import io
import json
import os
import unittest
from dataclasses import replace
from decimal import Decimal
from unittest.mock import patch
from urllib.error import URLError

from receipt_rag.assistant import ask, classify
from receipt_rag.benchmark import evaluate
from receipt_rag.ledger import Ledger, decimal_field


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.ledger = Ledger()

    def test_benchmark_fixture(self):
        report = evaluate(self.ledger)
        self.assertEqual(report["passed"], report["cases"])
        self.assertEqual(report["graph_hits"], report["expected_citations"])

    def test_duplicate_is_visible_but_contributes_no_quantity(self):
        audit = ask(self.ledger, "Reconcile INV-204-COPY.")
        line = audit["lines"][0]
        self.assertEqual((line["gross_billed"], line["net_billed"], line["quantity_delta"]), ("10", "8", "2"))
        rows = {record["citation"]: record for record in line["evidence"]}
        self.assertEqual(rows["INV-204-COPY#1"]["disposition"], "Ignored")

    def test_conflict_and_absence_are_distinct(self):
        conflict = self.ledger.audit("PO-608")["lines"][0]
        missing = self.ledger.audit("PO-305")["lines"][0]
        self.assertIsNone(conflict["net_amount"])
        self.assertEqual(sum(row["disposition"] == "Held" for row in conflict["evidence"]), 2)
        self.assertEqual(missing["net_amount"], "113.60")
        self.assertIsNone(missing["quantity_delta"])
        self.assertEqual(missing["status"], "insufficient_evidence")

    def test_credits_can_reference_duplicate_invoice_id(self):
        docs = dict(self.ledger.documents)
        docs["CN-204A"] = replace(docs["CN-204A"], invoice="INV-204-COPY")
        line = Ledger(docs).audit("PO-204")["lines"][0]
        self.assertEqual(line["net_billed"], "8")
        self.assertIn("credit_applied", line["flags"])

    def test_overlapping_credits_over_the_available_quantity_are_held(self):
        docs = dict(self.ledger.documents)
        credit = docs["CN-204A"]
        docs["CN-204B"] = replace(credit, id="CN-204B", lines=(replace(credit.lines[0], quantity=Decimal("9")),))
        line = Ledger(docs).audit("PO-204")["lines"][0]
        self.assertEqual(line["net_billed"], "10")
        self.assertEqual([r["disposition"] for r in line["evidence"] if r["kind"] == "credit"], ["Held", "Held"])

    def test_offsetting_price_variances_still_get_flagged(self):
        docs = dict(self.ledger.documents)
        invoice = docs["INV-507"]
        first = replace(invoice.lines[0], quantity=Decimal("2.5"), price=Decimal("50.00"))
        second = replace(first, id="2", price=Decimal("49.80"))
        docs["INV-507"] = replace(invoice, lines=(first, second))
        line = Ledger(docs).audit("PO-507")["lines"][0]
        self.assertEqual(Decimal(line["price_delta"]), 0)
        self.assertIn("price_variance", line["flags"])

    def test_reference_conflicts_and_ambiguous_suppliers_abstain(self):
        for question in ("Check INV-101 and PO-709", "Reconcile Northpoint Fixtures", "Check PO-999"):
            with self.subTest(question=question):
                self.assertEqual(ask(self.ledger, question)["status"], "abstained")

    def test_line_citation_limits_totals_and_evidence_to_the_linked_order_line(self):
        full = self.ledger.audit("PO-101")
        focus = ask(self.ledger, "Check inv-101#2 and GR-101A#2.")
        self.assertEqual(focus["route"], "Exact document line reference")
        self.assertEqual(focus["lines"], [full["lines"][1]])
        self.assertEqual({row["citation"] for row in focus["lines"][0]["evidence"]},
                         {"PO-101#2", "GR-101A#2", "INV-101#2"})
        both = ask(self.ledger, "Check INV-101#2 and PO-101#1.")
        self.assertEqual(both["lines"], full["lines"])

    def test_unknown_line_citation_abstains_without_calling_the_hosted_model(self):
        with patch("receipt_rag.assistant.classify") as classify:
            report = ask(self.ledger, "Check INV-101#9 and PO-101#1.", model="mock-model")
        self.assertEqual(report["status"], "abstained")
        self.assertIn("INV-101#9", report["route"])
        classify.assert_not_called()

    def test_decimal_literals_reject_ambiguous_or_nonfinite_values(self):
        for value in (None, 1.2, "NaN", "1e4", "-1.5"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                decimal_field(value)


class ClassifierTest(unittest.TestCase):
    def test_validated_provider_result_selects_only_intent(self):
        def opener(request, timeout):
            body = json.loads(request.data)
            self.assertEqual(body["messages"][1]["content"], "How large was the adjustment?")
            self.assertEqual(body["response_format"]["json_schema"]["strict"], True)
            response = {"choices": [{"message": {"content": '{"intent":"credits"}'}}]}
            return io.BytesIO(json.dumps(response).encode())

        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-value"}, clear=True):
            self.assertEqual(classify("How large was the adjustment?", "test-model", opener), ("credits", "OpenAI classifier"))

    def test_invalid_model_response_and_network_errors_use_local_rules(self):
        def invalid_response(request, timeout):
            content = '{"intent":"pricing","amount":400000000}'
            return io.BytesIO(json.dumps({"choices": [{"message": {"content": content}}]}).encode())

        def unavailable(request, timeout):
            raise URLError("fixture")

        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-value"}, clear=True):
            for opener in (invalid_response, unavailable):
                intent, route = classify("How many were delivered?", "test-model", opener)
                self.assertEqual(intent, "shipment")
                self.assertIn("fallback", route)

    def test_missing_key_stays_offline(self):
        def unexpected_request(*args, **kwargs):
            self.fail("The no-key route issued a network request")

        with patch.dict(os.environ, {}, clear=True):
            intent, route = classify("What price was charged?", "test-model", unexpected_request)
            self.assertEqual(intent, "pricing")
            self.assertIn("key absent", route)
