"""Built entirely from artificial records. Never opens the default ledger or mailboxes."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import footprints as fp, llm, mail_sensor as mail
from focusledger.services import profile_bench as bench, profile_report


def segments(day="2026-01-01"):
    common = dict(device_id="abc", started_at=day+"T08:00:00+03:00",
                  ended_at=day+"T14:00:00+03:00")
    return [dict(common, process_name="code.exe")], [
        dict(common, attention_state="active", attention_weight=1)]


class BenchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = build_default_config(Path(tmp.name))
        self.first = date(2026, 1, 1)

    def seed(self):
        with closing(connect(self.cfg.database_path)) as c:
            apply_migrations(c)
            for i in range(12):
                day = str(self.first + timedelta(days=i))
                for table in ("activity_segments", "attention_segments"):
                    extra = (",process_name,window_title", ",'Code.exe','PRIVATE_TITLE'") if table == "activity_segments" else (
                        ",attention_state,attention_weight", ",'active',1")
                    c.execute(f"INSERT INTO {table}(id,device_id,local_date,started_at,ended_at,"
                              f"duration_seconds,source,created_at,updated_at{extra[0]}) "
                              f"VALUES(?,?,?,?,?,21600,'test','x','x'{extra[1]})",
                              (str(i), "PRIVATE_ID", day, day+"T08:00:00+03:00", day+"T14:00:00+03:00"))
            c.commit()

    def test_day_masks_overlaps_and_unknown_attention(self):
        apps, att = segments()
        row, _ = fp.summarize(self.first, apps*2, att*2)
        self.assertEqual(row["minutes"], 360)
        self.assertEqual(row["periods"]["morning"], 240)
        self.assertEqual(row["periods"]["afternoon"], 120)
        self.assertEqual(row["families"]["dev"], 360)
        self.assertEqual(fp.summarize(self.first, apps, [dict(att[0], attention_state="unknown")])[1],
                         "low_coverage")
        other = dict(apps[0], process_name="chrome.exe")
        self.assertEqual(fp.summarize(self.first, apps+[other], att)[1], "low_coverage")
        self.assertEqual(fp.summarize(self.first, apps+[dict(other, device_id="other")], att)[1],
                         "multi_device")

    def test_recorded_zone_and_idle(self):
        apps, att = segments()
        row, _ = fp.summarize(self.first, apps, [dict(att[0], attention_weight=.5)])
        self.assertEqual(row["minutes"], 180)
        self.assertEqual(fp.labels(row)["volume"], "medium")
        self.assertEqual(fp.summarize(self.first, apps, [dict(att[0], attention_weight=0)])[1],
                         "low_activity")
        self.assertEqual(fp.summarize(self.first, [dict(apps[0], ended_at="2026-01-01T13:00:00+02:00")],
                                     att)[1], "ambiguous_offset")

    def test_raw_masked_columns_preserve_names(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE raw_activity_events(window_title TEXT,process_id INT)")
            db.execute("INSERT INTO raw_activity_events VALUES('PRIVATE_TITLE',42)")
            db.row_factory = fp.masked_row
            db.set_authorizer(fp.mask_columns)
            row = db.execute("SELECT r.window_title,r.process_id FROM raw_activity_events r").fetchone()
            self.assertIsNone(row["window_title"])
            self.assertIsNone(row["process_id"])

    def test_cutoff_and_no_target_leakage(self):
        self.seed()
        rows, info = fp.snapshot(self.cfg, self.first+timedelta(days=10))
        self.assertEqual((len(rows), info["observed"]), (10, 10))
        self.assertNotIn("PRIVATE", str(rows))
        a, truth = list(fp.folds(rows))[-1]
        rows[-1]["minutes"] = 30
        b, changed = list(fp.folds(rows))[-1]
        self.assertNotEqual(truth, changed)
        for variant in ("profile", "sequence"):
            self.assertEqual(bench.model_input(a, 1, variant), bench.model_input(b, 1, variant))
        self.assertTrue(all(0 < h["age"] <= 28 for h in a["history"]))
        self.assertFalse(list(fp.folds([*rows[:8], dict(rows[-1], day="2026-04-01")]))[-1][0]["id"]
                         == "2026-04-01")

    def test_unknown_controls_and_missing_outputs_scored(self):
        s = bench.score([{"a": "x"}, {"a": "x"}, {"a": "y"}],
                        [{"a": "x"}, {"a": "x"}, {}], ("a",))
        self.assertEqual(s["accuracy"], 2/3)
        self.assertEqual(s["macro_recall"], .5)
        self.assertEqual({v[1] for v in bench.CONTROLS}, {"yes", "no", "unknown"})

    def test_end_to_end_blind_artifacts_and_empty_model(self):
        self.seed()
        out = self.cfg.data_dir / "out"
        result = bench.run(self.cfg, before=self.first+timedelta(days=12), output=out, holdout=4)
        self.assertEqual(result["targets"], 5)
        self.assertEqual(result["held_out"]["mode_7"]["accuracy"], 1)
        profile_report.render(out)
        for p in out.iterdir():
            self.assertNotIn("PRIVATE", p.read_text(encoding="utf8"))
        self.assertNotIn("truth", (out/"inputs.json").read_text(encoding="utf8"))
        with self.assertRaises(FileExistsError):
            bench.run(self.cfg, before=date(2026, 1, 13), output=out, holdout=4)

    def test_model_failures_count_as_misses(self):
        self.seed()
        with patch.object(llm, "installed_models", return_value=["qwen3:8b"]), \
                patch.object(llm, "model_capabilities", return_value=("completion",)), \
                patch.object(llm, "_http_post", return_value="{}"):
            result = bench.run(self.cfg, before=date(2026, 1, 13), output=self.cfg.data_dir/"fail",
                               holdout=3, model="qwen3:8b")
        self.assertEqual(result["errors"], {"profile": 3, "sequence": 3})
        self.assertEqual(result["held_out"]["profile"]["accuracy"], 0)
        profile_report.render(self.cfg.data_dir/"fail")
        html = (self.cfg.data_dir/"fail"/"report.html").read_text(encoding="utf8")
        self.assertIn("明确不喜欢晚间", html)
        self.assertIn("0 / 1", html)

    def test_remote_alias_refused_before_snapshot(self):
        with patch.object(llm, "installed_models", return_value=["qwen3:8b"]), \
                patch.object(llm, "model_capabilities", side_effect=llm.LlmUnavailable("remote")), \
                patch.object(fp, "snapshot") as snapshot:
            with self.assertRaises(llm.LlmUnavailable):
                bench.run(self.cfg, before=self.first, output=self.cfg.data_dir/"reject", model="qwen3:8b")
            snapshot.assert_not_called()


class MailTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "mail.sqlite3"
        self.eml = self.root / "test.eml"
        self.now = datetime.now(timezone.utc)
        self.stamp = (self.now-timedelta(days=1)).strftime("%d %b %Y %H:%M:%S +0000")
        self.content = (f"Date: {self.stamp}\r\nMessage-ID: <private@example.invalid>\r\n"
                        "From: private@example.invalid\r\nIn-Reply-To: <x@example.invalid>\r\n"
                        "Subject: PRIVATE_SUBJECT\r\n\r\nPRIVATE_BODY\n").encode()
        self.eml.write_bytes(self.content)

    def test_preview_dedup_isolation_removal(self):
        self.assertEqual(mail.ingest(self.db, "school", self.eml, preview=True)["added"], 1)
        self.assertFalse(self.db.exists())
        for alias in ("school", "home"):
            self.assertEqual(mail.ingest(self.db, alias, self.eml, "sent")["added"], 1)
            self.assertEqual(mail.ingest(self.db, alias, self.eml, "sent")["duplicates"], 1)
        self.assertEqual(mail.forget(self.db, "school"), 1)
        self.assertEqual(mail.brief(self.db, "school")["sent_days"], 0)
        self.assertEqual(mail.brief(self.db, "home")["sent_with_reply_headers"], 1)
        for value in (b"PRIVATE_BODY", b"PRIVATE_SUBJECT", b"example.invalid"):
            self.assertNotIn(value, self.db.read_bytes())

    def test_mbox_input_timestamp_and_no_backfill_leak(self):
        mbox = self.root / "test.mbox"
        sep = b"From test@example.invalid Thu Jan  1 00:00:00 2026\n"
        original = (sep+self.content)*2
        mbox.write_bytes(original)
        outcome = mail.ingest(self.db, "school", mbox, "inbox")
        self.assertEqual((outcome["added"], outcome["duplicates"]), (1, 1))
        self.assertEqual(mbox.read_bytes(), original)
        self.assertFalse(mail.brief(self.db, "school", as_of=self.now-timedelta(minutes=1))["message_counts"])
        self.assertEqual(mail.brief(self.db, "school")["message_counts"], {"inbox": 1})
        self.assertEqual(mail.brief(self.db, "school")["sent_days"], 0)

    def test_no_timezone_and_oversize_header(self):
        self.assertIsNone(mail.extract(b"Date: 1 Jun 2026 10:00:00\n", b"salt"))
        self.eml.write_bytes(b"X: "+b"x"*mail.MAX_HEADER+b"\n\n")
        self.assertEqual(mail.ingest(self.db, "home", self.eml)["skipped"], 1)
        with self.assertRaises(ValueError):
            mail.ingest(self.db, "me@example.com", self.eml)
