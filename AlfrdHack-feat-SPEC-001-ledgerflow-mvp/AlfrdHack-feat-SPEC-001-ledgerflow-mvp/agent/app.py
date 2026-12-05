"""Fiona's review desk: the VAT return, every number opened to its source, and the decisions.

Run:  python agent/app.py   then open http://127.0.0.1:5057
"""
from __future__ import annotations

import csv
import email
import io
import json
from datetime import datetime
from email import policy
from pathlib import Path

from flask import Flask, abort, redirect, render_template, request, send_file, url_for

from close import close_quarter, gbp
from readers import ROOT, pdf_lines
from replies import attach_replies, draft_message

app = Flask(__name__)
DECISIONS_FILE = Path(__file__).resolve().parent / "decisions.json"
RUNS = {
    "q3": {"folders": ["clients/larkhall"], "start": "2026-09-01", "end": "2026-11-30",
           "label": "Sep to Nov 2026", "period": "26A3", "hint": "Files as they stood on 30 November"},
    "q3w": {"folders": ["clients/larkhall", "this-week/larkhall"], "start": "2026-09-01", "end": "2026-11-30",
            "label": "Sep to Nov 2026 + this week", "period": "26A3", "hint": "Adds everything that arrived 1 to 4 December"},
    "q2": {"folders": ["worked-examples/larkhall", "clients/larkhall"], "start": "2026-06-01", "end": "2026-08-31",
           "label": "Jun to Aug 2026 (already filed)", "period": "26A2", "hint": "Self-test against the return Tom filed"},
}
BOX_NAMES = {"box1": "VAT due on sales", "box2": "VAT due on acquisitions", "box3": "Total VAT due",
             "box4": "VAT reclaimed on purchases", "box5": "Net VAT", "box6": "Sales excluding VAT",
             "box7": "Purchases excluding VAT", "box8": "Supplies to EU", "box9": "Acquisitions from EU"}
_cache: dict[str, object] = {}


def get_run(key: str):
    if key not in RUNS:
        abort(404)
    if key not in _cache:
        spec = RUNS[key]
        result = close_quarter(spec["folders"], spec["start"], spec["end"], spec["label"])
        attach_replies(result)
        _cache[key] = result
    return _cache[key]


def load_decisions() -> dict:
    if not DECISIONS_FILE.exists():
        return {}
    return json.loads(DECISIONS_FILE.read_text(encoding="utf-8"))


def filed_return(period: str) -> dict | None:
    path = ROOT / "firm" / "hmrc-api" / f"vat-return-{period}-larkhall.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def obligation(period: str) -> dict:
    data = json.loads((ROOT / "firm" / "hmrc-api" / "vat-obligations-larkhall.json").read_text(encoding="utf-8"))
    return next((o for o in data["obligations"] if o["periodKey"] == period), {})


@app.template_filter("money")
def money(value) -> str:
    return gbp(value)


@app.template_filter("src")
def source_link(source: dict) -> str:
    params = {k: v for k, v in source.items() if k in ("file", "row", "row_to", "page", "line", "filter")}
    return url_for("source", **params)


@app.template_filter("srclabel")
def source_label(source: dict) -> str:
    name = source["file"].split("/")[-1]
    if "row" in source:
        return f"{name}, row {source['row']}" + (f" to {source['row_to']}" if source.get("row_to") else "")
    if "line" in source:
        return f"{name}, page {source.get('page', 1)} line {source['line']}"
    return name


@app.route("/")
def home():
    return redirect(url_for("desk", key="q3"))


@app.route("/run/<key>")
def desk(key: str):
    run = get_run(key)
    decisions = load_decisions()
    order = {"high": 0, "medium": 1, "low": 2}
    flags = sorted(run.flags, key=lambda f: (f["id"] in decisions, order[f["severity"]]))
    filed = filed_return(RUNS[key]["period"])
    boxes = run.boxes()
    check = None
    if filed:
        pairs = [("box1", "vatDueSales"), ("box4", "vatReclaimedCurrPeriod"), ("box5", "netVatDue"),
                 ("box6", "totalValueSalesExVAT"), ("box7", "totalValuePurchasesExVAT")]
        check = [{"box": b, "mine": boxes[b], "filed": filed[f], "same": float(boxes[b]) == float(filed[f])} for b, f in pairs]
    return render_template("desk.html", run=run, key=key, runs=RUNS, boxes=boxes, names=BOX_NAMES, flags=flags,
                           decisions=decisions, check=check, obligation=obligation(RUNS[key]["period"]),
                           open_count=sum(1 for f in run.flags if f["id"] not in decisions),
                           message=draft_message(run, decisions))


