import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import unittest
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


if __name__ == "__main__":
    unittest.main()
