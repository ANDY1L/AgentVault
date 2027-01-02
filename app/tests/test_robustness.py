"""Failures found in review: each test is one way real data or a real computer once broke something."""
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import plistlib
import shlex
import sqlite3
import tempfile
import unittest
from unittest import mock

APP = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("agentvault", APP / "agentvault.py")
av = importlib.util.module_from_spec(spec)
spec.loader.exec_module(av)
KEY = "sk-ant-api03-" + "A" * 50
PAGE = "Topic: {}\nIn one line: x\n---\n\n## Current state\n\n- a\n\n## Next steps\n\n- b\n"


class Robustness(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.use(self.base / "vault")

    def use(self, vault):
        self.vault = av.VAULT = vault
        for p in [vault / "config", vault / "index", vault / ".tmp", self.base / "claude/projects/p"]:
            p.mkdir(parents=True, exist_ok=True)
        av.write_json(vault / "config/config.json", {"language": "en", "min_free_bytes": 1, "sources": [{"tool": "claude-code", "root": str(self.base / "claude")}]})

    def say(self, name, *messages, role="user"):
        path = self.base / "claude/projects/p" / (name + ".jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            for m in messages:
                f.write(json.dumps({"type": role, "sessionId": Path(name).name, "cwd": "/p", "timestamp": "2026-01-01T00:00:00Z", "message": {"role": role, "content": m}}) + "\n")

    def collect(self, **options):
        return av.collect(auto_backup=False, **options)

    # Killed runs

    def test_the_next_run_removes_what_a_killed_run_left_behind(self):
        tmp = self.vault / ".tmp"
        with tempfile.TemporaryDirectory(dir=tmp) as real:
            left = Path(real).name
        (tmp / left).mkdir()
        (tmp / left / "snapshot.sqlite").write_bytes(b"x" * 100)
        # A cloud sync run waits between its steps without the lock, and lock files are in use.
        keep = [tmp / ("a" * 32), tmp / "tmp-by-hand"]
        for p in keep:
            p.mkdir()
        (tmp / "notes.lock").touch()
        self.collect()
        self.assertFalse((tmp / left).exists())
        self.assertTrue(all(p.exists() for p in [*keep, tmp / "notes.lock"]))

    def test_the_knowledge_pages_do_not_scan_every_entry_for_each_project(self):
        self.say("a", "hello")
        self.collect()
        conn = av.db()
        self.addCleanup(conn.close)
        plan = " ".join(row[-1] for row in conn.execute("EXPLAIN QUERY PLAN SELECT c.*,s.transcript,s.tool FROM candidates c JOIN sessions s ON c.session_id=s.id WHERE s.project=? AND ifnull(s.hidden,'')='' ORDER BY c.timestamp DESC,c.seq DESC", ("/p",)))
        self.assertIn("session_project", plan)
        self.assertIn("candidate_session", plan)

    # Backup

    def test_stray_files_among_the_objects_do_not_spoil_a_backup(self):
        self.say("a", "hello")
        self.collect()
        external = self.base / "external"
        strays = [self.vault / "raw/objects/.DS_Store", self.vault / "raw/objects/ab" / ("a" * 64 + ".gz.tmp-" + "0" * 32)]
        for size in [10, 20]:
            for p in strays:
                p.parent.mkdir(exist_ok=True)
                p.write_bytes(b"x" * size)
            av.backup(external)
            self.assertEqual(av.verify(external)["result"], "ok")
        # A snapshot written by an earlier version lists them.
        snapshot = external / "snapshots" / ((external / "LATEST").read_text().strip() + ".json")
        manifest = av.read_json(snapshot)
        manifest["raw_objects"].append(".DS_Store")
        av.write_json(snapshot, manifest)
        self.assertEqual(av.verify(external)["result"], "ok")
        av.restore_backup(external, self.base / "restored")
        self.assertTrue((self.base / "restored/raw/catalogue.json").exists())
        self.assertFalse((self.base / "restored/RESTORE-IN-PROGRESS").exists())

    def test_an_empty_backup_path_is_not_a_check_of_this_computer(self):
        with self.assertRaises(ValueError):
            av.verify("")

    def test_nothing_new_stays_quick_with_external_backup_on(self):
        self.say("a", "hello")
        av.write_json(self.vault / "config/config.json", {**av.config(), "external_backup": {"enabled": True, "destination": str(self.base / "external")}})
        av.collect()
        self.assertEqual(av.collect()["result"], "Nothing new")
        last = av.read_json(self.vault / "index/external-backup.json")
        av.write_json(self.vault / "index/external-backup.json", {**last, "quarter": "2000-Q1"})
        self.assertEqual(av.collect()["external_backup"]["quarter"], av.period())

    # Collection

    def test_half_an_emoji_does_not_keep_a_chat_out(self):
        self.say("a", "cut \ud83d here", [{"type": "tool_use", "input": {"x": "\ud83d"}}], [{"type": "image", "path": "/none/\ud83d.png"}], "zebra 😀")
        self.assertFalse(self.collect()["errors"])
        self.assertIn("😀", av.search("zebra")[0]["excerpt"])

    def test_a_run_that_stops_anywhere_is_finished_by_the_next(self):
        for i, step in enumerate(["parse_conversation", "mark_copies", "generate_knowledge", "generate_start"]):
            self.say(f"chat{i}", f"giraffe{i}")
            with mock.patch.object(av, step, side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                self.collect()
            self.collect()
            self.assertEqual(len(av.search(f"giraffe{i}")), 1, step)
            self.assertIn(f"giraffe{i}", (self.vault / "START-HERE.md").read_text(), step)
            self.assertEqual(self.collect()["result"], "Nothing new", step)

    @unittest.skipIf(os.geteuid() == 0, "root may read everything")
    def test_an_attachment_in_a_closed_folder_is_listed_as_missing(self):
        closed = self.base / "closed"
        closed.mkdir()
        (closed / "a.png").write_bytes(b"x")
        self.say("a", [{"type": "image", "path": str(closed / "a.png")}, {"type": "text", "text": "look"}])
        closed.chmod(0)
        self.addCleanup(closed.chmod, 0o700)
        self.assertFalse(self.collect()["errors"])
        self.assertEqual([x["path"] for x in av.read_json(self.vault / "assets/REFERENCES.json")["missing"]], [str(closed / "a.png")])

    def test_a_file_only_named_like_a_database_is_kept(self):
        fake = self.base / "claude/downloads/x.db"
        fake.parent.mkdir()
        fake.write_bytes(b"not a database" * 100)
        self.assertFalse(self.collect()["errors"])
        entry = next(x for x in av.read_json(self.vault / "raw/catalogue.json").values() if x["path"] == str(fake))
        av.restore_entry(entry, self.vault / "raw/objects", self.base / "again.db")
        self.assertEqual((self.base / "again.db").read_bytes(), fake.read_bytes())

    def test_the_index_folder_can_be_deleted(self):
        self.say("a", "hello")
        av.write_json(self.vault / "config/config.json", {**av.config(), "shared_copy_folder": str(self.base / "shared")})
        self.assertFalse(self.collect()["errors"])
        av.shutil.rmtree(self.vault / "index")
        (self.vault / "index").mkdir()
        self.assertFalse(self.collect()["errors"])
        self.assertEqual(len(av.search("hello")), 1)

    # Reading while something else writes

    def test_reading_and_saving_go_on_while_a_chat_is_indexed(self):
        self.say("a", "giraffe")
        self.collect()
        with contextlib.closing(sqlite3.connect(self.vault / "index/search.sqlite")) as writer:
            writer.execute("BEGIN EXCLUSIVE")
            self.assertEqual(len(av.search("giraffe")), 1)
            self.assertNotIn("could not", av.save_topic(PAGE.format("Trip"), "me", 0)["message"])
            writer.rollback()

    def test_saved_is_reported_even_if_the_entry_page_is_not(self):
        self.say("a", "giraffe")
        self.collect()
        with mock.patch.object(av, "generate_start", side_effect=sqlite3.OperationalError("database is locked")):
            message = av.save_topic(PAGE.format("Trip"), "me", 0)["message"]
        self.assertIn("Saved topic", message)
        self.assertIn("do not save it again", message)

    @unittest.skipIf(os.geteuid() == 0, "root may write everywhere")
    def test_an_agent_without_write_access_can_read(self):
        self.say("a", "giraffe")
        self.collect()
        index = self.vault / "index"
        index.chmod(0o500)
        self.addCleanup(index.chmod, 0o700)
        self.assertIn("giraffe", av.resume("giraffe"))

    def test_search_before_the_first_collection(self):
        self.assertEqual(av.search("x"), [])

    # Who said it

    def test_instructions_to_a_subagent_are_not_the_users_words(self):
        self.say("s", "please plan my trip")
        self.say("s/subagents/agent-x", "You must always use the banana API")
        self.collect()
        pages = {p.name: p.read_text() for p in (self.vault / "knowledge/generated/projects").glob("*/*.md")}
        self.assertNotIn("banana", pages["KNOWLEDGE.md"])
        self.assertNotIn("> You must", pages["HANDOFF.md"])
        self.assertIn("> please plan my trip", pages["HANDOFF.md"])
        self.assertEqual([r["role"] for r in av.search("banana")], ["task"])

    def test_messages_that_begin_like_code_are_the_users(self):
        for said in ["<div> does not center, why?", "<my-card> is empty", "# AGENTS.md is too long, shorten it"]:
            self.assertEqual(av.typed(said), said)
        for added in ["<environment_context>\n<cwd>/p</cwd>\n</environment_context>", "# AGENTS.md instructions for /p\n\n<INSTRUCTIONS>x</INSTRUCTIONS>", "<user_instructions>x</user_instructions>", "<system-reminder>cut off", "<bash-input>ls</bash-input>", "Caveat: The messages below were generated by the user"]:
            self.assertEqual(av.typed(added), "", added)

    # Keys

    def test_keys_are_masked_wherever_text_leaves(self):
        body = "\n".join(["MIIE" + "b" * 60] * 3 + ["Qw=="])
        whole = f"-----BEGIN RSA PRIVATE KEY-----\n{body}\n-----END RSA PRIVATE KEY-----"
        for text in [whole, whole.replace("\n", "\\n"), whole.split("-----END")[0]]:
            hidden = av.masked("before " + text + "\nafter words")
            self.assertNotIn("bbbb", hidden)
            self.assertNotIn("Qw", hidden)
            self.assertTrue(hidden.startswith("before ") and hidden.endswith("after words"), hidden)
        self.assertIn("is the first line", av.masked("-----BEGIN PRIVATE KEY----- is the first line"))
        self.say("a", KEY + " is for giraffe", "x" * 70 + " giraffe " + KEY)
        self.collect()
        av.save_note(f"Topic: Zoo\nTitle: t\n---\n\nbody {KEY}")
        for text in [av.resume("giraffe"), (self.vault / "START-HERE.md").read_text(), av.recall_notes("Zoo")[0]]:
            self.assertNotIn("AAAAAAAA", text)

    # Finding and naming

    def test_a_short_name_inside_another_word_is_not_a_match(self):
        for name in ["Car", "Art"]:
            av.save_topic(PAGE.format(name), "me", 0)
        for query in ["career plan", "apartment lease"]:
            self.assertEqual(av.find_topics(query, av.load_topics()), [], query)
        self.assertEqual(av.find_topics("car insurance", av.load_topics())[0]["name"], "Car")
        self.assertEqual(av.closeness("我的car保险", ["Car"]), 3)
        self.assertEqual(av.closeness("北京租房计划", ["租房"]), 3)

    def test_search_ignores_case_in_every_alphabet(self):
        self.say("a", "Привет from Élan")
        self.collect()
        for query in ["привет", "ПРИВЕТ", "élan", "FROM"]:
            self.assertEqual(len(av.search(query)), 1, query)

    def test_my_notes_are_protected_however_they_are_written(self):
        av.save_topic(PAGE.format("Trip") + "\n## My Notes\n\nthe user wrote this\n", "me", 0)
        with self.assertRaises(ValueError):
            av.save_topic(PAGE.format("Trip"), "me", 1)

    def test_topics_named_like_generated_pages(self):
        for name in ["Index", "Changes"]:
            self.assertIn("## Current state", Path(av.save_topic(PAGE.format(name), "me", 0)["path"]).read_text())
        self.assertEqual({t["name"] for t in av.load_topics()}, {"Index", "Changes"})

    # Turning collection on and off

    def test_reinstalling_without_zstd(self):
        with mock.patch.object(av, "load_schedule", return_value=(Path("x"), mock.Mock(returncode=0, stderr=""))), mock.patch.object(av.shutil, "which", return_value=None):
            av.install()
            av.install()

    def test_changing_the_language_does_not_reconnect(self):
        guide = self.base / "claude/CLAUDE.md"
        done = mock.Mock(returncode=0, stderr="", stdout="")
        with mock.patch.object(av.subprocess, "run", return_value=done), mock.patch.object(av.Path, "home", return_value=self.base):
            av.install()
            av.set_language("zh")
            self.assertIn("用户的本地知识库", guide.read_text())
            av.uninstall()
            av.set_language("en")
        self.assertNotIn("AGENTVAULT", guide.read_text())

    def test_only_this_vaults_schedule_is_stopped(self):
        plist = self.base / "Library/LaunchAgents" / (av.LABEL + ".plist")
        plist.parent.mkdir(parents=True)
        for owner, stopped in [("/other/vault", False), (str(self.vault), True)]:
            plist.write_bytes(plistlib.dumps({"Label": av.LABEL, "ProgramArguments": ["python3", owner + "/app/agentvault.py", "collect"]}))
            with mock.patch.object(av.subprocess, "run") as run, mock.patch.object(av.Path, "home", return_value=self.base):
                av.uninstall()
            self.assertEqual((run.called, plist.exists()), (stopped, not stopped))

    def test_the_command_in_the_guidance_works_with_spaces(self):
        self.use(self.base / "my vault")
        av.update_guidance(av.config())
        command = (self.base / "claude/CLAUDE.md").read_text().split("first run `")[1].split(" resume")[0]
        self.assertEqual(shlex.split(command), [av.sys.executable, str(self.vault / "app/agentvault.py")])


if __name__ == "__main__":
    unittest.main()
