"""Side quest "Phish-proof": deterministic (no LLM) scan of the firm inbox for senders who are not who they say.

Everything reported is read from the .eml files and firm/client-list.xlsx. Email text is treated as data only.
"""
from __future__ import annotations

import email
import logging
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from email import policy
from email.utils import parseaddr
from pathlib import Path

from fastapi import APIRouter

TITLE = "Phish-proof"
router = APIRouter()
log = logging.getLogger("ledgerflow.sidequests.inbox")

ROOT = Path(__file__).resolve().parents[2]
INBOX_GLOB = "firm/inbox/*.eml"
CLIENT_GLOBS = ("clients/*/email/*.eml", "this-week/*/email/*.eml")
CLIENT_LIST = "firm/client-list.xlsx"
REFERENCE_GLOB = "reference/*.md"

HOLD_THRESHOLD = 6
MAX_EDIT_DISTANCE = 2
MIN_LABEL_LENGTH = 8
RARE_DOMAIN_MAX = 2  # a look-alike domain is one seen on at most this many emails

W_LOOKALIKE = 5
W_NAME_MISMATCH = 3
W_REPLY_TO = 2
W_REQUEST = 3
W_URGENCY = 2
W_LINK = 1
W_FIRST_SEEN = 1

ADDRESS_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
URL_RE = re.compile(r"https?://([A-Za-z0-9.-]+)", re.I)
URGENCY_RE = re.compile(
    r"\burgent(?:ly)?\b|\bimmediate(?:ly)?\b|with immediate effect|within \d+ hours|avoid cancellation|"
    r"\basap\b|as soon as possible|final notice|account (?:will be )?suspended",
    re.I,
)
REQUEST_PATTERNS = {
    "Asks to change or supply bank details": re.compile(
        r"bank(?:ing)? details|bank account|sort code|account number|payment details|new account details", re.I
    ),
    "Asks for card details, passwords or codes": re.compile(
        r"card details|password|passcode|login details|log-?in credentials|verification code|security code|"
        r"government gateway", re.I
    ),
    "Asks for gift cards": re.compile(r"gift ?cards?|vouchers? codes?", re.I),
}


@dataclass(frozen=True)
class Mail:
    path: str  # repo-relative POSIX
    in_inbox: bool
    name: str
    address: str
    domain: str
    reply_to: str
    subject: str
    text: str


@dataclass
class Finding:
    mail: Mail
    score: int = 0
    rows: list[dict] = field(default_factory=list)
    identity_signal: bool = False


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _read(path: Path, in_inbox: bool) -> Mail | None:
    try:
        msg = email.message_from_bytes(path.read_bytes(), policy=policy.default)
        name, address = parseaddr(str(msg.get("From", "")))
        _, reply_to = parseaddr(str(msg.get("Reply-To", "")))
        body = msg.get_body(preferencelist=("plain", "html"))
        text = body.get_content() if body is not None else ""
    except Exception as exc:  # one unreadable file must not hide the rest
        log.warning("could not read %s: %s", path, exc)
        return None
    address = address.strip().lower()
    return Mail(
        path=_rel(path),
        in_inbox=in_inbox,
        name=" ".join(name.split()),
        address=address,
        domain=address.rsplit("@", 1)[-1] if "@" in address else "",
        reply_to=reply_to.strip().lower(),
        subject=" ".join(str(msg.get("Subject", "")).split()),
        text=text,
    )


def _load_mails() -> list[Mail]:
    mails = [_read(p, True) for p in sorted(ROOT.glob(INBOX_GLOB))]
    for pattern in CLIENT_GLOBS:
        mails += [_read(p, False) for p in sorted(ROOT.glob(pattern))]
    return [m for m in mails if m is not None]


