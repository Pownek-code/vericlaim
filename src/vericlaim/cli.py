"""Command line.

* ``vericlaim run <claims file> [--out results]``: for every claim, writes the evidence
  store, the decision and the letter, plus a ``results.json`` summary in the
  RESULTS_EXPECTATIONS format, and prints a table.
* ``vericlaim evaluate [--out results]``: runs the evaluation suite (reference claims,
  held-out claims and their perturbations) and writes ``metrics.json``, ``REPORT.md`` and
  ``example-decision.json``.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from vericlaim.pipeline import Container, PipelineResult, Settings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vericlaim", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Process a claims file (one record or a list)")
    run.add_argument("claims", type=Path, help="claims.json or claim.json")
    run.add_argument("--out", type=Path, default=Path("results"), help="output folder")
    run.add_argument("--policies", type=Path, help="policy register (policies.json)")
    run.add_argument("--contract", type=Path, help="contract Markdown file")
    run.add_argument("--claim-id", action="append", help="only these claims (repeatable)")
    run.add_argument("--retrieval", choices=("lexical", "dense", "hybrid"), help="clause searcher")
    run.add_argument("--sequential", action="store_true", help="run agents one by one")

    ev = commands.add_parser("evaluate", help="Run the evaluation suite and write a report")
    ev.add_argument("--data", type=Path, default=Path("data"), help="organisers' data folder")
    ev.add_argument(
        "--cases", type=Path, default=Path("eval/test-cases.json"), help="held-out cases"
    )
    ev.add_argument("--out", type=Path, default=Path("results"), help="output folder")
    ev.add_argument("--no-ablation", action="store_true", help="skip the ablation runs")
    return parser


def run(args: argparse.Namespace) -> list[PipelineResult]:
    overrides: dict = {}
    if args.policies:
        overrides["policies_path"] = args.policies
    if args.contract:
        overrides["contract_path"] = args.contract
    if args.retrieval:
        overrides["retrieval"] = args.retrieval
    if args.sequential:
        overrides["parallel_agents"] = False
    container = Container(Settings.from_env(**overrides))
    pipeline = container.pipeline

    results = []
    for record in container.loader.load(args.claims):
        if args.claim_id and record.claim_id not in args.claim_id:
            continue
        if record.claim is not None:
            results.append(pipeline.process(record.claim))
        else:
            results.append(pipeline.process_invalid(record.claim_id, record.error))
    write_outputs(results, args.out)
    return results


def write_outputs(results: Sequence[PipelineResult], out: Path) -> None:
    for folder in ("stores", "decisions", "letters"):
        (out / folder).mkdir(parents=True, exist_ok=True)
    for result in results:
        claim_id = result.decision.claim_id
        (out / "stores" / f"{claim_id}.json").write_text(result.store.to_json() + "\n")
        (out / "decisions" / f"{claim_id}.json").write_text(
            result.decision.model_dump_json(indent=2) + "\n"
        )
        (out / "letters" / f"{claim_id}.txt").write_text(result.letter + "\n", encoding="utf-8")
    summary = [result.decision.to_results_dict() for result in results]
    (out / "results.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")


def print_table(results: Sequence[PipelineResult]) -> None:
    header = f"{'claim':<14}{'decision':<14}{'route':<14}{'risk':<9}{'amount':>8}  rule  citations"
    print(header)
    print("-" * len(header))
    for result in results:
        d = result.decision
        amount = "" if d.eligible_amount_eur is None else f"{d.eligible_amount_eur:g}"
        clauses = ",".join(d.clause_citations)
        print(
            f"{d.claim_id:<14}{d.decision.value:<14}{d.route.value:<14}{d.fraud_risk.value:<9}"
            f"{amount:>8}  {d.rule_fired:<4}  {clauses}"
        )


def evaluate(args: argparse.Namespace) -> int:
    from vericlaim.evaluation import report, suite

    if not (args.data / "synthetic-dataset").exists():
        print(f"No synthetic dataset under {args.data}", file=sys.stderr)
        return 2
    settings = Settings.from_env(
        contract_path=args.data / "synthetic-dataset/contracts/auto-policy-synthetic.md"
    )
    cases = suite.build_cases(args.data, args.cases)
    result = suite.evaluate(settings, cases, ablations={} if args.no_ablation else None)
    paths = report.write(result, args.out)
    for split, metrics in result.metrics.items():
        d, c = metrics["decision"], metrics["citations"]
        print(
            f"{split:<6} cases={d['cases']:<4} accuracy={d['accuracy']:.3f} "
            f"route={d['route_accuracy']:.3f} citations={c['existence_rate']:.3f}"
        )
    print(f"\nWrote {', '.join(str(p) for p in paths.values())}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "evaluate":
        return evaluate(args)
    if not args.claims.exists():
        print(f"No such file: {args.claims}", file=sys.stderr)
        return 2
    results = run(args)
    print_table(results)
    print(f"\nWrote {len(results)} decision(s) to {args.out}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
