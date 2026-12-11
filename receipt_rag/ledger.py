import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path


DATA = Path(__file__).parent / "data"
DOCUMENT_ID = re.compile(r"\b(?:PO|GR|INV|CN)-[A-Z0-9]+(?:-[A-Z0-9]+)*\b", re.I)
LINE_REFERENCE = re.compile(rf"({DOCUMENT_ID.pattern})#([A-Z0-9_-]*)", re.I)
STOP = set("a an are as at audit can check did do does for from has how i in is it of on or please reconcile show that the to was were what which why with would".split())
KINDS = {"order": "Purchase order", "receipt": "Goods receipt", "invoice": "Invoice", "credit": "Credit note"}
ZERO = Decimal(0)


def tokens(text):
    return [word for word in re.findall(r"[a-z0-9]+", text.lower()) if word not in STOP]


def decimal_field(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{1,10}(?:\.\d{1,4})?", value):
        raise ValueError(f"Invalid decimal literal {value!r}")
    try:
        return Decimal(value)
    except InvalidOperation as error:
        raise ValueError(f"Invalid decimal literal {value!r}") from error


@dataclass(frozen=True)
class Line:
    id: str
    quantity: Decimal
    order_line: str
    item: str = ""
    price: Decimal | None = None
    invoice_line: str = ""


@dataclass(frozen=True)
class Document:
    id: str
    kind: str
    order: str
    lines: tuple[Line, ...]
    currency: str = ""
    supplier: str = ""
    reference: str = ""
    invoice: str = ""

    @property
    def search_text(self):
        items = " ".join(line.item for line in self.lines)
        return f"{self.id} {self.order} {KINDS[self.kind]} {self.supplier} {self.reference} {self.invoice} {items}"


def load_documents(path=DATA / "ledger.json"):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    documents = {}
    for row in raw:
        key = row["id"]
        kind = row["kind"]
        if key in documents or not DOCUMENT_ID.fullmatch(key) or kind not in KINDS:
            raise ValueError(f"Invalid or repeated document ID {key!r}")
        lines = tuple(
            Line(
                id=line["id"], quantity=decimal_field(line["qty"]),
                order_line=line["id"] if kind == "order" else line["po_line"],
                item=line.get("item", ""), invoice_line=line.get("invoice_line", ""),
                price=None if kind == "receipt" else decimal_field(line["unit_price"]),
            )
            for line in row["lines"]
        )
        if not lines or any(not line.id or line.quantity <= ZERO for line in lines):
            raise ValueError(f"Missing line or nonpositive quantity in {key}")
        if len({line.id for line in lines}) != len(lines):
            raise ValueError(f"Repeated line ID in {key}")
        documents[key] = Document(
            id=key, kind=kind, order=key if kind == "order" else row["po"], lines=lines,
            currency=row.get("currency", ""), supplier=row.get("supplier", ""),
            reference=row.get("reference", ""), invoice=row.get("invoice", ""),
        )
    for doc in documents.values():
        order = documents.get(doc.order)
        if order is None or order.kind != "order":
            raise ValueError(f"Unknown purchase order for {doc.id}")
        if doc.kind != "receipt" and not re.fullmatch(r"[A-Z]{3}", doc.currency):
            raise ValueError(f"Missing currency in {doc.id}")
        if doc.kind == "invoice" and not doc.reference:
            raise ValueError(f"Missing supplier invoice reference in {doc.id}")
        order_lines = {line.id for line in order.lines}
        if any(line.order_line not in order_lines for line in doc.lines):
            raise ValueError(f"Unknown order line for {doc.id}")
    return documents


class SearchIndex:
    def __init__(self, documents):
        self.documents = documents
        self.counts = {doc.id: Counter(tokens(doc.search_text)) for doc in documents.values()}
        self.frequencies = Counter(word for counts in self.counts.values() for word in counts)

    def rank(self, question, kind=None):
        query = set(tokens(question))
        ranked = []
        for key, counts in self.counts.items():
            if kind is not None and self.documents[key].kind != kind:
                continue
            score = sum(
                (1 + math.log(counts[word])) * math.log1p(len(self.counts) / self.frequencies[word])
                for word in sorted(query & counts.keys())
            )
            if score:
                ranked.append((key, score))
        return sorted(ranked, key=lambda match: (-match[1], match[0]))


def dec(value):
    return None if value is None else format(value, "f")


def evidence(document, line, disposition="Included", reason=""):
    details = [f"Quantity {dec(line.quantity)}"]
    if line.item:
        details.insert(0, line.item)
    if line.price is not None:
        details.append(f"Unit price {document.currency} {dec(line.price)}")
    if document.reference:
        details.append(f"Supplier invoice reference {document.reference}")
    if document.invoice:
        details.append(f"Credit targets {document.invoice}#{line.invoice_line}")
    return {
        "citation": f"{document.id}#{line.id}", "document_id": document.id,
        "kind": document.kind, "label": KINDS[document.kind],
        "order_line": line.order_line, "disposition": disposition, "reason": reason,
        "excerpt": " · ".join(details),
    }


def invoice_key(doc):
    payload = tuple(sorted((line.id, line.order_line, line.quantity, line.price) for line in doc.lines))
    return doc.currency, payload


class Ledger:
    def __init__(self, documents=None):
        self.documents = load_documents() if documents is None else documents
        self.search = SearchIndex(self.documents)
        self.children = defaultdict(list)
        for doc in self.documents.values():
            if doc.kind != "order":
                self.children[doc.order].append(doc)
        for documents in self.children.values():
            documents.sort(key=lambda doc: doc.id)

    def resolve_order(self, question):
        refs = {match.upper() for match in DOCUMENT_ID.findall(question)}
        if refs:
            unknown = sorted(ref for ref in refs if ref not in self.documents)
            if unknown:
                return None, "Unknown document reference: " + ", ".join(unknown), []
            orders = sorted({self.documents[ref].order for ref in refs})
            if len(orders) != 1:
                return None, "The question contains references to multiple orders.", orders
            return orders[0], "Exact document reference", orders

        ranked = self.search.rank(question, "order")
        if not ranked:
            return None, "No purchase order matches this question.", []
        key, score = ranked[0]
        near = [candidate for candidate, other in ranked if other >= score * 0.85]
        if len(near) > 1:
            return None, "Several orders match. Add an order ID or a more specific item name.", near
        return key, "Lexical order lookup", [candidate for candidate, _ in ranked[:3]]

    def resolve_order_lines(self, question):
        order_lines, unknown = set(), set()
        for match in LINE_REFERENCE.finditer(question):
            reference, line_id = match.groups()
            doc = self.documents.get(reference.upper())
            line = next((line for line in doc.lines if line.id == line_id), None) if doc else None
            if line is None:
                unknown.add(f"{reference.upper()}#{line_id}")
            else:
                order_lines.add(line.order_line)
        return frozenset(order_lines), sorted(unknown)

    def audit(self, order_id, *, line_ids=None):
        order = self.documents[order_id]
        if order.kind != "order":
            raise ValueError(f"Expected a purchase order, received {order_id}")
        targets = order.lines
        if line_ids is not None:
            line_ids = set(line_ids)
            targets = tuple(line for line in order.lines if line.id in line_ids)
            if not targets or len(targets) != len(line_ids):
                raise ValueError(f"Expected line IDs belonging to {order_id}")

        by_reference = defaultdict(list)
        children = self.children[order_id]
        for doc in children:
            if doc.kind == "invoice":
                by_reference[doc.reference.casefold()].append(doc)

        canonical = {}
        conflicts = set()
        for group in by_reference.values():
            if len({invoice_key(doc) for doc in group}) > 1:
                conflicts.update(doc.id for doc in group)
            else:
                canonical.update({doc.id: group[0].id for doc in group})

        with localcontext() as context:
            context.prec = 60
            result_lines = [self._audit_line(order, line, children, canonical, conflicts) for line in targets]
        flags = sorted({flag for line in result_lines for flag in line["flags"]})
        if any(line["status"] == "review" for line in result_lines):
            status = "review"
        elif any(line["status"] == "insufficient_evidence" for line in result_lines):
            status = "insufficient_evidence"
        else:
            status = "matched"
        return {"order_id": order.id, "supplier": order.supplier, "currency": order.currency,
                "status": status, "flags": flags, "lines": result_lines}

    def _audit_line(self, order, target, children, canonical, conflicts):
        trace = [evidence(order, target)]
        flags = set()
        receipts = []
        invoices = {}
        credits = []
        for doc in children:
            for line in doc.lines:
                if line.order_line != target.id:
                    continue
                if doc.kind == "receipt":
                    receipts.append(line.quantity)
                    trace.append(evidence(doc, line))
                elif doc.kind == "credit":
                    credits.append((doc, line))
                elif doc.id in conflicts:
                    flags.add("conflicting_invoice")
                    trace.append(evidence(doc, line, "Held", "Supplier reference has conflicting invoice contents."))
                elif canonical[doc.id] != doc.id:
                    flags.add("duplicate_invoice")
                    trace.append(evidence(doc, line, "Ignored", f"Identical to {canonical[doc.id]}."))
                elif doc.currency != order.currency:
                    flags.add("currency_mismatch")
                    trace.append(evidence(doc, line, "Held", "Currency differs from the order."))
                else:
                    invoices[doc.id, line.id] = line
                    trace.append(evidence(doc, line))

        credit_groups = defaultdict(list)
        for doc, line in credits:
            linked = (canonical.get(doc.invoice, doc.invoice), line.invoice_line)
            if linked not in invoices or doc.currency != order.currency:
                flags.add("invalid_credit")
                trace.append(evidence(doc, line, "Held", "Credit does not link to an eligible invoice line in this currency."))
            else:
                credit_groups[linked].append((doc, line))

        credited_qty = defaultdict(lambda: ZERO)
        credit_amounts = defaultdict(lambda: ZERO)
        for linked, group in credit_groups.items():
            quantity = sum((line.quantity for _, line in group), ZERO)
            if quantity > invoices[linked].quantity:
                flags.add("invalid_credit")
                trace.extend(evidence(doc, line, "Held", "Combined credits exceed the invoiced quantity.")
                             for doc, line in group)
                continue
            credited_qty[linked] = quantity
            credit_amounts[linked] = sum((line.quantity * line.price for _, line in group), ZERO)
            flags.add("credit_applied")
            trace.extend(evidence(doc, line) for doc, line in group)

        received = sum(receipts, ZERO) if receipts else None
        eligible_qty = sum((line.quantity for line in invoices.values()), ZERO)
        eligible_amount = sum((line.quantity * line.price for line in invoices.values()), ZERO)
        total_credits = sum(credited_qty.values(), ZERO)
        credited_amount = sum(credit_amounts.values(), ZERO)
        invoice_complete = bool(invoices) and not flags.intersection({"conflicting_invoice", "currency_mismatch"})
        net_quantity = eligible_qty - total_credits if invoice_complete else None
        net_amount = eligible_amount - credited_amount if invoice_complete else None
        ordered = target.quantity
        price_delta = net_amount - net_quantity * target.price if net_amount is not None else None
        quantity_delta = net_quantity - received if net_quantity is not None and received is not None else None

        if received is None:
            flags.add("missing_receipt")
        elif received < ordered:
            flags.add("partial_delivery")
        elif received > ordered:
            flags.add("excess_delivery")
        if not invoices and not flags.intersection({"conflicting_invoice", "currency_mismatch"}):
            flags.add("missing_invoice")
        if quantity_delta:
            flags.add("over_billed" if quantity_delta > ZERO else "under_billed")
        if any(
            line.quantity * line.price - credit_amounts[key] != (line.quantity - credited_qty[key]) * target.price
            for key, line in invoices.items()
        ):
            flags.add("price_variance")
        if net_quantity is not None and net_quantity > ordered:
            flags.add("billed_above_order")

        review_flags = {"over_billed", "under_billed", "price_variance", "excess_delivery", "billed_above_order",
                        "conflicting_invoice", "invalid_credit", "currency_mismatch"}
        if flags.intersection(review_flags):
            status = "review"
        elif flags.intersection({"missing_receipt", "missing_invoice"}):
            status = "insufficient_evidence"
        else:
            status = "matched"

        return {
            "id": target.id, "item": target.item, "status": status, "flags": sorted(flags),
            "ordered": dec(ordered), "received": dec(received),
            "gross_billed": dec(eligible_qty if invoice_complete else None),
            "credited": dec(total_credits if invoice_complete else None),
            "net_billed": dec(net_quantity), "net_amount": dec(net_amount),
            "credited_amount": dec(credited_amount if invoice_complete else None),
            "quantity_delta": dec(quantity_delta), "price_delta": dec(price_delta),
            "evidence": sorted(trace, key=lambda record: (tuple(KINDS).index(record["kind"]), record["citation"])),
        }
