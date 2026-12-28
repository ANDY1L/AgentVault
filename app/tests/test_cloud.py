"""Noticing ChatGPT chats that exist only in the cloud. All chats here are made up."""
import contextlib
import sqlite3
import sys
import time
import unittest
from unittest import mock

import test_import
from test_import import av, chat

sys.path.insert(0, str(test_import.APP))
import web_ui


class Cloud(unittest.TestCase):
    export = test_import.Import.export

    def setUp(self):
        test_import.Import.setUp(self)
        self.codex = self.base / "codex"
        (self.codex / "sessions").mkdir(parents=True)
        (self.codex / "sqlite").mkdir()
        self.settings(True)

    def settings(self, enabled):
        av.write_json(self.vault / "config/config.json", {"language": "en", "min_free_bytes": 1, "sources": [{"tool": "codex", "root": str(self.codex), "enabled": enabled}]})

    def listing(self, *rows):
        with contextlib.closing(sqlite3.connect(self.codex / "sqlite/codex.db")) as c, c:
            c.execute("DROP TABLE IF EXISTS local_thread_catalog")
            c.execute("CREATE TABLE local_thread_catalog (thread_id TEXT, display_title TEXT, source_updated_at REAL, source_kind TEXT, missing_candidate INTEGER)")
            c.executemany("INSERT INTO local_thread_catalog VALUES (?,?,?,?,?)", rows)

    def collect(self):
        av.collect(auto_backup=False)
        return av.read_json(self.vault / "index/status.json")["cloud_only"], (self.vault / "STATUS.md").read_text(), (self.vault / av.N("home")).read_text()

    def test_only_cloud_chats_are_counted_and_named(self):
        now = time.time()
        self.listing(("new", "Uber\n<b>goals</b>", now, "chatgpt", 0), ("old", "Long ago", now - 30 * 86400, "chatgpt", 0),
                     ("here", "On this computer", now, "vscode", 0), ("gone", "Deleted chat", now, "chatgpt", 1))
        cloud, status, home = self.collect()
        self.assertEqual((cloud["total"], cloud["recent"], cloud["continued"]), (2, 1, 0))
        self.assertIn("2 ChatGPT catalogue entries need checking", status)
        self.assertIn("· Uber <b>goals</b>\n", status)
        self.assertLess(status.index("Uber"), status.index("Long ago"))
        self.assertNotIn("On this computer", status)
        self.assertNotIn("Deleted chat", status)
        self.assertIn("2 ChatGPT catalogue entries need checking", home)
        self.assertIn("## Errors this time\n\nNone.", status)
        self.addCleanup(setattr, web_ui.av, "VAULT", web_ui.av.VAULT)
        web_ui.av.VAULT = self.vault
        self.assertIn("2 ChatGPT catalogue entries need checking", web_ui.overview()["cloud"])

    def test_a_new_cloud_chat_is_noticed_when_nothing_else_changed(self):
        self.listing(("one", "First", time.time(), "chatgpt", 0))
        self.collect()
        self.listing(("one", "First", time.time(), "chatgpt", 0), ("two", "Second", time.time(), "chatgpt", 0))
        # Pretend the list itself was not collected, as between two daily database copies.
        with mock.patch.object(av, "database_not_due", return_value=True):
            r = av.collect(auto_backup=False)
        self.assertEqual(r["result"], "Nothing new")
        self.assertIn("Second", (self.vault / "STATUS.md").read_text())

    def test_importing_a_chat_ends_the_reminder_until_it_goes_on(self):
        self.listing(("c1", "Buying a car", 1700000100.4, "chatgpt", 0))
        self.assertEqual(self.collect()[0]["total"], 1)
        av.import_chats([self.export([chat("c1", updated=1700000100)])])
        cloud, status, home = self.collect()
        self.assertEqual(cloud["total"], 0)
        self.assertNotIn("need checking against imports", status)
        self.assertNotIn("need checking against imports", home)
        self.listing(("c1", "Buying a car", 1700009000, "chatgpt", 0))
        cloud, status, _ = self.collect()
        self.assertEqual((cloud["total"], cloud["continued"]), (1, 1))
        self.assertIn("have changed since", status)

    def test_nothing_is_said_without_the_app_or_with_the_source_off(self):
        self.assertNotIn("need checking against imports", self.collect()[1])
        self.listing(("one", "First", time.time(), "chatgpt", 0))
        self.settings(False)
        self.assertNotIn("need checking against imports", self.collect()[1])

    def test_a_changed_or_damaged_list_is_reported_and_does_not_stop_collection(self):
        for make in [lambda p: p.write_bytes(b"not a database" * 100), lambda p: (p.unlink(), sqlite3.connect(p).close())]:
            path = self.codex / "sqlite/codex.db"
            make(path)
            with mock.patch.object(av, "database_not_due", return_value=True):
                r = av.collect(auto_backup=False)
            self.assertEqual(r["errors"], [])
            self.assertIn("Could not check whether", (self.vault / "STATUS.md").read_text())

    def test_missing_titles_and_times_and_keys_in_titles(self):
        self.listing(("a", None, None, "chatgpt", 0), ("b", "sk-abcdefghijklmnopqrstuvwxyz0123456789", time.time(), "chatgpt", 0))
        cloud, status, _ = self.collect()
        self.assertEqual(cloud["total"], 2)
        self.assertIn("Untitled", status)
        self.assertNotIn("sk-abcdefghijklmnopqrstuvwxyz0123456789", status)


if __name__ == "__main__":
    unittest.main()
