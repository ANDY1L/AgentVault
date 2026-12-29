"""Notes from the phone, with a made-up home folder in place of iCloud Drive."""
import os
import time
import unittest
from unittest import mock

import test_review_fixes
from test_review_fixes import av, web_ui


class PhoneNotes(unittest.TestCase):
    setUp0, settings, collect = (getattr(test_review_fixes.ReviewFixes, x) for x in ["setUp", "settings", "collect"])

    def setUp(self):
        self.setUp0()
        self.drive = self.base / "cloud"
        self.drive.mkdir()
        folders = [self.drive / av.PHONE, self.drive / "shortcuts"]
        for module in {av, web_ui.av}:
            p = mock.patch.object(module, "phone_folders", lambda: folders)
            p.start()
            self.addCleanup(p.stop)
        self.folder = folders[0]

    def send(self, name, data, age=60, folder=None):
        p = (folder or self.folder) / name
        p.write_bytes(data if isinstance(data, bytes) else data.encode())
        os.utime(p, (time.time() - age,) * 2)
        return p

    def texts(self):
        return [t["text"] for t in av.own_words()["thoughts"]]

    def test_off_until_turned_on(self):
        self.folder.mkdir()
        self.send("a.txt", "too early")
        self.collect()
        self.assertEqual(self.texts(), [])
        av.set_phone_notes(True)
        self.collect()
        self.assertEqual(self.texts(), ["too early"])
        av.set_phone_notes(False)
        self.send("b.txt", "after")
        self.collect()
        self.assertEqual(len(self.texts()), 1)

    def test_notes_become_thoughts_once(self):
        av.set_phone_notes(True)
        self.send("old.txt", "first idea", age=500)
        self.send("new.txt", "﻿第二个想法\r\n第二行".encode())
        self.send("empty.txt", " ")
        fresh = self.send("fresh.txt", "still writing", age=0)
        self.collect()
        self.assertEqual(self.texts(), ["第二个想法\n第二行", "first idea"])
        self.assertTrue(fresh.exists())
        self.assertEqual(len(list((self.folder / "Saved").iterdir())), 3)
        self.assertIn("first idea", (self.vault / av.MINE).with_suffix(".md").read_text())
        self.assertEqual(web_ui.phone()["count"], 2)
        # A thought deleted on the page does not come back when the same file is seen again.
        note = web_ui.mine()["thoughts"][0]
        web_ui.change({"do": "remove", "id": note["id"]})
        self.collect()
        self.assertEqual(self.texts(), ["first idea"])

    def test_an_interruption_before_moving_does_not_add_it_twice(self):
        av.set_phone_notes(True)
        p = self.send("a.txt", "only once")
        st = p.lstat()
        av.take_phone_note(p, st)
        again = self.send("a.txt", "only once")
        os.utime(again, ns=(st.st_mtime_ns, st.st_mtime_ns))
        av.take_phone_note(again, again.lstat())
        self.assertEqual(self.texts(), ["only once"])

    def test_what_cannot_be_saved_is_kept_and_mentioned(self):
        av.set_phone_notes(True)
        self.send("photo.jpg", b"\xff\xd8")
        self.send("key.txt", "ghp_" + "a" * 36)
        self.send("binary.txt", b"\xff\x00\x81\x82")
        self.collect()
        self.assertEqual(self.texts(), [])
        self.assertEqual(len(list((self.folder / "Not saved").iterdir())), 3)
        self.assertIn("3 files", web_ui.waiting()["problems"][-1])

    def test_a_file_that_is_only_in_the_cloud_is_asked_for_not_waited_for(self):
        av.set_phone_notes(True)
        self.send(".a.txt.icloud", "x")
        with mock.patch.object(av.subprocess, "run") as ran:
            self.assertEqual(av.receive_phone_notes(), [])
        self.assertIn("download", ran.call_args.args[0])
        self.assertEqual(self.texts(), [])

    def test_no_access_is_reported_and_nothing_else_stops(self):
        av.set_phone_notes(True)
        self.folder.chmod(0)
        self.addCleanup(self.folder.chmod, 0o700)
        r = self.collect()
        self.assertIn("phone", " ".join(r["errors"]))


if __name__ == "__main__":
    unittest.main()
