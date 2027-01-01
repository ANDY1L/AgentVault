"""Switching to another AI or account: what is handed over, how much of it, and what stays back."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_knowledge_mcp import mcp  # noqa: E402
import tempfile  # noqa: E402

av = mcp.av


def note(topic, title, ending):
    return f"---\n主题: {topic}\n标题: {title}\n来源: ChatGPT\n对话日期: 2026-03-01\n---\n\n## 一句话：这次我在想什么\n{title}的想法\n\n## 我是怎么一步步想过来的\n很长的经过{title}\n\n## 最后停在哪里\n{ending}\n"


class Handover(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.vault = av.VAULT = self.home / "vault"
        for name, text in {
            "config/config.json": json.dumps({"language": "zh"}),
            "knowledge/topics/露营.md": "---\n主题: 露营\n一句话: 还在挑帐篷\n更新时间: 2026-03-02 10:00\n---\n\n## 现状\n\n看中两款帐篷。\n\n## 决定和原因\n\n不买充气款。\n\n## 下一步\n\n周末去店里。\n",
            "knowledge/manual/about-me.md": "# 关于我\n\n说明\n\n## 兴趣与审美\n\n- 喜欢安静的地方\n",
            "knowledge/rules.json": json.dumps([{"id": "R1", "rule": "回答用中文", "date": "2026-01-01", "topic": "", "quote": "x", "source": "a", "by": "codex"}, {"id": "R2", "rule": "价格写人民币", "date": "2026-01-01", "topic": "露营", "quote": "x", "source": "a", "by": "codex"}], ensure_ascii=False),
            "summaries/帐篷.md": note("露营", "比较帐篷", "倾向小的那款"),
            "summaries/体检.md": note("体检安排", "周末体检", "露营前先去体检，password: abc12345"),
        }.items():
            path = self.vault / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def test_three_levels_rules_and_about_me(self):
        short, standard = (av.recall_notes("露营", detail=d)[0] for d in ["short", "standard"])
        for text in [short, standard]:
            for wanted in ["回答用中文", "价格写人民币", "看中两款帐篷", "周末去店里", "倾向小的那款"]:
                self.assertIn(wanted, text)
            self.assertNotIn("喜欢安静", text)
        self.assertNotIn("很长的经过", short)
        self.assertNotIn("不买充气款", short)
        self.assertIn("很长的经过", standard)
        self.assertIn("喜欢安静", av.recall_notes("露营", about=True)[0])
        self.assertNotIn("abc12345", standard)
        with self.assertRaises(ValueError):
            av.recall_notes("露营", detail="huge")

    def test_private_topic_stays_out_of_a_paste_unless_asked_for(self):
        av.keep_private("体检安排")
        with self.assertRaisesRegex(ValueError, "没有找到"):
            av.recall_notes("不存在的事")
        (self.vault / "summaries/菜.md").write_text(note("做饭", "菜单", "先去体检再定菜单"), encoding="utf-8")
        text, used, skipped = av.recall_notes("先去体检")
        self.assertIn("菜单", text)
        self.assertNotIn("周末体检", text)
        self.assertTrue(any("体检" in x for x in skipped))
        self.assertIn("周末体检", av.recall_notes("体检安排")[0])

    def chat(self, title, *messages):
        (self.vault / "index").mkdir(exist_ok=True)
        conn = av.db()
        conn.execute("INSERT INTO sessions(id,session_id,tool,title,updated,project,transcript,hidden) VALUES(?,?,'chatgpt',?,'2026-03-01T00:00:00+00:00','','transcripts/chatgpt/x.md','')", (title, title, title))
        for seq, (role, body) in enumerate(messages, 1):
            conn.execute("INSERT INTO messages(session_id,seq,role,body,timestamp,kind) VALUES(?,?,?,?,'2026-03-01T00:00:00+00:00','')", (title, seq, role, body))
        conn.commit()
        conn.close()

    def test_a_private_topic_needs_its_whole_name_and_its_chats_stay_out(self):
        av.keep_private("体检安排")
        self.chat("体检结果", ("user", "体检结果怎么看"), ("assistant", "先看血常规"))
        self.chat("周末计划", ("user", "周末计划怎么排"), ("assistant", "可以放在体检安排之后"))
        for query in ["体检", "周末体检", "周末计划"]:
            try:
                text = av.recall_notes(query, detail="full")[0]
            except ValueError:
                continue
            for secret in ["abc", "很长的经过周末体检", "血常规", "体检安排之后"]:
                self.assertNotIn(secret, text)
        self.assertIn("很长的经过周末体检", av.recall_notes("体检安排")[0])

    def test_with_private_topics_only_a_full_copy_carries_chats_and_says_so(self):
        av.keep_private("体检安排")
        self.chat("钓鱼装备", ("user", "想买钓鱼竿"), ("assistant", "可以看碳素竿"))
        with self.assertRaisesRegex(ValueError, "没有复制"):
            av.recall_notes("钓鱼")
        warnings = []
        self.assertIn("碳素竿", av.recall_notes("钓鱼", detail="full", warnings=warnings)[0])
        self.assertTrue(warnings)

    def test_covering_numbers_leaves_code_and_timestamps(self):
        for kept in ['password = request.form["password"]', "时间 1700000000004"]:
            self.assertEqual(av.hide(kept), kept)
        for covered in ["password: Summer[2024]!", "password: hunter(2)pass", "password: hunter2secret", "card 4111 1111 1111 1111"]:
            self.assertIn("***", av.hide(covered))

    def test_thoughts_from_the_web_page_are_covered(self):
        path = self.vault / av.MINE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"thoughts": [{"id": "t", "at": "2026-03-01", "matter": m, "question": "", "text": "露营 password: hunter2secret", "topic": ""} for m in ["露营", ""]]}, ensure_ascii=False), encoding="utf-8")
        text = av.resume("露营")
        self.assertIn("露营 password", text.replace("***", "password"))
        self.assertNotIn("hunter2secret", text)

    def test_passwords_in_chat_titles_are_covered(self):
        self.chat("路由器 password: hunter2secret", ("user", "路由器怎么设置"))
        self.assertNotIn("hunter2secret", av.resume("路由器"))
        self.assertNotIn("hunter2secret", av.recall_notes("路由器")[0])

    def test_what_did_not_fit_is_named(self):
        text, used, skipped = av.recall_notes("露营", max_chars=400)
        self.assertTrue(skipped)
        self.assertIn("这次没有带上", text)

    def test_chat_alone_can_be_copied_and_full_carries_both_sides(self):
        self.chat("钓鱼装备", ("user", "想买钓鱼竿，预算三百"), ("assistant", "可以看碳素竿"))
        for detail in ["standard", "full"]:
            text = av.recall_notes("钓鱼", detail=detail)[0]
            self.assertIn("预算三百", text)
            self.assertIn("可以看碳素竿", text)
            self.assertIn("可以看碳素竿", av.resume("钓鱼", detail=detail))
        self.assertNotIn("可以看碳素竿", av.resume("钓鱼", detail="short"))

    def test_handover_carries_rules_and_about_me(self):
        text = av.resume("露营", detail="short")
        for wanted in ["回答用中文", "价格写人民币", "喜欢安静", "周末去店里"]:
            self.assertIn(wanted, text)
        self.assertNotIn("不买充气款", text)
        self.assertIn("不买充气款", av.resume("露营"))

    def test_other_apps_get_the_rules(self):
        self.assertIn("回答用中文", mcp.instructions())
        self.assertIn("价格写人民币", mcp.read_document("主题页/露营.md"))
        self.assertIn("价格写人民币", av.shared_files()[av.N("shared_index")])

    def test_second_account_folder_and_other_agents(self):
        other = self.home / ".claude-work"
        (other / "projects").mkdir(parents=True)
        gemini = self.home / ".gemini/GEMINI.md"
        gemini.parent.mkdir()
        cfg = {"language": "zh", "sources": [{"tool": "claude-code", "root": str(self.home / ".claude")}], "extra_guidance": [str(gemini)]}
        (self.vault / "config/config.json").write_text(json.dumps(cfg), encoding="utf-8")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(av.uncovered_folders(), [str(other)])
            self.assertIn(".claude-work", av.resume("露营"))
        av.update_guidance(cfg)
        self.assertIn("START-HERE.md", gemini.read_text())


if __name__ == "__main__":
    unittest.main()
