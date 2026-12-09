import argparse
import json

from .assistant import ask
from .benchmark import evaluate, load_cases
from .ledger import Ledger


def print_result(result):
    print(f"{result['order_id'] or 'No order selected'} / {result['status'].replace('_', ' ')}")
    for statement in result["answer"]:
        print(f"  {statement}")
    for statement in result.get("observations", []):
        print(f"  - {statement}")
    for line in result.get("lines", []):
        print(f"  Evidence for order line {line['id']}")
        for row in line["evidence"]:
            print(f"    [{row['citation']}] {row['label']} / {row['disposition']} / {row['excerpt']}")
            if row["reason"]:
                print(f"      {row['reason']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Reconcile synthetic invoices with line-level evidence.")
    commands = parser.add_subparsers(dest="command", required=True)
    query = commands.add_parser("ask", help="Audit a single natural-language question")
    query.add_argument("question")
    query.add_argument("--json", action="store_true")
    query.add_argument("--model", help="Opt in to an OpenAI model for intent classification")
    demo = commands.add_parser("demo", help="Run the duplicate-and-shortfall scenario")
    demo.add_argument("--json", action="store_true")
    bench = commands.add_parser("eval", help="Run the fixture benchmark")
    bench.add_argument("--json", action="store_true")
    server = commands.add_parser("serve", help="Run the local reconciliation workbench")
    server.add_argument("--port", type=int, default=8043)
    server.add_argument("--model", help="Opt in to an OpenAI model for intent classification")
    args = parser.parse_args(argv)
    ledger = Ledger()
    if args.command == "serve":
        from .server import serve

        if not 0 <= args.port <= 65535:
            parser.error("Port must be between 0 and 65535.")
        serve(ledger, args.port, args.model)
        return 0
    if args.command == "eval":
        report = evaluate(ledger)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(f"Fixture checks: {report['passed']}/{report['cases']} cases passed")
            print(f"Evidence recall: linked pass {report['graph_hits']}/{report['expected_citations']}, "
                  f"lexical baseline {report['lexical_hits']}/{report['expected_citations']}")
            for case in report["details"]:
                print(f"  {'PASS' if case['passed'] else 'FAIL'} {case['case']} "
                      f"({case['graph_hits']}/{case['expected_citations']} linked, {case['lexical_hits']} lexical)")
        return int(report["passed"] != report["cases"])
    question = load_cases()[0]["question"] if args.command == "demo" else args.question
    try:
        result = ask(ledger, question, getattr(args, "model", None))
    except ValueError as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print_result(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
