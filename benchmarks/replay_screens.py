"""Read-only replay with aggregate output. No frame, window or OCR content leaves memory."""
from __future__ import annotations

import argparse
import io
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing

from PIL import Image, features

from focusledger.config import load_config
from focusledger.platform.screen_windows import unprotect
from focusledger.services import screenshots as sc


def replay(path, limit=120):
    if not features.check("webp"):
        raise RuntimeError("WebP support is required for this comparison.")
    if not 1 <= limit <= 2000:
        raise ValueError("Choose 1 to 2000 frames.")
    formats = Counter()
    totals = Counter()
    decisions = Counter()
    per_display = defaultdict(Counter)
    previous = {}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        options = db.execute("SELECT interval FROM prefs WHERE id=1").fetchone()
        gap = max(180, options["interval"] * 2 + 5)
        # Keep only row ids in memory. Fetch each encrypted blob on demand so
        # a slow benchmark does not hold a read lock across captures.
        ids = [r[0] for r in db.execute("SELECT id FROM frames ORDER BY id DESC LIMIT ?", (limit,))]
        for i in reversed(ids):
            row = db.execute("SELECT * FROM frames WHERE id=?", (i,)).fetchone()
            if row is None:
                continue
            raw = unprotect(row["image"])
            with Image.open(io.BytesIO(raw)) as img:
                img.load()
                formats[img.format] += 1
                totals["encrypted_bytes"] += row["size"]
                if img.format != "JPEG":
                    continue  # avoid comparing new WebPs to a second WebP encoding
                key = tuple(row[k] for k in ("display", "x", "y", "w", "h"))
                current = sc._preview(img)
                prior = previous.get(key)
                decision = "save"
                if prior and 0 <= row["at"] - prior[2] <= gap:
                    decision = sc._change(current, prior[0], row["at"] - prior[1])
                decisions[decision] += 1
                size = len(sc._compress(img.convert("RGB")))
                counts = per_display[row["display"]]
                counts["jpeg_bytes"] += len(raw)
                counts["webp_bytes"] += size
                counts["frames"] += 1
                if decision == "save":
                    counts["retained_webp_bytes"] += size
                    previous[key] = (current, row["at"], row["last_seen"])
                else:
                    previous[key] = (prior[0], prior[1], row["last_seen"])
    for counts in per_display.values():
        totals.update(counts)
    return dict(formats=dict(formats), jpeg_replay=dict(decisions), totals=dict(totals),
                by_display={k:dict(v) for k,v in per_display.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=120)
    args = parser.parse_args()
    print(json.dumps(replay(sc.archive(load_config()), args.limit), indent=2))
