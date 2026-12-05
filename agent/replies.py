"""This week's replies: read what the client said (chat, voice-note transcripts) and pin
each reply to the open question it answers. No reply is treated as an instruction and
nothing is auto-resolved: a reply is evidence shown next to the flag for Fiona to accept.
"""
from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal

from readers import rel

CHAT_LINE = re.compile(r"^\u200e?\[(\d\d/\d\d/\d{4}), (\d\d:\d\d:\d\d)\] ([^:]+): (.*)$")
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9}


def amounts_in(text: str) -> set[Decimal]:
    found = {Decimal(m.replace(",", "")) for m in re.findall(r"£\s?([\d,]+(?:\.\d\d)?)", text)}
    for word, n in NUMBER_WORDS.items():
        if re.search(rf"\b{word} hundred\b", text, re.I):
            found.add(Decimal(n * 100))
    return found


def read_messages(run) -> list[dict]:
    """Messages from the client dated after the quarter end, from every chat export and transcript."""
    messages = []
    for folder in run.folders:
        for chat in sorted(folder.rglob("_chat.txt")):
            for line_no, line in enumerate(chat.read_text(encoding="utf-8").splitlines(), start=1):
                match = CHAT_LINE.match(line.strip())
                if not match:
                    continue
                when = datetime.strptime(f"{match.group(1)} {match.group(2)}", "%d/%m/%Y %H:%M:%S")
                if when.date() <= run.end or "Keane" in match.group(3):
                    continue
                text = match.group(4).replace("\u200e", "")
                attached = re.search(r"<attached: ([^>]+)>", text)
                messages.append({"when": when, "who": match.group(3), "text": text, "channel": "WhatsApp",
                                 "source": {"file": rel(chat), "line": line_no},
                                 "attachment": attached.group(1) if attached else None, "folder": chat.parent})
        for transcript in sorted(folder.rglob("transcripts/*.txt")):
            stamp = re.search(r"(\d{4}-\d\d-\d\d-\d\d-\d\d-\d\d)", transcript.name)
            when = datetime.strptime(stamp.group(1), "%Y-%m-%d-%H-%M-%S") if stamp else datetime.max
            if when.date() <= run.end:
                continue
            messages.append({"when": when, "who": "Client", "text": transcript.read_text(encoding="utf-8").strip(),
                             "channel": "Voice note (transcript)", "source": {"file": rel(transcript), "line": 1},
                             "attachment": None, "folder": transcript.parent})
    messages.sort(key=lambda m: m["when"])
    # A photo and the caption sent with it are one reply: give the caption its attachment.
    for earlier, later in zip(messages, messages[1:]):
        if earlier["attachment"] and not later["attachment"] and (later["when"] - earlier["when"]).seconds <= 5:
            later["attachment"] = earlier["attachment"]
            later["attachment_source"] = {"file": rel(earlier["folder"] / earlier["attachment"])}
    return [m for m in messages if not re.match(r"^<attached:", m["text"])]


def attach_replies(run) -> None:
    messages = read_messages(run)
    run.replies = messages
    for flag in run.flags:
        flag["replies"] = []
        # Match on the individual amounts a flag lists, never on a total it adds up itself:
        # two unrelated things can share a total (3 x £42.00 gym = one £126.00 supplier receipt).
        itemised = flag["kind"] in ("personal", "no-receipt", "overdue")
        wanted = amounts_in(flag["why"] if itemised else flag["title"] + " " + flag["why"])
        for message in messages:
            hit = amounts_in(message["text"]) & wanted
            if hit:
                flag["replies"].append({**message, "amounts": sorted(hit)})


def draft_message(run, decisions: dict) -> str:
    """One message to the client covering every open question that is theirs to answer."""
    questions = [f for f in run.flags if f["ask"] == "Maya" and f["id"] not in decisions and not f.get("replies")]
    if not questions:
        return ""
    lines = [f"Hi Maya, it's Keane & Keith. {len(questions)} things and your VAT return for {run.label.split(' +')[0]} is done:"]
    for number, flag in enumerate(questions, start=1):
        lines.append(f"{number}. {flag['question']}")
    lines.append("Reply here or send a voice note, whichever's easier.")
    return "\n".join(lines)
