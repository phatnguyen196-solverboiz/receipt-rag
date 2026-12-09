import json

from .assistant import ask
from .ledger import DATA


def load_cases():
    return json.loads((DATA / "cases.json").read_text(encoding="utf-8"))


def evaluate(ledger):
    rows = []
    totals = {"routing_passes": 0, "status_passes": 0, "reconciliation_passes": 0,
              "citation_passes": 0, "expected_citations": 0, "graph_hits": 0, "lexical_hits": 0}
    for case in load_cases():
        result = ask(ledger, case["question"])
        lines = {line["id"]: line for line in result.get("lines", [])}
        relevant = set(case["citations"])
        retrieved = {record["citation"] for line in lines.values() for record in line["evidence"]}
        budget = len({citation.split("#")[0] for citation in relevant})
        baseline_docs = ledger.search.rank(case["question"])[:budget]
        baseline = {f"{key}#{line.id}" for key, _ in baseline_docs for line in ledger.documents[key].lines}

        flags = result.get("flags", []) == case.get("flags", [])
        values = all(line_id in lines and all(
            field in lines[line_id] and lines[line_id][field] == target for field, target in expected.items()
        ) for line_id, expected in case["values"].items())
        order = result["order_id"] == case["order"] and result.get("intent") == case.get("intent")
        status = result["status"] == case["status"]
        citations = retrieved == relevant
        totals["routing_passes"] += order
        totals["status_passes"] += status
        totals["reconciliation_passes"] += flags and values
        totals["citation_passes"] += citations
        totals["expected_citations"] += len(relevant)
        totals["graph_hits"] += len(relevant & retrieved)
        totals["lexical_hits"] += len(relevant & baseline)
        rows.append({"case": case["title"], "passed": order and status and flags and values and citations,
                     "graph_hits": len(relevant & retrieved), "lexical_hits": len(relevant & baseline),
                     "expected_citations": len(relevant), "baseline_documents": [key for key, _ in baseline_docs],
                     "missing_graph": sorted(relevant - retrieved), "missing_lexical": sorted(relevant - baseline),
                     "extra_graph": sorted(retrieved - relevant)})
    return {"cases": len(rows), "passed": sum(row["passed"] for row in rows), **totals, "details": rows}
