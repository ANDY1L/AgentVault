"""What must be refused or reported when imports, desktop sync and backups are given bad data. All chats here are made up."""
import contextlib
import gzip
import json
import sqlite3
import sys
import time
import unittest
from unittest import mock

import test_import
from test_import import av, chat

sys.path.insert(0, str(test_import.APP))
import cloud_sync as sync


def thread(texts=("first question", "first answer"), cid="t1", kind="chatgpt", updated=1700000300, **page):
    """What the desktop app returns for one page of a chat, two messages to a turn."""
    turns = [{"id": f"turn{i}", "startedAt": 1700000000 + i * 60, "completedAt": 1700000030 + i * 60, "items": [
        {"type": "userMessage", "id": "u", "content": [{"type": "text", "text": texts[i]}]}, {"type": "agentMessage", "id": "a", "text": texts[i + 1]}]} for i in range(0, len(texts), 2)]
    return {"thread": {"id": cid, "title": "trip", "kind": kind, "updatedAt": updated}, "turns": turns, "page": page}


class Safeguards(unittest.TestCase):
    export = test_import.Import.export
    zip = test_import.Import.zip

    def setUp(self):
        test_import.Import.setUp(self)
        self.addCleanup(setattr, sync.av, "VAULT", sync.av.VAULT)
        sync.av.VAULT = self.vault  # cloud_sync loads a copy of the program of its own

    def saved(self):
        return av.read_json(self.vault / "raw/catalogue.json", {})

    # Visible text of a chat

    def test_a_chat_with_pages_still_to_come_is_not_saved(self):
        for more in [{"hasMore": True}, {"nextCursor": "x"}, {"nextItemCursor": "x"}]:
            with self.assertRaisesRegex(ValueError, "remaining thread pages"):
                av.import_thread(thread(**more))
        self.assertEqual(self.saved(), {})

    def test_pages_of_two_chats_are_not_mixed(self):
        for other in [thread(cid="t2"), thread(kind="codex")]:
            with self.assertRaisesRegex(ValueError, "one thread at a time"):
                av.import_thread([thread(), other])
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            av.import_thread(thread(kind="email"))
        self.assertEqual(self.saved(), {})

    def test_an_older_or_shorter_snapshot_does_not_replace_a_better_one(self):
        av.import_thread(thread(("one", "two", "three", "four")))
        before = self.saved()
        for worse in [thread(("one", "two", "three", "four"), updated=1700000200), thread(("one", "two"), updated=1700000900)]:
            with self.assertRaisesRegex(ValueError, "newer or longer"):
                av.import_thread(worse)
        self.assertEqual(self.saved(), before)
        self.assertTrue(av.search("four"))

    # Official exports

    def test_exports_of_two_accounts_are_not_one_batch(self):
        one, two = [self.zip(f"export-part-{i}.zip", **{f"conversations-00{i}__json": [chat(f"c{i}")], "user__json": {"id": f"user-{i}"}}) for i in range(2)]
        with self.assertRaisesRegex(ValueError, "one account"):
            av.import_chats([one, two])
        self.assertEqual(self.saved(), {})

    def test_every_missing_part_is_reported(self):
        _, problems = av.inspect_exports([self.zip("x.zip", **{"conversations-000__json": [chat()], "conversations-004__json": [chat("two")]})], {})
        self.assertIn("Missing parts 1 through 3", problems)

    def test_an_unfinished_download_is_named_as_such(self):
        path = self.export([chat()], name="export.zip.download")
        with self.assertRaisesRegex(ValueError, "Download unfinished"):
            av.import_chats([path])

    def test_a_chat_file_with_something_after_the_list_or_from_claude_is_refused(self):
        for text, error in [(json.dumps([chat()]) + "[]", "extra content"), (json.dumps([{"uuid": "x", "chat_messages": []}]), "Claude export")]:
            with self.assertRaisesRegex(ValueError, error):
                av.import_chats([self.zip("bad.zip", conversations__json=text)])
        self.assertEqual(self.saved(), {})

    # Desktop sync

    def begin(self, *listing):
        folder = self.vault / ".tmp" / sync.begin()["run"]
        av.write_json(folder / "list.json", listing)
        return folder

    def test_one_run_takes_only_so_many_chats_the_newest_first(self):
        now = time.time()
        plan = sync.plan(self.begin(*([f"c{i}", now - i] for i in range(20))))
        self.assertEqual((plan["ids"], plan["waiting"]), ([f"c{i}" for i in range(16)], 20))

    def test_an_answer_about_another_chat_is_not_saved(self):
        now = time.time()
        folder = self.begin(["mine", now])
        sync.plan(folder)
        av.write_json(folder / "0.json", [thread(cid="other", updated=now)])
        self.assertEqual((sync.finish(folder)["saved"], self.saved()), (0, {}))

    def test_only_a_run_that_was_begun_here_is_accepted(self):
        folder = self.begin()
        link = folder.with_name("a" * 32)
        link.symlink_to(folder)
        for run, error in [("../" + folder.name, "Invalid run"), (link.name, "Unknown run"), ("b" * 32, "Unknown run")]:
            with mock.patch.object(sys, "argv", ["cloud_sync.py", "plan", run]), self.assertRaisesRegex(ValueError, error):
                sync.main()

    # Backups

    def test_a_catalogue_that_disagrees_with_its_files_is_not_backed_up(self):
        av.import_chats([self.export([chat()])])
        path = self.vault / "raw/catalogue.json"
        good = path.read_bytes()
        for change, error in [({"size": 1}, "disagree"), ({"revision": "raw/revisions/none.json"}, "Missing revision")]:
            rows = json.loads(good)
            next(iter(rows.values())).update(change)
            av.write_json(path, rows)
            with self.assertRaisesRegex(ValueError, error):
                av.backup(self.base / "ext")
        self.assertFalse((self.base / "ext/LATEST").exists())

    def test_a_damaged_block_is_not_restored(self):
        av.import_chats([self.export([chat()])])
        ext = self.base / "ext"
        av.backup(ext)
        with contextlib.closing(sqlite3.connect(ext / "object-store.sqlite")) as db, db:
            db.execute("UPDATE objects SET data=? WHERE namespace='raw'", (gzip.compress(b"something else"),))
        with mock.patch.object(av.PackedObjects, "get", lambda self, key: gzip.compress(b"something else")), self.assertRaisesRegex(ValueError, "Damaged raw object"):
            av.restore_backup(ext, self.base / "restored")
        self.assertFalse((self.base / "restored/RESTORED.json").exists())

    def test_the_backup_command_stops_when_chats_could_not_be_collected(self):
        cfg = av.config()
        cfg["sources"][0]["root"] = str(self.base / "gone")
        av.write_json(self.vault / "config/config.json", cfg)
        with mock.patch.object(sys, "argv", ["agentvault.py", "backup", "--destination", str(self.base / "ext")]):
            self.assertNotEqual(av.main(), 0)
        self.assertFalse((self.base / "ext/LATEST").exists())


if __name__ == "__main__":
    unittest.main()
