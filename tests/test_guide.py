import os
import queue
import sys
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import campaign, guide_panel, logwatch
from app.logwatch import AreaEvent, LevelEvent, LogTail, LogWatcher, parse_line

HEAD = b"2026/12/29 14:13:53 11473484 2caa061b [DEBUG Client 3956] "
INFO = b"2026/12/29 14:13:53 11473484 3ef23181 [INFO Client 3956] "


def area(id_, level=1):
    return HEAD + f'Generating level {level} area "{id_}" with seed 1\r\n'.encode()


class Config(dict):
    def set(self, key, value):
        self[key] = value


class Ctx:
    def __init__(self, root, **settings):
        self.root, self.config = root, Config(settings)
        self.queue, self.status = queue.Queue(), []

    def post(self, fn):
        self.queue.put(fn)

    def show_tab(self, name):
        pass

    def set_status(self, text, error=False):
        self.status.append(text)


class CampaignTest(unittest.TestCase):
    def test_ids_unique(self):
        ids = [i for z in campaign.ZONES for i in (z.id, *z.aliases)]
        self.assertEqual(len(ids), len(set(ids)))
        rewards = [r.id for _, r in campaign.REWARDS]
        self.assertEqual(len(rewards), len(set(rewards)))
        self.assertEqual([a.number for a in campaign.ACTS], [1, 2, 3, 4, 5, 6])

    def test_disputed_rewards_are_marked(self):
        marked = {r.id for _, r in campaign.REWARDS if r.unconfirmed}
        self.assertLessEqual({"a5_fish", "a5_library", "a6_beast", "a3_venom"}, marked)
        self.assertNotIn("a1_beira", marked)

    def test_endgame_trials_are_not_campaign(self):
        self.assertEqual(campaign.zone_for("G3_10", 38, 3).act, 3)
        self.assertIsNone(campaign.zone_for("G3_10", 79))
        self.assertIsNone(campaign.zone_for("G3_10_Airlock", 38, 0))
        self.assertIsNone(campaign.zone_for("HideoutShoreline", 65))

    def test_missed(self):
        at = campaign.ORDER["G1_11"]
        self.assertEqual([r.id for _, r in campaign.missed_rewards(at, set())],
                         ["a1_beira"])
        self.assertEqual(campaign.missed_rewards(at, {"a1_beira"}), [])
        self.assertEqual(len(campaign.missed_rewards(campaign.END, set())),
                         len(campaign.REWARDS))


class ParseTest(unittest.TestCase):
    def test_lines(self):
        self.assertEqual(parse_line(area("G1_2", 2)), AreaEvent("G1_2", 2, True))
        self.assertEqual(
            parse_line(INFO + b": Someone (Gemling Legionnaire) is now level 89\r"),
            LevelEvent(89, True))

    def test_chat_cannot_match(self):
        for text in (b'#Bob: Generating level 1 area "G1_1" with seed 1',
                     b"@From Bob: : X (Witch) is now level 5",
                     b"%Bob: \xff\xfe hello"):
            self.assertIsNone(parse_line(INFO + text))


class TailTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, "Client.txt")

    def write(self, data, mode="ab"):
        with open(self.path, mode) as f:
            f.write(data)

    def ids(self, tail):
        return [e.area_id for e in tail.read()]

    def test_recover_then_follow(self):
        self.write(area("G1_1") + area("G1_2"))
        tail = LogTail(self.path)
        self.assertEqual([(e.area_id, e.live) for e in tail.read()],
                         [("G1_1", False), ("G1_2", False)])
        self.write(area("G1_3"))
        self.assertEqual([(e.area_id, e.live) for e in tail.read()], [("G1_3", True)])
        self.assertEqual(tail.read(), [])

    def test_partial_line_and_bad_bytes(self):
        self.write(b"")
        tail = LogTail(self.path)
        tail.read()
        line = area("G1_4")
        self.write(b"\xff\xfe\x80 junk\n" + line[:40])
        self.assertEqual(tail.read(), [])
        self.write(line[40:])
        self.assertEqual(self.ids(tail), ["G1_4"])

    def test_long_file_reads_only_the_tail(self):
        self.write(area("G1_1") + b"x" * 5000 + b"\n" + area("G1_5"))
        self.assertEqual(self.ids(LogTail(self.path, tail_bytes=1000)), ["G1_5"])

    def test_truncation(self):
        self.write(area("G1_1") * 5)
        tail = LogTail(self.path)
        tail.read()
        self.write(area("G1_6"), "wb")
        self.assertEqual(self.ids(tail), ["G1_6"])

    def test_rotation_to_a_larger_file(self):
        self.write(area("G1_1"))
        tail = LogTail(self.path)
        tail.read()
        os.rename(self.path, self.path + ".old")
        self.write(area("G1_7") + area("G1_8"))
        self.assertEqual(self.ids(tail), ["G1_7", "G1_8"])

    def test_open_handle_blocks_nothing(self):
        self.write(area("G1_1"))
        with logwatch.open_shared(self.path):
            self.write(area("G1_2"))
            os.rename(self.path, self.path + ".old")
            os.remove(self.path + ".old")

    def test_watcher_waits_for_the_file(self):
        events, statuses = queue.Queue(), []
        w = LogWatcher(lambda: self.path if os.path.exists(self.path) else None,
                       events.put, statuses.append, poll=0.02, retry=0.02)
        w.start()
        self.addCleanup(w.stop)
        time.sleep(0.1)
        self.write(area("G1_1"))
        self.assertEqual(events.get(timeout=3)[0].area_id, "G1_1")
        self.assertEqual(statuses, [None, self.path])
        w.stop()
        self.assertFalse(w.is_alive())


