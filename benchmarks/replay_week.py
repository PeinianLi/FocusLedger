"""Read-only local replay. No raw window titles, mail content or generated answers in output."""
import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from focusledger.config import load_config
from focusledger.services import analyst, weekly


def replay(db, config, fixture):
    today = date.fromisoformat(fixture["as_of"])
    ledger = analyst.Ledger(db, config)
    expected = fixture["week"]
    week = weekly.collect(ledger, date.fromisoformat(expected["dates"][0]))
    for key in ("dates", "missing", "days", "seconds", "daily_seconds", "platform_seconds", "top_sources"):
        if json.loads(json.dumps(week[key])) != expected[key]:
            raise ValueError(f"Recorded data or classification changed for {key}. Check the local snapshot.")
    previous = None
    for i, case in enumerate(fixture["cases"], 1):
        plan = weekly.resolve(case["prompt"], previous, today)
        if not plan or plan.focus != case["focus"]:
            raise ValueError(f"Case {i} did not select the expected report.")
        monday = plan.monday or weekly.latest_covered(ledger.tracked_dates(), today)
        if str(monday) != case["start"]:
            raise ValueError(f"Case {i} selected the wrong calendar week.")
        data = week if str(monday) == week["dates"][0] else weekly.collect(ledger, monday)
        answer = weekly.render(data, plan.focus, detail=True)
        if any(day not in answer for day in data["missing"]):
            raise ValueError(f"Case {i} omitted a missing day.")
        previous = dict(answer=answer, model=weekly.MODEL)
        print(f"Case {i} OK ({plan.focus}, {data['days']}/7 days)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="Private weekly JSON file kept outside Git")
    args = parser.parse_args()
    fixture = json.loads(args.snapshot.read_text(encoding="utf-8"))
    config = load_config()
    with closing(sqlite3.connect(config.database_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        replay(db, config, fixture)


if __name__ == "__main__":
    main()
