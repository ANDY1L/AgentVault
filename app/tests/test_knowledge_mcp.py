import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "knowledge_mcp.py"
spec = importlib.util.spec_from_file_location("knowledge_mcp", SCRIPT)
mcp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mcp)


class KnowledgeServer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vault = mcp.av.VAULT = Path(self.tmp.name).resolve()
        for name, text in {
            "对话总结/买自行车.md": "---\n主题: 买自行车\n标题: 比较折叠车\n来源: ChatGPT\n关键词: 折叠款\n---\n\n想买 Model K。" + "长" * 25000,
            "对话总结/总结提示词.md": "提示词机密",
            "对话总结/目录.md": "目录机密",
            "knowledge/topics/图书证.md": "---\n主题: 图书证办理\n别名: 借书资格\n一句话: 等通知\n更新时间: 2026-12-24 10:00\n---\n\n## 现状\n\n表格交了。sk-ant-" + "a" * 40,
            "knowledge/topics/历史版本/旧.md": "旧版机密",
            "knowledge/草稿/关于我.md": "草稿机密",
            "knowledge/manual/设置.md": "手册机密",
            "config/config.json": "{\"x\": \"配置机密\", \"language\": \"zh\"}",
            "transcripts/codex/a.md": "聊天机密",
        }.items():
            p = self.vault / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        (self.vault / "对话总结/链接.md").symlink_to(self.vault / "config/config.json")
        mcp.av.write_json(self.vault / "knowledge/rules.json", [{"id": "R1", "rule": "写日期", "date": "2026-12-24", "topic": ""}])

    def call(self, name, **args):
        r = mcp.respond({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})["result"]
        return r["content"][0]["text"], r.get("isError", False)

    def test_finds_reads_in_parts_and_masks_keys(self):
        listing, _ = self.call("list_topics", area="all")
        for text in ["写日期", "总结/买自行车.md", "主题页/图书证.md"]:
            self.assertIn(text, listing)
        self.assertIn("总结/买自行车.md", self.call("search_knowledge", query="折叠款 model")[0])
        self.assertIn("主题页/图书证.md", self.call("search_knowledge", query="借书资格进展")[0])
        self.assertIn("没有找到", self.call("search_knowledge", query="滑雪")[0])
        self.assertIn("没有把握", self.call("search_knowledge", query="表格交了")[0])
        self.assertNotIn("没有把握", self.call("search_knowledge", query="借书资格")[0])
        first, _ = self.call("read_document", id="总结/买自行车.md")
        self.assertIn("offset=20000", first)
        self.assertNotIn("还没读完", self.call("read_document", id="总结/买自行车.md", offset=20000)[0])
        page, _ = self.call("read_document", id="主题页/图书证.md")
        self.assertIn("表格交了", page)
        self.assertNotIn("sk-ant-", page)

    def test_nothing_else_is_reachable_and_nothing_is_written(self):
        before = {p: p.read_bytes() for p in self.vault.rglob("*") if p.is_file()}
        self.assertNotIn("机密", self.call("list_topics", area="all")[0])
        self.assertIn("没有找到", self.call("search_knowledge", query="机密")[0])
        for path in ["../config/config.json", "总结/../../config/config.json", "总结/链接.md", "总结/总结提示词.md", "主题页/历史版本/旧.md", "草稿/关于我.md", str(self.vault / "config/config.json")]:
            text, failed = self.call("read_document", id=path)
            self.assertTrue(failed, path)
            self.assertNotIn("机密", text)
        self.assertEqual(before, {p: p.read_bytes() for p in self.vault.rglob("*") if p.is_file()})

    def test_saving_only_adds(self):
        before = {p: p.read_bytes() for p in self.vault.rglob("*") if p.is_file() and p.name != "目录.md"}
        note = "---\n主题: ../../config\n标题: 新想法\n来源: Gemini\n---\n\n我想到「先租房」。"
        text, failed = self.call("save_summary", markdown=note)
        self.assertFalse(failed, text)
        self.assertIn("之前已经存过", self.call("save_summary", markdown=note)[0])
        added = {p for p in self.vault.rglob("*.md") if p.is_file()} - set(before) - {self.vault / "对话总结/目录.md"}
        self.assertEqual([p.parent for p in added], [self.vault / "对话总结"])
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.assertIn("新想法", self.call("search_knowledge", query="先租房")[0])
        for bad in [note + "sk-ant-" + "b" * 40, note + "长" * mcp.av.SUMMARY_LIMIT]:
            self.assertTrue(self.call("save_summary", markdown=bad)[1])
        self.assertIn("save_summary", self.call("summary_format")[0])

    def test_private_topics_are_not_served_or_copied(self):
        for name, text in {"对话总结/借书一.md": "---\n主题: 借书资格\n标题: 按别名归入\n类别: 证件\n---\n\n不能外传甲",
                           "对话总结/借书二.md": "---\n主题: 办证旧名\n标题: 合并进来的\n---\n\n不能外传乙",
                           "对话总结/散步.md": "---\n主题: 散步\n标题: 路线\n---\n\n顺路去图书馆"}.items():
            (self.vault / name).write_text(text)
        mcp.av.write_json(self.vault / "对话总结" / mcp.av.N("groups"), {"合并": {"办证旧名": "图书证办理"}})
        copy = Path(self.tmp.name).resolve().parent / (self.vault.name + "-copy")
        self.addCleanup(mcp.av.shutil.rmtree, copy, True)
        config = self.vault / "config/config.json"
        mcp.av.write_json(config, {"language": "zh", "shared_copy_folder": str(copy)})
        everything = lambda: "\n".join([self.call("list_topics", area="all")[0], self.call("summary_format")[0], *(self.call("search_knowledge", query=q)[0] for q in ["图书证办理", "表格交了", "不能外传甲", "不能外传乙"])])
        copied = lambda: "\n".join(p.name + p.read_text() for p in copy.glob("*.md"))
        self.assertEqual(mcp.av.share_copies(), [])
        originals = {p: p.read_bytes() for folder in ["对话总结", "knowledge"] for p in (self.vault / folder).rglob("*") if p.is_file() and not p.is_symlink()}
        for text in [everything(), copied()]:
            for secret in ["按别名归入", "合并进来的", "表格交了"]:
                self.assertIn(secret, text)

        self.assertIn("没有删除", mcp.av.keep_private("图书证办理")["message"])
        for text in [self.call("list_topics", area="all")[0], self.call("summary_format")[0], copied()]:
            for secret in ["按别名归入", "合并进来的", "表格交了", "图书证", "借书", "办证旧名", "证件", "不能外传"]:
                self.assertNotIn(secret, text)
            self.assertIn("散步", text)
        for word in ["表格交了", "不能外传甲", "不能外传乙", "借书资格"]:
            self.assertIn("没有找到", self.call("search_knowledge", query=word)[0])
        for id in ["主题页/图书证.md", "总结/借书一.md", "总结/借书二.md"]:
            self.assertTrue(self.call("read_document", id=id)[1])
        # The user, Codex and Claude Code still have everything, and no file was touched.
        self.assertIn("不能外传乙", mcp.av.recall_notes("图书证办理")[0])
        self.assertEqual(originals, {p: p.read_bytes() for p in originals})
        # Hiding one topic by name does not hide a page that only lists that name as an alias.
        mcp.av.keep_private("图书证办理", undo=True)
        mcp.av.keep_private("借书资格")
        self.assertIn("主题页/图书证.md", self.call("list_topics", area="all")[0])
        self.assertTrue(self.call("read_document", id="总结/借书一.md")[1])
        with self.assertRaises(ValueError):
            mcp.av.keep_private("没有这个")
        # A mistake in the list must not open everything.
        for damaged in ['"图书证办理"', "{", "[1]"]:
            (self.vault / mcp.av.PRIVATE).write_text(damaged)
            self.assertTrue(self.call("list_topics", area="all")[1], damaged)

    def notes(self, **notes):
        for name, (topic, body) in notes.items():
            (self.vault / f"对话总结/{name}.md").write_text(f"---\n主题: {topic}\n标题: {name}\n---\n\n{body}\n")

    def with_copy(self):
        folder = self.vault.parent / (self.vault.name + "-copy")
        self.addCleanup(mcp.av.shutil.rmtree, folder, True)
        mcp.av.write_json(self.vault / "config/config.json", {"language": "zh", "shared_copy_folder": str(folder)})
        return folder, lambda: "\n".join(p.name + p.read_text() for p in folder.glob("*.md"))

    def served(self):
        return "\n".join(d["title"] + d["raw"] for d in mcp.documents())

    def test_names_that_look_alike_are_the_same_private_topic(self):
        self.notes(a=("Café 计划", "密甲"), b=("Cafe\u0301  计划", "密乙"), c=("café\u3000计划", "密丙"), d=("咖啡计划", "公开丁"), e=("两个  空格", "密戊"))
        mcp.av.keep_private("CAFÉ计划")
        mcp.av.keep_private("两个  空格")
        for secret in ["密甲", "密乙", "密丙", "密戊"]:
            self.assertNotIn(secret, self.served())
        self.assertIn("公开丁", self.served())
        mcp.av.keep_private("café计划", undo=True)
        self.assertIn("密乙", self.served())

    def test_a_summary_that_a_private_page_cites_is_private_too(self):
        self.notes(引用=("借书记录", "密引用"))
        page = self.vault / "knowledge/topics/图书证.md"
        page.write_text(page.read_text() + "\n见 [记录](../../对话总结/引用.md)\n")
        self.assertIn("密引用", self.served())
        mcp.av.keep_private("图书证办理")
        self.assertNotIn("密引用", self.served())

    def test_other_commands_do_not_undo_the_mark(self):
        self.notes(旧=("旧名", "密旧"), 新=("新名", "密新"))
        mcp.av.classify("旧名", under="新名")
        mcp.av.keep_private("新名")
        self.assertIn("仍然不给", mcp.av.classify("旧名", under="旧名")["message"])
        self.assertNotIn("密旧", self.served())
        mcp.av.keep_private("旧名", undo=True)
        self.assertIn("密旧", self.served())
        (self.vault / "config/config.json").unlink()
        self.assertNotIn("密新", self.served())
        # A page that was renamed by hand is open again, so the status says so.
        mcp.av.keep_private("图书证办理")
        self.assertEqual(mcp.av.private_problems(), [])
        page = self.vault / "knowledge/topics/图书证.md"
        page.write_text(page.read_text().replace("主题: 图书证办理", "主题: 换了名"))
        self.assertIn("图书证办理", " ".join(mcp.av.private_problems()))

    def test_marking_while_a_collection_updates_the_copy(self):
        self.notes(密=("要藏的", "密内容"))
        folder, copied = self.with_copy()
        mcp.av.share_copies()
        real, computed, go_on = mcp.av.shared_files, threading.Event(), threading.Event()

        def slow():
            files = real()
            if not computed.is_set():
                computed.set()
                go_on.wait(5)
            return files
        with mock.patch.object(mcp.av, "shared_files", slow):
            collecting = threading.Thread(target=mcp.av.share_copies)
            marking = threading.Thread(target=mcp.av.keep_private, args=["要藏的"])
            collecting.start()
            computed.wait(5)
            marking.start()
            marking.join(0.3)
            go_on.set()
            collecting.join(5)
            marking.join(5)
        self.assertNotIn("密内容", copied())

    def test_the_answer_tells_where_older_copies_are(self):
        self.notes(密=("要藏的", "密内容"), 名=("别名甲", "另一份"))
        folder, copied = self.with_copy()
        mcp.av.share_copies()
        sent = folder / mcp.av.N("inbox") / "回.md"
        sent.write_text("---\n主题: 要藏的\n标题: 回\n---\n\n写回的密")
        os.utime(sent, (1, 1))
        mcp.av.share_copies()
        real = mcp.av.atomic

        def full(path, data):
            if folder in Path(path).parents:
                raise OSError(28, "No space left")
            return real(path, data)
        with mock.patch.object(mcp.av, "atomic", full):
            message = mcp.av.keep_private("要藏的")["message"]
        self.assertIn("可能还有旧内容", message)
        self.assertIn("回-", message)
        # The private file is gone even so.
        self.assertFalse((folder / "密.md").exists())
        old = folder.with_name(folder.name + "2")
        self.addCleanup(mcp.av.shutil.rmtree, old, True)
        mcp.av.write_json(self.vault / "config/config.json", {"language": "zh", "shared_copy_folder": str(old)})
        self.assertEqual(mcp.av.share_copies(), [])
        self.assertIn(str(folder), mcp.av.keep_private("别名甲")["message"])
        # A name that is only an alias of a page leaves the page readable, and the answer says so.
        self.notes(别=("借书资格", "x"))
        self.assertIn("只是主题页“图书证办理”的别名", mcp.av.keep_private("借书资格")["message"])

    def test_bad_requests_get_errors_not_crashes(self):
        self.assertTrue(self.call("search_knowledge")[1])
        self.assertTrue(self.call("save_summary", markdown="没有格式")[1])
        self.assertTrue(self.call("search_knowledge", query="x", limit=99)[1])
        self.assertTrue(self.call("read_document", id="总结/买自行车.md", offset=-1)[1])
        self.assertIn("error", mcp.respond({"id": 1, "method": "tools/call", "params": {"name": "delete"}}))
        self.assertIn("error", mcp.respond([]))
        self.assertIsNone(mcp.respond({"method": "notifications/initialized"}))

    def test_half_an_emoji_does_not_stop_the_server(self):
        lines = [json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "search_knowledge", "arguments": {"query": "\ud83d"}}}), json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"})]
        run = subprocess.run([sys.executable, "-B", str(SCRIPT)], input="\n".join(lines) + "\n", capture_output=True, text=True)
        self.assertEqual([json.loads(x)["id"] for x in run.stdout.splitlines()], [1, 2], run.stderr)

    def test_stdio_session(self):
        lines = [json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}), json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}), "not json", json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})]
        run = subprocess.run([sys.executable, "-IB", str(SCRIPT)], input="\n".join(lines) + "\n", capture_output=True, text=True, timeout=30)
        replies = [json.loads(x) for x in run.stdout.splitlines()]
        self.assertEqual(len(replies), 3)
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(replies[1]["error"]["code"], -32700)
        self.assertEqual([t["name"] for t in replies[2]["result"]["tools"]], ["list_topics", "search_knowledge", "read_document", "summary_format", "save_summary"])
        self.assertEqual([t["name"] for t in replies[2]["result"]["tools"] if not t["annotations"]["readOnlyHint"]], ["save_summary"])


if __name__ == "__main__":
    unittest.main()
