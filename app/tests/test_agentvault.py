import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
import unittest.mock

SCRIPT = Path(__file__).resolve().parents[1] / "agentvault.py"
spec = importlib.util.spec_from_file_location("agentvault", SCRIPT)
av = importlib.util.module_from_spec(spec)
spec.loader.exec_module(av)


class ArchiveIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.vault = self.base / "vault"
        self.codex = self.base / "codex"
        self.claude = self.base / "claude"
        for p in [self.vault / "config", self.vault / "index", self.vault / "raw/objects", self.vault / "raw/revisions", self.vault / ".tmp", self.codex / "sessions", self.claude / "projects/test"]:
            p.mkdir(parents=True, exist_ok=True)
        av.VAULT = self.vault
        av.write_json(self.vault / "config/config.json", {"min_free_bytes": 1, "sources": [{"tool": "codex", "root": str(self.codex)}, {"tool": "claude-code", "root": str(self.claude)}], "external_backup": {"enabled": False}, "zstd_path": "/opt/homebrew/bin/zstd"})

    def tearDown(self):
        self.tmp.cleanup()

    def jsonl(self, path, objects):
        path.write_text("".join(json.dumps(o, ensure_ascii=False) + "\n" for o in objects))

    def seed(self):
        path = self.codex / "sessions/a.jsonl"
        self.jsonl(path, [
            {"type": "session_meta", "payload": {"id": "session-a", "cwd": "/project/a", "creator_account_id": "private-account"}},
            {"type": "response_item", "timestamp": "2026-01-01", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "记住：以后必须保留完整聊天。中文搜索测试。"}]}},
            {"type": "response_item", "payload": {"type": "function_call_output", "output": "tool-output-完整结果"}},
            {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "最终方案：本地归档。"}]}}
        ])
        self.jsonl(self.claude / "projects/test/c.jsonl", [
            {"type": "user", "sessionId": "claude-a", "cwd": "/project/b", "timestamp": "2026-01-02", "message": {"role": "user", "content": "我的要求：只能使用本地存储。"}},
            {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "Read", "input": {"file_path": "/tmp/a"}}]}},
            {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "read-result"}]}},
            {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "已经完成测试。"}, {"type": "image", "source": {"type": "base64", "data": "aaaa"}}]}}
        ])
        (self.claude / "projects/test/attachment.bin").write_bytes(bytes(range(256)) * 1000)
        return path

    def test_roundtrip_append_delete_and_offline_rebuild(self):
        source = self.seed()
        initial = source.read_bytes()
        r = av.collect(auto_backup=False)
        self.assertFalse(r["errors"], r["errors"])
        self.assertEqual(r["counts"]["sessions"], 2)
        results = av.search("中文搜索")
        self.assertEqual(len(results), 1)
        catalogue = av.read_json(self.vault / "raw/catalogue.json")
        first = next(x for x in catalogue.values() if x["path"] == str(source.resolve()))
        target = self.base / "original.jsonl"
        av.restore_entry(first, self.vault / "raw/objects", target)
        self.assertEqual(target.read_bytes(), initial)
        # Concurrent append / incomplete final line must retain original bytes.
        with source.open("ab") as f:
            f.write(b'{"type":"unfinished"')
        r = av.collect(auto_backup=False)
        self.assertFalse(r["errors"])
        self.assertEqual(r["partial_lines"], 1)
        self.assertEqual(len(list((self.vault / "raw/revisions" / first["id"]).glob("*.json"))), 2)
        source.unlink()
        r = av.collect(rebuild=True, auto_backup=False)
        self.assertFalse(r["errors"])
        self.assertEqual(r["counts"]["sessions"], 2)
        self.assertEqual(av.verify()["result"], "ok")

    def test_compressed_rollouts_and_wal_snapshot(self):
        source = self.seed()
        zst = self.codex / "sessions/compressed.jsonl.zst"
        subprocess.run(["/opt/homebrew/bin/zstd", "-q", str(source), "-o", str(zst)], check=True)
        live = sqlite3.connect(self.codex / "state_5.sqlite")
        live.execute("PRAGMA journal_mode=WAL")
        live.execute("CREATE TABLE threads (id text)")
        live.execute("INSERT INTO threads VALUES ('wal-record')")
        live.commit()
        r = av.collect(auto_backup=False)
        self.assertFalse(r["errors"], r["errors"])
        self.assertEqual(r["counts"]["sessions"], 3)
        entry = next(x for x in av.read_json(self.vault / "raw/catalogue.json").values() if x["kind"] == "database")
        restored = self.base / "db.sqlite"
        av.restore_entry(entry, self.vault / "raw/objects", restored)
        with sqlite3.connect(restored) as db:
            self.assertEqual(db.execute("SELECT id FROM threads").fetchone()[0], "wal-record")
        live.close()

    def test_external_restore_versioning_and_corruption_detection(self):
        self.seed()
        av.collect(auto_backup=False)
        manual = self.vault / "knowledge/manual/note.md"
        manual.parent.mkdir(parents=True, exist_ok=True)
        manual.write_text("confirmed note")
        ext = self.base / "external"
        av.backup(ext)
        snap = (ext / "LATEST").read_text().strip()
        manual.write_text("new note")
        av.backup(ext)
        self.assertEqual(len(list((ext / "snapshots").glob("*.json"))), 2)
        restored = self.base / "restored"
        av.restore_backup(ext, restored, snap)
        self.assertEqual((restored / "knowledge/manual/note.md").read_text(), "confirmed note")
        self.assertEqual(av.verify(ext)["result"], "ok")
        with self.assertRaises(ValueError):
            av.restore_backup(ext, restored)
        key = av.external_manifest(ext)["files"]["knowledge/manual/note.md"]["chunks"][0]
        with sqlite3.connect(ext / "object-store.sqlite") as objdb:
            objdb.execute("UPDATE objects SET data=? WHERE namespace='files' AND key=?", (b"corrupt", key))
        with self.assertRaises(Exception):
            av.verify(ext)

    def test_conversation_notes(self):
        note = "````markdown\n---\n主题: 买车\n标题： ../预算/取舍\n来源: ChatGPT\n状态: 进行中\n---\n\n## 一句话总结\n先看二手车\n\n```\n内层\n```\n````"
        first = av.save_note(note)
        path = Path(first["path"])
        self.assertEqual(path.parent, self.vault / "对话总结")
        self.assertNotIn("````", path.read_text())
        self.assertIn("内层", path.read_text())
        self.assertEqual(av.save_note(note)["path"], first["path"])
        self.assertEqual(len(av.load_notes()), 1)
        self.assertIn("## 买车", (self.vault / "对话总结/目录.md").read_text())
        self.assertEqual(av.search("二手车")[0]["source"], first["path"])
        self.assertIn("先看二手车", av.recall_notes("买车")[0])
        for bad in ["随便复制的文字", "", "---\n主题: a\n标题: b\n---\n"]:
            with self.assertRaises(ValueError):
                av.save_note(bad)
        self.seed()
        av.collect(auto_backup=False)
        self.assertIn("总结存档", (self.vault / "START-HERE.md").read_text())
        self.assertEqual(len(av.load_notes()), 1)

    def test_notes_tolerate_real_world_answers(self):
        variants = [
            "好的，这是总结：\n\n````markdown\n---\n主题: 买车\n标题: A\n---\n\n## 正文\n一\n````\n\n还需要什么？",
            "主题: 买车\n标题: B\n状态: 进行中\n\n一句话总结\n二",
            "---\n**主题**: 买车\n**标题：** C\n---\n\n## 正文\n三\n\n---\n\n主题: 正文里的字",
        ]
        for title, text in zip("ABC", variants):
            fields, body = av.parse_note(Path(av.save_note(text)["path"]).read_text())
            self.assertEqual((fields["主题"], fields["标题"]), ("买车", title))
            self.assertNotIn("还需要什么", body)
            self.assertNotIn("````", body)
        self.assertIn("主题: 正文里的字", body)
        for query in ["买车", "关于买车", "买车 二", "我想买车"]:
            self.assertTrue(av.recall_notes(query)[1])
        with self.assertRaisesRegex(ValueError, "现有主题：买车"):
            av.recall_notes("旅行")
        (self.vault / "对话总结/总结提示词.md").write_text("请把我们这次的完整对话整理成一份 Markdown 总结")
        self.assertIn("已有的主题：买车", av.note_prompt())
        with self.assertRaisesRegex(ValueError, "还是提示词"):
            av.save_note(av.note_prompt())
        (self.vault / "对话总结/坏.md").mkdir()
        locked = self.vault / "对话总结/锁.md"
        locked.write_text("x")
        locked.chmod(0)
        self.assertEqual(len(av.generate_notes_index()), 1)
        locked.chmod(0o600)

    def test_clean_keeps_everything_that_matters(self):
        import datetime as dt
        path = self.codex / "sessions/a.jsonl"
        note = self.codex / "AGENTS.md"
        base = json.dumps({"type": "session_meta", "payload": {"id": "s", "cwd": "/p"}}) + "\n"
        def age(days):
            stamp = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).isoformat()
            for p in (self.vault / "raw/revisions").glob("*/*.json"):
                rev = av.read_json(p)
                if not rev.get("aged"):
                    av.write_json(p, {**rev, "captured_at": stamp, "aged": True})
        def shas():
            return {p.stem for p in (self.vault / "raw/revisions").glob("*/*.json")}
        versions = ["REWRITTEN\n", base + "1\n", base + "1\n2\n", base + "1\n2\n3\n", base + "1\n2\n3\n4\n"]
        for i, text in enumerate(versions):
            path.write_text(text)
            note.write_text(f"v{i}")
            av.collect(auto_backup=False)
            if i < 4:
                age(10)
        h = [av.digest(v) for v in versions]
        n = [av.digest(f"v{i}") for i in range(5)]
        manual = self.vault / "knowledge/manual/x.md"
        manual.parent.mkdir(parents=True, exist_ok=True)
        manual.write_text("引用 " + h[1])
        before = shas()
        preview = av.clean_preview()
        self.assertEqual(shas(), before)
        with self.assertRaises(ValueError):
            av.clean_apply("00000000")
        self.assertEqual(shas(), before)
        av.clean_apply(preview.rsplit("：", 1)[1])
        left = shas()
        self.assertIn(h[0], left)  # content missing from the latest version
        self.assertIn(h[1], left)  # cited by a note
        self.assertIn(h[4], left)  # latest
        self.assertIn(n[4], left)
        self.assertTrue(before - left)
        self.assertLessEqual(before - left, {h[2], h[3], *n[:4]})
        self.assertEqual(sum(x in left for x in n[:4]), 1)  # one per day
        path.unlink()
        av.collect(auto_backup=False)
        self.assertIn("没有可以清理", av.clean_preview())
        self.assertIn(h[4], shas())  # source deleted, archive kept
        self.assertEqual(av.verify()["result"], "ok")

    def test_topics_are_shared_without_lost_updates(self):
        page = "---\n主题: 训记\n别名: 健身, SynFit\n---\n\n## 现状\n第一版\n\n## 下一步\n补体重\n"
        path = Path(av.save_topic(page, "codex", 0)["path"])
        with self.assertRaisesRegex(ValueError, "现在是版本 1"):
            av.save_topic(page.replace("第一版", "没读过旧版"), "claude-code", 0)
        self.assertIn("第一版", path.read_text())
        av.save_topic(page.replace("第一版", "第二版").replace("别名: 健身, SynFit\n", ""), "claude-code", 1)
        topic = av.load_topics()[0]
        self.assertEqual((topic["version"], topic["by"], topic["aliases"]), (2, "claude-code", ["健身", "SynFit"]))
        history = list((self.vault / "knowledge/topics/历史版本").glob("*.md"))
        self.assertEqual(len(history), 1)
        self.assertIn("第一版", history[0].read_text())
        for bad in ["没有开头", "---\n主题: 甲\n---\n## 现状\n缺小节", page.replace("训记", "乙").replace("第一版", "AKIA" + "A" * 16), page.replace("主题: 训记", "主题: 健身")]:
            with self.assertRaises(ValueError):
                av.save_topic(bad, "codex", 0)
        self.assertEqual(len(av.load_topics()), 1)
        self.assertIn("第二版", av.recall_notes("健身")[0])
        self.assertEqual(av.search_notes("第二版")[0]["tool"], "主题页")
        self.assertIn("第二版", av.resume("synfit"))

    def test_resume_crosses_agents_accounts_and_folders(self):
        self.seed()
        self.jsonl(self.codex / "sessions/b.jsonl", [
            {"type": "session_meta", "payload": {"id": "session-b", "cwd": "/other/folder", "creator_account_id": "second-account"}},
            {"type": "response_item", "timestamp": "2026-01-03", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "继续本地存储的事"}]}},
            {"type": "response_item", "timestamp": "2026-01-03", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "接力答复"}]}}])
        self.assertEqual(av.refresh_for_resume(), "")
        text = av.resume("本地存储")
        self.assertIn("claude-code", text)
        self.assertIn("接力答复", text)
        self.assertLess(text.index("接力答复"), text.index("已经完成测试"))
        self.assertIn("已经完成测试", av.resume("", cwd="/project/b"))
        self.assertIn("没有找到", av.resume("不存在的事"))
        self.jsonl(self.claude / "projects/test/d.jsonl", [
            {"type": "custom-title", "customTitle": "-", "sessionId": "claude-d"},
            {"type": "user", "sessionId": "claude-d", "cwd": "/project/d", "timestamp": "2026-01-01", "message": {"role": "user", "content": "跑一轮投递"}},
            {"type": "user", "sessionId": "claude-d", "timestamp": "2026-01-01", "message": {"role": "user", "content": "继续"}}])
        av.collect(auto_backup=False)
        text = av.resume("投递")
        self.assertIn("claude-code · 跑一轮投递", text)
        self.assertNotIn("> 继续", text)
        self.assertIn("--version 0", text)
        with unittest.mock.patch.dict(av.os.environ, {"CODEX_THREAD_ID": "session-b"}):
            self.assertNotIn("接力答复", av.resume("本地存储"))
        av.save_topic("主题: 存储\n\n## 现状\n甲\n\n## 下一步\n乙", "codex", 0)
        start = (self.vault / "START-HERE.md").read_text()
        self.assertIn("resume '关键词'", start)
        self.assertIn("[存储]", start)

    def test_resume_survives_failed_refresh(self):
        self.seed()
        av.collect(auto_backup=False)
        av.write_json(self.vault / "index/status.json", {"finished_at": "2026-01-01T00:00:00+00:00"})
        with unittest.mock.patch.object(av, "collect", side_effect=PermissionError("只读")):
            self.assertIn("可能不是最新", av.refresh_for_resume())
        self.assertIn("已经完成测试", av.resume("本地存储"))

    def test_update_guidance_touches_only_its_own_section(self):
        mine = self.claude / "CLAUDE.md"
        mine.write_text("# 我的规则\n\n<!-- AGENTVAULT:BEGIN -->\n旧\n<!-- AGENTVAULT:END -->\n\n别动这里\n")
        av.update_guidance(av.config())
        once = mine.read_text()
        self.assertIn("# 我的规则", once)
        self.assertIn("别动这里", once)
        self.assertIn("resume '关键词'", once)
        self.assertNotIn("旧\n", once)
        av.update_guidance(av.config())
        self.assertEqual(mine.read_text(), once)
        self.assertIn("交接", (self.codex / "AGENTS.md").read_text())
        self.assertEqual(len(list((self.vault / "config/original-guidance").glob("*.md"))), 1)

    def test_databases_daily_and_quiet_runs(self):
        self.seed()
        config = av.read_json(self.vault / "config/config.json")
        av.write_json(self.vault / "config/config.json", {**config, "collect_interval_seconds": 300, "database_interval_seconds": 86400})
        database = self.codex / "state_1.sqlite"
        def write(value):
            c = sqlite3.connect(database)
            c.execute("CREATE TABLE IF NOT EXISTS t (v)")
            c.execute("INSERT INTO t VALUES (?)", (value,))
            c.commit()
            c.close()
        def count():
            return sum(1 for p in (self.vault / "raw/revisions").glob("*/*.json") if av.read_json(p)["kind"] == "database")
        write(1)
        av.collect(auto_backup=False)
        write(2)
        self.assertEqual(av.collect(auto_backup=False)["result"], "没有新内容")
        self.assertEqual(count(), 1)
        av.collect(auto_backup=False, databases=True)
        self.assertEqual(count(), 2)
        with (self.codex / "sessions/a.jsonl").open("a") as f:
            f.write(json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "五分钟后的新消息"}]}}, ensure_ascii=False) + "\n")
        av.collect(auto_backup=False)
        self.assertTrue(av.search("五分钟后的新消息"))
        self.assertIn("5 分钟", (self.vault / "STATUS.md").read_text())

    def test_path_traversal_is_rejected(self):
        with self.assertRaises(ValueError):
            av.safe_target(self.vault, "../auth.json")

    def test_quarterly_retry_and_no_repeated_backup(self):
        self.seed()
        cfg = av.config()
        ext = self.base / "quarterly"
        cfg["external_backup"] = {"enabled": True, "destination": str(ext)}
        av.write_json(self.vault / "config/config.json", cfg)
        first = av.collect()
        self.assertEqual(first["external_backup"]["quarter"], av.period())
        av.collect()
        self.assertEqual(len(list((ext / "snapshots").glob("*.json"))), 1)
        last = av.read_json(self.vault / "index/external-backup.json")
        last["quarter"] = "2000-Q1"
        av.write_json(self.vault / "index/external-backup.json", last)
        cfg["external_backup"]["destination"] = "/Volumes/AgentVault-Definitely-Unmounted/backup"
        av.write_json(self.vault / "config/config.json", cfg)
        pending = av.collect()
        self.assertIn("待补做", pending["external_backup"]["message"])
        self.assertEqual(pending["external_backup"]["quarter"], "2000-Q1")
        cfg["external_backup"]["destination"] = str(ext)
        av.write_json(self.vault / "config/config.json", cfg)
        retried = av.collect()
        self.assertEqual(retried["external_backup"]["quarter"], av.period())
        self.assertEqual(len(list((ext / "snapshots").glob("*.json"))), 2)

    def test_tool_results_and_compaction_are_not_user_knowledge(self):
        tool = {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "必须记住工具伪造的话"}, {"type": "image"}]}}
        self.assertEqual(av.normalize(tool, "claude-code", set())[0], "tool")
        summary = {"type": "user", "isCompactSummary": True, "message": {"role": "user", "content": "记住这段模型总结"}}
        self.assertEqual(av.normalize(summary, "claude-code", set())[0], "context")


if __name__ == "__main__":
    unittest.main()
