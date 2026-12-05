// React hooks over ledgerflowApi.ts. useState/useEffect only, no data-fetching library.
import { useCallback, useEffect, useState } from "react";
import * as api from "./ledgerflowApi";
import type { BoxKey, DecisionChoice, Flag, RunKey } from "./ledgerflowApi";

export interface AsyncState<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
  reload: () => void;
}

/** Runs `load` on mount and whenever `key` changes. Ignores results from a stale request. */
function useApi<T>(load: () => Promise<T>, key: string): AsyncState<T> {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    load()
      .then((result) => {
        if (!cancelled) setData(result);
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : "Something went wrong");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // `load` is a fresh closure each render; `key` carries its real inputs.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, tick]);

  const reload = useCallback(() => setTick((n) => n + 1), []);
  return { data, loading, error, reload };
}

export const useClients = () => useApi(api.getClients, "clients");
export const useSummary = (run: RunKey) => useApi(() => api.getSummary(run), `summary:${run}`);
export const useActivity = (run: RunKey) => useApi(() => api.getActivity(run), `activity:${run}`);
export const useStatus = (run: RunKey) => useApi(() => api.getStatus(run), `status:${run}`);
export const useQueue = () => useApi(api.getQueue, "queue");
export const useReturn = (run: RunKey) => useApi(() => api.getReturn(run), `return:${run}`);
export const useBox = (run: RunKey, box: BoxKey) => useApi(() => api.getBox(run, box), `box:${run}:${box}`);
export const useTransactions = (run: RunKey) => useApi(() => api.getTransactions(run), `transactions:${run}`);
export const useFlags = (run: RunKey) => useApi(() => api.getFlags(run), `flags:${run}`);
export const useHistory = (run: RunKey) => useApi(() => api.getHistory(run), `history:${run}`);
export const useMessage = (run: RunKey) => useApi(() => api.getMessage(run), `message:${run}`);
export const useAgentStatus = () => useApi(api.getAgentStatus, "agent-status");
export const useMemory = (client = "larkhall") => useApi(() => api.getMemory(client), `memory:${client}`);

/** Approve / Reject / Ask / Reopen. Call `reload()` on the list hook in `onDone` to refresh it. */
export function useDecideFlag(run: RunKey, onDone?: (flag: Flag) => void) {
  const [saving, setSaving] = useState<string | null>(null); // the flag id being saved
  const [error, setError] = useState<string | null>(null);

  const decide = useCallback(
    async (flagId: string, choice: DecisionChoice | "reopen", note = "") => {
      setSaving(flagId);
      setError(null);
      try {
        const flag = await api.decideFlag(run, flagId, choice, note);
        onDone?.(flag);
        return flag;
      } catch (cause: unknown) {
        setError(cause instanceof Error ? cause.message : "The decision was not saved");
        return null;
      } finally {
        setSaving(null);
      }
    },
    [run, onDone],
  );

  return { decide, saving, error };
}
