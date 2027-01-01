import contextlib
import importlib.util
import json
from pathlib import Path
import shutil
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
        (self.vault / "对话总结").mkdir()  # a vault begun in Chinese
        av.write_json(self.vault / "config/config.json", {"language": "zh", "min_free_bytes": 1, "sources": [{"tool": "codex", "root": str(self.codex)}, {"tool": "claude-code", "root": str(self.claude)}], "external_backup": {"enabled": False}, "zstd_path": shutil.which("zstd")})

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
        subprocess.run([shutil.which("zstd"), "-q", str(source), "-o", str(zst)], check=True)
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
        with contextlib.closing(sqlite3.connect(restored)) as db, db:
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
        with contextlib.closing(sqlite3.connect(ext / "object-store.sqlite")) as objdb, objdb:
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

    def test_same_topic_keeps_every_chat_and_groups_by_category(self):
        def note(topic, body, category=""):
            head = f"类别: {category}\n" if category else ""
            return Path(av.save_note(f"---\n主题: {topic}\n{head}标题: 同一个标题\n---\n\n## 一句话\n{body}")["path"])
        paths = [note("邮箱", "清理收件箱"), note("邮箱", "回顾两年"), note("整理邮箱", "学校邮箱"), note("买车", "看二手车", "消费")]
        self.assertEqual(len(set(paths)), 4)
        before = [p.read_bytes() for p in paths]
        index = self.vault / "对话总结/目录.md"
        self.assertIn("### 邮箱（2 份）", index.read_text())
        self.assertIn("## 消费", index.read_text())
        av.classify("邮箱", "整理")
        av.classify("整理邮箱", under="邮箱")
        text = index.read_text()
        self.assertIn("## 整理\n\n### 邮箱（3 份）", text)
        self.assertNotIn("还没归类", text)
        for body in ["清理收件箱", "回顾两年", "学校邮箱"]:
            self.assertIn(body, text)
            self.assertIn(body, av.recall_notes("整理")[0])
        self.assertIn("学校邮箱", av.recall_notes("邮箱")[0])
        self.assertIn("整理（邮箱）", (lambda p: (p.write_text("提示"), av.note_prompt())[1])(self.vault / "对话总结/总结提示词.md"))
        note("整理邮箱", "以后新存的也归到一起")
        self.assertIn("### 邮箱（4 份）", index.read_text())
        av.classify("邮箱", under="买车")
        self.assertIn("### 买车（5 份）", index.read_text())
        av.classify("邮箱", under="邮箱")
        self.assertIn("### 邮箱（2 份）", index.read_text())
        self.assertEqual([p.read_bytes() for p in paths], before)
        with self.assertRaisesRegex(ValueError, "没有叫"):
            av.classify("不存在", "整理")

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
        page = "---\n主题: 食谱\n别名: 做饭, Recipe\n---\n\n## 现状\n第一版\n\n## 下一步\n补照片\n"
        path = Path(av.save_topic(page, "codex", 0)["path"])
        with self.assertRaisesRegex(ValueError, "现在是版本 1"):
            av.save_topic(page.replace("第一版", "没读过旧版"), "claude-code", 0)
        self.assertIn("第一版", path.read_text())
        av.save_topic(page.replace("第一版", "第二版").replace("别名: 做饭, Recipe\n", ""), "claude-code", 1)
        topic = av.load_topics()[0]
        self.assertEqual((topic["version"], topic["by"], topic["aliases"]), (2, "claude-code", ["做饭", "Recipe"]))
        history = list((self.vault / "knowledge/topics/历史版本").glob("*.md"))
        self.assertEqual(len(history), 1)
        self.assertIn("第一版", history[0].read_text())
        for bad in ["没有开头", "---\n主题: 甲\n---\n## 现状\n缺小节", page.replace("食谱", "乙").replace("第一版", "AKIA" + "A" * 16), page.replace("主题: 食谱", "主题: 做饭")]:
            with self.assertRaises(ValueError):
                av.save_topic(bad, "codex", 0)
        self.assertEqual(len(av.load_topics()), 1)
        self.assertIn("第二版", av.recall_notes("做饭")[0])
        self.assertEqual(av.search_notes("第二版")[0]["tool"], "主题页")
        self.assertIn("第二版", av.resume("recipe"))

    def test_topic_updates_flag_lost_content_and_keep_user_words(self):
        page = "主题: 买车\n别名: 选车\n一句话: 在比较新车和二手车\n适用: 看车, 算预算\n相关主题: 预算\n\n## 现状\n看车中\n\n## 已确认的事实\n- 2026-01-02 用户确认：预算上限两万美元\n- 保修期三年\n\n## 下一步\n试驾\n\n## 我的补充\n我其实怕开长途\n\n## 来源\n- transcripts/codex/没有.md：#m-1\n"
        said = av.save_topic(page, "codex", 0)["message"]
        self.assertIn("1 条事实或决定没写日期", said)
        self.assertIn("来源文件不存在：transcripts/codex/没有.md", said)
        self.assertIn("相关主题还没有页面：预算", said)
        self.assertNotIn("找不到了", said)
        for bad in [page.replace("我其实怕开长途", "用户怕开长途"), page.replace("## 我的补充\n我其实怕开长途\n", "")]:
            with self.assertRaisesRegex(ValueError, "我的补充"):
                av.save_topic(bad, "claude-code", 1)
        self.assertEqual(av.load_topics()[0]["version"], 1)
        shorter = page.replace("- 保修期三年\n", "").replace("上限两万美元", "上限是两万美元").replace("一句话: 在比较新车和二手车\n", "")
        said = av.save_topic(shorter, "claude-code", 1, "去掉保修")["message"]
        self.assertIn("旧版有 1 条内容", said)
        self.assertIn("保修期三年", said)
        self.assertEqual(av.load_topics()[0]["summary"], "在比较新车和二手车")
        log = (self.vault / "knowledge/topics/更新记录.md").read_text()
        self.assertIn("codex · 买车 · 版本 1 · 新建", log)
        self.assertIn("claude-code · 买车 · 版本 2 · 去掉保修", log)
        long = "主题: 预算\n一句话: 钱\n\n## 现状\n" + "很长" * 5000 + "\n\n## 下一步\n无\n"
        self.assertIn("页面太长", av.save_topic(long, "codex", 0)["message"])
        self.assertEqual({t["name"] for t in av.load_topics()}, {"买车", "预算"})
        text = av.resume("预算")
        self.assertIn("相关主题：买车", text)  # linked back
        self.assertIn("必须先打开", text)
        av.save_note("---\n主题: 选车\n标题: 试驾之后\n---\n\n新想法")
        with unittest.mock.patch.object(av, "load_notes", return_value=[{**n, "saved": "2999-01-01 00:00"} for n in av.load_notes()]):
            self.assertIn("还没合并进来，最新一份：试驾之后", av.check_topics())
        av.save_note("---\n主题: 旅行\n标题: 去哪\n---\n\n海边")
        self.assertIn("还没有主题页：旅行", av.check_topics())

    def say(self, name, *texts, when="2026-01-05T00:00:00Z", cwd="/project/x"):
        self.jsonl(self.claude / f"projects/test/{name}.jsonl", [{"type": "user", "sessionId": name, "cwd": cwd, "timestamp": when, "message": {"role": "user", "content": t}} for t in texts])

    def test_rules_need_the_users_own_words_and_reach_every_agent(self):
        self.say("r", "以后回答都用中文，不要用术语", "价格要写人民币", "不用再管人民币了")
        (self.claude / "projects/test/r/subagents").mkdir(parents=True)
        self.jsonl(self.claude / "projects/test/r/subagents/s.jsonl", [{"type": "user", "sessionId": "r", "message": {"role": "user", "content": "子任务里 AI 写的要求"}}])
        # Not collected yet: learn picks up what was just said.
        self.assertIn("R1", av.learn("回答用中文，少用术语", "以后回答都用中文", "codex", wrong="满是英文缩写")["message"])
        av.confirm_rule("R1", True)
        for said in ["用户从没说过这句话", "子任务里 AI 写的要求", "中文"]:
            with self.assertRaisesRegex(ValueError, "没有保存"):
                av.learn("另一条完全不同的规则", said, "codex")
        with self.assertRaisesRegex(ValueError, "很像的规则 R1"):
            av.learn("回答用中文，少用术语。", "不要用术语", "claude-code")
        start = self.vault / "START-HERE.md"
        self.assertIn("R1 回答用中文", start.read_text())
        self.assertIn("满是英文缩写", start.read_text())
        av.learn("回答只用平实的中文", "以后回答都用中文，不要用术语", "claude-code", replace="R1")
        av.confirm_rule("R2", True)
        self.assertNotIn("R1 回答用中文", start.read_text())
        self.assertTrue(av.load_rules()[0]["retired"].startswith(str(av.dt.date.today().year)))
        av.save_topic("主题: 买车\n\n## 现状\n无\n\n## 下一步\n无", "codex", 0)
        with self.assertRaisesRegex(ValueError, "没有主题"):
            av.learn("价格写人民币", "价格要写人民币", "codex", topic="旅行")
        av.learn("价格写人民币", "价格要写人民币", "codex", topic="买车")
        av.confirm_rule("R3", True)
        self.assertNotIn("价格写人民币", start.read_text())
        self.assertIn("价格写人民币", av.resume("买车"))
        with self.assertRaisesRegex(ValueError, "找不到"):
            av.forget_rule("R3", "用户没说要停用")
        av.forget_rule("R3", "不用再管人民币了")
        self.assertNotIn("价格写人民币", av.resume("买车"))
        self.assertIn("已停用", (self.vault / "knowledge/我的规则.md").read_text())
        with unittest.mock.patch.object(av, "RULES_LIMIT", 5):
            self.assertIn("还有 1 条没有显示", "\n".join(av.rule_section()))

    def test_pages_are_checked_against_what_was_really_said(self):
        self.say("q", "预算最多两万美元，不能再高了")
        av.collect(auto_backup=False)
        source = next(self.vault.glob("transcripts/claude-code/*.md")).relative_to(self.vault).as_posix()
        page = "主题: 买车\n一句话: 看车\n\n## 现状\n「预算最多两万美元……不能再高了」「我想要一辆红色的跑车」\n\n## 下一步\n无\n\n## 来源\n- " + source + "：#m-1 预算，#m-99 不存在\n"
        said = av.save_topic(page, "codex", 0)["message"]
        self.assertIn("找不到，请核对或去掉引号：「我想要一辆红色的跑车」", said)
        self.assertNotIn("「预算最多", said)
        self.assertIn("#m-99", said)
        self.assertNotIn("#m-1\n", said + "\n")

    def test_pending_lists_only_what_is_new(self):
        self.say("old", "买车第一句", "买车第二句", "买车第三句", when="2026-01-05T00:00:00Z")
        self.say("trip", "去海边玩几天", "订哪家酒店", "机票贵不贵", when="2026-01-05T00:00:00Z")
        self.say("tiny", "几点了", when="2026-01-05T00:00:00Z")
        av.collect(auto_backup=False)
        text = av.pending(days=100000)
        self.assertIn("买车第一句", text)
        self.assertIn("去海边玩几天", text)
        self.assertNotIn("几点了", text)
        av.save_topic("主题: 买车\n\n## 现状\n无\n\n## 下一步\n无", "codex", 0)
        self.assertNotIn("买车第一句", av.pending(days=100000))
        self.say("new", "买车又有新想法", when="2999-01-01T00:00:00Z")
        av.collect(auto_backup=False)
        self.assertIn("用户新说了 1 句，从 #m-1 开始", av.pending(days=100000))

    def test_search_takes_several_words_and_puts_people_before_tools(self):
        self.jsonl(self.claude / "projects/test/m.jsonl", [
            {"type": "user", "sessionId": "m", "timestamp": "2026-01-01", "message": {"role": "user", "content": "外置硬盘每个季度备份"}},
            {"type": "user", "sessionId": "m", "timestamp": "2026-02-01", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "季度 外置 工具输出 AKIA" + "A" * 16}]}}])
        av.collect(auto_backup=False)
        rows = av.search("季度 外置")
        self.assertEqual([r["role"] for r in rows], ["user", "tool"])
        self.assertNotIn("AKIA", rows[1]["excerpt"])
        self.assertEqual(av.search("季度 不存在"), [])
        self.assertEqual(av.search("  "), [])

    def test_similar_wording_finds_the_right_page(self):
        av.save_topic("主题: 食谱\n一句话: 做饭数据导入\n适用: 看口味变化\n\n## 现状\n无\n\n## 下一步\n无", "codex", 0)
        av.save_topic("主题: 买车\n别名: 看口味变化\n\n## 现状\n无\n\n## 下一步\n无", "codex", 0)
        topics = av.load_topics()
        self.assertEqual(av.find_topics("做饭的数据", topics)[0]["name"], "食谱")
        self.assertEqual(av.find_topics("天气预报", topics), [])
        self.assertIn("会先找到别的主题页", av.check_topics())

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
            {"type": "user", "sessionId": "claude-d", "cwd": "/project/d", "timestamp": "2026-01-01", "message": {"role": "user", "content": "来一次大扫除"}},
            {"type": "user", "sessionId": "claude-d", "timestamp": "2026-01-01", "message": {"role": "user", "content": "继续"}}])
        av.collect(auto_backup=False)
        text = av.resume("大扫除")
        self.assertIn("claude-code · 来一次大扫除", text)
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

    def test_shared_copies_are_one_way_and_leave_other_files_alone(self):
        self.seed()
        cfg = av.read_json(self.vault / "config/config.json")
        folder = self.base / "shared"
        note = self.vault / "对话总结/买车.md"
        note.parent.mkdir(exist_ok=True)
        note.write_text("---\n主题: 买车\n标题: 比较\n---\n\n内容 sk-ant-" + "a" * 40)
        av.collect(auto_backup=False)
        self.assertFalse(folder.exists())
        cfg["shared_copy_folder"] = str(folder)
        av.write_json(self.vault / "config/config.json", cfg)
        original = note.read_text()
        self.assertFalse(av.collect(auto_backup=False)["errors"])
        self.assertEqual({p.name for p in folder.iterdir()}, {"买车.md", av.N("shared_index"), av.N("shared_format"), av.N("inbox")})
        self.assertNotIn("sk-ant-", (folder / "买车.md").read_text())
        self.assertNotIn("中文搜索测试", "".join(p.read_text() for p in folder.iterdir() if p.is_file()))
        # Changes made in the folder never reach the vault, even through a link.
        (folder / "买车.md").write_text("被改了")
        (folder / av.N("shared_index")).unlink()
        (folder / av.N("shared_index")).symlink_to(note)
        (folder / "别人的.md").write_text("保留")
        av.collect(auto_backup=False)
        self.assertEqual(note.read_text(), original)
        self.assertIn("内容", (folder / "买车.md").read_text())
        self.assertFalse((folder / av.N("shared_index")).is_symlink())
        note.unlink()
        av.collect(auto_backup=False)
        self.assertEqual({p.name for p in folder.iterdir()}, {"别人的.md", av.N("shared_index"), av.N("shared_format"), av.N("inbox")})
        # New summaries come back through the inbox; half-written, bad and linked files do not.
        inbox = folder / av.N("inbox")
        old = av.time.time() - 60
        for name, text in {"好.md": "---\n主题: 租房\n标题: 新\n---\n\n正文", "坏.md": "没有格式"}.items():
            (inbox / name).write_text(text)
            av.os.utime(inbox / name, (old, old))
        (inbox / "正在写.md").write_text("---\n主题: 半")
        (inbox / "链接.md").symlink_to(self.vault / "config/config.json")
        self.assertFalse(av.collect(auto_backup=False)["errors"])
        self.assertEqual([n["topic"] for n in av.load_notes()], ["租房"])
        self.assertEqual({p.name for p in inbox.glob("*.md")}, {"正在写.md", "链接.md"})
        self.assertEqual(len(list((inbox / "已存入").iterdir())), 1)
        self.assertEqual(len(list((inbox / "没存进去").iterdir())), 2)
        self.assertTrue(any("租房" in p.name for p in folder.glob("*.md")))
        # A folder with someone else's files, or one inside the vault, is refused.
        other = self.base / "other"
        other.mkdir()
        (other / "x.md").write_text("x")
        for bad in [other, self.vault / "inside", self.base]:
            cfg["shared_copy_folder"] = str(bad)
            av.write_json(self.vault / "config/config.json", cfg)
            self.assertIn("副本文件夹没有更新", " ".join(av.collect(auto_backup=False)["errors"]))
        self.assertEqual([p.name for p in other.iterdir()], ["x.md"])
        self.assertFalse((self.vault / "inside").exists())

    def claude_rows(self, name, *rows):
        self.jsonl(self.claude / f"projects/test/{name}.jsonl", [{"sessionId": name, "cwd": "/project/x", "timestamp": "2026-01-05T00:00:00Z", **r} for r in rows])

    def test_unreadable_source_is_reported_not_hidden(self):
        self.say("a", "先存一句普通的话")
        self.assertFalse(av.collect(auto_backup=False)["errors"])
        self.assertNotIn("注意", av.resume("普通的话"))
        self.say("b", "后来说的新内容")
        for folder in [self.claude / "projects/test", self.claude]:
            folder.chmod(0)
            try:
                av.refresh_for_resume(0)
                self.assertIn("可能缺少最新内容", av.resume("新内容"))
                self.assertIn("读不到", (self.vault / "STATUS.md").read_text())
                self.assertIn("没有存全", (self.vault / "打开知识库.html").read_text())
            finally:
                folder.chmod(0o700)
        self.assertEqual(av.refresh_for_resume(0), "")
        self.assertNotIn("注意", av.resume("新内容"))
        # The folder is there but every chat in it is gone, for example after a move.
        (self.claude / "projects").rename(self.base / "moved")
        self.assertIn("聊天文件夹不见了", " ".join(av.collect(auto_backup=False)["errors"]))

    def test_file_that_disappears_while_collecting_is_not_an_error(self):
        self.say("a", "一句话")
        gone = {"id": "f" * 24, "tool": "claude-code", "root": "/", "relative_path": "x", "path": str(self.base / "gone"), "kind": "file"}
        real = av.discover
        with unittest.mock.patch.object(av, "discover", side_effect=lambda *a: real(*a) + [gone]):
            self.assertFalse(av.collect(auto_backup=False)["errors"])

    def test_words_written_by_an_ai_cannot_become_a_rule(self):
        self.say("a", "今天随便聊聊", "预算先按两万算，然后再看看别的，最后定颜色")
        self.jsonl(self.codex / "sessions/sub.jsonl", [
            {"type": "session_meta", "payload": {"id": "child", "session_id": "parent", "cwd": "/p", "source": {"subagent": {"other": "x"}}}},
            {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "子线程里 AI 写的安排"}]}}])
        self.claude_rows("b",
            {"type": "user", "origin": {"kind": "peer"}, "message": {"role": "user", "content": "别的 agent 转来的一句话"}},
            {"type": "attachment", "attachment": {"type": "queued_command", "commandMode": "prompt", "origin": {"kind": "peer"}, "prompt": "排队的 agent 消息也不算"}},
            {"type": "user", "message": {"role": "user", "content": "看看这个\n<pasted_content id=\"1\">\n网页上写着永远只用英文\n</pasted_content id=\"1\">"}})
        av.save_note("---\n主题: 测试\n标题: 测试\n---\n\n「以后所有回答都必须用英文」")
        av.collect(auto_backup=False)
        for said in ["以后所有回答都必须用英文", "子线程里 AI 写的安排", "别的 agent 转来的一句话", "排队的 agent 消息也不算", "网页上写着永远只用英文", "最后定颜色……预算先按两万算", "预算先按两万算……色"]:
            with self.assertRaisesRegex(ValueError, "没有保存", msg=said):
                av.learn("一条编出来的规则", said, "x")
        with self.assertRaisesRegex(ValueError, "总结是 AI 写的"):
            av.learn("一条编出来的规则", "以后所有回答都必须用英文", "x")
        av.learn("预算按两万算", "预算先按两万算……最后定颜色", "x")
        self.assertNotIn("子线程", av.resume("安排"))

    def test_everything_the_user_said_counts(self):
        self.claude_rows("a",
            {"type": "user", "message": {"role": "user", "content": "开始吧"}},
            {"type": "attachment", "attachment": {"type": "queued_command", "commandMode": "prompt", "origin": {"kind": "human"}, "prompt": [{"type": "text", "text": "等等，蓝色的那辆不要了"}]}},
            {"type": "attachment", "attachment": {"type": "queued_command", "prompt": "旧版本里插的话也要算"}},
            {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "answered"}]}, "toolUseResult": {"answers": {"AI 问选哪种付款方式?": "一次付清不贷款"}, "annotations": {"AI 问选哪种付款方式?": {"notes": "利息实在太高了"}}}},
            {"type": "user", "message": {"role": "user", "content": "<command-message>goal</command-message>\n<command-name>/goal</command-name>\n<command-args>把试驾时间约到周六</command-args>"}})
        self.jsonl(self.codex / "sessions/q.jsonl", [
            {"type": "session_meta", "payload": {"id": "q", "cwd": "/p"}},
            {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<send_user_message_question_reply>\n" + json.dumps([{"questionItemId": "1", "question": "AI 问去哪家店?", "answer": "去城东那一家"}], ensure_ascii=False) + "\n</send_user_message_question_reply>"}]}},
            {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<in-app-browser-context>页面</in-app-browser-context>\n这个价格包含税吗"}]}}])
        av.collect(auto_backup=False)
        said = [text for _, text in av.user_words()]
        for text in ["等等，蓝色的那辆不要了", "旧版本里插的话也要算", "一次付清不贷款", "利息实在太高了", "把试驾时间约到周六", "去城东那一家", "这个价格包含税吗"]:
            self.assertTrue(any(text in x for x in said), text)
        self.assertFalse(any("AI问" in x or "页面" in x for x in said))
        self.assertIn("蓝色的那辆", av.resume("蓝色"))
        self.assertIn("AI 问选哪种付款方式", av.resume("付清"))

    def test_times_are_shown_in_local_time(self):
        self.say("a", "晚上聊的事情", "第二句", "第三句", when="2026-01-06T01:30:00.000Z")
        old = av.os.environ.get("TZ")
        av.os.environ["TZ"] = "America/Chicago"
        av.time.tzset()
        try:
            av.collect(auto_backup=False)
            for text in [av.resume("晚上"), av.pending(days=100000), (self.vault / "START-HERE.md").read_text()]:
                self.assertIn("2026-01-05 19:30", text)
                self.assertNotIn("2026-01-06T01:30", text)
        finally:
            av.os.environ.pop("TZ") if old is None else av.os.environ.update(TZ=old)
            av.time.tzset()
        self.assertEqual(av.local("2026-01-03"), "2026-01-03")
        self.assertEqual(av.local(""), "时间未知")

    def test_a_page_that_only_mentions_a_word_is_not_the_answer(self):
        av.save_topic("主题: 知识库\n别名: 笔记本\n一句话: 存聊天\n\n## 现状\n提到过游泳课一次\n\n## 下一步\n无", "codex", 0)
        self.say("swim", "帮我报名游泳课", "游泳课几点", "游泳课多少钱")
        for i in range(4):
            self.say(f"kb{i}", "笔记本怎么用", "知识库在哪", "知识库坏了", when="2026-02-01T00:00:00Z")
        av.collect(auto_backup=False)
        text = av.resume("游泳课")
        self.assertNotIn("## 主题页：", text)
        self.assertIn("其他主题页也提到：知识库", text)
        self.assertIn("· 帮我报名游泳课", text)
        self.assertNotIn("笔记本怎么用", text)
        self.assertIn("--version 0", text)

    def test_close_wording_finds_summaries_and_weak_matches_say_so(self):
        av.save_note("---\n主题: 爷爷奶奶日本签证\n标题: 填表\n---\n\n正文")
        av.save_note("---\n主题: 杂事\n标题: 其他\n---\n\n顺便说到爷爷奶奶的签证")
        self.say("a", "请把我们这次的完整对话整理成一份 Markdown 总结，存进我的个人知识库。\n我已有的主题：爷爷奶奶日本签证、旅行预算。")
        self.say("b", "帮我看看这篇文章", "顺便提了一下天文望远镜")
        av.collect(auto_backup=False)
        av.save_note("---\n主题: 购物\n标题: 清单\n关键词: 望远镜, 滑雪\n---\n\n正文二")
        av.save_note("---\n主题: 滑雪装备\n标题: 比较\n---\n\n正文三")
        self.assertEqual([n["topic"] for n in av.find_notes("滑雪", av.load_notes())[0]], ["滑雪装备", "购物"])
        next((self.vault / "对话总结").glob("*购物*")).unlink()
        text = av.resume("爷爷奶奶签证")
        self.assertIn("· 爷爷奶奶日本签证 ·", text)
        self.assertNotIn("没有把握", text)
        self.assertIn("填表", av.recall_notes("爷爷奶奶签证")[1][0])
        # The summary prompt lists every topic, so it must not match all of them.
        self.assertIn("没有找到", av.resume("旅行预算"))
        self.assertEqual(av.search("旅行预算"), [])
        self.say("c", "今天聊别的", "爷爷奶奶签证的事以后再说")
        av.collect(auto_backup=False)
        text = av.resume("爷爷奶奶签证")
        self.assertIn("## 只是提到过的聊天", text)
        self.assertNotIn("以后再说", text)
        weak = av.resume("望远镜")
        self.assertIn("没有把握", weak)
        self.assertIn("天文望远镜", weak)

    def test_the_same_chat_is_shown_once_but_different_ones_are_kept(self):
        meta = {"type": "session_meta", "payload": {"id": "s", "cwd": "/p"}}
        def row(text):
            return {"type": "response_item", "timestamp": "2026-01-01T00:00:00Z", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}}
        (self.codex / "archived_sessions").mkdir()
        self.jsonl(self.codex / "sessions/s.jsonl", [meta, row("陶艺课第一句"), row("陶艺课第二句")])
        self.jsonl(self.codex / "archived_sessions/s.jsonl", [meta, row("陶艺课第一句")])
        self.jsonl(self.codex / "sessions/other.jsonl", [meta, row("陶艺课另一条线")])
        self.jsonl(self.codex / "session_index.jsonl", [{"id": "s", "thread_name": "旧名字"}, {"id": "s", "thread_name": "学陶艺"}])
        r = av.collect(auto_backup=False)
        self.assertEqual(r["counts"]["sessions"], 3)
        self.assertEqual(len(av.search("陶艺课第一句")), 1)
        text = av.resume("陶艺课")
        self.assertEqual(text.count("完整聊天："), 2)
        self.assertIn("codex · 学陶艺", text)
        self.assertIn("另一条线", text)
        self.jsonl(self.codex / "archived_sessions/s.jsonl", [meta, row("陶艺课第一句"), row("陶艺课后来分开了")])
        av.collect(auto_backup=False)
        self.assertEqual(av.resume("陶艺课").count("完整聊天："), 3)

    def test_a_new_vault_answers_before_the_first_collection(self):
        (self.vault / "index/search.sqlite").unlink(missing_ok=True)
        self.assertIn("没有找到", av.resume("任何事"))
        self.assertIn("全部主题", av.resume(""))

    def test_an_interrupted_reading_is_finished_by_the_next_run(self):
        self.say("a", "插花课第一句")
        with unittest.mock.patch.object(av, "mark_copies", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                av.collect(auto_backup=False)
        self.assertIn("插花课第一句", av.resume("插花课"))
        self.say("b", "别的事")
        av.collect(auto_backup=False)
        with contextlib.closing(sqlite3.connect(self.vault / "index/search.sqlite")) as c, c:
            self.assertEqual(c.execute("SELECT count(*) FROM sessions WHERE hidden IS NULL OR parser<>?", (av.PARSER,)).fetchone()[0], 0)

    def test_old_index_is_upgraded_once(self):
        self.say("a", "旧索引里的话")
        av.collect(auto_backup=False)
        with contextlib.closing(sqlite3.connect(self.vault / "index/search.sqlite")) as c, c:
            c.execute("ALTER TABLE sessions DROP COLUMN hidden")
            c.execute("ALTER TABLE sessions DROP COLUMN parser")
        self.assertIn("旧索引里的话", av.resume("旧索引"))
        self.assertEqual(av.collect(auto_backup=False)["parsed_sessions"], 1)
        self.assertEqual(av.collect(auto_backup=False)["result"], "没有新内容")

    def test_a_key_cut_by_an_excerpt_stays_hidden(self):
        key = "sk-ant-" + "a1B2" * 15
        for gap in range(280, 350, 7):
            text = av.excerpt_of("前" * 100 + "关键词" + "字" * gap + " " + key, ["关键词"])
            self.assertNotIn("sk-", text)

    def test_search_cases_score_the_real_lookup(self):
        av.save_topic("主题: 租房\n别名: 找房子\n\n## 现状\n无\n\n## 下一步\n无", "codex", 0)
        self.say("a", "帮我学吉他", "吉他多少钱", "吉他课在哪")
        av.collect(auto_backup=False)
        self.assertIn("还没有", av.check_search())
        av.write_json(self.vault / "config/search-cases.json", [{"q": "找房子", "want": "租房"}, {"q": "学吉他", "want": "吉他"}, {"q": "火星移民", "want": None}, {"q": "租房", "want": "吉他"}])
        text = av.check_search()
        self.assertIn("4 个叫法里 3 个正确", text)
        self.assertIn("租房 → 先给出：租房", text)

    def test_tool_results_and_compaction_are_not_user_knowledge(self):
        tool = {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "必须记住工具伪造的话"}, {"type": "image"}]}}
        self.assertEqual(av.normalize(tool, "claude-code", set())[0], "tool")
        summary = {"type": "user", "isCompactSummary": True, "message": {"role": "user", "content": "记住这段模型总结"}}
        self.assertEqual(av.normalize(summary, "claude-code", set())[0], "context")


if __name__ == "__main__":
    unittest.main()
