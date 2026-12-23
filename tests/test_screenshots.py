from contextlib import closing
import io
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from focusledger.agent import control
from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.platform import screen_windows as sw
from focusledger.services import screenshots as sc
from focusledger.services.sensors import Registry, Invalid

try:
    from PIL import Image
except ImportError:
    Image = None

A = sw.Display("main", True, (0, 0, 440, 240))
B = sw.Display("side", False, (-320, -160, 0, 280))


@unittest.skipUnless(Image, "Pillow required")
class ScreenTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = build_default_config(Path(temp.name))
        self.path = sc.archive(self.config)
        self.rec = sc.Recorder(self.config)
        self.ledger = connect(self.config.database_path)
        self.addCleanup(self.ledger.close)
        apply_migrations(self.ledger)
        self.reg = Registry(self.config, lambda *_: {"stale": False, "status": "running"})

    @staticmethod
    def frames(secondary="red"):
        return [(A, Image.new("RGB", (440, 240), "blue")),
                (B, Image.new("RGB", (320, 440), secondary))]

    def sample(self, when, frames=None, idle=1, paused=False, protect=True):
        def mock_capture(snapshot, primary):
            return self.frames() if frames is None else frames
        with closing(sc._open(self.path)) as db, patch.object(sw, "capture", side_effect=mock_capture) as grab:
            if protect:
                with patch.object(sw, "protect", side_effect=lambda data:b"mock"+data):
                    self.rec._tick(db, self.ledger, object(), idle, paused, when, when)
            else:
                self.rec._tick(db, self.ledger, object(), idle, paused, when, when)
            return grab.call_count

    def test_negative_coordinates_and_monitor_change(self):
        desk = Image.new("RGB", (760,440))
        desk.paste("red",(0,0,320,440))
        desk.paste("blue",(320,160,760,400))
        self.assertEqual([(s.name, im.size, im.getpixel((0,0))) for s, im in sw.split(desk,[B,A],False)],
                         [("side",(320,440),(255,0,0)),("main",(440,240),(0,0,255))])
        self.assertEqual([s for s,_ in sw.split(desk,[A,B],True)],[A])
        with self.assertRaises(ValueError):
            list(sw.split(desk,[A],False))
        self.assertTrue(sw.sensitive("File - InPrivate"))
        self.assertTrue(sw.sensitive("Bitwarden"))
        self.assertTrue(sw.sensitive("屏幕截图回看"))
        self.assertFalse(sw.sensitive("My notes"))

    def test_realistic_right_and_above(self):
        d1=sw.Display("p",True,(0,0,2048,1152))
        d2=sw.Display("q",False,(2048,-575,4608,865))
        desk=Image.new("L",(4608,1727),0)
        desk.paste(11,(0,575,2048,1727))
        desk.paste(27,(2048,0,4608,1440))
        self.assertEqual([(i.size,i.getextrema()) for _,i in sw.split(desk,[d1,d2],False)],
                         [((2048,1152),(11,11)),((2560,1440),(27,27))])

    def test_physical_layout_and_primary_only_when_scaled(self):
        from unittest.mock import Mock
        from contextlib import nullcontext
        from PIL import ImageGrab
        d1 = sw.Display("main", True, (0, 0, 2560, 1440))
        d2 = sw.Display("side", False, (2560, -719, 6400, 1441))
        desktop = Image.new("L", (6400, 2160))
        desktop.paste(1, (0, 719, 2560, 2159))
        desktop.paste(2, (2560, 0, 6400, 2160))
        active = Mock(window_title="Document", process_name="demo.exe", window_handle="123")
        with patch.object(sw, "physical_pixels", nullcontext), patch.object(sw, "layout", return_value=[d1,d2]), \
                patch.object(sw, "safe_desktop", return_value=True) as safe, \
                patch.object(ImageGrab, "grab", return_value=desktop) as grab:
            result = sw.capture(active, False)
            self.assertEqual([(im.size, im.getextrema()) for _, im in result],
                             [((2560,1440),(1,1)), ((3840,2160),(2,2))])
            grab.assert_called_once_with(all_screens=True)
            grab.reset_mock()
            grab.return_value = Image.new("L", (2560,1440))
            self.assertEqual([screen for screen,_ in sw.capture(active, True)], [d1])
            grab.assert_called_once_with()
            safe.return_value = False
            grab.reset_mock()
            self.assertEqual(sw.capture(active, False), [])
            grab.assert_not_called()

    def test_sensitive_background_window_on_other_monitor(self):
        if os.name != "nt":
            self.skipTest("Windows desktop")
        import win32gui
        with patch.object(sw, "unlocked", return_value=True), \
                patch.object(win32gui, "GetForegroundWindow", return_value=1), \
                patch.object(win32gui, "EnumWindows", side_effect=lambda fn, _: [fn(h,None) for h in (1,2)]), \
                patch.object(win32gui, "IsWindowVisible", return_value=True), \
                patch.object(win32gui, "IsIconic", return_value=False), \
                patch.object(win32gui, "GetWindowText", side_effect=["doc", "tab - InPrivate"]):
            self.assertFalse(sw.safe_desktop())

    def test_no_default_capture_and_validation(self):
        self.assertFalse(sc.stats(self.path)["enabled"])
        with patch.object(sw,"capture") as grab:
            self.rec.tick(self.ledger,object(),0)
            grab.assert_not_called()
        self.assertFalse(self.path.exists())
        for bad in [{"days":True},{"limit_mb":0},{"interval":12},{"primary_only":0},{"upload":True}]:
            with self.assertRaises(ValueError):
                sc.configure(self.path,dict(sc.DEFAULTS,**bad))
        with self.assertRaises((Invalid,ValueError)):
            self.reg.command("screenshots","configure",dict(sc.DEFAULTS))
        with self.assertRaises(Invalid):
            self.reg.command("screenshots","clear",{})
        with self.assertRaises(PermissionError):
            self.reg.detail("screenshots","7")

    def test_one_second_observation_uses_last_saved_reference(self):
        self.reg.command("screenshots","configure",dict(sc.DEFAULTS, interval=1, consent=True))
        t = time.time()
        self.sample(t)
        self.assertEqual(self.rec.next_check, t+1)
        self.assertAlmostEqual(self.rec.next_poll(t+.42, 1), t+1, places=5)
        self.assertGreater(self.rec.next_poll(t+1.2, 1), t+1.2)
        self.assertEqual(self.rec.next_poll(t, 3), t+3)
        for second in range(1, 8):
            frames = self.frames()
            frames[0][1].paste("black",(8,35,10,46))
            self.sample(t+second,frames)
        self.assertEqual(sc.stats(self.path)["count"],2)
        frames = self.frames()
        frames[0][1].paste("black",(8,35,78,46))
        self.sample(t+8, frames)
        self.assertEqual(sc.stats(self.path)["count"],3)
        with closing(sc._open(self.path)) as db:
            self.assertEqual([tuple(r) for r in db.execute("SELECT display,last_seen FROM frames ORDER BY id")],
                             [("main",t+7),("side",t+8),("main",t+8)])
        self.sample(t+9, idle=999)
        self.assertEqual(sc.stats(self.path)["result"],"idle")
        self.assertEqual(self.sample(t+10,paused=True),0)
        self.assertEqual(self.rec.next_poll(t+10,1), t+11)

    def test_only_changed_monitor_is_saved(self):
        sc.configure(self.path,sc.DEFAULTS)
        t=time.time()
        self.sample(t)
        self.sample(t+30)
        self.assertEqual(sc.stats(self.path)["result"],"unchanged")
        self.sample(t+60,self.frames("green"))
        self.assertEqual(sc.stats(self.path)["count"],3)
        with closing(sc._open(self.path)) as db:
            rows=list(db.execute("SELECT display,at,last_seen FROM frames ORDER BY id"))
            self.assertEqual([tuple(r) for r in rows],[("main",t,t+60),("side",t,t+30),("side",t+60,t+60)])
        self.sample(t+90,[])
        self.assertEqual(sc.stats(self.path)["result"],"privacy")
        self.sample(t+120)
        self.assertEqual(sc.stats(self.path)["count"],5)
        sc.disable(self.path)
        self.assertEqual(self.sample(t+150),0)
        self.assertEqual(sc.stats(self.path)["count"],5)
        self.reg.command("screenshots","clear",{"confirm":"clear-screenshots"})
        self.assertEqual(sc.stats(self.path)["count"],0)
        self.assertFalse(sc.enabled(self.path))

    def test_blocks_filter_minor_changes_and_preserve_lines(self):
        ref = Image.new("RGB", (640, 368), "white")
        now = ref.copy()
        self.assertEqual(sc._change(now, ref, 3600), "same")
        now.paste("black", (8, 35, 10, 46))
        self.assertEqual(sc._change(now, ref, 30), "minor")
        self.assertEqual(sc._change(now, ref, 300), "save")
        self.assertEqual(sc._change(now, ref, -1), "save")
        now.paste("red", (60, 38, 131, 42))
        self.assertEqual(sc._change(now, ref, 30), "save")
        self.assertEqual(sc._change(Image.new("RGB", (640, 368), "blue"), ref, 30), "save")

    def test_mixed_archives_and_missing_encoder(self):
        from PIL import features
        image = Image.new("RGB", (2000, 1000), "green")
        with patch.object(sw, "protect", side_effect=lambda b: b):
            data, _ = sc._encode(image, None, 0)
        with Image.open(io.BytesIO(data)) as view:
            view.load()
            self.assertEqual(view.format, "WEBP" if features.check("webp") else "JPEG")
            self.assertEqual(view.size, (1600, 800))
        with patch("PIL.features.check", return_value=False):
            fallback = sc._compress(image)
        with Image.open(io.BytesIO(fallback)) as view:
            self.assertEqual(view.format, "JPEG")

    def test_resume_and_evicted_frames_get_new_anchor(self):
        sc.configure(self.path, sc.DEFAULTS)
        t = time.time()
        self.sample(t)
        with closing(sc._open(self.path)) as db, db:
            db.execute("DELETE FROM frames WHERE display='side'")
        self.sample(t + 30)
        self.assertEqual(sc.stats(self.path)["count"], 2)
        self.sample(t + 1800)
        self.assertEqual(sc.stats(self.path)["count"], 4)

    def test_idle_pause_and_low_disk_never_grab(self):
        sc.configure(self.path,sc.DEFAULTS)
        t=time.time()
        for idle in (None,400,float("nan"),-1):
            self.assertEqual(self.sample(t,idle=idle),0)
        with patch.object(sc.shutil,"disk_usage") as space:
            space.return_value.free=10
            self.assertEqual(self.sample(t),0)
        control.pause(self.ledger,"forever")
        self.assertEqual(self.sample(t),0)
        self.assertEqual(sc.stats(self.path)["count"],0)

    def test_disable_wins_against_inflight_frame(self):
        sc.configure(self.path,sc.DEFAULTS)
        def revoke(data):
            sc.disable(self.path,clear=True)
            return data
        with patch.object(sw,"protect",side_effect=revoke):
            self.sample(time.time(),protect=False)
        self.assertEqual(sc.stats(self.path)["count"],0)
        self.assertFalse(sc.enabled(self.path))

    def test_age_and_capacity_discard_oldest(self):
        sc.configure(self.path,sc.DEFAULTS)
        t=time.time()
        self.sample(t)
        self.sample(t+100,self.frames("green"))
        with closing(sc._open(self.path)) as db:
            with db:
                sc._trim(db,t+86401,1,1024*1024)
            self.assertEqual(db.execute("SELECT count(*) FROM frames").fetchone()[0],1)
            with db:
                for i in range(5):
                    db.execute("INSERT INTO frames(at,last_seen,display,size,image) VALUES(?,?,?,?,zeroblob(?))",
                               (t+101+i,t+101+i,"test",64000,64000))
                sc._trim(db,t+110,1,160000)
            self.assertLessEqual(self.path.stat().st_size,160000)
            self.assertEqual(db.execute("SELECT max(at) FROM frames").fetchone()[0],t+105)

    @unittest.skipUnless(os.name=="nt","Windows DPAPI")
    def test_user_scoped_encryption_and_no_image_in_catalog(self):
        self.reg.command("screenshots","configure",dict(sc.DEFAULTS,consent=True))
        self.sample(time.time(),protect=False)
        with closing(sc._open(self.path)) as db:
            blob=db.execute("SELECT image FROM frames ORDER BY id LIMIT 1").fetchone()[0]
            self.assertFalse(blob.startswith(b"\xff\xd8"))
            with Image.open(io.BytesIO(sw.unprotect(blob))) as img:
                self.assertEqual(img.size,(440,240))
        item=self.reg.catalog()["sensors"][-1]
        self.assertNotIn("image",item)
        self.assertEqual(item["count"],2)
        self.assertEqual(item["state"],"running")
