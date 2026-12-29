"""Gaps found in the review of 2026-12-28. All chats, pages and names here are made up."""
import contextlib
import io
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

import test_robustness

APP = test_robustness.APP
sys.path.insert(0, str(APP))
import cloud_sync
import knowledge_mcp
import web_ui

av = web_ui.av
NOTE = "---\nTopic: {}\nTitle: {}\nSource: ChatGPT\n---\n\n{}\n"
BODY = "## Current state\n\n{}\n\n## Next steps\n\n- none yet\n"


class ReviewFixes(unittest.TestCase):
    say = test_robustness.Robustness.say

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.vault = self.base / "vault"
        for module in {av, cloud_sync.av, knowledge_mcp.av, web_ui.profile.av}:
            self.addCleanup(setattr, module, "VAULT", module.VAULT)
            module.VAULT = self.vault
        for p in [self.vault / "config", self.vault / "index", self.vault / ".tmp", self.base / "claude/projects/p"]:
            p.mkdir(parents=True)
        self.settings()

    def settings(self, *more, **extra):
        av.write_json(self.vault / "config/config.json", {"language": "en", "min_free_bytes": 1, "sources": [{"tool": "claude-code", "root": str(self.base / "claude")}, *more], **extra})

    def collect(self, **options):
        return av.collect(auto_backup=False, **options)

    def main(self, *args):
        with mock.patch.object(sys, "argv", ["agentvault.py", *args]), contextlib.redirect_stdout(None), mock.patch.object(sys, "stderr", new_callable=io.StringIO) as err:
            return av.main(), err.getvalue()

    # Private topics

    def page(self, name, state, version=0, aliases=""):
        head = f"Topic: {name}\nIn one line: x\n" + f"Aliases: {aliases}\n" + "---\n\n"
        return av.save_topic(head + BODY.format(state), "test", version)["message"]

    def test_rewriting_a_private_page_does_not_open_its_summaries(self):
        self.settings(shared_copy_folder=str(self.base / "shared"))
        av.save_note(NOTE.format("Knee", "First visit", "KNEE-TEXT"))
        bill = Path(av.save_note(NOTE.format("Bills", "Invoice", "BILL-TEXT"))["path"]).name
        av.save_note(NOTE.format("Garden", "Tomatoes", "GARDEN-TEXT"))
        self.page("Clinic", f"- see summaries/{bill}", aliases="Knee")
        av.keep_private("Clinic")
        message = self.page("Clinic", "- nothing cited here", version=1, aliases="Doctor")
        _, notes = av.outside(av.load_topics(), av.load_notes())
        self.assertEqual([n["topic"] for n in notes], ["Garden"])
        av.share_copies()
        copies = "\n".join(p.read_text() for p in (self.base / "shared").rglob("*.md"))
        self.assertIn("GARDEN-TEXT", copies)
        for text in ["KNEE-TEXT", "BILL-TEXT"]:
            self.assertNotIn(text, copies)
            self.assertNotIn(text, str(knowledge_mcp.documents()))
        self.assertIn("Knee", message)
        self.assertIn("Bills", message)
        av.keep_private("Bills", undo=True)
        self.assertIn("Bills", [n["topic"] for n in av.outside(av.load_topics(), av.load_notes())[1]])

    def test_the_private_list_is_written_before_the_page(self):
        av.save_note(NOTE.format("Knee", "First visit", "KNEE-TEXT"))
        self.page("Clinic", "- a", aliases="Knee")
        av.keep_private("Clinic")
        real = av.atomic

        def crash(path, data):
            if "clinic" in Path(path).name.casefold() and "history" not in str(path):
                raise OSError("power cut")
            return real(path, data)

        with mock.patch.object(av, "atomic", crash), self.assertRaises(OSError):
            self.page("Clinic", "- a", version=1, aliases="Doctor")
        self.assertIn("Knee", av.private_names())

    def test_ordinary_saves_leave_the_private_list_alone(self):
        av.save_note(NOTE.format("Knee", "First visit", "KNEE-TEXT"))
        self.page("Clinic", "- a", aliases="Knee")
        self.page("Clinic", "- b", version=1, aliases="Doctor")
        self.assertFalse((self.vault / av.PRIVATE).exists())
        av.keep_private("Clinic")
        self.page("Clinic", "- c", version=2, aliases="Doctor")
        self.assertEqual(av.private_names(), ["Clinic"])

    # Speed and waiting

    def test_dating_summaries_does_not_hold_up_a_save(self):
        started, go = threading.Event(), threading.Event()
        real, main = av.date_notes, threading.current_thread()

        def slow(notes):
            if threading.current_thread() is main:
                return real(notes)
            started.set()
            go.wait(20)
            return real(notes)

        with mock.patch.object(av, "date_notes", slow):
            background = threading.Thread(target=av.generate_notes_index)
            background.start()
            try:
                self.assertTrue(started.wait(10))
                saver = threading.Timer(5, go.set)  # frees a save that does have to wait, so that a failure ends
                saver.start()
                av.save_note(NOTE.format("Garden", "Tomatoes", "text"))
                self.assertFalse(go.is_set(), "the save waited for the background work")
                saver.cancel()
            finally:
                go.set()
                background.join(20)
        self.assertIn("Tomatoes", (self.vault / av.N("notes") / av.N("index")).read_text())

    def test_dates_are_looked_up_through_an_index(self):
        self.say("a", "hello")
        self.collect()
        with contextlib.closing(sqlite3.connect(self.vault / "index/search.sqlite")) as c:
            plan = str(c.execute("EXPLAIN QUERY PLAN SELECT m.body FROM messages m JOIN sessions s ON s.id=m.session_id WHERE m.role IN ('assistant','tool') AND m.timestamp<>'' AND s.tool IN ('chatgpt') AND m.timestamp>=? AND m.timestamp<=? ORDER BY m.timestamp", ("", "3")).fetchall())
        self.assertIn("msg_time", plan)

    # A collection that breaks off

    def test_a_damaged_index_is_reported_and_can_be_rebuilt(self):
        self.say("a", "findable words")
        self.collect()
        before = av.read_json(self.vault / "index/status.json")["finished_at"]
        index = self.vault / "index/search.sqlite"
        for p in index.parent.glob("search.sqlite-*"):
            p.unlink()
        index.write_bytes(b"garbage" * 1000)
        code, said = self.main("collect", "--no-external")
        self.assertEqual(code, 1)
        self.assertIn("--rebuild", said)
        status = av.read_json(self.vault / "index/status.json")
        self.assertEqual(status["finished_at"], before)
        self.assertIn("--rebuild", web_ui.warning(status))
        self.assertIn("--rebuild", av.stale_note())
        self.assertIn("--rebuild", (self.vault / "STATUS.md").read_text())
        self.assertEqual(self.main("collect", "--rebuild", "--no-external")[0], 0)
        self.assertTrue((index.parent / "search.sqlite.damaged").exists())
        self.assertTrue(av.search("findable"))
        self.assertEqual(av.stale_note(), "")

    def test_a_healthy_index_is_not_set_aside_and_a_busy_one_is_not_called_damaged(self):
        self.say("a", "hello")
        self.collect()
        self.collect(rebuild=True)
        self.assertEqual(list((self.vault / "index").glob("*.damaged")), [])
        self.assertFalse(av.damaged(sqlite3.OperationalError("database is locked")))

    def test_waiting_for_another_collection_is_not_recorded_as_a_problem(self):
        self.say("a", "hello")
        self.collect()
        with mock.patch.object(av, "lock", side_effect=RuntimeError("Another collection is running")):
            self.assertEqual(self.main("collect", "--no-external")[0], 1)
        self.assertEqual(av.stale_note(), "")

    # The list of archived chats

    def test_a_missing_catalogue_stops_the_collection(self):
        self.say("gone", "only here")
        self.collect()
        (self.base / "claude/projects/p/gone.jsonl").unlink()
        self.say("b", "other")
        catalogue = self.vault / "raw/catalogue.json"
        kept = catalogue.read_bytes()
        catalogue.unlink()
        with self.assertRaisesRegex(ValueError, "catalogue.json"):
            self.collect()
        self.assertFalse(catalogue.exists())
        catalogue.write_bytes(kept)
        self.collect()
        self.assertTrue(av.search("only here"))
        self.assertTrue(av.search("other"))

    def test_the_list_is_made_again_when_the_index_is_gone_too(self):
        self.say("gone", "only here")
        self.collect()
        (self.base / "claude/projects/p/gone.jsonl").unlink()
        self.say("b", "other")
        for p in [self.vault / "raw/catalogue.json", *(self.vault / "index").glob("search.sqlite*")]:
            p.unlink()
        self.collect()
        self.assertTrue(av.search("only here"))
        self.assertTrue(av.search("other"))

    def test_an_interrupted_first_run_can_be_repeated(self):
        self.say("a", "hello")
        with mock.patch.object(av, "db", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.collect()
        (self.vault / "raw/catalogue.json").unlink()  # as if it broke off even earlier
        self.assertTrue(any((self.vault / "raw/revisions").rglob("*.json")))
        self.collect()
        self.assertTrue(av.search("hello"))

    # Chats fetched from the cloud

    def thread(self, text="cloud words"):
        return {"thread": {"id": "one", "kind": "chatgpt", "updatedAt": 1700000300, "title": "t"}, "page": {"hasMore": False},
                "turns": [{"id": "a", "startedAt": 1700000000, "items": [{"id": "b", "type": "agentMessage", "text": text}]}]}

    def test_trouble_elsewhere_does_not_fail_a_saved_cloud_chat(self):
        self.settings({"tool": "codex", "root": str(self.base / "missing")})
        result = av.import_thread([self.thread()])
        self.assertTrue(result["other_problems"])
        self.assertTrue(av.search("cloud words"))
        folder = self.vault / ".tmp" / cloud_sync.begin()["run"]
        av.write_json(folder / "start.json", {"since": 0})
        av.write_json(folder / "list.json", [["one", 1700000400]])
        cloud_sync.plan(folder)
        newer = self.thread("newer words")
        newer["thread"]["updatedAt"] = 1700000400
        av.write_json(folder / "0.json", [newer])
        with mock.patch.object(sys, "argv", ["cloud_sync.py", "finish", folder.name]):
            done = cloud_sync.main()
        self.assertEqual((done["saved"], done["failed"], done["other_problems"]), (1, 0, 1))
        self.assertFalse(folder.exists())
        self.assertEqual(av.read_json(self.vault / "index/cloud-sync.json")["saved"], 1)
        self.assertTrue(av.search("newer words"))

    def test_a_cloud_chat_that_cannot_be_searched_is_still_a_failure(self):
        with mock.patch.object(av, "parse_conversation", side_effect=ValueError("x")), self.assertRaisesRegex(RuntimeError, "cannot be searched"):
            av.import_thread([self.thread()])

    # Topic pages

    def test_a_lost_paragraph_is_reported_and_a_reworded_one_is_not(self):
        text = "The landlord promised on the phone to repair the heating before January."
        self.page("Flat", text)
        self.assertNotIn("landlord", self.page("Flat", text.replace("promised on the phone", "promised by phone"), version=1))
        self.assertNotIn("landlord", self.page("Flat", "- " + text, version=2))
        self.page("Flat", text, version=3)
        self.assertIn("landlord", self.page("Flat", "- something else entirely", version=4))

    # Finding a chat

    def test_a_cloud_snapshot_is_not_about_chatgpt(self):
        page = self.thread("mix flour and water")
        page["thread"]["title"] = "Bread"
        av.import_thread([page])
        with contextlib.closing(av.reading()) as conn:
            row = conn.execute("SELECT * FROM sessions").fetchone()
        self.assertEqual(av.folder_of(row), "")
        self.assertNotIn("Folder: ChatGPT", av.resume("Bread", None))

    # Git

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_only_program_files_can_be_committed(self):
        root = self.base / "repo"
        root.mkdir()
        shutil.copy(APP.parent / ".gitignore", root)
        subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
        ignored = lambda x: subprocess.run(["git", "-C", str(root), "check-ignore", "-q", x]).returncode == 0
        for x in ["app/.env", "app/notes.md", "app/tests/x.json", "app/prompts/mine.md", "launchers/foo.txt", "summaries/a.md", "config/config.json", "raw/x", "knowledge/topics/a.md"]:
            self.assertTrue(ignored(x), x)
        program = [p.relative_to(APP.parent).as_posix() for folder in ["app", "launchers"] for p in (APP.parent / folder).rglob("*") if p.suffix in {".py", ".js", ".html", ".sh", ".command"}]
        for x in [*program, "app/prompts/summary.zh.md", "README.md", "config/config.example.json"]:
            self.assertFalse(ignored(x), x)


if __name__ == "__main__":
    unittest.main()
