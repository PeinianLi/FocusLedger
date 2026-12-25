"""Synthetic alternative amounts, no model service and no reference labels required."""

import hashlib
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from focusledger.cli import main
from focusledger.config import build_default_config
from focusledger.services import settlement_model as sm
from focusledger.services.node_extraction import ExtractionError
from focusledger.services.settlement import derive, fen, reconcile


def sample(*labels):
    nodes = []
    for i, text in enumerate(labels, 1):
        at = f"2026-02-{i:02d}T15:30:00Z"
        nodes.append(dict(id=f"m{i}", source="chat", account="private-alias", type="note",
                          start=at, asof=at, what=text, refs=[f"private-ref-{i}"]))
    return dict(nodes=nodes, zone="UTC", audit=["private-extra"])


def reconstruct(packet, model, i):
    return derive(packet, model, payer="A", payee="B", target=f"m{i}")


class SettlementTests(unittest.TestCase):
    def test_early_decision_no_amount_leak_equal_debts_and_currency(self):
        packet = sample("B asks 11", "B now asks 13 instead", "B gave A 5 USD at 3.20",
                        "B received 3", "B says 16 due, 3 paid", "A sent B 25",
                        "short 1?", "deduct 1", "agreed")
        original = json.dumps(packet)
        answers = {
            sm.DUE: iter([dict(due=x) for x in (11, 13, 0, 0, 0)]),
            sm.PAID: iter([dict(received=x) for x in (0, 0, 0, 3, 0)]),
            sm.FX: iter([{"面额": 5, "汇率": 3.2, "提供外币的人": "B", "拿到外币的人": "A"},
                         {"面额": 0, "汇率": 0, "提供外币的人": "", "拿到外币的人": ""}]),
            sm.REVISION: iter([{"已含旧项": "1"}, {"已含旧项": 0}]),
            sm.RECIPIENT: iter([{"收款方": "B", "金额": 3}]),
            sm.PROOF: iter([dict(gross=16, paid=3)]),
            sm.GROUP: iter([dict(selected=[2, 1])]),
            sm.TARGET: iter([dict(received=25)]),
            sm.AFTER: iter([dict(question=1, proposal=2, accept=3, value=1)]),
        }

        def infer(system, text):
            self.assertNotIn("private-", text)
            if system not in (sm.TARGET, sm.AFTER):
                for phrase in ("25", "deduct", "short", "agreed"):
                    self.assertNotIn(phrase, text)
            if system == sm.GROUP:
                self.assertEqual(text.count("未付 13.00"), 2)
            return json.dumps(next(answers[system]))

        result = reconstruct(packet, infer, 6)
        self.assertEqual(json.dumps(packet), original)
        self.assertEqual(result["pre_transfer"]["replaced"], {"m1": "m2"})
        self.assertEqual(result["pre_transfer"]["selected"], ["m3", "m2"])
        self.assertEqual(result["amounts"], reconcile(2600, 2500, 100, True))
        self.assertEqual(result["status"], "balanced")
        self.assertEqual(result["selection_calls"], result["calls"] - 2)
        order = result["order"]
        self.assertEqual(set(order), {n["id"] for n in packet["nodes"] + result["derived_nodes"]})
        for edge in result["derived_edges"]:
            self.assertLess(order.index(edge["src"]), order.index(edge["dst"]))

    def test_no_confirmation_no_discount(self):
        data = sample("B wants 7", "A paid B 4", "A proposes 3")
        replies = [dict(due=7), dict(received=0), dict(selected=[1]), dict(received=4),
                   dict(question=0, proposal=1, accept=0, value=3)]
        result = reconstruct(data, Mock(side_effect=map(json.dumps, replies)), 2)
        self.assertEqual(result["amounts"]["balance_fen"], 300)
        self.assertEqual(result["status"], "open")
        self.assertNotIn("D:offset", result["order"])

    def test_duplicates_invalid_rows_invented_operands(self):
        for reply in ({"selected": [1, 1]}, {"selected": [2]}, {"selected": [True]}, {"selected": "1"}):
            reader = sm.Reviewer(lambda *_: json.dumps(reply), "A", "B")
            with self.assertRaises(ExtractionError):
                reader.group([{"id": "m1"}], ["x"])
        for value in (True, -1, 2, 0.001, "NaN", "1e2"):
            with self.assertRaises(ExtractionError):
                sm.literal(value, "1.00 元")
        self.assertEqual(sm.literal(18, "十八块钱"), 18)
        self.assertEqual(fen(Decimal("1.10"), Decimal("7.2")), 792)
        with self.assertRaises(ExtractionError):
            fen(Decimal("0.001"))

    def test_unassigned_payment_never_force_a_balanced_result(self):
        model = Mock(side_effect=map(json.dumps, [
            dict(due=7), dict(received=0), dict(due=0), dict(received=2),
            {"收款方": "B", "金额": 2}, dict(selected=[1]), dict(received=7)]))
        result = reconstruct(sample("B wants 7", "B received 2", "A paid B 7"), model, 3)
        self.assertEqual(result["pre_transfer"]["unresolved_payments"], ["m2"])
        self.assertEqual(result["status"], "needs_review")

    def test_reject_ambiguous_times_bad_replies_and_overcredit(self):
        packet = sample("B wants 7", "A paid B 6")
        packet["nodes"][1].update(start=packet["nodes"][0]["start"], asof=packet["nodes"][0]["asof"])
        model = Mock(return_value="{}")
        with self.assertRaises(ExtractionError):
            reconstruct(packet, model, 2)
        model.assert_not_called()
        with self.assertRaises(ExtractionError):
            reconstruct(sample("B wants 7", "A paid B 6"), model, 2)
        self.assertEqual(model.call_count, 2)
        self.assertEqual(reconcile(500, 400, 200, True)["balance_fen"], 100)
        self.assertEqual(reconcile(500, 700, 0, False)["balance_fen"], -200)

    def test_cli_frozen_input_group_can_exclude_claim_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src, dest = root / "input.json", root / "result.json"
            src.write_text(json.dumps(sample("B wants 15", "B wants 12", "A paid B 12")), encoding="utf8")
            model = Mock(side_effect=map(json.dumps, [
                dict(due=15), dict(received=0), dict(due=12), dict(received=0),
                {"已含旧项": 0}, dict(selected=[2]), dict(received=12)]))
            args = ["events", "derive", "--points", str(src), "--payer", "A", "--payee", "B",
                    "--target", "m3", "--out", str(dest)]
            with patch("focusledger.commands.events_cmd.load_config", return_value=build_default_config(root)), \
                    patch("focusledger.commands.events_cmd.local_completion", return_value=model):
                main(args)
                result = json.loads(dest.read_bytes())
                self.assertEqual(result["source_sha256"], hashlib.sha256(src.read_bytes()).hexdigest())
                self.assertEqual(result["amounts"]["due_fen"], 1200)
                with self.assertRaises(SystemExit):
                    main(args)
