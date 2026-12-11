import json
import os
from urllib.error import URLError
from urllib.request import Request, urlopen

from .ledger import tokens


INTENTS = ("audit", "shipment", "credits", "pricing")
MODEL_ENDPOINT = "https://api.openai.com/v1/chat/completions"
FLAGS = {
    "billed_above_order": "The net billed quantity exceeds the order.",
    "conflicting_invoice": "Invoices sharing a supplier reference disagree. The billed total is withheld.",
    "credit_applied": "A credit was applied to its original invoice line.",
    "currency_mismatch": "An invoice uses a currency that differs from the order.",
    "duplicate_invoice": "An identical supplier invoice was excluded from billing totals.",
    "excess_delivery": "The recorded delivery exceeds the order quantity.",
    "invalid_credit": "A linked credit requires review and was excluded from totals.",
    "missing_invoice": "There is no eligible invoice in the ledger.",
    "missing_receipt": "There is no goods receipt in the ledger.",
    "over_billed": "The net billed quantity exceeds recorded receipt quantity.",
    "partial_delivery": "The receipt trail records fewer units than the order.",
    "price_variance": "At least one net billed amount differs from the order unit price.",
    "under_billed": "The net billed quantity is below recorded receipt quantity.",
}
STATUS = {"matched": "Matched to receipts", "review": "Review required", "insufficient_evidence": "Evidence missing"}


def keyword_intent(question):
    words = set(tokens(question))
    for intent, signals in (
        ("credits", {"credit", "credits", "credited", "refund", "refunds"}),
        ("pricing", {"price", "prices", "pricing", "cost", "costs", "charged", "rate", "rates"}),
        ("shipment", {"ship", "shipped", "shipment", "delivery", "deliveries", "delivered", "received", "receipts"}),
    ):
        if signals & words:
            return intent
    return "audit"


def validated_model_intent(payload):
    content = payload["choices"][0]["message"]["content"]
    parsed = json.loads(content)
    if not isinstance(parsed, dict) or parsed.keys() != {"intent"} or parsed["intent"] not in INTENTS:
        raise ValueError("Invalid model intent")
    return parsed["intent"]


def classify(question, model, opener=urlopen):
    local_intent = keyword_intent(question)
    if not model:
        return local_intent, "Local rules"
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        return local_intent, "Local fallback (model key absent)"

    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Classify the procurement question as audit, shipment, credits, or pricing. "
             "Use audit for broad reconciliation, shipment for goods received, credits for invoice adjustments, "
             "and pricing for monetary or unit price differences. You only select an intent."},
            {"role": "user", "content": question},
        ],
        "response_format": {"type": "json_schema", "json_schema": {
            "name": "receipt_intent", "strict": True,
            "schema": {"type": "object", "properties": {
                "intent": {"type": "string", "enum": list(INTENTS)},
            }, "required": ["intent"], "additionalProperties": False},
        }},
    }
    request = Request(MODEL_ENDPOINT, method="POST", data=json.dumps(body).encode("utf-8"),
                      headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with opener(request, timeout=10) as response:
            return validated_model_intent(json.loads(response.read(131072))), "OpenAI classifier"
    except (OSError, URLError, ValueError, TypeError, KeyError, IndexError):
        return local_intent, "Local fallback (model unavailable or invalid response)"


def show(value):
    return "unknown" if value is None else value


def line_answer(line, intent, currency):
    if intent == "shipment":
        return f"{line['item']}: received {show(line['received'])} of {line['ordered']} ordered units."
    if intent == "credits":
        return (f"{line['item']}: gross billed {show(line['gross_billed'])}, credited {show(line['credited'])}, "
                f"net billed {show(line['net_billed'])} units.")
    if intent == "pricing":
        return (f"{line['item']}: net invoice amount {show(line['net_amount'])} {currency}, "
                f"net price variance {show(line['price_delta'])} {currency} at the net billed quantity.")
    return (f"{line['item']}: {STATUS[line['status']]}. Ordered {line['ordered']}, received {show(line['received'])}, "
            f"net billed {show(line['net_billed'])} units.")


def ask(ledger, question, model=None):
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 450:
        raise ValueError("Enter a question of 1 to 450 characters.")
    order, route, candidates = ledger.resolve_order(question)
    line_ids = None
    if order:
        selected, unknown = ledger.resolve_order_lines(question)
        if unknown:
            order, route = None, "Unknown document line reference: " + ", ".join(unknown)
        elif selected:
            line_ids, route = selected, "Exact document line reference"
    if order is None:
        return {"order_id": None, "status": "abstained", "answer": [route], "route": route, "candidates": candidates}
    intent, router = classify(question, model)
    audit = ledger.audit(order, line_ids=line_ids)
    return {**audit, "intent": intent, "router": router, "route": route, "candidates": candidates,
            "answer": [line_answer(line, intent, audit["currency"]) for line in audit["lines"]],
            "observations": [FLAGS[flag] for flag in audit["flags"]]}
