"""Local event extraction, graph construction and isolated graph queries."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from focusledger.config import load_config
from focusledger.services import personal_timeline
from focusledger.services.events import Stream
from focusledger.services.node_extraction import DEFAULT_BATCH, GRANULARITIES, ExtractionError, extract_nodes
from focusledger.services.node_model import local_completion
from focusledger.services.node_sources import read_sources
from focusledger.services.timeline_events import timeline_observations


def register(subparsers):
    group = subparsers.add_parser("events", help="Extract evidence-backed event nodes locally.")
    sub = group.add_subparsers(dest="operation", required=True)
    p = sub.add_parser("extract", help="Task 1 only. One source/account per context.")
    inputs = p.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--source", action="append", default=[], metavar="CODE[@ACCOUNT]=FILE",
                        help="UTF-8 JSON with source and records. Repeat for more streams.")
    inputs.add_argument("--day", type=date.fromisoformat, help="Select a local observations day.")
    p.add_argument("--bank", action="append", default=[], metavar="ALIAS")
    p.add_argument("--mail", action="append", default=[], metavar="ALIAS")
    p.add_argument("--screens", action="store_true", help="Frame timestamps only, no pixels.")
    p.add_argument("--mask", action="append", default=[], metavar="CODE[@ACCOUNT]")
    p.add_argument("--year", type=int, help="Anchor month-day times in the input files.")
    p.add_argument("--zone", required=True, help="IANA zone for local times and day grouping, e.g. UTC.")
    p.add_argument("--person", default="", help="Optional first-person alias.")
    p.add_argument("--model", help="Installed Ollama name or local llama.cpp model alias.")
    p.add_argument("--llama-url", help="Optional local llama.cpp origin, e.g. http://127.0.0.1:18087")
    p.add_argument("--granularity", choices=GRANULARITIES, default="semantic",
                   help="semantic (default): locally refine each session, rules: no model, session: original extractor.")
    p.add_argument("--batch-size", type=int, default=DEFAULT_BATCH, help="Maximum records per request (default 48, limit 96).")
    p.add_argument("--out", type=Path, help="Create a new private points JSON file. Default is stdout.")
    p.set_defaults(func=command)
    link = sub.add_parser("link", help="Task 2. Build a local DAG from a frozen Task 1 output.")
    link.add_argument("--points", type=Path, required=True)
    _graph_args(link)
    ask = sub.add_parser("ask", help="Read a saved graph in a fresh local context.")
    ask.add_argument("--dag", type=Path, required=True)
    ask.add_argument("--question", required=True)
    ask.add_argument("--view", choices=("nodes", "graph", "focus"), default="graph")
    ask.add_argument("--focus", help="Include ancestors and descendants of this ID in the focus view.")
    _graph_args(ask)
    derive = sub.add_parser("derive", help="Task 3. Reconstruct one two-party CNY settlement locally.")
    derive.add_argument("--points", type=Path, required=True)
    derive.add_argument("--payer", required=True)
    derive.add_argument("--payee", required=True)
    derive.add_argument("--target", required=True, help="ID of the transfer receipt, without its amount.")
    _graph_args(derive)


def _graph_args(parser):
    parser.add_argument("--model", help="Installed local model name.")
    parser.add_argument("--llama-url", help="Local llama.cpp origin instead of Ollama.")
    parser.add_argument("--out", type=Path, required=True, help="Create a new JSON file. Never overwritten.")
    parser.set_defaults(func=graph_command)


def graph_command(args):
    from focusledger.services.event_linking import answer_graph, build_graph, graph_schema

    try:
        if args.out.exists():
            raise ExtractionError("Output already exists. Choose a new --out path.")
        if args.llama_url and not args.model:
            raise ExtractionError("Specify a llama.cpp alias with --model.")
        source = args.dag if args.operation == "ask" else args.points
        frozen = source.read_bytes()
        packet = json.loads(frozen)
        config = load_config()
        model = args.model or config.llm_analyst_model or config.llm_model
        client = None

        def request(system, prompt):
            nonlocal client
            if client is None:
                client = local_completion(config, model=model, llama_url=args.llama_url,
                                          schema=None if args.operation == "derive" else graph_schema(args.operation))
            return client(system, prompt)

        def progress(i, total):
            if i == total or i % 10 == 0:
                print(f"Linked {i}/{total} targets", file=sys.stderr, flush=True)

        if args.operation == "link":
            result = build_graph(packet, request, progress=progress)
        elif args.operation == "derive":
            from focusledger.services.settlement import derive

            result = derive(packet, request, payer=args.payer, payee=args.payee, target=args.target)
        else:
            result = answer_graph(packet, request, question=args.question, view=args.view, focus=args.focus)
        result.update(model=model, source_sha256=hashlib.sha256(frozen).hexdigest())
        body = (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf8")
        args.out.parent.mkdir(exist_ok=True, parents=True)
        with args.out.open("xb") as target:
            target.write(body)
        print(f"Saved {args.operation} result, {result['calls']} local calls", file=sys.stderr)
    except ExtractionError as exc:
        raise SystemExit(str(exc)) from None
    except (OSError, ValueError, TypeError, OverflowError, RecursionError, ZoneInfoNotFoundError):
        raise SystemExit("Check the selected JSON file, observations, dates and output path.") from None


def _inputs(args, config, zone):
    if args.source:
        if args.mail or args.bank or args.screens:
            raise ExtractionError("Use --mail, --bank or --screens only with --day.")
        return read_sources(args.source, zone=zone, year=args.year, mask=set(args.mask))
    if args.mask or args.year is not None:
        raise ExtractionError("For --day, select only the desired accounts directly.")
    selected = {Stream("bank", x) for x in args.bank} | {Stream("mail", x) for x in args.mail}
    if args.screens:
        selected.add(Stream("screen"))
    if not selected:
        raise ExtractionError("Choose at least one --bank, --mail or --screens with --day.")
    timeline = personal_timeline.show(config.data_dir, args.day, bank=args.bank, mail=args.mail,
                                      screens=args.screens)
    if timeline["unavailable"]:
        raise ExtractionError("Unavailable streams: " + ", ".join(timeline["unavailable"]))
    return list(timeline_observations(timeline, allowed=selected)), {s: s.source for s in selected}


def command(args):
    try:
        zone = ZoneInfo(args.zone)
        config = load_config()
        if args.out and args.out.exists():
            raise ExtractionError("Output already exists. Choose a new --out path.")
        if args.granularity != "rules" and args.llama_url and not args.model:
            raise ExtractionError("Specify the local llama.cpp alias with --model.")
        rows, names = _inputs(args, config, zone)
        model = args.model or config.llm_analyst_model or config.llm_model
        complete = None

        def request(system, prompt):
            nonlocal complete
            if complete is None:
                complete = local_completion(config, model=model, llama_url=args.llama_url)
            return complete(system, prompt)

        result = extract_nodes(rows, allowed=set(names), zone=zone, complete=request,
                               person=args.person, source_names=names, batch_size=args.batch_size,
                               granularity=args.granularity)
        packet = result.points()
        packet.update(model=None if args.granularity == "rules" else model, zone=args.zone,
                      year=args.year, record_count=len(rows))
        content = json.dumps(packet, ensure_ascii=False, indent=2) + "\n"
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8", newline="\n") as output:
                output.write(content)
            print(f"{len(rows)} records, {len(result.nodes)} nodes, {result.calls} model calls, "
                  f"{len(result.audit)} audit entries", file=sys.stderr)
        else:
            print(content, end="")
    except ExtractionError as exc:
        raise SystemExit(str(exc)) from None
    except ZoneInfoNotFoundError:
        raise SystemExit("Unknown time zone. Use UTC or an installed IANA zone.") from None
    except (OSError, ImportError, sqlite3.Error, OverflowError, ValueError):
        raise SystemExit("Check local permissions, configuration, record IDs and time values.") from None
