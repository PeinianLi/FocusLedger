"""Offline Outlook Object Model doubles. No live Outlook connection or mail operations."""
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from focusledger.services import mail_sensor, outlook_bridge as bridge


class FakeTable:
    def __init__(self, rows, field):
        self.Columns = self
        self.columns = ["default"]
        self.rows = list(rows)
        self.field = field
        self.EndOfTable = not rows

    def RemoveAll(self):
        self.columns.clear()

    def Add(self, field):
        self.columns.append(field)

    def Sort(self, name, descending):
        if name != self.field or not descending:
            raise ValueError("Must sort by the appropriate timestamp, newest first")
        self.rows.sort(key=lambda row: row[2], reverse=True)

    def GetArray(self, n):
        if self.columns != ["EntryID", "MessageClass", self.field]:
            raise ValueError("Unexpected columns")
        batch, self.rows = self.rows[:n], self.rows[n:]
        self.EndOfTable = not self.rows
        # Column first per Microsoft Outlook Table.GetArray.
        return tuple(zip(*batch))


class FakeStore:
    def __init__(self, key):
        self.StoreID = "PRIVATE_STORE_" + key
        self.DisplayName = key + "@example.invalid"
        self.DeliveryStore = self
        self.failed = set()
        self.reads = []
        at = datetime.now() - timedelta(days=1)
        self.rows = {
            6: [("PRIVATE_IN", "IPM.Note", at), ("PRIVATE_OTHER", "IPM.Appointment", at)],
            5: [("PRIVATE_OUT", "IPM.Note", at),
                ("PRIVATE_OLD", "IPM.Note", at - timedelta(days=100))],
        }

    def GetDefaultFolder(self, number):
        self.reads.append(number)
        if number in self.failed:
            raise RuntimeError("simulated unavailable folder")
        name = {6: "ReceivedTime", 5: "SentOn"}[number]
        return SimpleNamespace(StoreID=self.StoreID, GetTable=lambda: FakeTable(self.rows[number], name))


def session(*stores):
    return SimpleNamespace(Accounts=SimpleNamespace(Count=len(stores), Item=lambda i: stores[i-1]))


class OutlookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "mail" / "metadata.sqlite3"
        self.a, self.b, self.c = (FakeStore(k) for k in ("one", "two", "three"))
        mock = patch.object(bridge, "active_session", return_value=session(self.a, self.b, self.c))
        self.session = mock.start()
        self.addCleanup(mock.stop)
        self.codes = [s["code"] for s in bridge.available()["stores"]]

    def test_two_stores_reordered_unlinked_ignored_and_repeated_import(self):
        for alias, code in zip(("home", "school"), self.codes):
            self.assertFalse(bridge.link(self.db, alias, code)["synced"])
        self.assertFalse(self.a.reads)
        self.session.return_value = session(self.c, self.b, self.a)
        self.assertEqual(bridge.sync(self.db, alias="home")["home"]["added"], 2)
        self.assertFalse(self.b.reads)
        result = bridge.sync(self.db)
        self.assertEqual([v["added"] for v in result.values()], [0, 2])
        self.assertFalse(self.c.reads)
        report = bridge.overview(self.db)
        self.assertEqual(report["combined_counts"], {"sent": 2, "inbox": 2})
        self.assertIsNone(report["accounts"]["home"]["sent_with_reply_headers"])
        self.assertTrue(report["accounts"]["school"]["last_complete_outlook_read_utc"])
        self.assertNotIn(b"PRIVATE", self.db.read_bytes())
        self.assertNotIn(b"example.invalid", self.db.read_bytes())
        self.assertEqual(mail_sensor.forget(self.db, "home"), 2)
        self.assertEqual(list(bridge.sync(self.db)), ["school"])

    def test_missing_account_and_broken_folder_do_not_block_other_accounts(self):
        for alias, code in zip(("a", "b", "c"), self.codes):
            bridge.link(self.db, alias, code)
        self.session.return_value = session(self.c, self.a)
        self.a.failed = {5}
        result = bridge.sync(self.db)
        self.assertEqual([r["state"] for r in result.values()], ["partial", "unavailable", "read"])
        self.assertEqual(result["a"]["unavailable_folders"], ["sent"])
        self.assertIsNone(bridge.overview(self.db)["accounts"]["a"]["last_complete_outlook_read_utc"])
        self.assertEqual(bridge.overview(self.db)["combined_counts"], {"sent": 1, "inbox": 2})
        self.a.failed.clear()
        self.assertEqual(bridge.sync(self.db, alias="a")["a"]["added"], 1)

    def test_shared_store_and_alias_collisions_rejected(self):
        self.session.return_value = session(self.a, self.a, self.b)
        self.assertEqual(len(bridge.available()["stores"]), 1)
        with self.assertRaises(ValueError):
            bridge.link(self.db, "blocked", self.codes[0])
        bridge.link(self.db, "school", self.codes[1])
        with self.assertRaises(ValueError):
            bridge.link(self.db, "other", self.codes[1])
        with self.assertRaises(ValueError):
            bridge.link(self.db, "school", self.codes[1])
        with self.assertRaises(ValueError):
            mail_sensor.ingest(self.db, "school", self.db.with_suffix(".eml"))
        self.session.return_value = session(self.b, self.b)
        self.assertEqual(bridge.sync(self.db)["school"]["state"], "unavailable")
        self.assertFalse(self.b.reads)

    def test_pywin32_row_major_one_three_and_many_messages(self):
        original = FakeTable.GetArray

        def as_pywin32(table, size):
            return tuple(zip(*original(table, size)))

        bridge.link(self.db, "home", self.codes[0])
        with patch.object(FakeTable, "GetArray", as_pywin32):
            self.a.rows[5] = self.a.rows[5][:1]
            for n in (3, 205):
                self.a.rows[6] = [(str(i), "IPM.Note", datetime.now() - timedelta(days=1)) for i in range(n)]
                self.assertEqual(bridge.sync(self.db)["home"]["state"], "read")
                self.assertEqual(bridge.overview(self.db)["combined_counts"], {"inbox": n, "sent": 1})
                self.assertEqual(bridge.sync(self.db)["home"]["added"], 0)

    def test_paging_and_cap(self):
        bridge.link(self.db, "home", self.codes[0])
        self.a.rows[6] = [(str(i), "IPM.Note", datetime.now() - timedelta(days=1)) for i in range(207)]
        with patch.object(bridge, "MAX_ROWS", 204):
            result = bridge.sync(self.db)["home"]
        self.assertEqual(result["state"], "partial")
        self.assertEqual(result["capped_folders"], ["inbox"])
        self.assertEqual(result["added"], 205)
        self.assertEqual(bridge.sync(self.db)["home"]["added"], 3)

    def test_newly_mounted_stores_before_accounts_refresh(self):
        extra = [FakeStore(name) for name in ("imap", "archive", "public", "closed", "data", "other")]
        for i, store in enumerate(extra):
            store.ExchangeStoreType = 2 if i == 2 else 3
            store.IsOpen = i != 3
            store.FilePath = "local.pst" if i == 1 else ""
            store.IsDataFileStore = i == 4
        extra[-1].DisplayName = "Archive"
        mounted = [self.a, *extra]
        self.a.IsOpen, self.a.IsDataFileStore, self.a.ExchangeStoreType, self.a.FilePath = True, False, 3, ""
        outlook = session(self.a, self.a, self.b)
        outlook.Stores = SimpleNamespace(Count=len(mounted), Item=lambda i: mounted[i-1])
        self.session.return_value = outlook
        options = bridge.available()["stores"]
        self.assertEqual([s["display"] for s in options], [self.b.DisplayName, extra[0].DisplayName])
        self.assertFalse(any(store.reads for store in mounted))
        bridge.link(self.db, "imap", options[1]["code"])
        self.assertEqual(bridge.sync(self.db)["imap"]["added"], 2)
        self.session.return_value = session(self.b, extra[0])  # After profile reload.
        self.assertEqual(bridge.sync(self.db)["imap"]["added"], 0)

    def test_empty_cache_distinct_from_a_quiet_week(self):
        bridge.link(self.db, "home", self.codes[0])
        self.a.rows = {5: [], 6: []}
        result = bridge.sync(self.db, days=7)["home"]
        self.assertEqual(result["state"], "empty_cache")
        self.assertEqual(mail_sensor.dashboard(self.db, 7)["accounts"][0]["last_scan"]["state"], "empty_cache")
        self.a.rows[6] = [("old", "IPM.Note", datetime.now() - timedelta(days=20))]
        self.assertEqual(bridge.sync(self.db, days=7)["home"]["state"], "read")
        self.assertEqual(bridge.overview(self.db)["combined_counts"], {})

    def test_cross_store_folder_is_rejected(self):
        bridge.link(self.db, "home", self.codes[0])
        with patch.object(self.a, "GetDefaultFolder", side_effect=self.b.GetDefaultFolder):
            self.assertEqual(bridge.sync(self.db)["home"]["state"], "unavailable")
        self.assertEqual(bridge.overview(self.db)["combined_counts"], {})

    def test_com_fallback_requires_existing_classic_window(self):
        client, window = Mock(), Mock()
        self.assertIs(bridge.running_application(client, window), client.GetActiveObject.return_value)
        window.FindWindow.assert_not_called()
        client.GetActiveObject.side_effect = RuntimeError("Not registered yet")
        window.FindWindow.return_value = 0
        with self.assertRaises(RuntimeError):
            bridge.running_application(client, window)
        client.Dispatch.assert_not_called()
        window.FindWindow.return_value = 42
        self.assertIs(bridge.running_application(client, window), client.Dispatch.return_value)
        window.FindWindow.assert_called_with("rctrl_renwnd32", None)
        client.Dispatch.assert_called_once_with("Outlook.Application")

    def test_no_implicit_login(self):
        self.session.reset_mock()
        self.assertEqual(bridge.overview(self.db)["accounts"], {})
        with self.assertRaises(ValueError):
            bridge.sync(self.db)
        with self.assertRaises(ValueError):
            bridge.link(self.db, "user@example.invalid", self.codes[0])
        self.session.assert_not_called()
        self.session.return_value = None
        with self.assertRaisesRegex(ValueError, "account list unavailable"):
            bridge.available()
