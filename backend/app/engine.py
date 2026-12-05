from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from io import BytesIO
from pathlib import Path
from typing import Any

import pandas as pd


CLIENT_PREFIX = {"larkhall": "lar"}
ALLOWED_CURRENCIES = {"GBP", "USD", "EUR"}
PENNY = Decimal("0.01")


def _decimal(value: Any, *, default: Decimal | None = None) -> Decimal:
    if value is None or pd.isna(value) or str(value).strip() == "":
        if default is not None:
            return default
        raise ValueError("A required financial amount is blank.")
    try:
        return Decimal(str(value).replace(",", "").replace("£", "").strip())
    except InvalidOperation as exc:
        raise ValueError(f"Invalid financial amount: {value!r}") from exc


def _money(value: Decimal) -> float:
    return float(value.quantize(PENNY, rounding=ROUND_HALF_UP))


def _date(value: Any, *, dayfirst: bool = False) -> str:
    parsed = pd.to_datetime(value, dayfirst=dayfirst, errors="coerce", utc=True)
    if pd.isna(parsed):
        raise ValueError(f"Invalid transaction date: {value!r}")
    return parsed.strftime("%Y-%m-%d")


def _source_file(path: Path, pack_root: Path | None) -> str:
    if pack_root is not None:
        try:
            return path.resolve().relative_to(pack_root.resolve()).as_posix()
        except ValueError:
            pass
    return path.name


def _read_csv(path_or_buffer: Any, *, encoding: str | None = None) -> pd.DataFrame:
    if encoding is not None:
        return pd.read_csv(path_or_buffer, dtype=object, encoding=encoding, skip_blank_lines=False)
    try:
        return pd.read_csv(path_or_buffer, dtype=object, encoding="utf-8-sig", skip_blank_lines=False)
    except UnicodeDecodeError:
        if hasattr(path_or_buffer, "seek"):
            path_or_buffer.seek(0)
        return pd.read_csv(path_or_buffer, dtype=object, encoding="cp1252", skip_blank_lines=False)


def _record_id(client: str, kind: str, path: str, row: int) -> str:
    prefix = CLIENT_PREFIX.get(client, client[:3])
    key = re.sub(r"[^a-z0-9-]+", "-", Path(path).stem.lower()).strip("-")
    return f"{prefix}-{kind}-{key}-{row:04d}"


def _classify_bank(description: str, transaction_type: str, amount: Decimal) -> tuple[str | None, str]:
    upper = description.upper()
    if "STRIPE" in upper:
        return "Stripe", "payout"
    if "TILLPOINT" in upper:
        return "TillPoint", "payout"
    if transaction_type in {"CHG", "FEE"}:
        return "Bank", "fee"
    if transaction_type in {"FPI", "BGC"} and amount > 0:
        return description.title(), "sale"
    if amount < 0:
        return description.title(), "purchase"
    return description.title(), "other"


def _normalise_bank(
    frame: pd.DataFrame,
    client: str,
    source_file: str,
    sheet: str | None = None,
) -> list[dict[str, Any]]:
    records = []
    for index, row in frame.iterrows():
        if row.isna().all():
            continue
        row_number = int(index) + 2
        debit = _decimal(row.get("Debit Amount"), default=Decimal("0"))
        credit = _decimal(row.get("Credit Amount"), default=Decimal("0"))
        if debit == 0 and credit == 0:
            continue
        if debit != 0 and credit != 0:
            raise ValueError(f"Bank row {row_number} has both debit and credit amounts.")
        amount = credit if credit != 0 else -debit
        description = str(row.get("Transaction Description", "")).strip()
        transaction_type = str(row.get("Transaction Type", "")).strip()
        counterparty, record_type = _classify_bank(description, transaction_type, amount)
        source: dict[str, Any] = {"file": source_file, "row": row_number}
        if sheet is not None:
            source["sheet"] = sheet
        records.append({
            "id": _record_id(client, "bank", source_file, row_number),
            "client": client,
            "source": source,
            "date": _date(row.get("Transaction Date"), dayfirst=True),
            "description": description,
            "counterparty": counterparty,
            "amount": _money(amount),
            "currency": "GBP",
            "amount_gbp": _money(amount),
            "type": record_type,
            "documents": [],
        })
    return records


