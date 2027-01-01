import ast
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import unittest
import unittest.mock
from urllib.parse import quote
from urllib.request import Request, urlopen

APP = Path(__file__).resolve().parents[1]
CHINESE = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")


def load(name):
    spec = importlib.util.spec_from_file_location(name, APP / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


av, mcp, ui = load("agentvault"), load("knowledge_mcp"), load("web_ui")
NOTE = "---\nTopic: Garden\nCategory: Home\nTitle: Choosing plants\nSource: ChatGPT\nKeywords: tomato\n---\n\n## In one line: what I was thinking about\n\nWhich plants survive the winter."
PAGE = "---\nTopic: Garden\nAliases: yard\nIn one line: planning beds\nUse when: asking about plants\n---\n\n## Current state\n\nPlanning\n\n## Next steps\n\nBuy seeds\n\n## My notes\n\nI like roses best\n"


class Languages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Path(tmp.name).resolve() / "vault"
        chats = Path(tmp.name).resolve() / "claude/projects/p"
        chats.mkdir(parents=True)
        (chats / "a.jsonl").write_text(json.dumps({"type": "user", "sessionId": "a", "cwd": "/p", "timestamp": "2026-01-01T00:00:00Z", "message": {"role": "user", "content": "From now on always water the garden at night"}}) + "\n")
        for name in ["config", "index", ".tmp"]:
            (self.vault / name).mkdir(parents=True)
        for m in [av, mcp.av, ui.av]:
            m.VAULT = self.vault
        av.write_json(self.vault / "config/config.json", {"min_free_bytes": 1, "sources": [{"tool": "claude-code", "root": str(chats.parents[1])}]})

    def files(self):
        return {p.relative_to(self.vault).as_posix(): p.read_text() for p in self.vault.rglob("*") if p.suffix in {".md", ".html"}}

    def test_a_new_vault_is_english_throughout(self):
        self.assertEqual(av.collect(auto_backup=False)["errors"], [])
        self.assertIn("Saved. Category: Home; topic: Garden", av.save_note(NOTE)["message"])
        av.save_topic(PAGE, "codex", 0)
        av.confirm_rule(av.learn("Water at night", "always water the garden at night", "codex")["id"], True)
        av.collect(auto_backup=False, rebuild=True)
        for name, text in self.files().items():
            self.assertIsNone(CHINESE.search(name + text), name)
        self.assertLessEqual({"summaries/index.md", "knowledge/topics/index.md", "knowledge/topics/changes.md", "knowledge/my-rules.md", "Open AgentVault.html"}, set(self.files()))
        for text in [av.resume("garden"), av.resume("nothing like this"), av.pending(), av.check_topics(), av.check_search().split("[", 1)[0], av.note_prompt(), av.recall_notes("garden")[0], json.dumps(av.shared_files(), ensure_ascii=False), av.clean_preview(), json.dumps(mcp.tools(), ensure_ascii=False), mcp.list_topics(), mcp.search_knowledge("garden")]:
            self.assertIsNone(CHINESE.search(text), text[:300])
        self.assertEqual(av.note_gist(av.load_notes()[0]["body"]), "Which plants survive the winter.")
        self.assertIn("Current state", mcp.read_document("topics/Garden.md"))

    def test_english_pages_have_the_same_safeguards(self):
        av.save_topic(PAGE, "codex", 0)
        with self.assertRaisesRegex(ValueError, "now at version 1"):
            av.save_topic(PAGE, "claude-code", 0)
        with self.assertRaisesRegex(ValueError, "My notes"):
            av.save_topic(PAGE.replace("I like roses best", "The user likes roses"), "claude-code", 1)
        with self.assertRaisesRegex(ValueError, "missing sections: Next steps"):
            av.save_topic(PAGE.replace("## Next steps", "## Later"), "claude-code", 1)
        with self.assertRaisesRegex(ValueError, "still holds the prompt"):
            av.save_note(av.note_prompt())
        said = av.save_topic(PAGE.replace("Planning", "The user said “I never said this at all”"), "claude-code", 1)["message"]
        self.assertIn("quote was not found", said)
        self.assertEqual(av.load_topics()[0]["version"], 2)

    def test_switching_changes_messages_but_not_what_is_saved(self):
        av.collect(auto_backup=False)
        av.save_note(NOTE)
        av.save_topic(PAGE, "codex", 0)
        kept = [av.load_notes()[0]["path"], av.load_topics()[0]["path"]]
        before = [p.read_bytes() for p in kept]
        names = set(self.files())
        self.assertIn("已切换为中文", av.set_language("zh"))
        self.assertIn("从这里开始", (self.vault / "START-HERE.md").read_text())
        self.assertEqual([p.read_bytes() for p in kept], before)
        self.assertEqual(set(self.files()), names)
        self.assertEqual((av.load_notes()[0]["topic"], av.load_topics()[0]["name"]), ("Garden", "Garden"))
        self.assertEqual(list(self.vault.glob("*.command")), [])
        self.assertIn("版本 1", av.resume("garden"))
        av.set_language("en")
        self.assertIn("start here", (self.vault / "START-HERE.md").read_text())
        self.assertEqual(set(self.files()), names)
        self.assertEqual(len(av.config()["sources"]), 1)
        with self.assertRaises(ValueError):
            av.set_language("fr")

    def test_a_chinese_vault_is_english_until_chosen_and_keeps_its_folders(self):
        (self.vault / "对话总结").mkdir()
        self.assertEqual(av.language(), "en")
        av.set_language("zh")
        av.save_note("---\n主题: 花园\n标题: 选植物\n---\n\n想种玫瑰。")
        av.set_language("en")
        self.assertIn("Saved", av.save_note(NOTE)["message"])
        self.assertFalse((self.vault / "summaries").exists())
        self.assertEqual({n["topic"] for n in av.load_notes()}, {"花园", "Garden"})
        self.assertIn("# Conversation summaries", (self.vault / "对话总结/目录.md").read_text())

    def test_a_new_vault_in_chinese_has_english_names(self):
        av.set_language("zh")
        av.save_note("---\n主题: 花园\n标题: 选植物\n---\n\n想种玫瑰。")
        av.collect(auto_backup=False)
        self.assertIn("对话总结目录", (self.vault / "summaries/index.md").read_text())
        self.assertEqual([x for x in self.files() if not x.isascii()], [av.load_notes()[0]["path"].relative_to(self.vault).as_posix()])

    def begun_in_chinese(self):
        """A vault with everything that an older version named in Chinese, used in Chinese."""
        for old in [self.vault / "对话总结", self.vault / "knowledge/topics/历史版本", self.vault / "knowledge/附件/旅行"]:
            old.mkdir(parents=True)
        av.set_language("zh")
        av.collect(auto_backup=False)
        av.save_note("---\n主题: 花园\n类别: 家\n标题: 选植物 (春)\n---\n\n想种玫瑰。")
        av.classify("花园", "生活")
        (self.vault / "对话总结/总结提示词.md").write_text("我自己的提示词")
        (self.vault / "knowledge/附件/旅行/地图.txt").write_text("x")
        note = av.load_notes()[0]["path"].name
        body = f"见 对话总结/{note}、[总结](../../对话总结/{quote(note)})、`knowledge/附件/旅行/地图.txt`、[图](../附件/旅行/地图.txt)、{self.vault}/对话总结/{note}。\n\n对话总结/主题页都要看；目录.md 是另一个文件；对话总结/没有.md"
        self.page = f"---\n主题: 花园\n---\n\n## 现状\n\n{body}\n\n## 下一步\n\n买种子\n\n## 我的补充\n\n我记在 对话总结/{note}\n"
        av.save_topic(self.page, "codex", 0)
        av.save_topic(self.page, "codex", 1)
        av.confirm_rule(av.learn("晚上浇水", "always water the garden at night", "codex")["id"], True)
        av.collect(auto_backup=False, rebuild=True)
        for x in av.OLDER_LAUNCHERS:
            p, text = av.older_launcher(x)
            p.parent.mkdir(exist_ok=True)
            p.write_text(text)
        av.keep_private("花园")
        return note

    def everything(self):
        return {p.relative_to(self.vault).as_posix(): p.read_bytes() for p in self.vault.rglob("*") if p.is_file() and not p.relative_to(self.vault).as_posix().startswith(("index/", ".tmp/", "logs/"))}

    def test_an_older_vault_can_get_english_names_and_go_back(self):
        note = self.begun_in_chinese()
        before = self.everything()
        also = ["knowledge/附件=knowledge/attachments"]
        said = av.english_names(also)
        self.assertEqual(self.everything(), before)
        for old, new in [("对话总结", "summaries"), ("对话总结/目录.md", "summaries/index.md"), ("knowledge/topics/历史版本", "knowledge/topics/history"), ("维护工具/立即采集.command", "launchers/Collect now.command"), ("knowledge/附件", "knowledge/attachments")]:
            self.assertIn(f"  {old}  ->  {new}\n", said)
        self.assertIn("更正了 1 个文件", av.english_names(also, apply=True))
        after = self.everything()
        self.assertEqual({x for x in after if not x.isascii()}, {f"summaries/{note}", "knowledge/topics/花园.md", "knowledge/attachments/旅行/地图.txt", *(x for x in after if x.startswith("knowledge/topics/history/"))})
        self.assertEqual(after[f"summaries/{note}"], before[f"对话总结/{note}"])
        self.assertEqual(after["summaries/summary-prompt.md"].decode(), "我自己的提示词")
        page = after["knowledge/topics/花园.md"].decode()
        for text in [f"见 summaries/{note}、[总结](../../summaries/{quote(note)})、`knowledge/attachments/旅行/地图.txt`、[图](../attachments/旅行/地图.txt)、{self.vault}/summaries/{note}。", "对话总结/主题页都要看；目录.md 是另一个文件；对话总结/没有.md", f"我记在 对话总结/{note}"]:
            self.assertIn(text, page)
        # The language, the grouping and what is held back are as they were.
        self.assertEqual((av.language(), av.load_notes()[0]["category"], av.outside(av.load_topics(), av.load_notes())), ("zh", "生活", ([], [])))
        self.assertIn("我自己的提示词", av.note_prompt())
        self.assertIn("summaries/index.md", (self.vault / "START-HERE.md").read_text())
        self.assertEqual(av.collect(auto_backup=False, rebuild=True)["errors"], [])
        self.assertFalse((self.vault / "对话总结").exists())
        self.assertIn("什么都没改", av.english_names(apply=True))
        av.save_note("---\n主题: 院子\n标题: 围栏\n---\n\n要修。")
        later = next(n["path"].name for n in av.load_notes() if n["topic"] == "院子")
        av.undo_english_names()
        back = self.everything()
        self.assertIn(f"对话总结/{later}", back)
        changing = {f"对话总结/{later}", "对话总结/目录.md", "START-HERE.md", "STATUS.md", "打开知识库.html", "config/config.json"}
        self.assertEqual({k: v for k, v in back.items() if k not in changing}, {k: v for k, v in before.items() if k not in changing})
        with self.assertRaisesRegex(ValueError, "没有可以撤销的"):
            av.undo_english_names()

    def test_renaming_changes_nothing_when_something_is_in_the_way(self):
        self.begun_in_chinese()
        (self.vault / "knowledge/my-rules.md").write_text("mine")
        before = self.everything()
        for also in [[], ["knowledge/附件=app/x"], ["knowledge/附件=../x"], ["knowledge/none=knowledge/x"]]:
            with self.assertRaises(ValueError):
                av.english_names(also, apply=True)
        (self.vault / "knowledge/my-rules.md").unlink()
        real = os.rename
        with unittest.mock.patch.object(av.os, "rename", side_effect=lambda a, b: real(a, b) if Path(b).name != "history" else (_ for _ in ()).throw(OSError("no"))), self.assertRaises(OSError):
            av.english_names(apply=True)
        before.pop("knowledge/my-rules.md")
        self.assertEqual(self.everything(), before)

    def test_an_app_may_go_on_using_the_older_inbox(self):
        copy = self.vault.parent / "copy"
        self.begun_in_chinese()
        cfg = av.config()
        av.write_json(self.vault / "config/config.json", {**cfg, "shared_copy_folder": str(copy)})
        self.assertEqual(av.share_copies(), [])
        (copy / "写回/已存入/以前.md").write_text("x")
        av.english_names(apply=True)
        self.assertEqual({p.name for p in copy.iterdir()}, {"00-read-me-first.md", "01-summary-format.md", "inbox"})
        self.assertEqual((copy / "inbox/saved/以前.md").read_text(), "x")
        (copy / "写回").mkdir()
        (copy / "写回/新.md").write_text("---\n主题: 鱼\n标题: 鱼缸\n---\n\n养鱼。")
        os.utime(copy / "写回/新.md", (0, 0))
        self.assertEqual(av.share_copies(), [])
        self.assertIn("鱼", av.topic_names())
        self.assertFalse((copy / "写回").exists())

    def test_what_the_user_writes_can_be_in_any_language(self):
        words = {"Jardín": "¿Qué plantas sobreviven?", "Сад": "Какие растения выживут зимой", "बगीचा": "कौन से पौधे", "สวน": "ปลูกต้นไม้อะไรดี", "حديقة": "أي نباتات تعيش", "정원": "어떤 식물이 살아남을까"}
        for topic, text in words.items():
            av.save_note(f"---\nTopic: {topic}\nTitle: {text}\nKeywords: a، b\n---\n\n## In one line\n\n{text}")
            av.save_topic(f"---\nTopic: {topic}\nIn one line: {text}\n---\n\n## Current state\n\n{text}\n\n## Next steps\n\n-\n", "codex", 0)
        self.assertEqual({t["name"] for t in av.load_topics()}, set(words))
        for topic, text in words.items():
            self.assertTrue((self.vault / f"knowledge/topics/{topic}.md").is_file(), topic)
            self.assertEqual(av.search(text)[0]["project"], topic)
            self.assertEqual([n["topic"] for n in av.find_notes(topic, av.load_notes())[0]], [topic])
            self.assertEqual(av.similarity(text, text), 1)
        self.assertEqual(av.split_names("a، b"), ["a", "b"])
        for language in ["en", "zh"]:
            self.assertRegex((APP / f"prompts/summary.{language}.md").read_text(), "language I mainly used|主要使用的语言")

    def test_the_web_page_can_switch(self):
        server = ui.serve(0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        at = f"http://127.0.0.1:{server.server_address[1]}"
        with urlopen(at) as r:
            self.assertIn('<html lang="en">', r.read().decode())
        with urlopen(Request(at + "/api/language", data=b'{"language": "zh"}', headers={"X-Vault-Key": server.key})) as r:
            self.assertIn("已切换为中文", json.loads(r.read())["message"])
        with urlopen(at) as r:
            self.assertIn('<html lang="zh">', r.read().decode())

    def test_both_languages_say_the_same_values(self):
        """Each pair must use the same variables, and the English half must be English."""
        pairs = 0
        for path in [APP / "agentvault.py", APP / "knowledge_mcp.py", APP / "web_ui.py"]:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "L" and len(node.args) == 2 and all(isinstance(a, (ast.JoinedStr, ast.Constant)) for a in node.args):
                    english, chinese = node.args
                    names = [{n.id for n in ast.walk(a) if isinstance(n, ast.Name)} - {"quote", "relative_link", "os"} for a in node.args]
                    self.assertEqual(*names, f"{path.name}:{node.lineno}")
                    words = "".join(n.value for n in ast.walk(english) if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value not in av.FIELDS and not n.value.startswith("[「“]"))
                    self.assertIsNone(CHINESE.search(words), f"{path.name}:{node.lineno}")
                    pairs += 1
        self.assertGreater(pairs, 400)

    def test_launchers_match(self):
        actions = {p.read_text().split()[-1] for p in (APP.parent / "launchers").glob("*.command")}
        self.assertTrue(all(p.name.isascii() for p in (APP.parent / "launchers").iterdir()))
        self.assertEqual(actions, set(av.OLDER_LAUNCHERS))
        script = (APP / "launch.sh").read_text()
        for action in actions:
            self.assertRegex(script, rf"(?m)^  (.*\|)?{action}(\|.*)?\)$")
        self.assertEqual(subprocess.run(["/bin/zsh", "-n", str(APP / "launch.sh")]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
