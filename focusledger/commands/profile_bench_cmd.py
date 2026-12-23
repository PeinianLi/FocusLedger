"""Offline personal footprint evaluation."""
from __future__ import annotations

from datetime import date, datetime

from focusledger.config import load_config
from focusledger.services import llm, mcp, profile_bench, profile_report


def register(subparsers):
    bench = subparsers.add_parser("profile-bench", help="Backtest a private desktop activity profile.")
    bench.add_argument("--before", type=date.fromisoformat, help="Exclude this local date and later.")
    bench.add_argument("--holdout", type=int, default=14, help="Number of trailing target days.")
    bench.add_argument("--model", choices=profile_bench.LOCAL_MODELS,
                       help="Opt into a local Ollama run. Omit for offline rules only.")
    bench.set_defaults(func=cmd_bench)


def cmd_bench(args):
    cfg = load_config()
    before = args.before or date.today()
    if before > date.today():
        raise SystemExit("Future cutoff would include an incomplete day.")
    folder = cfg.data_dir / "benchmarks" / profile_bench.VERSION / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    try:
        result = profile_bench.run(
            cfg, before=before, output=folder, model=args.model, holdout=args.holdout,
            on_progress=lambda i, n, state: print(f"Local inference {i}/{n} {state}", flush=True))
        profile_report.render(folder)
    except (ValueError, OSError, mcp.LedgerUnavailable, llm.LlmUnavailable) as exc:
        raise SystemExit(str(exc)) from exc
    print(f'{result["targets"]} rolling targets, last {args.holdout} used for paired comparison')
    for name, score in result["held_out"].items():
        print(f'{name:<16} hit {score["accuracy"]:.1%}   mean class recall {score["macro_recall"]:.1%}')
    print(f"Private report: {folder / 'report.html'}")
    if any(result.get("errors", {}).values()):
        raise SystemExit("Some responses failed and were counted as misses. Inspect scores.json.")