def _normalise_stripe(
    frame: pd.DataFrame,
    client: str,
    source_file: str,
    sheet: str | None = None,
) -> list[dict[str, Any]]:
    records = []
    for index, row in frame.iterrows():
        if row.isna().all():
            continue
        row_number = int(index) + 2
        currency = str(row.get("currency", "")).strip().upper()
        if currency not in ALLOWED_CURRENCIES:
            raise ValueError(f"Unsupported or missing Stripe currency on row {row_number}: {currency!r}")
        gross = _decimal(row.get("gross"))
        fee = _decimal(row.get("fee"))
        net = _decimal(row.get("net"))
        category = str(row.get("reporting_category", "")).strip().lower()
        source: dict[str, Any] = {"file": source_file, "row": row_number}
        if sheet is not None:
            source["sheet"] = sheet
        created = row.get("created") or row.get("automatic_payout_effective_at")
        records.append({
            "id": _record_id(client, "stripe", source_file, row_number),
            "client": client,
            "source": source,
            "date": _date(created),
            "description": str(row.get("description", "")).strip(),
            "counterparty": "Stripe",
            "amount": _money(net),
            "currency": currency,
            "amount_gbp": _money(net) if currency == "GBP" else None,
            "type": "sale" if category == "charge" else "other",
            "gross": _money(gross),
            "fee": _money(fee),
            "net": _money(net),
            "payout_id": str(row.get("automatic_payout_id", "")).strip() or None,
            "transaction_id": str(row.get("balance_transaction_id", "")).strip() or None,
            "reporting_category": str(row.get("reporting_category", "")).strip() or None,
            "documents": [],
        })
    return records


def _normalise_generic(
    frame: pd.DataFrame,
    client: str,
    source_file: str,
    sheet: str | None = None,
) -> list[dict[str, Any]]:
    aliases = {str(column).strip().lower(): column for column in frame.columns}

    def find(*names: str) -> Any:
        for name in names:
            if name in aliases:
                return aliases[name]
        return None

    date_column = find("date", "transaction date", "payment date")
    description_column = find("description", "transaction description", "details", "payee")
    amount_column = find("amount", "transaction amount", "net")
    debit_column = find("debit", "debit amount", "money out")
    credit_column = find("credit", "credit amount", "money in")
    if date_column is None or description_column is None or (
        amount_column is None and debit_column is None and credit_column is None
    ):
        raise ValueError(
            "Unrecognised CSV/Excel columns. Expected date, description, and amount or debit/credit columns."
        )

    records = []
    for index, row in frame.iterrows():
        if row.isna().all():
            continue
        row_number = int(index) + 2
        if amount_column is not None:
            amount = _decimal(row.get(amount_column))
        else:
            debit = _decimal(row.get(debit_column), default=Decimal("0")) if debit_column else Decimal("0")
            credit = _decimal(row.get(credit_column), default=Decimal("0")) if credit_column else Decimal("0")
            amount = credit if credit else -debit
        currency_column = find("currency")
        currency = str(row.get(currency_column, "GBP") if currency_column else "GBP").strip().upper()
        if currency not in ALLOWED_CURRENCIES:
            raise ValueError(f"Unsupported or missing currency on row {row_number}: {currency!r}")
        source: dict[str, Any] = {"file": source_file, "row": row_number}
        if sheet is not None:
            source["sheet"] = sheet
        records.append({
            "id": _record_id(client, "transaction", source_file, row_number),
            "client": client,
            "source": source,
            "date": _date(row.get(date_column), dayfirst=True),
            "description": str(row.get(description_column, "")).strip(),
            "counterparty": None,
            "amount": _money(amount),
            "currency": currency,
            "amount_gbp": _money(amount) if currency == "GBP" else None,
            "type": "sale" if amount > 0 else "purchase" if amount < 0 else "other",
            "documents": [],
        })
    return records


