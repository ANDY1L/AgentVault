import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock
import zipfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen

SCRIPT = Path(__file__).resolve().parents[1] / "web_ui.py"
spec = importlib.util.spec_from_file_location("web_ui", SCRIPT)
ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui)
me = ui.profile
SECRET = "sk-ant-" + "a" * 40
ANSWER = """好的，下面是我记得的：
```
- [兴趣与审美] 喜欢胶片摄影 | 依据：原话 | 日期：2026-08-30 | 原话：「清晨的街道最好拍」
- 【身份与手续】 护照 2030 年到期 | 依据：推断 | 日期：未知 | 原话：无
- [Interests and taste] A | B testing | basis: inferred | date: 2026-13 weeks | quote: none
- [没有这一章] 随便
```
"""


class AboutMe(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = ui.av.VAULT = Path(tmp.name).resolve()
        (self.vault / "config").mkdir()
        (self.vault / "config/config.json").write_text('{"language": "zh"}')
        me.last = None
        self.server = ui.serve(0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, code=200, key=None, **asked):
        body = json.dumps(asked).encode() if asked else None
        request = Request(f"http://127.0.0.1:{self.server.server_address[1]}/api/about", data=body, headers={"X-Vault-Key": self.server.key if key is None else key})
        try:
            with urlopen(request) as r:
                got, text = r.status, r.read().decode()
        except HTTPError as e:
            with e:
                got, text = e.code, e.read().decode()
        self.assertEqual(got, code, text)
        return json.loads(text)

    def entries(self):
        return {e["text"]: e for e in self.ask()["entries"]}

    def copy(self):
        return (self.vault / me.SHARED).read_text()

    def test_an_import_waits_until_the_user_agrees(self):
        r = self.ask(do="import", text=ANSWER, source="ChatGPT")
        self.assertEqual((r["added"], r["known"], len(r["unread"])), (3, 0, 2))
        found = self.entries()
        self.assertEqual(set(found), {"喜欢胶片摄影", "护照 2030 年到期", "A | B testing"})
        film, passport = found["喜欢胶片摄影"], found["护照 2030 年到期"]
        self.assertEqual((film["chapter"], film["basis"], film["day"], film["quote"], film["confirmed"], film["local"]), ("fun", "said", "2026-08-30", "清晨的街道最好拍", False, False))
        self.assertEqual((passport["basis"], passport["day"], passport["quote"], passport["local"]), ("inferred", "", "", True))
        self.assertNotIn("胶片", self.copy())
        self.ask(do="confirm", id=film["id"])
        self.ask(do="confirm", id=passport["id"])
        self.assertIn("喜欢胶片摄影（截至 2026 年 8 月）", self.copy())
        self.assertNotIn("护照", self.copy())
        self.assertEqual(self.copy(), self.ask()["shared"])
        self.ask(do="local", id=passport["id"], local=False)
        self.assertIn("护照", self.copy())

    def test_what_is_known_changed_or_refused_is_not_asked_again(self):
        self.ask(do="import", text=ANSWER, source="ChatGPT")
        found = self.entries()
        self.ask(do="remove", id=found["A | B testing"]["id"])
        self.ask(do="confirm", id=found["喜欢胶片摄影"]["id"])
        self.ask(do="edit", id=found["喜欢胶片摄影"]["id"], text="改拍数码了", chapter="fun")
        now = self.entries()["改拍数码了"]
        self.assertEqual((now["old"], now["source"], now["quote"]), ([{"day": "2026-08-30", "text": "喜欢胶片摄影"}], "user", ""))
        r = self.ask(do="import", text=ANSWER.replace("摄影 |", "摄影。 |"), source="Claude")
        self.assertEqual((r["added"], r["known"]), (0, 3))
        self.assertNotIn("undo", r)

    def test_numbers_of_documents_and_passwords_are_refused(self):
        for text in ["身份证 11010519491231002X", "SSN 123-45-6789", "护照号码是 E12345678", "passport number: X1234567", "卡号 4111 1111 1111 1111", "收据 IOE0123456789",
                     "密码是 hunter2!", "password: letmein", "my password is abc123", "银行账号：6222-0211-2345"]:
            with self.assertRaises(ValueError, msg=text):
                me.change({"do": "add", "chapter": "base", "text": text})
            self.assertNotEqual(me.without_numbers(text), text)
        for text in ["护照 2030 年到期", "护照 2030-05-01 到期", "password managers are useful", "我总是忘记密码", "电话在 2026-12-28 打过", "跑了 10000 米，用了 4567 秒", "GitHub 账号 ANDY1L",
                     "临时身份，2030-06-15 到期", "时间戳 1766900000000", "密码学课程 XY100", "房租 1500 到 2000 美元", "身份证明 2026 12 28 前交", "PIN 码记不住"]:
            self.assertEqual(me.without_numbers(text), text)

    def test_the_version_for_an_ai_never_keeps_what_became_private(self):
        me.change({"do": "add", "chapter": "fun", "text": "爱好甲"})
        id = me.load()["entries"][0]["id"]
        ai = self.vault / me.SHARED
        self.assertIn("爱好甲", ai.read_text())
        with mock.patch.object(me.av, "write_json", side_effect=OSError(28, "No space left")), self.assertRaises(OSError):
            me.change({"do": "local", "id": id, "local": True})
        self.assertNotIn("爱好甲", ai.read_text())
        me.change({"do": "local", "id": id, "local": True})
        ai.write_text("爱好甲")  # as if an earlier version had been interrupted
        me.page()
        self.assertNotIn("爱好甲", ai.read_text())

    def test_only_the_latest_change_can_be_undone(self):
        first = self.ask(do="add", text="住在一座小城", chapter="home")["undo"]
        id = self.entries()["住在一座小城"]["id"]
        second = self.ask(do="remove", id=id)["undo"]
        self.assertEqual(self.entries(), {})
        self.ask(404, do="undo", id=first)
        self.ask(do="undo", id=second)
        self.assertIn("小城", self.copy())
        self.ask(404, do="undo", id=second)
        third = self.ask(do="add", text="喜欢下雨", chapter="fun")["undo"]
        path = self.vault / me.STORE
        path.write_text(path.read_text().replace("喜欢下雨", "喜欢晴天"))  # changed elsewhere in the meantime
        self.ask(404, do="undo", id=third)
        self.assertIn("喜欢晴天", self.entries())

    def test_bad_requests_and_a_damaged_file_change_nothing(self):
        self.ask(401, key="wrong")
        self.ask(401, key="wrong", do="add", text="x", chapter="home")
        self.ask(do="add", text="第一条", chapter="money")
        path = self.vault / me.STORE
        before = path.read_bytes()
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        for bad in [{"do": "add", "text": " ", "chapter": "home"}, {"do": "add", "text": "x", "chapter": "none"}, {"do": "add", "text": SECRET, "chapter": "home"}, {"do": "add", "text": "x", "chapter": "home", "local": "yes"}, {"do": "add", "text": "长" * 5001, "chapter": "home"}, {"do": "import", "text": "没有格式"}, {"do": "wipe"}]:
            self.ask(400, **bad)
        self.ask(404, do="confirm", id="none")
        self.assertEqual(path.read_bytes(), before)
        for broken in ["{坏了", "[]", '{"entries": [{"id": "a"}]}', '{"refused": [1]}']:
            path.write_text(broken)
            self.ask(400)
            self.ask(400, do="add", text="新的", chapter="home")
            self.assertEqual(path.read_text(), broken)

    def test_other_apps_are_not_served_it(self):
        self.ask(do="add", text="只有我知道", chapter="people")
        self.ask(do="add", text="大家都知道", chapter="home")
        spec = importlib.util.spec_from_file_location("knowledge_mcp", SCRIPT.with_name("knowledge_mcp.py"))
        mcp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mcp)
        mcp.av.VAULT = self.vault
        self.assertNotIn("知道", json.dumps(mcp.documents(), ensure_ascii=False, default=str))

    def exported(self, email, *memories, **parts):
        """A file as export_chatgpt_memory.js saves it."""
        return json.dumps({"format": "agentvault-chatgpt-memory", "version": 1, "exported_at": "2026-12-28T08:00:00Z", "account": {"id": "u", "email": email, "workspace": ""}, "problems": [],
                           "memories": {"memories": list(memories), "memory_num_tokens": 9}, "summary": None, "instructions": None, **parts}, ensure_ascii=False, indent=2)

    def test_an_exported_chatgpt_memory_is_kept_as_it_came_and_can_be_looked_up(self):
        film = {"id": "1", "content": "User photographs on film.", "created_timestamp": 1772000000.5, "last_updated": {"actor": "assistant", "timestamp": 1772625600.5}, "updated_at": "2026-03-05", "conversation_id": "11111111-2222-4333-8444-555555555555", "status": "warm"}
        file = self.exported("one@example.com", film, {"id": "2", "content": "Key " + SECRET}, problems=["custom instructions: HTTP 500"],
                             summary={"sections": [{"title": "Overview", "description": "Studies statistics.\n\n- Likes tea."}]}, instructions={"about_model_message": "Answer in Chinese.", "enabled": True})
        r = self.ask(do="import", text=file, source="ChatGPT")
        self.assertEqual((r["added"], len(r["unread"])), (4, 2))
        self.assertNotIn(SECRET, json.dumps(r) + (self.vault / me.STORE).read_text())
        kept = list((self.vault / me.EXPORTS).iterdir())
        self.assertEqual([p.read_text() for p in kept], [file])
        self.assertEqual(kept[0].stat().st_mode & 0o777, 0o600)
        found = self.entries()
        first = found["User photographs on film."]
        self.assertEqual((first["chapter"], first["source"], first["day"], first["basis"], first["local"], first["chat"]), ("", "ChatGPT one@example.com", "2026-03-04", "inferred", True, ""))
        self.assertEqual(found["Likes tea."]["source"], "ChatGPT one@example.com · 记忆总结：Overview")
        self.assertEqual(found["Answer in Chinese."]["basis"], "said")
        self.assertEqual(json.loads(me.original(first["refs"][0])["text"]), film)
        self.assertEqual(json.loads(me.original(found["Answer in Chinese."]["refs"][0])["text"]), "Answer in Chinese.")
        for bad in ["", "../about-me.json#entries", kept[0].name + "#memories.memories.9", kept[0].name + "#nothing"]:
            self.assertRaises(LookupError, me.original, bad)
        # The second account keeps its own name; what both remember is asked once and points to both files.
        r = self.ask(do="import", text=self.exported("two@example.com", film, {"id": "3", "content": "User moved."}), source="ChatGPT")
        self.assertEqual((r["added"], r["known"]), (1, 1))
        found = self.entries()
        self.assertEqual(found["User moved."]["source"], "ChatGPT two@example.com")
        self.assertEqual([me.original(ref)["account"] for ref in found["User photographs on film."]["refs"]], ["one@example.com", "two@example.com"])

    def test_an_entry_without_a_chapter_needs_one_before_it_is_kept(self):
        self.ask(do="import", text=self.exported("one@example.com", {"content": "Likes film."}, {"content": "Passport until 2030."}, {"content": "Likes tea."}), source="ChatGPT")
        ids = {t: e["id"] for t, e in self.entries().items()}
        self.ask(400, do="confirm", id=ids["Likes film."])
        r = self.ask(do="sort", text=f"{ids['Likes film.']} 兴趣与审美\n{ids['Passport until 2030.']} papers\nnone fun\n{ids['Likes tea.']} 没有这一章")
        self.assertEqual((r["sorted"], len(r["unread"])), (2, 2))
        found = self.entries()
        self.assertEqual([(found[t]["chapter"], found[t]["local"]) for t in ["Likes film.", "Passport until 2030."]], [("fun", False), ("papers", True)])
        self.ask(do="confirm", id=ids["Likes film."])
        self.ask(do="edit", id=ids["Likes tea."], text="Likes tea.", chapter="fun", local=False)
        self.assertIn("Likes tea.", self.copy())

    def test_a_file_that_is_not_an_export_changes_nothing(self):
        good = self.exported("one@example.com", {"content": "x"})
        for bad in ["{}", good[:-9], good.replace("agentvault-chatgpt-memory", "other"), self.exported("a", memories={"memories": "x"}), self.exported("a", summary={"sections": ["x"]}), self.exported("a", instructions=[])]:
            self.ask(400, do="import", text=bad, source="x")
        self.assertFalse((self.vault / "knowledge").exists())

    def test_quotes_are_looked_up_in_the_imported_chats_of_both_accounts(self):
        ids = ["11111111-2222-4333-8444-555555555555", "99999999-2222-4333-8444-555555555555"]
        for n, cid in enumerate(ids, 1):
            words = "我觉得清晨的街道最好拍，你说呢" if n == 1 else "周末想去看海"
            chat = {"id": cid, "conversation_id": cid, "title": f"t{n}", "create_time": 1772625600 + n, "update_time": 1772625700 + n, "current_node": "b", "mapping": {
                "a": {"id": "a", "parent": None, "message": None},
                "b": {"id": "b", "parent": "a", "message": {"id": "b", "author": {"role": "user"}, "create_time": 1772625650, "content": {"content_type": "text", "parts": [words]}}}}}
            with zipfile.ZipFile(self.vault / f"export-{n}.zip", "w") as z:
                z.writestr("conversations.json", json.dumps([chat]))
                z.writestr("user.json", json.dumps({"id": f"user-{n}"}))
        r = ui.av.import_chats([self.vault / "export-1.zip", self.vault / "export-2.zip"])
        self.assertEqual((r["new"], r["searchable"], r["problems"]), (2, 2, []))
        labels = {row["account_label"] for row in ui.av.read_json(self.vault / "raw/catalogue.json").values() if row["kind"] == "conversation"}
        self.assertEqual(labels, {"account-" + ui.av.digest(f"user-{n}")[:10] for n in (1, 2)})
        self.ask(do="import", text=ANSWER.replace("原话：无", "原话：从没说过的一句话"), source="ChatGPT 账号一")
        found = {e["quote"]: places for e, places in me.check()}
        sid = ui.av.digest("chatgpt\0" + ids[0])[:24]
        self.assertEqual(found, {"清晨的街道最好拍": [("2026-03-04", sid)], "从没说过的一句话": []})
        self.ask(do="import", text=self.exported("one@example.com", {"content": "User photographs on film.", "conversation_id": ids[0]}), source="ChatGPT")
        self.assertEqual(self.entries()["User photographs on film."]["chat"], sid)


if __name__ == "__main__":
    unittest.main()
