import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

APP = Path(__file__).resolve().parents[1]


def module(name):
    spec = importlib.util.spec_from_file_location(name, APP / f"{name}.py")
    found = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(found)
    return found


ui, mcp = module("web_ui"), module("knowledge_mcp")
links = ui.memory
FACT, WHY = "周末喜欢去湖边划船", "说的是同一条船"


class MemoryLinks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = ui.av.VAULT = mcp.av.VAULT = Path(tmp.name).resolve() / "vault"
        self.copy = Path(tmp.name).resolve() / "copy"
        for name, text in {
            "config/config.json": json.dumps({"language": "zh", "shared_copy_folder": str(self.copy)}),
            "knowledge/topics/买船.md": "---\n主题: 买船\n别名: 小船, Boat Plan\n一句话: 在看二手船\n更新时间: 2026-12-24 10:00\n---\n\n## 现状\n\n在看。\n\n## 下一步\n\n- 试船",
            "对话总结/露营.md": "---\n主题: 露营\n标题: 选帐篷\n---\n\n想买双人帐篷。",
            "app/prompts/summary.zh.md": "请总结",
        }.items():
            p = self.vault / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        ui.profile.last = None
        self.server = ui.serve(0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        ui.profile.change({"do": "import", "text": f"- [兴趣与审美] {FACT} | 依据：推断 | 日期：未知 | 原话：无\n- [怎么和我配合] 回答要短 | 依据：原话 | 日期：未知 | 原话：说短一点", "source": "ChatGPT"})
        self.boat, self.short = [e["id"] for e in ui.profile.load()["entries"]]

    def ask(self, path="links", code=200, **asked):
        request = Request(f"http://127.0.0.1:{self.server.server_address[1]}/api/{path}", data=json.dumps(asked).encode() if asked else None, headers={"X-Vault-Key": self.server.key})
        try:
            with urlopen(request) as r:
                got, text = r.status, r.read().decode()
        except HTTPError as e:
            with e:
                got, text = e.code, e.read().decode()
        self.assertEqual(got, code, text)
        return json.loads(text)

    def of(self, id):
        return next(e for e in self.ask()["entries"] if e["id"] == id)

    def test_a_suggestion_waits_and_a_refusal_stays(self):
        r = links.suggest(f"{self.boat} | Boat plan | {WHY}\n{self.boat}｜买船｜重复\n{self.short} | 没有这件事 | 无\nffff | 买船 | 无\n{self.short} | 露营 |", "Codex")
        self.assertEqual((r["added"], r["known"], len(r["unread"])), (1, 1, 3))
        self.assertEqual(self.of(self.boat)["links"], [{"matter": "买船", "found": True, "why": WHY, "by": "Codex", "sure": False}])
        self.assertFalse(self.of(self.boat)["confirmed"])
        self.ask(do="confirm", id=self.boat)
        self.assertTrue(self.of(self.boat)["links"][0]["sure"])
        self.assertFalse(self.of(self.boat)["confirmed"])  # agreeing to a link is not agreeing to the entry
        self.ask(do="refuse", id=self.boat, matter="小船")
        self.assertEqual(self.of(self.boat)["links"], [])
        self.assertEqual(links.suggest(f"{self.boat} | 买船 | 再来", "Codex")["added"], 0)
        self.ask(do="add", id=self.boat, matter="小船")
        self.assertEqual([(x["matter"], x["sure"]) for x in self.of(self.boat)["links"]], [("买船", True)])

    def test_links_go_when_the_entry_goes(self):
        links.suggest(f"{self.boat} | 买船 | {WHY}", "Codex")
        self.assertNotIn(FACT, (self.vault / links.STORE).read_text())
        self.ask("about", do="remove", id=self.boat)
        self.assertEqual([e["id"] for e in self.ask()["entries"]], [self.short])
        self.ask(code=404, do="confirm", id=self.boat)

    def test_nothing_reaches_other_apps_or_copied_text(self):
        links.suggest(f"{self.boat} | 买船 | {WHY}\n{self.short} | 露营 | {WHY}", "Codex")
        for id in [self.boat, self.short]:  # even when everything is confirmed
            self.ask("about", do="confirm", id=id)
            self.ask(do="confirm", id=id)
        self.assertEqual(ui.av.share_copies(), [])
        given = [p.read_text() for p in self.copy.rglob("*") if p.is_file()]
        self.assertTrue(any("在看二手船" in x for x in given))
        given += [mcp.list_topics(), mcp.summary_format(), *(mcp.search_knowledge(q) for q in ["买船", "划船", WHY]), *(mcp.read_document(d["id"]) for d in mcp.documents())]
        given += [json.dumps(self.ask(f"{path}?{urlencode({key: name})}"), ensure_ascii=False) for name in ["买船", "露营"] for path, key in [("matter", "name"), ("export", "name"), ("bundle", "topic")]]
        for text in given:
            for private in [FACT, "回答要短", WHY, self.boat]:
                self.assertNotIn(private, text.replace("没有找到和“" + WHY, ""))

    def test_how_far_an_entry_can_be_traced(self):
        entry = ui.profile.entry("fun", "收藏旧相机", chat="c-1", refs=["0123456789abcdef.json#memories.memories.0"])
        data = ui.profile.load()
        data["entries"].append(entry)
        ui.profile.store(data)
        self.assertEqual({k: self.of(entry["id"])[k] for k in ["export", "waiting", "chat"]}, {"export": True, "waiting": True, "chat": ""})
        (self.vault / "index").mkdir()
        conn = ui.av.db()
        conn.execute("INSERT INTO sessions(id,tool,title) VALUES(?,'chatgpt','相机')", (ui.profile.chat_id(entry),))
        conn.commit()
        conn.close()
        self.assertEqual({k: self.of(entry["id"])[k] for k in ["waiting", "chat"]}, {"waiting": False, "chat": ui.profile.chat_id(entry)})

    def test_a_vanished_matter_is_shown_as_such(self):
        links.suggest(f"{self.short} | 露营 | {WHY}", "Codex")
        (self.vault / "对话总结/露营.md").unlink()
        self.assertEqual([(x["matter"], x["found"]) for x in self.of(self.short)["links"]], [("露营", False)])

    def test_damage_and_bad_requests_change_nothing(self):
        self.ask(code=400, do="add", id=self.boat, matter="没有这件事")
        self.ask(code=400, do="refuse", id=self.boat)
        self.ask(code=400, do="other", id=self.boat)
        p = self.vault / links.STORE
        p.write_text('{"links": [{}]}')
        self.ask(code=400)
        self.ask(code=400, do="add", id=self.boat, matter="买船")
        self.assertEqual(p.read_text(), '{"links": [{}]}')

    def test_the_command_can_only_suggest(self):
        file = self.vault / "links.txt"
        file.write_text(f"{self.boat} | 买船 | {WHY}")
        with mock.patch.object(sys, "argv", ["memory_links.py", "suggest", "--by", "Codex", "--file", str(file)]), mock.patch("builtins.print"):
            self.assertEqual(links.main(), 0)
        self.assertEqual([x["state"] for x in links.load()], ["suggested"])
        bad = subprocess.run([sys.executable, str(APP / "memory_links.py"), "confirm"], capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)


if __name__ == "__main__":
    unittest.main()