def _normalise_frame(
    frame: pd.DataFrame,
    client: str,
    source_file: str,
    sheet: str | None = None,
) -> list[dict[str, Any]]:
    columns = {str(column).strip().lower() for column in frame.columns}
    if {"transaction date", "transaction description", "debit amount", "credit amount"} <= columns:
        return _normalise_bank(frame, client, source_file, sheet)
    if {"balance_transaction_id", "gross", "fee", "net", "currency"} <= columns:
        return _normalise_stripe(frame, client, source_file, sheet)
    return _normalise_generic(frame, client, source_file, sheet)


def read_financial_file(path: Path, client: str, pack_root: Path | None = None) -> list[dict[str, Any]]:
    """Read a CSV or every sheet in an Excel workbook into traceable records."""
    path = Path(path)
    source_file = _source_file(path, pack_root)
    suffix = path.suffix.lower()
    if suffix == ".csv":
        frame = _read_csv(path)
        return _normalise_frame(frame, client, source_file)
    if suffix in {".xlsx", ".xls"}:
        sheets = pd.read_excel(path, sheet_name=None, dtype=object)
        return [
            record
            for sheet_name, frame in sheets.items()
            for record in _normalise_frame(frame, client, source_file, sheet_name)
        ]
    raise ValueError("Only CSV and Excel (.xls/.xlsx) files are supported.")


def read_uploaded_file(contents: bytes, filename: str, client: str) -> list[dict[str, Any]]:
    """Read uploaded CSV or Excel bytes without writing user uploads to disk."""
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        frame = _read_csv(BytesIO(contents))
        return _normalise_frame(frame, client, Path(filename).name)
    if suffix in {".xlsx", ".xls"}:
        sheets = pd.read_excel(BytesIO(contents), sheet_name=None, dtype=object)
        return [
            record
            for sheet_name, frame in sheets.items()
            for record in _normalise_frame(frame, client, Path(filename).name, sheet_name)
        ]
    raise ValueError("Only CSV and Excel (.xls/.xlsx) files are supported.")


def _stripe_bank_match(
    bank_records: list[dict[str, Any]],
    stripe_rows: pd.DataFrame,
    stripe_source_file: str,
) -> list[dict[str, Any]]:
    payouts = []
    for payout_id, group in stripe_rows.groupby("automatic_payout_id", dropna=True, sort=True):
        effective_at = group["automatic_payout_effective_at"].iloc[0]
        expected = sum((_decimal(value) for value in group["net"]), Decimal("0"))
        charges = group[group["reporting_category"].astype(str).str.lower() == "charge"]
        refund_rows = group[group["reporting_category"].astype(str).str.lower() == "refund"]
        dispute_rows = group[group["reporting_category"].astype(str).str.lower() == "dispute"]
        gross = sum((_decimal(value) for value in charges["gross"] if _decimal(value) > 0), Decimal("0"))
        refunds = -sum((_decimal(value) for value in refund_rows["gross"]), Decimal("0"))
        disputes = -sum((_decimal(value) for value in dispute_rows["gross"]), Decimal("0"))
        fees = sum((_decimal(value) for value in group["fee"]), Decimal("0"))
        candidates = [
            tx for tx in bank_records
            if tx["type"] == "payout"
            and tx["date"] == _date(effective_at)
            and abs(Decimal(str(tx["amount"])) - expected) <= PENNY
        ]
        if len(candidates) == 1:
            status = "matched"
            bank_transaction = candidates[0]
        elif len(candidates) > 1:
            status = "ambiguous"
            bank_transaction = None
        else:
            status = "unmatched"
            bank_transaction = None
        payouts.append({
            "payout_id": str(payout_id),
            "payout_date": _date(effective_at),
            "gross_sales": _money(gross),
            "refunds": _money(refunds),
            "disputes": _money(disputes),
            "fees": _money(fees),
            "net_payout": _money(expected),
            "status": status,
            "bank_transaction": bank_transaction,
            "stripe_sources": [
                {"file": stripe_source_file, "row": int(index) + 2}
                for index in group.index
            ],
        })
    return payouts


