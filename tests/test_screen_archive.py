import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from contextlib import closing

from focusledger.services import screen_archive as a, screenshots as s


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.src = Path(td.name)/"frames.sqlite3"
        self.out = Path(td.name)/"backup.sqlite3"
        s.configure(self.src, s.DEFAULTS)
        self.data = a.SIGNATURE + bytes(6200)
        with closing(sqlite3.connect(self.src)) as c, c:
            for disp in ("main","side"):
                c.execute("INSERT INTO frames(at,last_seen,display,image,size) VALUES(100,100,?,?,?)",
                          (disp,self.data,len(self.data)))

    def test_copy_refresh_prune(self):
        self.assertEqual(a.sync(self.src,self.out,200)["copied"],2)
        self.assertEqual(a.sync(self.src,self.out,200)["copied"],0)
        with closing(sqlite3.connect(self.src)) as db, db:
            db.execute("UPDATE frames SET last_seen=150 WHERE display='main'")
        self.assertEqual(a.sync(self.src,self.out,210)["refreshed"],1)
        with closing(a._reader(self.out)) as db:
            self.assertEqual(db.execute("SELECT image,last_seen FROM frames WHERE display='main'").fetchone(),(self.data,150))
        s.disable(self.src)
        self.assertEqual(a.sync(self.src,self.out,210)["state"],"disabled")
        self.assertEqual(a.sync(self.src,self.out,210+30*86400,days=30)["total"],0)
        with closing(a._reader(self.src)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM frames").fetchone()[0],2)

    def test_daily_restart_offline_and_reconnect(self):
        import json
        cfg = self.src.parent / 'archive-target.json'
        cfg.write_text(json.dumps(dict(root=self.src.anchor,volume='expected',token='marker')),encoding='utf8')
        with patch.object(a,'volume',side_effect=OSError('offline')):
            with self.assertRaises(OSError):
                a.target(self.src)
        self.assertFalse(self.out.exists())
        self.assertEqual(a.sync(self.src,self.out,200)['copied'],2)
        with closing(sqlite3.connect(self.src)) as db, db:
            db.executemany("INSERT INTO frames(at,last_seen,display,image,size) VALUES(?,?,?,?,?)",
                           ((201+i//2,201+i//2,str(i%2),self.data,len(self.data)) for i in range(2052)))
        self.assertEqual(a.sync(self.src,self.out,86400)['copied'],2052)
        result=a.sync(self.src,self.out,86401)
        self.assertEqual((result['total'],result['copied'],result['refreshed']),(2054,0,0))
        self.assertEqual(a.sync(self.src,self.out,90*86400)['total'],2054)
        self.assertEqual(a.sync(self.src,self.out,366*86400)['total'],0)
        self.assertEqual((a.DAYS,a.LIMIT),(365,10**12))
        s.configure(self.src, dict(s.DEFAULTS,limit_mb=65536))
        self.assertEqual(s.stats(self.src)['limit_mb'],65536)

    def test_status_distinguishes_unbound_from_disconnected(self):
        import json
        with patch.object(a, "load_config"), patch.object(a, "archive", return_value=self.src), \
                patch("sys.argv", ["screen_archive", "status"]), patch("builtins.print") as output:
            a.main()
            self.assertEqual(json.loads(output.call_args.args[0])["state"], "unbound")
            config = self.src.parent / "archive-target.json"
            config.write_text(json.dumps(dict(root=self.src.anchor, volume="vol", token="private")))
            with patch.object(a, "volume", side_effect=OSError):
                a.main()
            self.assertEqual(json.loads(output.call_args.args[0]), {"state": "not-connected"})

    def test_incomplete_binding_never_starts_sync(self):
        import io
        config = self.src.parent / "archive-target.json"
        config.write_text('{"root":"confidential"}')
        with patch.object(a, "load_config"), patch.object(a, "archive", return_value=self.src), \
                patch("sys.argv", ["screen_archive", "sync"]), patch.object(a, "sync") as sync, \
                patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
            a.main()
        sync.assert_not_called()
        self.assertIn("Invalid archive binding", err.getvalue())
        self.assertNotIn("confidential", err.getvalue())

    def test_invalid_plain(self):
        with closing(sqlite3.connect(self.src)) as c,c:
            c.execute("UPDATE frames SET image=x'00',size=1")
        with self.assertRaises(ValueError):
            a.sync(self.src,self.out,120)

    def test_limit_and_drive(self):
        self.assertLessEqual(a.sync(self.src,self.out,200,limit=24576)["bytes"],24576)
        with self.assertRaises(ValueError):
            a.sync(self.src,self.src)
        with patch.object(a,"volume",return_value="someOtherVolume"):
            with self.assertRaises(ValueError):
                a.bind(self.src,Path(self.src.anchor),"expected")

    def test_low_space(self):
        with patch.object(a.shutil,"disk_usage") as du:
            du.return_value.free=5
            self.assertEqual(a.sync(self.src,self.out,200)["state"],"space")
        self.assertEqual(a.sync(self.src,self.out,200)["total"],2)

    def test_disconnected(self):
        import json
        cfg = self.src.parent / 'archive-target.json'
        cfg.write_text(json.dumps(dict(root=self.src.anchor,volume='expected',token='marker')),encoding='utf8')
        with patch.object(a,'volume',return_value='other'), patch.object(a,'_folder') as check:
            with self.assertRaises(OSError):
                a.target(self.src)
            check.assert_not_called()
        with patch.object(a,'volume',return_value='expected'), patch.object(a,'_folder',return_value=self.src.parent):
            marker = self.src.parent / a.MARKER
            marker.write_text('invalid',encoding='ascii')
            with self.assertRaises(OSError):
                a.target(self.src)
            marker.write_text('marker',encoding='ascii')
            self.assertEqual(a.target(self.src),self.src.parent / a.DB)
