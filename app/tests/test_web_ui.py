import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

SCRIPT = Path(__file__).resolve().parents[1] / "web_ui.py"
spec = importlib.util.spec_from_file_location("web_ui", SCRIPT)
ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui)
SECRET = "sk-ant-" + "a" * 40


class WebPage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = ui.av.VAULT = Path(tmp.name).resolve()
        for name, text in {
            "对话总结/买自行车.md": "---\n主题: 买自行车\n标题: 比较折叠车\n关键词: 折叠款\n---\n\n想买 Model K。" + SECRET,
            "knowledge/topics/图书证.md": "---\n主题: 图书证办理\n一句话: 等通知\n更新时间: 2026-12-24 10:00\n---\n\n## 现状\n\n表格交了。",
            "config/config.json": "{\"x\": \"配置机密\"}",
        }.items():
            p = self.vault / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        (self.vault / "index").mkdir()
        conn = ui.av.db()
        conn.execute("INSERT INTO sessions(id,tool,session_id,project,title,updated,transcript,source,hidden) VALUES('s','codex','x','/p','聊自行车','2026-12-24T10:00:00Z','transcripts/codex/s.md','s.jsonl','')")
        for i in range(1, 151):
            conn.execute("INSERT INTO messages VALUES('s',?,?,?,'2026-12-24T10:00:00Z','')", (i, "tool" if i % 3 == 0 else "user" if i % 3 == 1 else "assistant", f"第{i}句 续航" + "长" * (7000 if i == 2 else 0)))
        conn.commit()
        conn.close()
        self.server = ui.serve(0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, path, body=None, **headers):
        headers = {"X-Vault-Key": self.server.key, **{k.replace("_", "-"): v for k, v in headers.items()}}
        request = Request(f"http://127.0.0.1:{self.server.server_address[1]}{path}", data=body, headers=headers)
        try:
            with urlopen(request) as r:
                return r.status, r.read().decode()
        except HTTPError as e:
            with e:
                return e.code, e.read().decode()

    def get(self, name, **args):
        code, text = self.ask(f"/api/{name}?" + urlencode(args))
        return code, json.loads(text)

    def test_strangers_are_refused(self):
        self.assertEqual(self.ask("/api/overview", X_Vault_Key="")[0], 401)
        self.assertEqual(self.ask("/api/save", b"{}", X_Vault_Key="wrong")[0], 401)
        self.assertEqual(self.ask("/api/overview", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("/", Host="evil.example")[0], 403)
        self.assertNotIn(self.server.key, self.ask("/")[1])
        again = ui.serve(0)
        self.addCleanup(again.server_close)
        self.assertNotEqual(again.key, self.server.key)
        self.assertFalse([p for p in self.vault.rglob("*") if p.is_file() and self.server.key.encode() in p.read_bytes()])
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_only_listed_documents_open_and_keys_are_masked(self):
        for bad in ["总结/../config/config.json", "../config/config.json", "/etc/hosts"]:
            self.assertEqual(self.get("doc", id=bad)[0], 404)
        self.assertEqual(self.ask("/config/config.json")[0], 404)
        code, note = self.get("doc", id="总结/买自行车.md")
        self.assertEqual((code, note["topic"]), (200, "买自行车"))
        self.assertNotIn(SECRET, note["body"])
        self.assertEqual(self.get("search-docs", q="折叠款")[1]["results"][0]["id"], "总结/买自行车.md")
        self.assertEqual(self.get("doc", wrong="x")[0], 400)

    def test_reads_every_message_in_pages(self):
        _, page = self.get("chat", id="s")
        seen = [m["seq"] for m in page["messages"]]
        self.assertFalse(page["earlier"])
        self.assertTrue(page["messages"][1]["cut"])
        while page["later"]:
            _, page = self.get("chat", id="s", start=seen[-1] + 1)
            seen += [m["seq"] for m in page["messages"]]
        self.assertEqual(seen, [i for i in range(1, 151) if i % 3])
        _, last = self.get("chat", transcript="transcripts/codex/s.md", before="end", tools="1")
        self.assertEqual([m["seq"] for m in last["messages"]], list(range(91, 151)))
        self.assertTrue(last["earlier"])
        self.assertFalse(last["later"])
        self.assertGreater(len(self.get("message", id="s", seq=2)[1]["body"]), 7000)

    def test_searches_chats(self):
        _, found = self.get("search-chats", q="续航")
        self.assertEqual((len(found["results"]), found["more"]), (ui.FOUND, True))
        self.assertEqual(self.get("search-chats", q="第3句")[1]["results"], [])
        self.assertEqual(self.get("search-chats", q="第3句", tools="1")[1]["results"][0]["title"], "聊自行车")

    def test_what_does_not_fit_in_a_copied_topic_is_named(self):
        for i in range(2):
            ui.av.save_note(f"主题: 长事\n标题: 第{i}份\n---\n\n第{i}份" + "字" * 30000)
        reply = self.get("bundle", topic="长事")[1]
        self.assertEqual(len(reply["skipped"]), 1)
        self.assertNotIn(reply["skipped"][0] + "字", reply["text"])

    def test_messages_that_begin_like_code_are_shown(self):
        with ui.av.contextlib.closing(ui.av.db()) as conn, conn:
            conn.execute("DELETE FROM messages")
            for i, body in enumerate(["<div> 不居中，为什么？", "<environment_context>\n<cwd>/p</cwd>\n</environment_context>", "ПРИВЕТ"], 1):
                conn.execute("INSERT INTO messages VALUES('s',?,'user',?,'','')", (i, body))
        self.assertEqual([m["seq"] for m in self.get("chat", id="s")[1]["messages"]], [1, 3])
        self.assertEqual(len(self.get("search-chats", q="привет")[1]["results"]), 1)

    def test_saves_a_new_summary_without_touching_others(self):
        before = {p: p.read_bytes() for p in (self.vault / "对话总结").glob("*.md")}
        send = lambda text: self.ask("/api/save", json.dumps({"markdown": text}).encode())
        self.assertEqual(send("随便一句话")[0], 400)
        code, text = send("---\n主题: 租房\n标题: 看房\n---\n\n想住得近。")
        self.assertEqual(code, 200)
        self.assertEqual(self.get("doc", id=json.loads(text)["id"])[1]["topic"], "租房")
        for p, data in before.items():
            self.assertEqual(p.read_bytes(), data)


if __name__ == "__main__":
    unittest.main()
