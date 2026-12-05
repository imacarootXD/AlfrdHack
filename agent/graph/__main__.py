"""cd agent && python -m graph q3w   -> run the pipeline to the review pause and print a summary."""
from __future__ import annotations

import sys

from .pipeline import run_pipeline


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    run_key = sys.argv[1] if len(sys.argv) > 1 else "q3w"
    try:
        summary = run_pipeline(run_key)
    except KeyError as error:
        print(error.args[0])
        return 2
    out = [f"LedgerFlow agent run '{run_key}' ({summary['label']})  thread {summary['thread_id']}",
           f"mode: {summary['mode']}   tracing: {summary['tracing']}   llm cache: {summary['cache']}",
           f"files: {summary['files_total']} read, {len(summary['new_files'])} new -> {summary['new_files_by_class']}",
           f"VAT boxes: box1 {summary['boxes']['box1']:,.2f}  box4 {summary['boxes']['box4']:,.2f}  "
           f"box5 {summary['boxes']['box5']:,.2f} ({summary['boxes']['box5_direction']})",
           f"review queue: {len(summary['queue'])} flags, status {summary['status']}; top 5:"]
    for flag in summary["queue"][:5]:
        p = flag["priority"]
        out.append(f"  [{p['score']:>3}] {flag['severity']:<6} ask {flag['ask']:<5} {flag['title']}")
        out.append(f"        score = severity {p['severity']} + urgency {p['urgency']} "
                   f"({p['days_to_vat_due']} days to VAT due) + held {p['held']}")
        out.append(f"        next ({flag['explanation']['mode']}): {flag['explanation']['next_action']}")
        if flag.get("suggestion"):
            out.append(f"        memory: {flag['suggestion']['text']}")
    out += ["log:"] + [f"  {line}" for line in summary["log"]]
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
