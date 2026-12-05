from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.ledgerflow import api as ledgerflow_api
from backend.app.main import app


class LedgerFlowIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_review_desk_and_api_are_mounted(self) -> None:
        page = self.client.get("/review/")
        script = self.client.get("/review/app.js")
        health = self.client.get("/ledgerflow/api/health")

        self.assertEqual(page.status_code, 200)
        self.assertIn("Larkhall close", page.text)
        self.assertEqual(script.status_code, 200)
        self.assertEqual(health.json(), {"status": "ok"})

    def test_q3_return_and_verified_stripe_matches(self) -> None:
        response = self.client.get("/ledgerflow/api/run/q3/return")
        self.assertEqual(response.status_code, 200)
        result = response.json()

        self.assertEqual(result["boxes"]["box1"], 2521.93)
        self.assertEqual(result["boxes"]["box4"], 3206.2)
        self.assertEqual(result["boxes"]["box5"], 684.27)
        self.assertEqual(result["boxes"]["box6"], 110977)
        self.assertEqual(result["boxes"]["box7"], 80832)

        transactions = self.client.get("/ledgerflow/api/run/q3/transactions").json()
        payouts = [row for row in transactions if row["type"] == "stripe_payout"]
        self.assertEqual(len(payouts), 13)
        self.assertTrue(all(row["status"] == "matched" for row in payouts))

    def test_review_decision_is_saved_and_reopened(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            decisions_file = Path(directory) / "decisions.json"
            history_file = Path(directory) / "review_history.jsonl"
            with (
                patch.object(ledgerflow_api, "DECISIONS_FILE", decisions_file),
                patch.object(ledgerflow_api, "HISTORY_FILE", history_file),
            ):
                flags = self.client.get("/ledgerflow/api/run/q3/flags").json()
                flag_id = flags[0]["id"]
                endpoint = f"/ledgerflow/api/run/q3/flags/{flag_id}/decision"

                saved = self.client.post(endpoint, json={"choice": "approve", "note": "Checked source"})
                self.assertEqual(saved.status_code, 200)
                self.assertEqual(saved.json()["decision"]["choice"], "approve")
                self.assertEqual(
                    json.loads(decisions_file.read_text(encoding="utf-8"))[flag_id]["note"],
                    "Checked source",
                )

                reopened = self.client.post(endpoint, json={"choice": "reopen"})
                self.assertEqual(reopened.status_code, 200)
                self.assertIsNone(reopened.json()["decision"])
                self.assertEqual(json.loads(decisions_file.read_text(encoding="utf-8")), {})
                self.assertEqual(len(history_file.read_text(encoding="utf-8").splitlines()), 2)

    def test_source_endpoint_rejects_path_traversal(self) -> None:
        source = self.client.get(
            "/ledgerflow/api/source",
            params={"file": "clients/larkhall/bank/2026-09.csv", "row": 16},
        )
        response = self.client.get("/ledgerflow/api/source", params={"file": "../../outside.txt"})

        self.assertEqual(source.status_code, 200)
        self.assertEqual([row["n"] for row in source.json()["rows"] if row["hit"]], [16])
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
