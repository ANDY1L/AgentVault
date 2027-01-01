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

    def get(self, name, /, **args):
        code, text = self.ask(f"/api/{name}?" + urlencode(args))
        return code, json.loads(text)

    def test_keywords_come_the_most_recently_used_first(self):
        # Dated by when the conversation took place, so an old one saved today does not jump ahead.
        for name, topic, words, day in [("a", "买自行车", "车锁、续航", "2026-03-01"), ("b", "买自行车", "头盔", "2025-01-01"), ("c", "学做饭", "菜谱、续航", "2026-06-01")]:
            (self.vault / f"对话总结/{name}.md").write_text(f"---\n主题: {topic}\n标题: {name}\n关键词: {words}\n存入时间: 2026-12-30 10:00\n对话日期: {day}（已确认）\n---\n\n正文。")
        found = self.get("knowledge")[1]
        words = [w for w in found["words"] if w in ("车锁", "续航", "头盔", "菜谱")]
        self.assertEqual((set(words[:2]), words[2:]), ({"菜谱", "续航"}, ["车锁", "头盔"]))
        bike = next(m for m in found["matters"] if m["name"] == "买自行车")["keywords"]
        self.assertLess(bike.index("车锁"), bike.index("头盔"))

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

    def test_a_keyword_leads_to_the_thinking_the_points_and_what_is_open(self):
        for name, text in {
            "对话总结/车一.md": "---\n主题: 买车\n标题: 先看新车\n对话日期: 2026-08-03（不确定）\n关键词: 特斯拉, 贷款\n---\n\n## 一句话：这次我在想什么\n\n想买特斯拉。\n\n## 我是怎么一步步想过来的\n\n### 1. 先算钱\n\n特斯拉要多少钱？" + SECRET + "\n\n### 2. 再看保险\n\n保险太贵。\n\n## 当时还没想明白的\n\n- 特斯拉值不值\n\n## 还没做完的事\n\n无",
            "对话总结/车二.md": "---\n主题: 看二手\n标题: 二手\n---\n\n## 随便一节\n\n特斯拉折旧快。",
            "knowledge/topics/买车.md": "---\n主题: 买车\n别名: 购车\n一句话: 还没定\n更新时间: 2026-12-24 10:00\n---\n\n## 现状\n\n没买。\n\n## 未解决的问题\n\n- 特斯拉还是丰田\n  - 看保险\n- 贷多少\n\n## 下一步\n\n- 无\n\n## 来源\n\n- `对话总结/车二.md` 特斯拉",
        }.items():
            (self.vault / name).write_text(text)
        everything = {m["name"]: m for m in self.get("knowledge")[1]["matters"]}
        self.assertEqual(set(everything), {"买车", "图书证办理", "买自行车"})
        self.assertEqual([o["text"] for o in everything["买车"]["open"]], ["特斯拉还是丰田\n  - 看保险", "贷多少"])
        found = self.get("keyword", q="特斯拉")[1]["matters"]
        self.assertEqual([m["name"] for m in found], ["买车"])
        said = found[0]["said"]
        self.assertEqual([(said[k]["count"]) for k in ["thinking", "key", "open"]], [1, 2, 2])
        self.assertEqual((said["thinking"]["shown"][0]["stage"], said["thinking"]["shown"][0]["day"]), ("先算钱", "2026-08-03"))
        code, page = self.get("matter", name="买车")
        self.assertEqual([[s["title"] for s in t["stages"]] for t in page["talks"]], [["先算钱", "再看保险"], ["随便一节"]])
        self.assertEqual((code, page["now"], page["talks"][0]["undone"]), (200, "没买。", ""))
        self.assertNotIn(SECRET, json.dumps([found, page]))
        self.assertEqual(self.get("matter", name="没有")[0], 404)
        self.assertEqual(self.get("keyword", q=" ")[1]["matters"], [])

    def test_what_the_user_writes_is_kept_apart_and_can_be_undone(self):
        (self.vault / "knowledge/topics/图书证.md").write_text("---\n主题: 图书证办理\n更新时间: 2026-12-24 10:00\n---\n\n## 现状\n\n交了。\n\n## 未解决的问题\n\n- 要带照片吗\n- 多久能办好\n")
        before = {p: p.read_bytes() for p in self.vault.rglob("*.md")}

        def send(code=200, **asked):
            got, text = self.ask("/api/mine", json.dumps(asked).encode())
            self.assertEqual(got, code, text)
            return json.loads(text)
        open_now = lambda: [o["text"] for m in self.get("knowledge")[1]["matters"] if m["name"] == "图书证办理" for o in m["open"]]
        id = send(do="add", matter="图书证办理", question="要带照片吗", text="带一张蓝底的")["id"]
        send(do="edit", id=id, matter="图书证办理", text="带两张蓝底的")
        self.assertEqual([t["text"] for t in self.get("matter", name="图书证办理")[1]["mine"]], ["带两张蓝底的"])
        self.assertEqual(len(self.get("keyword", q="蓝底")[1]["thoughts"]), 1)
        for name, args in [("bundle", {"topic": "图书证办理"}), ("export", {"name": "图书证办理"})]:
            self.assertIn("带两张蓝底的", self.get(name, **args)[1]["text"])
        self.assertIn("带两张蓝底的", (self.vault / ui.MINE).with_suffix(".md").read_text())
        send(do="remove", id=id)
        self.assertEqual(self.get("knowledge")[1]["thoughts"], [])
        send(do="restore", id=id)
        self.assertEqual(self.get("knowledge")[1]["thoughts"][0]["question"], "要带照片吗")
        send(do="settle", matter="图书证办理", text="要带照片吗")
        self.assertEqual(open_now(), ["多久能办好"])
        send(do="reopen", matter="图书证办理", text="要带照片吗")
        self.assertEqual(len(open_now()), 2)
        send(do="star", matter="图书证办理")
        self.assertTrue(next(m for m in self.get("knowledge")[1]["matters"] if m["name"] == "图书证办理")["starred"])
        for bad in [{"do": "add", "text": " "}, {"do": "add", "text": SECRET}, {"do": "add", "text": 5}, {"do": "wipe"}, {"do": "add", "text": "长" * 20001}]:
            send(400, **bad)
        send(404, do="remove", id="没有")
        self.assertEqual(self.ask("/api/mine", b"[]")[0], 400)
        self.assertEqual(self.ask("/api/mine", b"{}", X_Vault_Key="wrong")[0], 401)
        for p, data in before.items():
            self.assertEqual(p.read_bytes(), data)
        (self.vault / ui.MINE).write_text("{坏了")
        send(400, do="add", text="新的")
        self.assertEqual((self.vault / ui.MINE).read_text(), "{坏了")

    def test_a_topic_can_be_chosen_thought_about_and_finished(self):
        def send(code=200, **asked):
            got, text = self.ask("/api/mine", json.dumps(asked).encode())
            self.assertEqual(got, code, text)
        self.assertEqual(self.get("ideas")[1]["topics"], [])
        path = self.vault / ui.IDEAS
        path.parent.mkdir(parents=True, exist_ok=True)
        good = {"topics": [{"id": "slow", "title": "为什么想慢一点？" + SECRET, "matter": "买自行车", "questions": ["慢给谁看？"], "quotes": [{"text": "每天骑车", "day": "2026-10-02"}]}, {"id": "far", "title": "想骑多远？", "questions": []}]}
        path.write_text(json.dumps(good))
        before = path.read_bytes()
        code, page = self.get("ideas")
        self.assertEqual((code, page["topics"][1]["minutes"], page["picked"]), (200, 15, None))
        self.assertNotIn(SECRET, json.dumps(page))
        send(do="pick", topic="slow")
        self.assertEqual(self.get("ideas")[1]["picked"]["id"], "slow")
        send(do="add", topic="slow", matter="买自行车", question="慢给谁看？", text="给自己看")
        self.assertEqual(self.get("knowledge")[1]["thoughts"][0]["topic"], "slow")
        send(do="finish", topic="far")
        self.assertEqual(self.get("ideas")[1]["picked"]["id"], "slow")
        send(do="finish", topic="slow")
        page = self.get("ideas")[1]
        self.assertEqual((page["picked"], [x["id"] for x in page["finished"]]), (None, ["slow", "far"]))
        self.assertIn("想骑多远？", (self.vault / ui.MINE).with_suffix(".md").read_text())
        send(do="unfinish", topic="slow")
        self.assertEqual([x["id"] for x in self.get("ideas")[1]["finished"]], ["far"])
        send(404, do="pick", topic="没有")
        send(400, do="pick")
        self.assertEqual(path.read_bytes(), before)
        self.assertIn(str(path), self.get("ideas-prompt")[1]["text"])
        for bad in ["{坏了", "[]", '{"topics": [{"id": "a"}]}', json.dumps({"topics": good["topics"] * 2})]:
            path.write_text(bad)
            self.assertEqual(self.get("ideas")[0], 400, bad)
            self.assertEqual(self.get("knowledge")[0], 200)
        send(do="add", topic="slow", text="选题文件坏了也能记")

    def test_own_words_come_back(self):
        (self.vault / "对话总结/话.md").write_text("---\n主题: 买自行车\n标题: 话\n对话日期: 2026-10-02\n---\n\n## 最能代表我当时想法的原话\n\n1. 「我其实只是想每天骑车上班」\n2. 「好」\n")
        self.assertEqual([(q["text"], q["day"]) for q in self.get("quotes")[1]["quotes"]], [("我其实只是想每天骑车上班", "2026-10-02")])

    def test_old_words_come_with_what_was_going_on(self):
        note = "---\n主题: 买自行车\n标题: 话\n对话日期: 2026-10-02\n存入时间: %s\n---\n\n## 一句话：这次我在想什么\n\n想换个上班的办法。\n\n## 我是怎么一步步想过来的\n\n### 1. 先算路程\n\n「%s」\n\n## 最能代表我当时想法的原话\n\n1. 「%s」\n"
        for name, saved, said in [("旧", "2026-10-10 10:00", "我其实只是想每天骑车上班"), ("新", "2026-12-01 10:00", "下雨天我还是想骑车去")]:
            (self.vault / f"对话总结/{name}.md").write_text(note % (saved, said, said))
        all = self.get("quotes")[1]["quotes"]
        self.assertEqual({q["text"] for q in all}, {"我其实只是想每天骑车上班", "下雨天我还是想骑车去"})
        self.assertIn("想换个上班的办法。", all[0]["background"])
        self.assertIn("先算路程", all[0]["background"])
        path = self.vault / ui.WORDS
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"updated": "2026-11-01 00:00", "quotes": [{"text": "每天骑车", "day": "2026-10-02", "matter": "没有这件事", "background": "当时刚搬家。" + SECRET}]}))
        got = self.get("quotes")[1]["quotes"]
        self.assertEqual([(q["text"], q["matter"]) for q in got], [("每天骑车", ""), ("下雨天我还是想骑车去", "买自行车")])
        self.assertIn("当时刚搬家。", got[0]["background"])
        self.assertNotIn(SECRET, json.dumps(got))
        path.write_text("{坏了")
        self.assertEqual(len(self.get("quotes")[1]["quotes"]), 2)
        self.assertEqual(path.read_text(), "{坏了")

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
