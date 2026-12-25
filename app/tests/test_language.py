import ast
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import unittest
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
        av.learn("Water at night", "always water the garden at night", "codex")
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
        self.assertTrue((self.vault / "打开知识库界面.command").stat().st_mode & 0o100)
        self.assertIn("版本 1", av.resume("garden"))
        av.set_language("en")
        self.assertIn("start here", (self.vault / "START-HERE.md").read_text())
        self.assertEqual(set(self.files()), names)
        self.assertEqual(len(av.config()["sources"]), 1)
        with self.assertRaises(ValueError):
            av.set_language("fr")

    def test_a_chinese_vault_stays_chinese_and_keeps_its_folders(self):
        (self.vault / "对话总结").mkdir()
        self.assertEqual(av.language(), "zh")
        av.save_note("---\n主题: 花园\n标题: 选植物\n---\n\n想种玫瑰。")
        av.set_language("en")
        self.assertIn("Saved", av.save_note(NOTE)["message"])
        self.assertFalse((self.vault / "summaries").exists())
        self.assertEqual({n["topic"] for n in av.load_notes()}, {"花园", "Garden"})
        self.assertIn("# Conversation summaries", (self.vault / "对话总结/目录.md").read_text())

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
        self.assertEqual(actions, set(av.LAUNCHERS))
        script = (APP / "launch.sh").read_text()
        for action in actions:
            self.assertRegex(script, rf"(?m)^  (.*\|)?{action}(\|.*)?\)$")
        self.assertEqual(subprocess.run(["/bin/zsh", "-n", str(APP / "launch.sh")]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