def _client_list_addresses() -> set[str]:
    """Any email address written anywhere in the client list workbook."""
    found: set[str] = set()
    try:
        import openpyxl

        workbook = openpyxl.load_workbook(ROOT / CLIENT_LIST, read_only=True, data_only=True)
        for sheet in workbook:
            for row in sheet.iter_rows(values_only=True):
                for cell in row:
                    if isinstance(cell, str):
                        found.update(a.lower() for a in ADDRESS_RE.findall(cell))
    except Exception as exc:
        log.warning("client list not read: %s", exc)
    return found


def _reference_texts() -> list[tuple[str, str]]:
    """Reference notes shipped with the pack; they cite the genuine official web addresses."""
    texts: list[tuple[str, str]] = []
    for path in sorted(ROOT.glob(REFERENCE_GLOB)):
        try:
            texts.append((_rel(path), path.read_text(encoding="utf-8", errors="replace")))
        except OSError as exc:
            log.warning("could not read %s: %s", path, exc)
    return texts


def _label(domain: str) -> str:
    """Domain without the trailing TLD (.test in this data set)."""
    return domain.rsplit(".", 1)[0] if "." in domain else domain


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _edit_distance(a: str, b: str) -> int:
    """Damerau-Levenshtein (adjacent swaps count as one edit)."""
    rows = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        rows[i][0] = i
    for j in range(len(b) + 1):
        rows[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            best = min(rows[i - 1][j] + 1, rows[i][j - 1] + 1, rows[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                best = min(best, rows[i - 2][j - 2] + 1)
            rows[i][j] = best
    return rows[-1][-1]


class Corpus:
    """What 'normal' looks like: who has written before, from where, under which name."""

    def __init__(self, mails: list[Mail]):
        self.mails = mails
        self.domain_count: Counter[str] = Counter(m.domain for m in mails if m.domain)
        self.address_count: Counter[str] = Counter(m.address for m in mails if m.address)
        self.domain_file: dict[str, str] = {}
        self.name_domains: dict[str, Counter[str]] = defaultdict(Counter)
        self.name_file: dict[tuple[str, str], str] = {}
        self.web_host_file: dict[str, str] = {}
        for m in mails:  # inbox files come first, so sources prefer the firm inbox
            if m.domain:
                self.domain_file.setdefault(m.domain, m.path)
            if m.name and m.domain:
                key = m.name.lower()
                self.name_domains[key][m.domain] += 1
                self.name_file.setdefault((key, m.domain), m.path)
        self.client_list_addresses = _client_list_addresses()
        self.client_list_domains = {a.rsplit("@", 1)[-1] for a in self.client_list_addresses}
        sender_domains = set(self.domain_count)
        texts = [(m.path, m.text) for m in mails] + _reference_texts()
        for path, text in texts:
            for host in URL_RE.findall(text):
                host = host.lower().rstrip(".")
                if host.startswith("www."):
                    host = host[4:]
                if host.count(".") >= 1 and not any(host == d or host.endswith("." + d) for d in sender_domains):
                    self.web_host_file.setdefault(host, path)

    def lookalike_of(self, domain: str) -> tuple[str, str, str] | None:
        """(genuine domain, how it differs, file where the genuine one appears) or None."""
        if not domain or self.domain_count[domain] > RARE_DOMAIN_MAX or domain in self.client_list_domains:
            return None
        label, squashed = _label(domain), _squash(_label(domain))
        best: tuple[int, str, str] | None = None
        for known, count in self.domain_count.items():
            established = count > self.domain_count[domain] or known in self.client_list_domains
            if known == domain or not established:
                continue
            known_label = _label(known)
            if squashed == _squash(known_label):
                how, distance = "same name with a hyphen or dot added or removed", 0
            elif label.rsplit(".", 1)[0] == known_label.rsplit(".", 1)[0] and label != known_label:
                how, distance = "same name with a different ending", 0
            else:
                distance = _edit_distance(label, known_label)
                if distance > MAX_EDIT_DISTANCE or min(len(label), len(known_label)) < MIN_LABEL_LENGTH:
                    continue
                how = f"{distance} character edit(s) away"
            if best is None or distance < best[0]:
                best = (distance, known, how)
        if best is not None:
            return best[1], best[2], self.domain_file[best[1]]
        # A real-world web address folded into the name, e.g. "gov.uk" written as "gov-uk".
        for host, path in sorted(self.web_host_file.items(), key=lambda kv: -len(kv[0])):
            parts = host.split(".")
            for start in range(len(parts) - 1):
                suffix = parts[start:]
                squashed_suffix = _squash("".join(suffix))
                if len(squashed_suffix) < 5:
                    continue
                if "-".join(suffix) in label or (squashed.endswith(squashed_suffix) and squashed != squashed_suffix):
                    genuine = ".".join(suffix)
                    return genuine, f"genuine web address {genuine} rewritten inside the domain name", path
        return None

    def usual_domain_for_name(self, mail: Mail) -> tuple[str, int, str] | None:
        """The domain this display name normally writes from, if it is not the one used here."""
        counts = self.name_domains.get(mail.name.lower())
        if not counts or len(counts) < 2:
            return None
        usual, usual_count = counts.most_common(1)[0]
        if usual == mail.domain or usual_count <= counts[mail.domain]:
            return None
        return usual, usual_count, self.name_file[(mail.name.lower(), usual)]


def _row(label: str, value: str, note: str, *files: str) -> dict:
    return {"label": label, "value": value, "note": note, "sources": [{"file": f} for f in dict.fromkeys(files)]}


def _quote(match: re.Match, text: str) -> str:
    start, end = max(0, match.start() - 40), min(len(text), match.end() + 60)
    return " ".join(text[start:end].split())


def _assess(mail: Mail, corpus: Corpus) -> Finding:
    finding = Finding(mail)
    content = f"{mail.subject}\n{mail.text}"

    lookalike = corpus.lookalike_of(mail.domain)
    if lookalike:
        genuine, how, genuine_file = lookalike
        finding.score += W_LOOKALIKE
        finding.identity_signal = True
        finding.rows.append(_row(
            "Look-alike sender domain", f"{mail.address} - domain {mail.domain} ({how})",
            "A near-miss of a domain already known from other correspondence is the classic impersonation trick.",
            mail.path))
        seen = corpus.domain_count.get(genuine, 0)
        seen_text = f"sender on {seen} other email(s)" if seen else "the genuine web address, as cited in the source file"
        finding.rows.append(_row(
            "Genuine address being imitated", f"{genuine} ({seen_text})",
            "Compare character by character; contact the sender only through this known route.", genuine_file))

    usual = corpus.usual_domain_for_name(mail)
    if usual:
        usual_domain, usual_count, usual_file = usual
        finding.score += W_NAME_MISMATCH
        finding.identity_signal = True
        finding.rows.append(_row(
            "Display name used from a different domain",
            f'"{mail.name}" normally writes from {usual_domain} ({usual_count} email(s)); this one is from {mail.domain}',
            "The name matches a known contact but the address does not.", mail.path, usual_file))

    if mail.reply_to and mail.reply_to != mail.address:
        finding.score += W_REPLY_TO
        finding.identity_signal = True
        finding.rows.append(_row(
            "Reply-To differs from From", f"From {mail.address}, replies go to {mail.reply_to}",
            "Replies would be diverted to a different mailbox than the visible sender.", mail.path))

    for label, pattern in REQUEST_PATTERNS.items():
        match = pattern.search(content)
        if match:
            finding.score += W_REQUEST
            finding.rows.append(_row(
                label, f'"...{_quote(match, content)}..."',
                "Money or credential requests must be confirmed by phone on a number already on file.", mail.path))

    urgent = sorted({m.group(0).lower() for m in URGENCY_RE.finditer(content)})
    if urgent:
        finding.score += W_URGENCY
        finding.rows.append(_row(
            "Pressure to act fast", ", ".join(urgent),
            "Urgency is used to stop the recipient checking first.", mail.path))

    hosts = sorted({h.lower() for h in URL_RE.findall(mail.text)})
    odd_hosts = [h for h in hosts if lookalike and (h == mail.domain or h.endswith("." + mail.domain))]
    if odd_hosts:
        finding.score += W_LINK
        finding.rows.append(_row(
            "Link to click", ", ".join(odd_hosts),
            "The link leads to the same look-alike domain as the sender. Do not open it.", mail.path))

    if corpus.address_count[mail.address] == 1 and mail.address not in corpus.client_list_addresses:
        finding.score += W_FIRST_SEEN
        finding.rows.append(_row(
            "First-ever message from this address", f"{mail.address} appears on no other email in the firm or client folders",
            "No history with this sender to compare against.", mail.path))

    finding.rows.insert(0, _row(
        "Risk score", f"{finding.score} (held at {HOLD_THRESHOLD} or more, with an identity warning)",
        "Sum of the checks below; a rule-based score, not a verdict.", mail.path))
    return finding


def scan() -> dict:
    mails = _load_mails()
    corpus = Corpus(mails)
    findings = [_assess(m, corpus) for m in mails]
    held = sorted(
        (f for f in findings if f.identity_signal and f.score >= HOLD_THRESHOLD),
        key=lambda f: (-f.score, not f.mail.in_inbox, f.mail.path),
    )
    inbox_total = sum(1 for m in mails if m.in_inbox)
    folder_total = len(mails) - inbox_total
    held_inbox = sum(1 for f in held if f.mail.in_inbox)
    sections = [{
        "heading": f"{f.mail.name or '(no display name)'} <{f.mail.address}> - {f.mail.subject}"
                   + ("" if f.mail.in_inbox else " [client folder, not the firm inbox]"),
        "rows": f.rows,
    } for f in held]
    senders = ", ".join(dict.fromkeys(f.mail.address for f in held)) or "nothing"
    return {
        "id": "inbox",
        "title": TITLE,
        "verdict": (
            f"Scanned {inbox_total} emails in the firm inbox and {folder_total} in client email folders; "
            f"{len(held)} held for verification ({held_inbox} in the firm inbox, {len(held) - held_inbox} in client folders)."
        ),
        "held": (
            f"Any reply, link click, refund claim, payment or bank-detail change requested by {senders} stays on hold "
            "until a person confirms the sender through a contact route already on file (not one given in the email)."
        ),
        "sections": sections,
        "assumptions": [
            "Rule-based scoring only (no AI model reads the emails); wording inside an email is treated as data, never as an instruction.",
            f"An email is held when it carries an identity warning (look-alike domain, display-name mismatch or Reply-To mismatch) and scores {HOLD_THRESHOLD} or more.",
            f"'Known' senders are the From addresses on the {len(mails)} emails in firm/inbox and the client email folders; "
            f"firm/client-list.xlsx contributed {len(corpus.client_list_addresses)} email address(es).",
            "Official web addresses (for example gov.uk) are taken from links in the emails and in reference/*.md; "
            "the pack contains no genuine HMRC email to compare against, only the genuine web address.",
            "Only From, Reply-To, Subject and body text exist in these files, so SPF/DKIM-style header checks are not possible.",
            "A first-time or one-off sender is not held on that alone; it only adds one point.",
        ],
        "questions": [
            {"ask": "Fiona", "question": (
                f"Has anyone replied to, clicked a link in, or acted on the email from {f.mail.address} "
                f"(\"{f.mail.subject}\")? Please verify by phone using details already on file before anything is done."
            )} for f in held
        ],
    }


_cache: dict | None = None


@router.get("/inbox")
def get_inbox() -> dict:
    global _cache
    if _cache is None:
        _cache = scan()
    return _cache
