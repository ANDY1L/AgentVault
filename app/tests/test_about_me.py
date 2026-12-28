import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import unittest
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
        self.assertIn("喜欢胶片摄影（2026-08-30）", self.copy())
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

    def test_chatgpt_memories_from_amphora(self):
        chat = "11111111-2222-4333-8444-555555555555"
        saved = [{"id": "1", "content": "User photographs on film.", "date": "2026-03-04", "status": "warm", "chat": "https://chatgpt.com/c/" + chat},
                 {"id": "2", "content": "User has a passport until 2030.", "date": "", "status": "cold", "chat": ""},
                 {"id": "3", "content": "Key " + SECRET, "date": "2026-03-04", "chat": ""}]
        file = {"platform": "chatgpt", "exportedAt": "2026-12-28T00:00:00Z", "exportedBy": "Amphora", "saved": saved, "problems": [],
                "summary": {"generatedAt": "2026-12-01", "sections": [{"title": "Overview", "text": "Studies statistics.\n\n- Likes tea."}]}}
        r = self.ask(do="import", text=json.dumps(file), source="ChatGPT 账号一")
        self.assertEqual((r["added"], len(r["unread"])), (4, 1))
        self.assertNotIn(SECRET, json.dumps(r) + (self.vault / me.STORE).read_text())
        found = self.entries()
        film = found["User photographs on film."]
        self.assertEqual((film["chapter"], film["source"], film["day"], film["basis"], film["local"], film["chat"]), ("", "ChatGPT 账号一", "2026-03-04", "inferred", True, ""))
        self.assertEqual(found["Likes tea."]["source"], "ChatGPT 账号一 · 记忆总结：Overview")
        self.ask(400, do="confirm", id=film["id"])
        # The second account keeps its own name; what both remember is asked once.
        r = self.ask(do="import", text=json.dumps({**file, "summary": None, "saved": [saved[0], {**saved[1], "content": "User moved."}]}), source="ChatGPT 账号二")
        self.assertEqual((r["added"], r["known"]), (1, 1))
        self.assertEqual(self.entries()["User moved."]["source"], "ChatGPT 账号二")
        r = self.ask(do="sort", text=f"{film['id']} 兴趣与审美\n{found['User has a passport until 2030.']['id']} papers\nnone fun\n{found['Likes tea.']['id']} 没有这一章")
        self.assertEqual((r["sorted"], len(r["unread"])), (2, 2))
        found = self.entries()
        self.assertEqual([(found[t]["chapter"], found[t]["local"]) for t in ["User photographs on film.", "User has a passport until 2030."]], [("fun", False), ("papers", True)])
        self.ask(do="confirm", id=film["id"])
        self.ask(do="edit", id=found["Likes tea."]["id"], text="Likes tea.", chapter="fun", local=False)
        self.assertIn("Likes tea.", self.copy())
        for bad in [{"platform": "claude", "memories": []}, {"platform": "chatgpt", "saved": "x"}, {}]:
            self.ask(400, do="import", text=json.dumps(bad), source="x")
        self.ask(400, do="import", text=json.dumps(file)[:-9], source="x")

    def test_quotes_are_looked_up_in_the_imported_chats_of_both_accounts(self):
        ids = ["11111111-2222-4333-8444-555555555555", "99999999-2222-4333-8444-555555555555"]
        for n, cid in enumerate(ids, 1):
            words = "我觉得清晨的街道最好拍，你说呢" if n == 1 else "周末想去看海"
            chat = {"id": cid, "conversation_id": cid, "title": f"t{n}", "create_time": 1772600000 + n, "update_time": 1772600100 + n, "current_node": "b", "mapping": {
                "a": {"id": "a", "parent": None, "message": None},
                "b": {"id": "b", "parent": "a", "message": {"id": "b", "author": {"role": "user"}, "create_time": 1772600050, "content": {"content_type": "text", "parts": [words]}}}}}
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
        file = {"platform": "chatgpt", "saved": [{"content": "User photographs on film.", "date": "2026-03-04", "chat": "https://chatgpt.com/c/" + ids[0]}]}
        self.ask(do="import", text=json.dumps(file), source="ChatGPT 账号一")
        self.assertEqual(self.entries()["User photographs on film."]["chat"], sid)


if __name__ == "__main__":
    unittest.main()