def reconcile_larkhall(pack_root: Path, period: str) -> dict[str, Any]:
    """Reconcile Larkhall's Stripe payouts for YYYY-MM to same-day bank credits."""
    if not re.fullmatch(r"\d{4}-\d{2}", period):
        raise ValueError("Period must use YYYY-MM format.")
    root = Path(pack_root)
    bank_path = root / "clients" / "larkhall" / "bank" / f"{period}.csv"
    stripe_path = root / "clients" / "larkhall" / "stripe" / f"payout_reconciliation_{period}.csv"
    missing = [str(path) for path in (bank_path, stripe_path) if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Missing Larkhall source file(s): {', '.join(missing)}")

    bank_records = read_financial_file(bank_path, "larkhall", root)
    stripe_frame = _read_csv(stripe_path, encoding="utf-8")
    stripe_source_file = _source_file(stripe_path, root)
    stripe_records = _normalise_frame(stripe_frame, "larkhall", stripe_source_file)

    stripe_id_values = stripe_frame["balance_transaction_id"]
    missing_stripe_ids = [
        int(index) + 2
        for index, value in stripe_id_values.items()
        if pd.isna(value) or not str(value).strip()
    ]
    stripe_ids = stripe_id_values.dropna().astype(str)
    stripe_ids = stripe_ids[stripe_ids.str.strip() != ""]
    duplicate_stripe_rows = [
        {"transaction_id": transaction_id, "rows": [int(index) + 2 for index in indexes]}
        for transaction_id, indexes in stripe_ids.groupby(stripe_ids).groups.items()
        if len(indexes) > 1
    ]
    arithmetic_errors = []
    for index, row in stripe_frame.iterrows():
        gross, fee, net = _decimal(row["gross"]), _decimal(row["fee"]), _decimal(row["net"])
        if abs((gross - fee) - net) > PENNY:
            arithmetic_errors.append({
                "row": int(index) + 2,
                "transaction_id": str(row["balance_transaction_id"]),
                "expected_net": _money(gross - fee),
                "reported_net": _money(net),
            })

    payouts = _stripe_bank_match(bank_records, stripe_frame, stripe_source_file)
    matched_bank_ids = {
        payout["bank_transaction"]["id"]
        for payout in payouts
        if payout["bank_transaction"] is not None
    }
    stripe_bank_lines = [
        tx for tx in bank_records
        if tx["counterparty"] == "Stripe" and tx["type"] == "payout"
    ]
    duplicate_bank_groups: dict[tuple[str, str, float], list[str]] = {}
    for tx in bank_records:
        key = (tx["date"], tx["description"], tx["amount"])
        duplicate_bank_groups.setdefault(key, []).append(tx["id"])
    duplicate_bank_rows = [
        {"date": key[0], "description": key[1], "amount": key[2], "transaction_ids": ids}
        for key, ids in duplicate_bank_groups.items()
        if len(ids) > 1
    ]

    stripe_categories = stripe_frame["reporting_category"].astype(str).str.lower()
    gross_sales = sum(
        (_decimal(value) for value in stripe_frame.loc[stripe_categories == "charge", "gross"]),
        Decimal("0"),
    )
    refunds = -sum(
        (_decimal(value) for value in stripe_frame.loc[stripe_categories == "refund", "gross"]),
        Decimal("0"),
    )
    disputes = -sum(
        (_decimal(value) for value in stripe_frame.loc[stripe_categories == "dispute", "gross"]),
        Decimal("0"),
    )
    fees = sum((_decimal(row["fee"]) for row in stripe_records), Decimal("0"))
    net_payouts = sum((_decimal(row["net"]) for row in stripe_records), Decimal("0"))
    return {
        "client": "larkhall",
        "period": period,
        "totals": {
            "gross_sales": _money(gross_sales),
            "refunds": _money(refunds),
            "disputes": _money(disputes),
            "stripe_fees": _money(fees),
            "net_payouts": _money(net_payouts),
        },
        "payouts": payouts,
        "exceptions": {
            "unmatched_payouts": [payout for payout in payouts if payout["status"] == "unmatched"],
            "ambiguous_payouts": [payout for payout in payouts if payout["status"] == "ambiguous"],
            "unmatched_bank_transactions": [
                tx for tx in stripe_bank_lines if tx["id"] not in matched_bank_ids
            ],
            "duplicate_stripe_transactions": duplicate_stripe_rows,
            "missing_stripe_transaction_ids": missing_stripe_ids,
            "duplicate_bank_transactions": duplicate_bank_rows,
            "inconsistent_stripe_transactions": arithmetic_errors,
        },
    }
