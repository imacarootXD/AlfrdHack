from __future__ import annotations

import tempfile
import unittest
import os
from pathlib import Path

import pandas as pd

from backend.app.engine import read_financial_file, read_uploaded_file, reconcile_larkhall


def _pack_root() -> Path:
    return Path(os.environ.get(
        "ALFRD_PACK_ROOT",
        Path(__file__).resolve().parents[2],  # the data pack at the repository root
    ))


class IngestionTests(unittest.TestCase):
    def test_csv_bank_records_keep_source_row_and_signed_amount(self) -> None:
        content = (
            "Transaction Date,Transaction Type,Transaction Description,Debit Amount,Credit Amount\n"
            "03/07/2026,BGC,STRIPE PAYMENTS UK LTD,,1838.60\n"
            "04/07/2026,DEB,CARD 1234 SUPPLIES,64.99,\n"
        ).encode("cp1252")

        records = read_uploaded_file(content, "bank.csv", "larkhall")

        self.assertEqual([record["amount_gbp"] for record in records], [1838.6, -64.99])
        self.assertEqual(records[0]["type"], "payout")
        self.assertEqual(records[1]["source"], {"file": "bank.csv", "row": 3})

    def test_excel_records_preserve_sheet_name_and_row(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ledger.xlsx"
            with pd.ExcelWriter(path) as writer:
                pd.DataFrame([{
                    "Date": "2026-09-01",
                    "Description": "Coffee sale",
                    "Amount": 25.5,
                }]).to_excel(writer, sheet_name="Sales", index=False)

            records = read_financial_file(path, "larkhall")

        self.assertEqual(records[0]["source"], {"file": "ledger.xlsx", "row": 2, "sheet": "Sales"})
        self.assertEqual(records[0]["amount_gbp"], 25.5)

    def test_unrecognised_file_type_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "Only CSV and Excel"):
            read_uploaded_file(b"data", "ledger.pdf", "larkhall")


class ReconciliationTests(unittest.TestCase):
    def test_larkhall_september_payouts_match_bank_and_balance(self) -> None:
        pack_root = _pack_root()
        if not pack_root.is_dir():
            self.skipTest("Local data pack not found; set ALFRD_PACK_ROOT to enable the integration test.")

        result = reconcile_larkhall(pack_root, "2026-09")

        self.assertEqual(result["period"], "2026-09")
        self.assertTrue(result["payouts"])
        self.assertTrue(all(payout["status"] == "matched" for payout in result["payouts"]))
        self.assertEqual(result["exceptions"]["unmatched_payouts"], [])
        self.assertEqual(result["exceptions"]["inconsistent_stripe_transactions"], [])
        self.assertAlmostEqual(
            result["totals"]["gross_sales"] - result["totals"]["stripe_fees"],
            result["totals"]["net_payouts"],
            places=2,
        )

    def test_refunds_are_not_conflated_with_disputes(self) -> None:
        pack_root = _pack_root()
        if not pack_root.is_dir():
            self.skipTest("Local data pack not found; set ALFRD_PACK_ROOT to enable the integration test.")

        result = reconcile_larkhall(pack_root, "2026-10")

        self.assertEqual(result["totals"]["gross_sales"], 9214.0)
        self.assertEqual(result["totals"]["refunds"], 28.0)
        self.assertEqual(result["totals"]["disputes"], 42.0)
        self.assertEqual(result["totals"]["stripe_fees"], 195.21)
        self.assertEqual(result["totals"]["net_payouts"], 8948.79)

    def test_duplicates_and_arithmetic_mismatch_are_flagged(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bank_dir = root / "clients" / "larkhall" / "bank"
            stripe_dir = root / "clients" / "larkhall" / "stripe"
            bank_dir.mkdir(parents=True)
            stripe_dir.mkdir(parents=True)
            (bank_dir / "2026-09.csv").write_text(
                "Transaction Date,Transaction Type,Transaction Description,Debit Amount,Credit Amount\n"
                "04/09/2026,BGC,STRIPE PAYMENTS UK LTD,,9.00\n"
                "04/09/2026,BGC,STRIPE PAYMENTS UK LTD,,9.00\n",
                encoding="utf-8",
            )
            header = (
                "automatic_payout_effective_at,automatic_payout_id,available_on,balance_transaction_id,"
                "created,currency,description,fee,gross,net,reporting_category\n"
            )
            row = (
                "2026-09-04 00:00:00,po_test,2026-09-04 00:00:00,txn_duplicate,"
                "2026-09-03 12:00:00,gbp,Test charge,1.00,10.00,8.00,charge\n"
            )
            (stripe_dir / "payout_reconciliation_2026-09.csv").write_text(
                header + row + row,
                encoding="utf-8",
            )

            result = reconcile_larkhall(root, "2026-09")

        self.assertEqual(len(result["exceptions"]["duplicate_stripe_transactions"]), 1)
        self.assertEqual(len(result["exceptions"]["duplicate_bank_transactions"]), 1)
        self.assertEqual(len(result["exceptions"]["inconsistent_stripe_transactions"]), 2)
        self.assertEqual(len(result["exceptions"]["unmatched_payouts"]), 1)


if __name__ == "__main__":
    unittest.main()
