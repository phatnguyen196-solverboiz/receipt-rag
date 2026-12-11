# Receipt RAG

**An evidence-linked reconciliation workbench for purchase orders, receipts, invoices, and credits.**

One order requests ten units. The warehouse records six. Two invoice files both bill ten under the same supplier reference. A credit removes two. Receipt RAG follows the references, identifies the identical copy, and shows the two-unit discrepancy with each source line attached.

![Receipt RAG showing the three-way match, a credit note, and an excluded duplicate invoice](docs/demo.png)

## Run locally

Requires Python 3.10 or later. Run from the repository root. The default mode uses the Python standard library and works offline without credentials.

```text
python -m receipt_rag demo
python -m receipt_rag ask "How did the ceramic wall tiles credit affect the bill?" --json
python -m receipt_rag ask "Reconcile INV-101#2" --json
python -m receipt_rag serve
```

Open [the local workbench](http://127.0.0.1:8043/). In the first case, open `INV-204-COPY#1` to inspect the excluded duplicate, then `CN-204A#1` to see which invoice line the credit adjusts. Try **Two versions of an invoice** to see the engine withhold a total when two files with the same supplier reference disagree.

## How it works

```text
Question  -> exact document ID or lexical order retrieval
          -> anchored order / receipt / invoice / credit traversal
          -> per-line Decimal reconciliation and evidence disposition
          -> structured report and intent-specific answer
```

- **Retrieve the order.** Exact IDs identify the order through document references. Otherwise, weighted lexical matching searches supplier and item text. Cite a specific line with `DOC-ID#line` to restrict the report and evidence trail to its linked order line. Multiple references within one order select the union of their linked lines. The engine abstains when a cited line ID is unknown.
- **Resolve the trail.** The engine follows explicit order-line links, checks invoice copies by their supplier reference and normalized contents, and validates every credit against the original invoice line. Each cited record has an `Included`, `Ignored`, or `Held` disposition.
- **Reconcile the quantity and price.** Net billed quantity is the eligible invoice quantity minus applicable credit quantity. Quantity delta compares net billed with received. Price delta compares net billed amount with the order unit price at net billed quantity. Missing receipt or invoice quantities and conflicting invoice totals appear as `null` in JSON. The engine reports a price variance if any eligible invoice line differs, even when their amounts offset.
- **Generate the view.** The lookup, source links, exact arithmetic, and statuses are deterministic. The selected intent changes which verified facts the answer emphasizes. The UI still exposes all cited order lines.

### Optional live LLM

Set `OPENAI_API_KEY` in your environment and pass an OpenAI model that supports Structured Outputs. The model receives the question text and selects an intent from four options. Ledger documents stay local. Missing credentials, network failures, or an invalid response use the local rules. [OpenAI Structured Outputs guide](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=chat)

```text
python -m receipt_rag ask "How much did the supplier charge above the order rate on INV-507?" --model gpt-4o-mini
python -m receipt_rag serve --model gpt-4o-mini
```

## Evaluation

```text
python -m receipt_rag eval
python -m receipt_rag eval --json
python -m unittest discover -s tests -v
```

| Fixture measure | Result |
| --- | ---: |
| Exact match on order, intent, status, listed values, flags, and citation set | 10/10 cases |
| Line-level evidence recall after reference traversal | 31/31 |
| Line-level evidence recall with lexical-only document retrieval | 17/31 |

The data is a small authored fixture with eight orders, twenty-eight documents, and ten questions. The retrieval baseline ranks each document independently by lexical score, with a per-question budget equal to the number of gold documents. The baseline runs only evidence retrieval. The benchmark reports each missing source and measures offline behavior on these authored cases. Hosted model outputs and unseen question distributions are outside those figures.

## Scope and sources

The synthetic ledger uses structured JSON, explicit line references, zero tolerance, quantity credits, one currency per order, and pre-tax line amounts. OCR, UBL ingestion, returns, tax, allowances, multi-currency conversion, and payment approval are outside the prototype's scope.

- Oracle's three-way match definition compares order, receipt, and invoice quantities. Receipt RAG uses that check and adds a separately traceable credit step. [Oracle Match Approval Level Options](https://docs.oracle.com/en/cloud/saas/procurement/25c/oapro/match-approval-level-options.html)
- OpenPeppol Billing describes order line references and preceding invoice references. Those patterns inform the synthetic order-line and credit links. [OpenPeppol BIS Billing](https://docs.peppol.eu/poacc/billing/3.0/bis/)
