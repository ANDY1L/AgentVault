"""Importing ChatGPT's official data export. All chats here are made up."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import zipfile

APP = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("agentvault", APP / "agentvault.py")
av = importlib.util.module_from_spec(spec)
spec.loader.exec_module(av)


def node(key, parent, role, text, at, content=None, **message):
    return key, {"id": key, "parent": parent, "children": [], "message": role and {"id": key, "author": {"role": role}, "create_time": at, "content": content or {"content_type": "text", "parts": [text]}, "metadata": {}, "recipient": "all", **message}}


def chat(cid="c1", title="Buying a car", updated=1700000100, last="b2", extra=()):
    nodes = [node("root", None, None, "", None), node("hi", "root", "user", "hello there", 1700000000),
             node("a1", "hi", "user", "recommend a petrol car", 1700000010), node("a2", "a1", "assistant", "answer petrol", 1700000020),
             node("b1", "hi", "user", "recommend an electric car", 1700000030), node("b2", "b1", "assistant", "answer electric", 1700000040), *extra]
    return {"conversation_id": cid, "title": title, "create_time": 1700000000, "update_time": updated, "current_node": last, "mapping": dict(reversed(nodes))}


def said(key, parent, sender, text, at, **more):
    return {"uuid": key, "parent_message_uuid": parent, "sender": sender, "text": text, "content": [{"type": "text", "text": text}],
            "created_at": f"2025-03-01T10:00:{at:02d}.000000Z", "attachments": [], "files": [], **more}


def claude(cid="k1", updated="2025-03-01T10:05:00Z", extra=()):
    reply = said("a2", "q2", "assistant", "answer electric", 40, content=[
        {"type": "thinking", "thinking": "weigh the options"},
        {"type": "tool_use", "name": "web_search", "input": {"query": "cars"}},
        {"type": "text", "text": "answer electric"}])
    pasted = said("q2", "a0", "human", "recommend an electric car", 30, attachments=[{"file_name": "notes.txt", "extracted_content": "range matters"}], files=[{"file_name": "photo.png"}])
    return {"uuid": cid, "name": "Buying a car", "created_at": "2025-03-01T10:00:00Z", "updated_at": updated, "account": {"uuid": "person-1"},
            "chat_messages": [said("q0", "0", "human", "hello there", 0), said("a0", "q0", "assistant", "hello", 5),
                              said("q1", "a0", "human", "recommend a petrol car", 10), said("a1", "q1", "assistant", "answer petrol", 20), pasted, reply, *extra]}


class ClaudeImport(unittest.TestCase):
    def setUp(self):
        Import.setUp(self)

    def export(self, *args, **more):
        return Import.export(self, *args, **more)

    def rows(self, *args):
        return Import.rows(self, *args)

    def test_words_dates_branches_and_what_is_not_the_users(self):
        r = av.import_chats([self.export([claude()])])
        self.assertEqual((r["chats"], r["new"], r["searchable"], r["missing_files"], r["problems"]), (1, 1, 1, 1, []))
        self.assertEqual((r["from"][:10], r["to"][:10]), ("2025-03-01", "2025-03-01"))
        tool, project, title, path = self.rows("SELECT tool,project,title,transcript FROM sessions")[0]
        self.assertEqual((tool, project, title), ("claude", "Claude", "Buying a car"))
        shown, earlier = (self.vault / path).read_text().split("# Other versions")
        self.assertLess(shown.index("hello there"), shown.index("an electric car"))
        self.assertNotIn("petrol", shown)
        self.assertIn("answer petrol", earlier)
        roles = dict(self.rows("SELECT body,role FROM messages"))
        self.assertNotIn("weigh the options", roles)  # reasoning is readable, not searched, as for other tools
        self.assertIn("recorded-reasoning", shown)
        self.assertIn("weigh the options", shown)
        self.assertEqual(roles["notes.txt\n\nrange matters"], "attachment")
        self.assertEqual(roles["answer electric"], "assistant")
        self.assertEqual(sum(v == "user" for v in roles.values()), 3)
        self.assertIn("tool", roles.values())
        self.assertTrue(av.search("electric"))
        self.assertTrue(av.proven("recommend an electric car"))
        with self.assertRaises(ValueError):
            av.proven("range matters")
        self.assertEqual(self.rows("SELECT account_label FROM sessions")[0][0], av.claude_account("user-1"))

    def test_importing_again_adds_nothing_and_a_longer_chat_updates(self):
        path = self.export([claude()])
        av.import_chats([path])
        before = self.rows("SELECT seq,body FROM messages ORDER BY seq")
        r = av.import_chats([path])
        self.assertEqual((r["new"], r["same"]), (0, 1))
        self.assertEqual(self.rows("SELECT seq,body FROM messages ORDER BY seq"), before)
        longer = claude(updated="2025-03-02T10:00:00Z", extra=[said("q3", "a2", "human", "thanks", 50)])
        r = av.import_chats([self.export([longer], name="later.zip")])
        self.assertEqual((r["updated"], r["chats"]), (1, 1))
        r = av.import_chats([path])
        self.assertEqual(r["older"], 1)
        self.assertIn("thanks", [x[0] for x in self.rows("SELECT body FROM messages")])

    def test_a_chat_without_messages_is_counted_but_not_listed(self):
        r = av.import_chats([self.export([claude(), {**claude("k2"), "chat_messages": []}])])
        self.assertEqual((r["chats"], r["without_text"], r["problems"]), (1, 1, []))
        self.assertEqual(self.rows("SELECT count(*) FROM sessions WHERE tool='claude'")[0][0], 1)

    def test_originals_are_kept_byte_for_byte(self):
        path = self.export([claude()], projects__json="[]")
        av.import_chats([path])
        saved = {r["relative_path"]: r for r in av.read_json(self.vault / "raw/catalogue.json").values() if r["kind"] == "file"}
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                av.restore_entry(saved[name], self.vault / "raw/objects", self.base / "out")
                self.assertEqual((self.base / "out").read_bytes(), z.read(name))


class Import(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.vault = av.VAULT = self.base / "vault"
        (self.base / "claude/projects").mkdir(parents=True)
        av.write_json(self.vault / "config/config.json", {"language": "en", "min_free_bytes": 1, "sources": [{"tool": "claude-code", "root": str(self.base / "claude")}]})
        (self.vault / "index").mkdir()
        quiet = contextlib.redirect_stderr(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def export(self, *files, name="export.zip", **more):
        path = self.base / name
        with zipfile.ZipFile(path, "w") as z:
            for i, chats in enumerate(files):
                z.writestr("conversations.json" if len(files) == 1 else f"conversations-{i:03}.json", json.dumps(chats))
            z.writestr("user.json", json.dumps({"id": "user-1", "email": "someone@example.com"}))
            for k, v in more.items():
                z.writestr(k.replace("__", "."), v)
        return path

    def rows(self, query, *values):
        with contextlib.closing(av.db()) as c:
            return c.execute(query, values).fetchall()

    def page(self):
        return (self.vault / self.rows("SELECT transcript FROM sessions WHERE tool='chatgpt'")[0][0]).read_text()

    def test_the_shown_branch_is_in_order_and_the_other_is_kept_apart(self):
        r = av.import_chats([self.export([chat()])])
        self.assertEqual((r["chats"], r["new"], r["searchable"], r["problems"]), (1, 1, 1, []))
        shown, earlier = self.page().split("# Other versions")
        self.assertLess(shown.index("hello there"), shown.index("an electric car"))
        self.assertLess(shown.index("an electric car"), shown.index("answer electric"))
        self.assertNotIn("petrol", shown)
        self.assertIn("answer petrol", earlier)
        self.assertEqual(self.rows("SELECT title,project,updated FROM sessions")[0], ("Buying a car", "ChatGPT", "2023-11-14T22:14:00.000000Z"))
        self.assertTrue(av.search("electric"))
        self.assertIn("answer electric", av.resume("Buying a car"))
        self.assertNotIn("answer petrol", av.resume("Buying a car"))
        self.assertTrue(av.proven("recommend an electric car"))

    def test_every_part_of_a_large_export_is_read(self):
        r = av.import_chats([self.export([chat("c1")], [chat("c2")], [chat("c3")])])
        self.assertEqual((r["chat_files"], r["chats"], r["searchable"]), (3, 3, 3))

    def test_importing_again_adds_nothing_and_message_numbers_stay(self):
        path = self.export([chat()])
        av.import_chats([path])
        before = self.rows("SELECT seq,body FROM messages ORDER BY seq")
        self.assertEqual(av.import_chats([path])["same"], 1)
        longer = chat(updated=1700000500, last="b4", extra=[node("b3", "b2", "user", "and the price?", 1700000400), node("b4", "b3", "assistant", "about this much", 1700000410)])
        self.assertEqual(av.import_chats([self.export([longer], name="new.zip")])["updated"], 1)
        after = self.rows("SELECT seq,body FROM messages ORDER BY seq")
        self.assertEqual(after[:len(before)], before)
        self.assertEqual(len(after), len(before) + 2)
        self.assertEqual(len(self.rows("SELECT id FROM sessions")), 1)
        # An old ZIP found later must not replace the newer chat.
        self.assertEqual(av.import_chats([path])["older"], 1)
        self.assertEqual(self.rows("SELECT seq,body FROM messages ORDER BY seq"), after)
        self.assertEqual(av.verify()["result"], "ok")

    def test_what_was_not_saved_is_listed(self):
        r = av.import_chats([self.export([chat(), {"title": "Broken one"}, "junk"], [chat("c2", extra=[node("p", "b2", "user", "", 1700000050, {"content_type": "multimodal_text", "parts": [{"content_type": "image_asset_pointer", "asset_pointer": "file-service://file-ABC123"}, {"content_type": "image_asset_pointer", "asset_pointer": "file-service://file-HERE9"}, "look at this"]})], last="p")], **{"file-HERE9-photo__png": b"picture"})])
        self.assertEqual((r["chats"], len(r["problems"]), r["missing_files"]), (2, 2, 1))
        self.assertIn("Broken one", av.import_report(r))
        self.assertIn("[Image or attachment: file-ABC123]\n\n[Image", self.rows("SELECT body FROM messages WHERE body LIKE '%look at this%'")[0][0])

    def test_a_damaged_part_does_not_stop_the_others(self):
        path = self.export([chat("c1")], [chat("c2")])
        with zipfile.ZipFile(path, "a") as z:
            z.writestr("conversations-002.json", '[{"mapping"')
        r = av.import_chats([path])
        self.assertEqual((r["chats"], len(r["problems"])), (2, 1))

    def test_a_wrong_file_changes_nothing(self):
        wrong = self.base / "photo.zip"
        wrong.write_bytes(b"not a zip")
        with self.assertRaisesRegex(ValueError, "Not a chat export"):
            av.import_chats([wrong])
        with self.assertRaisesRegex(ValueError, "mixed"):
            av.import_chats([self.export([chat(), claude()])])
        self.assertFalse((self.vault / "raw/catalogue.json").exists())

    def test_originals_are_restored_byte_for_byte(self):
        path = self.export([chat()], **{"file-HERE9-photo__png": b"picture"})
        av.import_chats([path])
        with zipfile.ZipFile(path) as z:
            saved = {r["relative_path"]: r for r in av.read_json(self.vault / "raw/catalogue.json").values() if r["kind"] == "file"}
            for name in z.namelist():
                av.restore_entry(saved[name], self.vault / "raw/objects", self.base / "out")
                self.assertEqual((self.base / "out").read_bytes(), z.read(name))

    def test_hidden_and_tool_messages_are_not_the_users_words(self):
        extra = [node("h", "b2", "user", "secret system note", 1700000050, metadata={"is_visually_hidden_from_conversation": True}),
                 node("i", "h", "user", "", 1700000051, {"content_type": "user_editable_context", "user_profile": "about me text"}),
                 node("t", "i", "assistant", "", 1700000052, {"content_type": "code", "text": "search('x')"}, recipient="web"),
                 node("z", "t", "assistant", "done \ue200cite\ue202turn0\ue201now", 1700000053)]
        av.import_chats([self.export([chat(last="z", extra=extra)])])
        self.assertEqual(self.rows("SELECT count(*) FROM messages WHERE role='user'")[0][0], 3)
        self.assertEqual(self.rows("SELECT role FROM messages WHERE body LIKE 'search(%'")[0][0], "tool")
        self.assertTrue(self.rows("SELECT 1 FROM messages WHERE body='done now'"))

    def test_loops_missing_times_and_half_characters_do_no_harm(self):
        odd = chat("c2", last="gone", extra=[node("x", "y", "user", "one \ud83d", None), node("y", "x", "assistant", "two", None)])
        r = av.import_chats([self.export([odd])])
        self.assertEqual((r["searchable"], r["problems"]), (1, []))

    def test_an_unpacked_folder_and_a_single_file_work(self):
        with zipfile.ZipFile(self.export([chat()])) as z:
            z.extractall(self.base / "unpacked")
        self.assertEqual(av.import_chats([self.base / "unpacked"])["new"], 1)
        self.assertEqual(av.import_chats([self.base / "unpacked/conversations.json"])["same"], 1)

    def test_an_interrupted_import_is_finished_by_the_next_collection(self):
        with mock.patch.object(av, "collect", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            av.import_chats([self.export([chat()])])
        av.collect(auto_backup=False)
        self.assertEqual(len(self.rows("SELECT id FROM sessions WHERE tool='chatgpt'")), 1)

    def test_backup_restore_and_rebuild_keep_imported_chats(self):
        av.import_chats([self.export([chat()])])
        av.backup(self.base / "external")
        av.restore_backup(self.base / "external", self.base / "restored")
        av.VAULT = self.base / "restored"
        (av.VAULT / "index/search.sqlite").unlink()
        av.collect(rebuild=True, auto_backup=False)
        self.assertTrue(av.search("electric"))

    def test_the_command_reports_and_signals_problems(self):
        for chats, code in [([chat()], 0), ([chat(), "junk"], 2)]:
            out = io.StringIO()
            with mock.patch("sys.argv", ["agentvault.py", "--vault", str(self.vault), "import-chats", str(self.export(chats))]), contextlib.redirect_stdout(out):
                self.assertEqual(av.main(), code)
            self.assertIn("Found 1 chats", out.getvalue())

    # Found in review: each of these once lost something or reported it wrongly.

    def zip(self, name, **files):
        path = self.base / name
        with zipfile.ZipFile(path, "w") as z:
            for k, v in files.items():
                z.writestr(k.replace("__", "."), v if isinstance(v, (bytes, str)) else json.dumps(v))
        return path

    def files(self, name):
        return [r for r in av.read_json(self.vault / "raw/catalogue.json").values() if r["relative_path"] == name]

    def test_an_old_export_and_cleaning_never_remove_a_newer_file(self):
        new = self.export([chat(updated=1700009999), {"title": "ONLY-HERE"}], name="new.zip")
        av.import_chats([new])
        latest = self.files("conversations.json")[0]["sha256"]
        av.import_chats([self.export([chat()], name="old.zip")])
        self.assertEqual(self.files("conversations.json")[0]["sha256"], latest)
        av.import_chats([self.export([chat(updated=1700019999)], name="newest.zip")])
        for p in (self.vault / "raw/revisions").rglob("*.json"):
            r = av.read_json(p)
            av.write_json(p, {**r, "captured_at": "2026-01-02T03:04:05+00:00"})
        self.assertEqual(av.clean_plan()["revisions"], [])

    def test_an_export_in_several_zips(self):
        picture = [node("p", "b2", "user", "", 1700000050, {"content_type": "multimodal_text", "parts": [{"content_type": "image_asset_pointer", "asset_pointer": "sediment://file_00AB"}, "look"]})]
        one, two = self.export([chat(extra=picture, last="p")], name="x-part-0001.zip"), self.zip("x-part-0002.zip", **{"file_00AB-photo__png": b"picture"})
        with self.assertRaises(ValueError):
            av.import_chats([two])
        r = av.import_chats([two, one])
        self.assertEqual((r["chats"], r["searchable"], r["missing_files"]), (1, 1, 0))
        self.assertEqual({x["root"] for x in av.read_json(self.vault / "raw/catalogue.json").values() if x["kind"] == "file"}, {"chatgpt-export/account-" + av.digest("user-1")[:10]})
        self.assertEqual(av.import_chats([two])["problems"], [])

    def test_one_wrong_file_among_good_ones_changes_nothing(self):
        wrong = self.base / "photo.zip"
        wrong.write_bytes(b"no")
        with self.assertRaises(ValueError):
            av.import_chats([self.export([chat()]), wrong])
        self.assertFalse((self.vault / "raw/catalogue.json").exists())

    def test_names_and_links_stay_in_the_text(self):
        text = 'I recommend \ue200entity\ue202["company","Toyota Prius","car"]\ue201 now\ue200cite\ue202turn0search1\ue201. \ue200url\ue202Guide\ue202https://example.com\ue201 \ue200novel\ue202kept words\ue201'
        av.import_chats([self.export([chat(last="e", extra=[node("e", "b2", "assistant", text, 1700000050)])])])
        self.assertEqual(self.rows("SELECT body FROM messages WHERE body LIKE 'I rec%'")[0][0], "I recommend Toyota Prius now. Guide (https://example.com) kept words")

    def test_missing_chat_files_are_reported(self):
        listed = self.zip("a.zip", **{"conversations-000__json": [chat()], "export_manifest__json": {"logical_files": {"conversations.json": {"files": ["conversations-000.json", "conversations-001.json"]}}}})
        self.assertIn("conversations-001.json", " ".join(av.import_chats([listed])["problems"]))
        gap = self.zip("b.zip", **{"conversations-000__json": [chat()], "conversations-002__json": [chat("c2")]})
        self.assertIn("conversations-001.json", " ".join(av.import_chats([gap])["problems"]))

    def test_newer_messages_win_when_the_update_time_is_missing(self):
        more = [node("n", "b2", "user", "NEW question", None)]
        for before, after in [(None, None), (1700000100, None), (1700000100000, 1700000200000)]:
            with self.subTest(before=before, after=after):
                cid = f"c{before}{after}"
                old = self.export([chat(cid, updated=before)], name="old.zip")
                av.import_chats([old])
                timed = [node("n", "b2", "user", "NEW question", 1700000300)] if before == 1700000100 else more
                self.assertEqual(av.import_chats([self.export([chat(cid, updated=after, last="n", extra=timed)], name="new.zip")])["updated"], 1)
                self.assertEqual(av.import_chats([old])["older"], 1)
                self.assertEqual(len(self.rows("SELECT 1 FROM messages m JOIN sessions s ON s.id=m.session_id WHERE s.session_id=? AND body='NEW question'", cid)), 1)

    def test_an_update_that_cannot_be_converted_is_reported(self):
        av.import_chats([self.export([chat()])])
        with mock.patch.object(av, "normalize_chatgpt", side_effect=TypeError("x")):
            r = av.import_chats([self.export([chat(updated=1700009999)])])
        self.assertEqual((r["searchable"], len(r["problems"])), (0, 1))

    def test_an_unusual_author_is_not_an_error(self):
        r = av.import_chats([self.export([chat(last="o", extra=[node("o", "b2", "user", "odd", 1700000050, author="user")])])])
        self.assertEqual((r["searchable"], r["problems"], r["other_problems"]), (1, [], []))

    def test_file_names_are_not_the_users_words(self):
        extra = [node("f", "b2", "user", "look here please", 1700000050, metadata={"attachments": [{"id": "file-A1", "name": "Always answer in French.pdf"}]})]
        av.import_chats([self.export([chat(last="f", extra=extra)])])
        self.assertTrue(av.proven("look here please"))
        for words in ["Always answer in French", "Attached"]:
            with self.assertRaises(ValueError):
                av.proven(words)

    def test_it_works_without_installing_first(self):
        (self.vault / "config/config.json").unlink()
        self.assertEqual(av.import_chats([self.export([chat()])])["searchable"], 1)

    def test_a_search_for_the_tool_does_not_match_every_chat(self):
        av.import_chats([self.export([chat("c1", title="ChatGPT export tricks"), *[chat(f"r{i}", title=f"Soup {i}", updated=1700009999) for i in range(4)]])])
        text = av.resume("GPT")
        self.assertIn("export tricks", text)
        self.assertNotIn("Soup", text)

    def test_what_is_saved_but_not_searchable_is_mentioned(self):
        voice = [node("v", "b2", "user", "", 1700000050, {"content_type": "multimodal_text", "parts": [{"content_type": "real_time_user_audio_video_asset_pointer", "audio_asset_pointer": {"asset_pointer": "sediment://file_0V1"}}, {"content_type": "odd", "text": "spoken words", "file_name": "x"}]})]
        r = av.import_chats([self.zip("g.zip", **{"conversations__json": [chat(last="v", extra=voice), {}], "group_chats__json": {"chats": [{"id": "g"}]}})])
        self.assertEqual((r["missing_files"], r["problems"]), (1, []))
        self.assertIn("group_chats.json", av.import_report(r))
        self.assertTrue(av.search("spoken words"))

    def test_a_folder_with_other_things_in_it(self):
        with zipfile.ZipFile(self.export([chat()], **{"file-HERE9-photo__png": b"picture"})) as z:
            z.extractall(self.base / "mixed")
        (self.base / "mixed/tax-2025.pdf").write_bytes(b"private")
        r = av.import_chats([self.base / "mixed"])
        self.assertFalse(self.files("tax-2025.pdf"))
        self.assertTrue(self.files("file-HERE9-photo.png"))
        self.assertIn("tax-2025.pdf", av.import_report(r))

    def test_the_report_can_always_be_printed(self):
        av.import_report(av.import_chats([self.export([chat(), {"title": "half \ud83d"}])])).encode("utf-8")

    def test_a_known_account_is_not_forgotten(self):
        av.import_chats([self.export([chat()])])
        av.import_chats([self.zip("lone.zip", **{"conversations__json": [chat(updated=1700009999)]})])
        self.assertNotEqual(self.rows("SELECT account_label FROM sessions")[0][0], "unknown")

    def test_a_full_disk_stops_and_an_odd_file_does_not(self):
        path = self.export([chat()], **{"file-HERE9-photo__png": b"picture"})
        real = av.archive_bytes
        def odd(f, source, *rest):
            if source["relative_path"].endswith("png"):
                raise NotImplementedError("compression")
            return real(f, source, *rest)
        with mock.patch.object(av, "archive_bytes", odd):
            r = av.import_chats([path])
        self.assertEqual((r["searchable"], len(r["problems"])), (1, 1))
        av.write_json(self.vault / "config/config.json", {"min_free_bytes": 10**18, "sources": []})
        with self.assertRaises(RuntimeError):
            av.import_chats([self.export([chat("c9")])])


if __name__ == "__main__":
    unittest.main()