@app.route("/run/<key>/box/<box>")
def box(key: str, box: str):
    run = get_run(key)
    if box not in ("box1", "box4", "box6", "box7"):
        abort(404)
    groups = run.groups(box)
    for group in groups:
        group["entries"] = [e for e in run.entries if e["group"] == group["group"] and e[box] != 0]
    return render_template("box.html", run=run, key=key, box=box, name=BOX_NAMES[box], groups=groups,
                           total=run.boxes().get(box + "_exact", run.boxes()[box]), final=run.boxes()[box])


@app.route("/run/<key>/decide/<flag_id>", methods=["POST"])
def decide(key: str, flag_id: str):
    run = get_run(key)
    flag = next((f for f in run.flags if f["id"] == flag_id), None)
    choice = request.form.get("choice", "")
    if flag is None or choice not in ("approve", "reject", "ask", "reopen"):
        abort(400)
    decisions = load_decisions()
    if choice == "reopen":
        decisions.pop(flag_id, None)
    else:
        decisions[flag_id] = {"choice": choice, "note": request.form.get("note", "").strip()[:500],
                              "title": flag["title"], "by": "Fiona Keane",
                              "at": datetime.now().isoformat(timespec="seconds")}
    DECISIONS_FILE.write_text(json.dumps(decisions, indent=2), encoding="utf-8")
    return redirect(url_for("desk", key=key) + f"#f-{flag_id}")


@app.route("/rerun/<key>", methods=["POST"])
def rerun(key: str):
    _cache.pop(key, None)
    return redirect(url_for("desk", key=key))


def safe_path(relative: str) -> Path:
    path = (ROOT / relative).resolve()
    if ROOT not in path.parents or not path.is_file():
        abort(404)
    return path


@app.route("/raw")
def raw():
    return send_file(safe_path(request.args.get("file", "")))


@app.route("/source")
def source():
    relative = request.args.get("file", "")
    path = safe_path(relative)
    row = request.args.get("row", type=int)
    row_to = request.args.get("row_to", type=int) or row
    line = request.args.get("line", type=int)
    page = request.args.get("page", type=int) or 1
    needle = request.args.get("filter", "")
    suffix = path.suffix.lower()
    view = {"file": relative, "kind": "other", "needle": needle}
    if suffix == ".csv":
        raw_bytes = path.read_bytes()
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw_bytes.decode("cp1252")
        rows = list(csv.reader(io.StringIO(text)))
        view.update(kind="csv", header=rows[0], rows=[{"n": i, "cells": cells, "hit": bool(
            (row and row <= i <= row_to) or (needle and all(part in ",".join(cells) for part in needle.split(" ", 1))))}
            for i, cells in enumerate(rows[1:], start=2)])
    elif suffix == ".pdf":
        view.update(kind="pdf", lines=[{"page": p, "n": n, "text": t, "hit": p == page and n == line}
                                       for p, n, t in pdf_lines(str(path))])
    elif suffix == ".eml":
        with path.open("rb") as handle:
            msg = email.message_from_binary_file(handle, policy=policy.default)
        body = msg.get_body(("plain",))
        view.update(kind="eml", headers={h: str(msg[h] or "") for h in ("From", "To", "Date", "Subject", "Reply-To")},
                    body=body.get_content() if body else "")
    elif suffix in (".jpg", ".jpeg", ".png"):
        view.update(kind="image")
    elif suffix in (".txt", ".md", ".xml", ".json"):
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        view.update(kind="text", lines=[{"n": i, "text": t, "hit": i == line} for i, t in enumerate(lines, start=1)])
    return render_template("source.html", view=view)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5057, debug=False)