class FindTest(unittest.TestCase):
    def test_library_folders_and_override(self):
        with tempfile.TemporaryDirectory() as d:
            steam, lib = Path(d, "Steam"), Path(d, "Games")
            (steam / "steamapps").mkdir(parents=True)
            escaped = str(lib).replace("\\", "\\\\")
            (steam / "steamapps" / "libraryfolders.vdf").write_text(
                '"libraryfolders" { "1" { "path"\t\t"%s" } }' % escaped)
            log = lib / "steamapps/common/Path of Exile 2/logs/Client.txt"
            log.parent.mkdir(parents=True)
            log.write_text("")
            logs = logwatch.candidate_logs([steam], [d])
            self.assertIn(log, logs)
            self.assertIn(Path(d, "Grinding Gear Games/Path of Exile 2/logs/Client.txt"),
                          logs)
            with mock.patch.object(logwatch, "candidate_logs", return_value=[]):
                self.assertIsNone(logwatch.find_client_log({}))
                for setting in (log, log.parent, log.parent.parent):
                    self.assertEqual(
                        logwatch.find_client_log({"client_log": str(setting)}), str(log))


class TimerTest(unittest.TestCase):
    def test_run_pause_split_restore(self):
        now = [100.0]
        t = guide_panel.RunTimer(clock=lambda: now[0])
        self.assertFalse(t.enter_act(1))
        t.start()
        self.assertTrue(t.enter_act(1))
        now[0] += 60
        self.assertTrue(t.enter_act(2))
        now[0] += 5
        self.assertFalse(t.enter_act(2))
        t.pause()
        now[0] += 1000
        self.assertEqual(t.elapsed, 65)
        again = guide_panel.RunTimer(t.to_dict(), clock=lambda: now[0])
        self.assertEqual((again.elapsed, again.splits, again.running),
                         (65, {1: 0, 2: 60}, False))
        self.assertEqual(guide_panel.RunTimer({"elapsed": "junk"}).elapsed, 0)


class PanelTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.geometry("420x640")
        self.addCleanup(self.root.destroy)

    def make(self, **settings):
        ctx = Ctx(self.root, **settings)
        panel = guide_panel.GuidePanel(self.root, ctx, find_log=lambda: None)
        panel.pack(fill="both", expand=True)
        self.addCleanup(panel.close)
        self.root.update()
        return panel, ctx

    def test_zone_highlight_never_ticks(self):
        panel, ctx = self.make()
        panel.handle_events([AreaEvent("G2_4_1", 21, True)])
        self.assertEqual((panel.zone.name, panel.view), ("Keth", 2))
        self.assertEqual(panel._rows["G2_4_1"]["bg"], guide_panel.theme.ACCENT)
        self.assertEqual(panel.done, set())
        self.assertNotIn("guide_done", ctx.config)

    def test_tick_saves_and_restores(self):
        panel, ctx = self.make()
        panel._rows["a1_beira"].invoke()
        self.assertEqual(ctx.config["guide_done"], ["a1_beira"])
        self.assertTrue(panel._progress["text"].startswith("1 of "))
        again, _ = self.make(guide_done=ctx.config["guide_done"])
        self.assertTrue(again._rows["a1_beira"].var.get())

    def test_missed_view_and_new_character(self):
        panel, _ = self.make()
        panel.show("missed")
        panel.handle_events([AreaEvent("G1_11", 10, True)])
        self.assertIn("a1_beira", panel._rows)
        self.assertNotIn("a1_una_lute", panel._rows)
        panel.handle_events([AreaEvent("G1_1", 1, True)])
        self.assertNotIn("a1_beira", panel._rows)

    def test_switching_view_goes_to_the_top(self):
        panel, _ = self.make()
        self.root.deiconify()
        self.root.update()
        panel.handle_events([AreaEvent("G3_4", 35, True)])
        self.root.update()
        self.assertGreater(panel._canvas.canvasy(0), 0)
        panel.show("missed")
        self.root.update()
        self.assertEqual(panel._canvas.canvasy(0), 0)

    def test_reset_asks_first(self):
        panel, ctx = self.make(guide_done=["a1_beira"])
        with mock.patch.object(guide_panel.messagebox, "askyesno", return_value=False):
            panel.reset_rewards()
            self.assertEqual(panel.done, {"a1_beira"})
        with mock.patch.object(guide_panel.messagebox, "askyesno", return_value=True):
            panel.reset_rewards()
        self.assertEqual(ctx.config["guide_done"], [])

    def test_splits_only_from_live_events(self):
        panel, ctx = self.make()
        panel.toggle_timer()
        panel.handle_events([AreaEvent("G1_1", 1, False)])
        self.assertEqual(panel.timer.splits, {})
        panel.handle_events([AreaEvent("G2_1", 16, True)])
        self.assertEqual(list(panel.timer.splits), [2])
        panel.close()
        self.assertEqual(list(ctx.config["timer"]["splits"]), ["2"])

    def test_every_view_renders_narrow(self):
        panel, _ = self.make()
        self.root.deiconify()
        for size in ("420x640", "300x400", "800x700"):
            self.root.geometry(size)
            for view in (1, 2, 3, 4, 5, 6, "missed"):
                panel.show(view)
                self.root.update()
                self.assertLessEqual(panel._list.winfo_reqwidth(),
                                     panel._canvas.winfo_width() + 1, (size, view))


if __name__ == "__main__":
    unittest.main()
