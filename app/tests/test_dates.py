"""When a summarized conversation really took place."""
import datetime as dt
import os
import sys
import tempfile
import time
import unittest
import unittest.mock
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agentvault as av
import knowledge_mcp as mcp
import web_ui as ui

GIST = "想买一辆能开着去露营的车，又怕油耗太高养不起。"


def at(day, hour=12):
    """Seconds since 1970 for a time on this computer's clock."""
    return dt.datetime.fromisoformat(f"{day} {hour:02}:00").timestamp()


class Dates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vault = Path(self.tmp.name) / "vault"
        self.agents = Path(self.tmp.name) / "claude"
        for p in ["config", "index", "raw/objects", "raw/revisions", ".tmp", "对话总结"]:
            (self.vault / p).mkdir(parents=True)
        (self.agents / "projects/x").mkdir(parents=True)
        self.addCleanup(setattr, av, "VAULT", av.VAULT)
        self.addCleanup(setattr, ui.av, "VAULT", ui.av.VAULT)
        av.VAULT = ui.av.VAULT = self.vault  # the page loads a copy of the program of its own
        av.write_json(self.vault / "config/config.json", {"language": "zh", "min_free_bytes": 1, "sources": [{"tool": "claude-code", "root": str(self.agents)}], "external_backup": {"enabled": False}})
        self.today = dt.datetime.now().strftime("%Y-%m-%d")

    def text(self, date, source="ChatGPT", title="从油耗想到露营到底要买哪辆车", gist=GIST):
        return f"---\n主题: 买车\n标题: {title}\n来源: {source}\n对话日期: {date}\n状态: 进行中\n---\n\n## 一句话：这次我在想什么\n\n{gist}\n\n## 当时的情况\n\n无"

    def chat(self, turns, cid="chat-1"):
        """turns: (time, question, answer)"""
        items = [{"id": f"t{i}", "startedAt": t, "completedAt": t + 5, "items": [{"id": "u", "type": "userMessage", "content": [{"type": "text", "text": q}]}, {"id": "a", "type": "agentMessage", "text": a}]} for i, (t, q, a) in enumerate(turns)]
        return av.import_thread({"thread": {"id": cid, "kind": "chatgpt", "title": "车", "createdAt": turns[0][0], "updatedAt": turns[-1][0]}, "turns": items, "page": {}})

    def only(self):
        [n] = av.load_notes()
        return n

    def summarize(self, date="未知"):
        path = Path(av.save_note(self.text(date))["path"])
        return path, path.read_bytes()

    def test_the_day_of_the_summary_is_not_taken_for_the_day_of_the_chat(self):
        for written in ["未知", "", self.today, self.today + "（整理日期，原始日期未确认）", "未知（截图更新于 2025-09-02）"]:
            with self.subTest(written):
                d = av.note_date({"对话日期": written, "来源": "ChatGPT"}, self.today + " 10:00")
                self.assertEqual(d["day"], "")
        self.summarize(self.today)
        [talk] = ui.knowledge()["talks"]
        self.assertEqual((talk["day"], talk["basis"]), ("", "unsure"))
        self.assertIn("日期待核对", (self.vault / "对话总结/目录.md").read_text())

    def test_the_original_chat_gives_the_days_even_if_it_arrives_later(self):
        path, before = self.summarize(self.today)
        now = dt.datetime.now().timestamp() - 120
        self.chat([(at("2026-03-05"), "油耗高吗", "高"), (at("2026-03-09"), "露营呢", "可以"), (now, av.PROMPT_HEADS[1] + "，存进知识库", "````markdown\n" + self.text(self.today) + "\n````")])
        d = self.only()["date"]
        self.assertEqual((d["day"], d["end"], d["basis"]), ("2026-03-05", "2026-03-09", "chat"))
        self.assertEqual(path.read_bytes(), before)
        self.assertIn("2026-03-05 至 2026-03-09", (self.vault / "对话总结/目录.md").read_text())
        self.assertIn("2026-03-05 至 2026-03-09", av.recall_notes("买车")[0])
        self.assertIn("2026-03-05 至 2026-03-09", av.resume("买车"))
        [talk] = ui.knowledge()["talks"]
        self.assertEqual((talk["day"], talk["end"]), ("2026-03-05", "2026-03-09"))
        with av.contextlib.closing(av.reading()) as conn:
            body = conn.execute("SELECT body FROM messages WHERE session_id=? AND seq=?", (d["chat"], d["message"])).fetchone()[0]
        self.assertIn(GIST, body)
        (self.vault / av.NOTE_DATES).write_text("{坏了")
        self.assertEqual(self.only()["date"]["basis"], "unsure")
        av.generate_notes_index()
        self.assertEqual(self.only()["date"]["basis"], "chat")

    def test_a_chat_that_only_quotes_the_summary_is_not_its_origin(self):
        self.summarize()
        later = dt.datetime.now().timestamp() + 7200
        self.chat([(at("2026-04-01"), "另一件事", "好"), (later, "读一下", self.text("未知"))], "chat-2")
        self.assertEqual(self.only()["date"]["basis"], "unknown")
        # A summary pasted by the user into another chat is not written there.
        self.chat([(at("2026-04-02"), self.text("未知"), "收到")], "chat-3")
        self.assertEqual(self.only()["date"]["basis"], "unknown")

    def test_a_local_agent_that_saves_a_pasted_summary_is_not_the_chat(self):
        stamp = lambda s: dt.datetime.fromtimestamp(s, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        now = dt.datetime.now().timestamp() - 60
        rows = [{"type": "user", "sessionId": "s", "timestamp": stamp(at("2026-05-01")), "message": {"role": "user", "content": "帮我存这份总结"}},
                {"type": "assistant", "sessionId": "s", "timestamp": stamp(now), "message": {"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": self.text("未知")}}]}}]
        (self.agents / "projects/x/s.jsonl").write_text("".join(av.json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        self.summarize()
        av.collect(auto_backup=False)
        self.assertEqual(self.only()["date"]["basis"], "unknown")
        path = self.only()["path"]
        path.write_text(path.read_text().replace("来源: ChatGPT", "来源: Claude Code"))
        av.generate_notes_index()
        self.assertEqual((self.only()["date"]["day"], self.only()["date"]["basis"]), ("2026-05-01", "chat"))

    def test_written_dates_and_dates_the_user_confirmed(self):
        when = lambda text, source="ChatGPT": av.note_date({"对话日期": text, "来源": source}, "2026-12-24 10:00")
        for text, day, end in [("2026年11月，至少持续至11月27日", "2026-11", "2026-11"), ("2026-8-3（开始日期）", "2026-08-03", "2026-08-03"), ("2026-11-30 至 2026-12-01；2026-12-24提出存档要求", "2026-11-30", "2026-12-01")]:
            self.assertEqual((when(text)["day"], when(text)["end"], when(text)["basis"]), (day, end, "written"), text)
        self.assertEqual(when("2026-12-24")["day"], "")
        self.assertEqual(when("2026-12-24", "Codex")["day"], "2026-12-24")
        self.assertEqual((when("2026-12-24（已确认）")["day"], when("2026-12-24（未确认）")["day"]), ("2026-12-24", ""))

    def test_an_old_chat_summarized_today_does_not_outrank_a_newer_one(self):
        for name, date, saved in [("旧", "2026-03-05", "2026-12-27 10:00"), ("新", "2026-12-01", "2026-12-02 10:00")]:
            (self.vault / f"对话总结/{name}.md").write_text(self.text(date, title=name).replace("状态:", f"存入时间: {saved}\n状态:"))
        self.assertEqual([n["title"] for n in av.load_notes()], ["新", "旧"])

    def test_an_unchecked_date_says_so_and_never_ends_after_saving(self):
        d = av.note_date({"对话日期": "2026-11-01 至 2027-02-01", "来源": "ChatGPT"}, "2026-12-24 10:00")
        self.assertEqual((d["day"], d["end"]), ("2026-11-01", "2026-12-24"))
        self.assertIn("未核对", d["label"])
        self.assertIn("未核对", av.save_note(self.text("2026-01-02"))["message"])

    def test_the_page_is_in_order_and_quotes_need_a_day(self):
        for name, date, saved in [("后来", "2026-06-01", "2026-06-20 10:00"), ("起初", "2026-03-05", "2026-12-20 10:00"), ("不知", "未知", "2026-12-21 10:00")]:
            text = self.text(date, title=name).replace("状态:", f"存入时间: {saved}\n状态:")
            (self.vault / f"对话总结/{name}.md").write_text(text + f"\n\n## 最能代表我当时想法的原话\n\n1. 「{name}我还是想开车去露营」\n")
        page = ui.export("买车")["text"]
        self.assertLess(page.index("· 起初"), page.index("· 后来"))
        self.assertLess(page.index("· 后来"), page.index("· 不知"))
        self.assertEqual({q["text"][:2] for q in ui.quotes()["quotes"]}, {"后来", "起初"})
        self.addCleanup(setattr, mcp.av, "VAULT", mcp.av.VAULT)
        mcp.av.VAULT = self.vault
        [time] = [d["time"] for d in mcp.documents() if d["title"].endswith("后来")]
        self.assertIn("2026-06-01", time)

    def test_the_prompt_asks_for_the_real_days(self):
        self.assertIn("写这份总结的今天不算", av.note_prompt())

    # Each of these was once a wrong date

    PROMPT = av.PROMPT_HEADS[1] + "，存进知识库"

    def ago(self, minutes):
        return dt.datetime.now().timestamp() - 60 * minutes

    def day(self, minutes):
        return dt.datetime.fromtimestamp(self.ago(minutes)).strftime("%Y-%m-%d")

    def days(self, text=None):
        """Dates of the summary, or of the one with this text."""
        [n] = [n for n in av.load_notes() if text is None or av.parse_note(text)[1] == n["body"]]
        return n["date"]["day"], n["date"]["end"]

    def test_asking_for_the_summary_is_not_a_day_of_the_chat(self):
        cases = [["谢谢，请总结一下"], ["把上面的内容归纳成一份笔记"], ["帮我把以上内容总结成 Markdown"], ["Thanks, please summarize this chat"], ["请回顾我们从头到尾聊过的所有内容，按下面的格式写成一份完整的回忆录，细节不要省略，数字和名字都要保留。"],
                 [self.PROMPT, "继续"], [self.PROMPT, "严格按格式重新输出一次"], ["请总结一下", "continue"], ["谢谢", self.PROMPT], [self.PROMPT, "然后呢", "完整输出一遍"], ["Thanks! Can you summarize everything we discussed into a note?", "keep going"], ["按我上次说的那种写法来一份，要有数字和原话", "好的"]]
        for i, asked in enumerate(cases):
            with self.subTest(asked):
                text = self.text("未知", title=f"第{i}次", gist=f"第{i}次聊买车的时候写下来的一句话，各不相同。")
                turns = [(self.ago(9 - k), q, "第一部分写到这里" if k < len(asked) - 1 else text) for k, q in enumerate(asked)]
                self.chat([(at("2026-03-05"), "油耗高吗", "高"), (at("2026-03-09"), "露营呢", "可以"), *turns], f"asked-{i}")
                av.save_note(text)
                self.assertEqual(self.days(text), ("2026-03-05", "2026-03-09"))

    def test_the_second_half_and_an_earlier_summary_do_not_add_a_day(self):
        first, second = (self.text("未知", title=f"买车的回忆录（{x}）", gist=f"买车回忆录的{x}半部分，写的是完全不同的内容。") for x in "上下")
        self.chat([(at("2026-03-05"), "油耗高吗", "高"), (at("2026-04-01"), "请按我的模板写", first), (at("2026-05-02"), "又想到露营", "嗯"), (self.ago(9), "用我的模板再写", first.replace("无", "有")), (self.ago(5), "继续", second)])
        av.save_note(second)
        self.assertEqual(self.days(), ("2026-03-05", "2026-05-02"))

    def test_filling_gaps_in_a_summary_is_part_of_asking_for_it(self):
        full = self.text("未知").replace("无", "补上了保险的价格，还有当时放弃的两款车，以及为什么放弃。")
        early = [(at("2026-03-05"), "油耗高吗", "高"), (at("2026-03-06"), self.PROMPT, self.text("未知")), (at("2026-03-20"), "帮我补漏，保险的价格没有写进去", full)]
        self.chat(early, "gaps")
        av.save_note(full)
        self.assertEqual(self.days(), ("2026-03-05", "2026-03-05"))
        # Talk that goes on after a summary counts; changing that summary once more does not.
        last = full.replace("保险", "车险")
        self.chat([*early, (at("2026-04-02"), "那露营呢", "可以"), (self.ago(9), "把露营也写进去，标题不变", last.replace("车险", "汽车保险")), (self.ago(5), "补漏", "哪里漏了？"), (self.ago(4), "车险那两个字", last)], "gaps")
        av.save_note(last)
        self.assertEqual((self.days(full), self.days(last)), (("2026-03-05", "2026-03-05"), ("2026-03-05", "2026-04-02")))

    def test_both_prompts_are_recognized(self):
        for name, head in zip(["en", "zh"], av.PROMPT_HEADS):
            self.assertTrue((Path(av.__file__).parent / f"prompts/summary.{name}.md").read_text().startswith(head))

    def test_talking_on_the_day_of_the_summary_counts(self):
        for i, said in enumerate(["那二手车呢", "继续"]):
            with self.subTest(said):
                text = self.text("未知", title=f"当天{i}", gist=f"总结那天也聊了{i}件正经事，这一天应该算进去。")
                self.chat([(at("2026-03-05"), "油耗高吗", "高"), (self.ago(9), "保险怎么算", "这样算"), (self.ago(8), said, "也行"), (self.ago(5), self.PROMPT, text)], f"same-{i}")
                av.save_note(text)
                self.assertEqual(self.days(text), ("2026-03-05", self.day(8)))

    def test_words_that_only_look_like_a_request_count(self):
        for i, said in enumerate(["帮我写一段英语对话练口语", "我想写一个聊天机器人", "整理一下我的录音文件", "write a chat app", "总结一下这个文档", "保存文件", "更新文档", "save this note"]):
            with self.subTest(said):
                text = self.text("未知", title=f"看着像{i}", gist=f"第{i}句话只是看着像在要总结，其实是正经事。")
                self.chat([(at("2026-03-05"), "你好呀，在吗", "在"), (self.ago(400), said, "好"), (self.ago(5), self.PROMPT, text)], f"like-{i}")
                av.save_note(text)
                self.assertEqual(self.days(text), ("2026-03-05", self.day(400)))
        self.assertTrue(av.only_says(av.SAVE_REQUEST, "给我总结到知识库"))
        started = time.time()
        for pattern in [av.SAVE_REQUEST, av.RETRY, av.THANKS]:
            self.assertFalse(av.only_says(pattern, "谢谢" + "！" * 77 + "x") or av.only_says(pattern, "！ " * 50000 + "x"))
        self.assertLess(time.time() - started, 5)

    def test_two_summaries_that_begin_alike_keep_their_own_dates(self):
        old, new = self.text("未知"), self.text("未知").replace("无", "后来换了工作，通勤更远，所以重新考虑了混动车，也看了两家店。")
        self.chat([(at("2026-09-28"), "油耗高吗", "高"), (at("2026-10-28"), self.PROMPT, old)], "first")
        av.save_note(old)
        av.save_note(new)
        self.assertEqual(self.days(new), ("", ""))  # its own chat is not here, and the other one is not a substitute
        self.chat([(at("2026-12-17"), "换工作了", "嗯"), (self.ago(5), self.PROMPT, new)], "second")
        self.assertEqual((self.days(old), self.days(new)), (("2026-09-28", "2026-09-28"), ("2026-12-17", "2026-12-17")))
        chats = {n["date"]["chat"] for n in av.load_notes()}
        self.assertEqual(len(chats), 2)

    def test_two_summaries_in_one_chat_keep_their_own_dates(self):
        old, new = self.text("未知"), self.text("未知").replace("无", "后来又聊了露营装备，决定先租一辆试试，周末再去看车。")
        self.chat([(at("2026-03-05"), "油耗高吗", "高"), (at("2026-03-06"), self.PROMPT, old), (at("2026-06-01"), "露营装备呢", "嗯"), (self.ago(5), self.PROMPT, new)])
        av.save_note(old), av.save_note(new)
        self.assertEqual((self.days(old), self.days(new)), (("2026-03-05", "2026-03-05"), ("2026-03-05", "2026-06-01")))

    def test_a_reply_that_was_cut_off_is_still_found_unless_it_fits_two_chats(self):
        long = self.text("未知").replace("无", "".join(f"第{i}条细节是编号{i * 7919}。" for i in range(80)))
        cut = long[:len(long) // 2]
        def snapshot(cid, day):
            item = lambda t, q, a, **k: {"id": q, "startedAt": t, "completedAt": t + 5, "items": [{"id": "u", "type": "userMessage", "content": [{"type": "text", "text": q}]}, {"id": "a", "type": "agentMessage", "text": a, **k}]}
            av.import_thread({"thread": {"id": cid, "kind": "chatgpt", "title": "车", "createdAt": at(day), "updatedAt": self.ago(5)}, "turns": [item(at(day), "油耗", "高"), item(self.ago(5), "请总结一下", cut, truncated=True)], "page": {}})
        snapshot("cut-1", "2026-03-05")
        av.save_note(long)
        self.assertEqual(self.days(), ("2026-03-05", "2026-03-05"))
        snapshot("cut-2", "2026-04-05")
        self.assertEqual(self.days(), ("", ""))

    def test_a_fuller_copy_that_arrives_later_corrects_the_dates(self):
        text, asked = self.text("未知"), self.ago(5)
        self.chat([(at("2026-03-09"), "露营呢", "可以"), (asked, self.PROMPT, text)])
        av.save_note(text)
        self.assertEqual(self.days(), ("2026-03-09", "2026-03-09"))
        nodes, before = {}, None
        for i, (t, role, words) in enumerate([(at("2026-03-05"), "user", "油耗高吗"), (at("2026-03-05") + 5, "assistant", "高"), (at("2026-03-09"), "user", "露营呢"), (at("2026-03-09") + 5, "assistant", "可以"), (asked, "user", "请总结一下"), (asked + 9, "assistant", text)]):
            nodes[f"n{i}"] = {"id": f"n{i}", "parent": before, "children": [], "message": {"id": f"n{i}", "author": {"role": role}, "create_time": t, "content": {"content_type": "text", "parts": [words]}}}
            before = f"n{i}"
        with zipfile.ZipFile(self.vault.parent / "export.zip", "w") as z:
            z.writestr("conversations.json", av.json.dumps([{"title": "车", "create_time": at("2026-03-05"), "update_time": asked + 60, "conversation_id": "chat-1", "id": "chat-1", "mapping": nodes, "current_node": before}]))
        av.import_chats([self.vault.parent / "export.zip"])
        self.assertEqual(self.days(), ("2026-03-05", "2026-03-09"))

    DETAILS = "".join(f"第{i}条细节是编号{i * 7919}。" for i in range(200))

    def test_a_new_version_of_a_summary_is_not_dated_by_the_old_one(self):
        old = self.text("未知").replace("无", self.DETAILS)
        new, shorter = old + "\n\n## 后来\n\n决定先租一辆试试。", self.text("未知").replace("无", self.DETAILS[:-400])
        self.chat([(at("2026-03-05"), "油耗高吗", "高"), (at("2026-03-06"), self.PROMPT, old)], "old")
        for text in [old, new, shorter]:
            av.save_note(text)
        self.assertEqual([self.days(x) for x in [old, new, shorter]], [("2026-03-05", "2026-03-05"), ("", ""), ("", "")])
        # The old version is pasted into a new chat, which returns the new one.
        self.chat([(at("2026-06-01"), "接着聊：" + old, "好"), (at("2026-06-10"), "先租一辆呢", "可以"), (self.ago(9), self.PROMPT, new), (self.ago(5), "短一点，重新输出", shorter)], "new")
        self.assertEqual([self.days(x) for x in [old, new, shorter]], [("2026-03-05", "2026-03-05"), ("2026-06-01", "2026-06-10"), ("", "")])  # all of the short one was pasted, so its origin is not certain

    def test_a_rather_different_summary_is_not_a_match(self):
        self.chat([(at("2026-03-05"), "油耗高吗", "高"), (at("2026-03-06"), self.PROMPT, self.text("未知").replace("无", self.DETAILS))])
        av.save_note(self.text("未知").replace("无", self.DETAILS[:-900] + "后面全都不一样了，因为换了工作也搬了家。" * 12))
        self.assertEqual(self.days(), ("", ""))

    def test_the_first_chat_with_the_whole_summary_is_its_origin(self):
        text = self.text("未知").replace("无", self.DETAILS)
        self.chat([(at("2026-03-05"), "油耗高吗", "高"), (at("2026-03-09"), "谢谢", "不客气"), (at("2026-04-06"), self.PROMPT, text)], "origin")
        self.chat([(at("2026-06-01"), "换个话题", "好"), (at("2026-06-02"), "你记得我那份总结吗", text)], "repeated")
        av.save_note(text)
        self.assertEqual(self.days(), ("2026-03-05", "2026-03-09"))

    def test_a_summary_pasted_by_the_user_is_not_from_that_chat(self):
        text = self.text("未知").replace("无", self.DETAILS)
        self.chat([(at("2026-06-01"), "看看这份：" + text, "我复述一遍：" + text)], "pasted")
        av.save_note(text)
        self.assertEqual(self.days(), ("", ""))

    def test_two_summaries_cannot_both_come_from_one_cut_off_reply(self):
        one, two = (self.text("未知").replace("无", self.DETAILS + x * 40) for x in ["第一版的结尾。", "另一版的收场。"])
        item = lambda t, q, a, **k: {"id": q, "startedAt": t, "completedAt": t + 5, "items": [{"id": "u", "type": "userMessage", "content": [{"type": "text", "text": q}]}, {"id": "a", "type": "agentMessage", "text": a, **k}]}
        av.import_thread({"thread": {"id": "cut", "kind": "chatgpt", "title": "车", "createdAt": at("2026-03-05"), "updatedAt": self.ago(5)}, "turns": [item(at("2026-03-05"), "油耗", "高"), item(self.ago(5), "请总结一下", one[:1500], truncated=True)], "page": {}})
        av.save_note(one)
        self.assertEqual(self.days(one), ("2026-03-05", "2026-03-05"))
        av.save_note(two)
        self.assertEqual((self.days(one), self.days(two)), (("", ""), ("", "")))

    def test_editing_a_saved_summary_or_copying_it_without_links_keeps_its_date(self):
        links = "".join(f"[第{i}家店](https://example.com/{i * 7919}/shop) 的报价我记下来了。" for i in range(30))
        text = self.text("未知").replace("无", links)
        self.chat([(at("2026-03-05"), "油耗高吗", "高"), (self.ago(5), self.PROMPT, text)])
        path = Path(av.save_note(av.re.sub(r"\]\([^)]*\)", "]", text))["path"])
        self.assertEqual(self.days(), ("2026-03-05", "2026-03-05"))
        path.write_text(path.read_text() + "\n\n" + "这是我后来自己补充的回忆。" * 40)
        for _ in range(2):
            av.generate_notes_index()
            self.assertEqual(self.days(), ("2026-03-05", "2026-03-05"))

    def local(self, turns, tool_text):
        stamp = lambda s: dt.datetime.fromtimestamp(s, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = [{"type": "user", "sessionId": "s", "timestamp": stamp(t), "message": {"role": "user", "content": q}} for t, q in turns]
        rows += [{"type": "assistant", "sessionId": "s", "timestamp": stamp(t), "message": {"role": "assistant", "content": [{"type": "tool_use", "id": f"t{t}", "name": "Bash", "input": {"command": x}}]}} for t, x in tool_text]
        (self.agents / "projects/x/s.jsonl").write_text("".join(av.json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        av.collect(auto_backup=False)

    def test_asking_a_local_agent_to_save_is_not_a_day_of_the_work(self):
        text = self.text("未知", "Claude Code")
        av.save_note(text)
        for asked, end in [("总结这次对话，存进知识库", "2026-05-01"), ("把这次对话存进知识库，主题叫买车", "2026-05-01"), ("总结并存档", "2026-05-01"), ("add this to my knowledge base", "2026-05-01"), ("修一下知识库的网页", self.day(9)), ("写一个聊天机器人", self.day(9))]:
            with self.subTest(asked):
                self.local([(at("2026-05-01"), "修一下登录页"), (self.ago(9), asked)], [(self.ago(5), text)])
                self.assertEqual(self.days(), ("2026-05-01", end))

    def test_a_file_written_in_pieces_belongs_to_the_agent_that_just_wrote_it(self):
        whole = self.text("未知", "Claude Code").replace("无", self.DETAILS)
        av.save_note(whole)
        for minutes, day in [(30, "2026-05-01"), (300, "")]:
            with self.subTest(minutes):
                self.local([(at("2026-05-01"), "修一下登录页")], [(self.ago(minutes), whole[:600]), (self.ago(minutes - 1), whole[600:])])
                self.assertEqual(self.days()[0], day)

    def test_a_copy_with_nothing_but_the_request_gives_no_date(self):
        self.chat([(self.ago(9), "谢谢", "不客气"), (self.ago(5), "请总结一下", self.text("未知"))])
        self.summarize()
        self.assertEqual(self.days(), ("", ""))

    def test_damaged_records_do_not_stop_saving(self):
        path, _ = self.summarize()
        for i, bad in enumerate([{"saved": 5, "before": 5}, {"days": ["2026-03-05"], "chat": "x", "message": 10**30}]):
            av.write_json(self.vault / av.NOTE_DATES, {path.name: bad})
            self.assertIn("已存好", av.save_note(self.text("未知", title=f"坏记录{i}", gist=f"日期文件坏了的时候存的第{i}份总结。"))["message"])
        self.chat([(at("2026-03-05"), "油耗高吗", "高"), (self.ago(5), self.PROMPT, self.text("未知"))])
        with av.contextlib.closing(av.db()) as c, c:
            c.execute("INSERT INTO messages SELECT session_id,seq+100,role,NULL,timestamp,kind FROM messages")
            c.execute("INSERT INTO messages SELECT session_id,seq+300,role,body,'0001-01-01T00:00:00Z',kind FROM messages WHERE body IS NOT NULL")
        av.generate_notes_index()
        self.assertEqual(self.days(self.text("未知")), ("2026-03-05", "2026-03-05"))
        with unittest.mock.patch.object(av.Origins, "choose", side_effect=RuntimeError("anything")):
            self.assertIn("已存好", av.save_note(self.text("未知", title="查日期时出错", gist="查日期的那一步出了意外，总结还是要存好。"))["message"])
        self.assertIn("查日期时出错", (self.vault / "对话总结/目录.md").read_text())

    def test_a_date_written_just_before_saving_is_not_trusted(self):
        when = lambda text, saved, source="ChatGPT": av.note_date({"对话日期": text, "来源": source}, saved)
        for saved in ["2026-12-24 10:00", "2026-12-25 00:10", "2026-12-27 10:00"]:
            self.assertEqual((when("2026-12-24", saved)["day"], when("2026-12-24", saved)["basis"]), ("", "unsure"), saved)
            self.assertIn("2026-12-24", when("2026-12-24", saved)["label"])  # it can be right, so it stays visible
        self.assertEqual(when("2026-12-22 至 2026-12-23", "2026-12-24 10:00")["basis"], "unsure")
        self.assertEqual(when("2026-12-24", "2026-12-28 10:00")["basis"], "written")
        self.assertEqual(when("2026-12-24", "2026-12-25 10:00", "Codex")["day"], "2026-12-24")
        self.assertEqual(when("2026-12-24（已确认）", "2026-12-25 10:00")["day"], "2026-12-24")

    def test_a_damaged_or_locked_index_does_not_stop_saving(self):
        index = self.vault / "index/search.sqlite"
        index.write_bytes(b"damaged" * 1000)
        self.assertIn("已存好", av.save_note(self.text("未知"))["message"])
        self.assertIn("从油耗想到露营", (self.vault / "对话总结/目录.md").read_text())
        index.unlink()
        self.chat([(at("2026-03-05"), "油耗高吗", "高")])
        with av.contextlib.closing(av.sqlite3.connect(index)) as c, unittest.mock.patch.object(av.sqlite3, "connect", lambda *a, _open=av.sqlite3.connect, **k: _open(*a, **{**k, "timeout": 0.1})):
            c.execute("PRAGMA journal_mode=DELETE")
            c.execute("BEGIN EXCLUSIVE")
            self.assertIn("已存好", av.save_note(self.text("未知", title="锁住的时候存的", gist="索引被别的程序锁住时存的另一份总结。"))["message"])
            c.rollback()
        self.assertIn("锁住的时候存的", (self.vault / "对话总结/目录.md").read_text())

    def test_a_malformed_date_file_is_made_again(self):
        path, _ = self.summarize()
        for bad in [5, {"days": []}, {"days": ["2026-03-05"]}, {"days": 7, "chat": "x", "message": 1}]:
            av.write_json(self.vault / av.NOTE_DATES, {path.name: bad})
            self.assertEqual(self.only()["date"]["basis"], "unknown")
            av.generate_notes_index()

    def test_moving_to_another_time_zone_keeps_the_dates(self):
        def zone(name):
            os.environ.pop("TZ", None) if name is None else os.environ.update(TZ=name)
            time.tzset()
        self.addCleanup(zone, os.environ.get("TZ"))
        zone("America/New_York")
        self.chat([(at("2026-03-05"), "油耗高吗", "高"), (self.ago(1), self.PROMPT, self.text("未知"))])
        self.summarize()
        late = self.text("未知", title="后来才有原聊天", gist="这份总结的原聊天要等搬家以后才会存到本机。")
        av.save_note(late)
        known = av.read_json(self.vault / av.NOTE_DATES)
        for old_file in [False, True]:  # also one written before the UTC time was kept
            with self.subTest(old_file):
                if old_file:
                    av.write_json(self.vault / av.NOTE_DATES, {k: {x: v[x] for x in ["days", "chat", "message"]} for k, v in known.items() if "days" in v})
                zone("Asia/Shanghai")
                av.generate_notes_index()
                av.generate_notes_index()
                self.assertEqual(self.days(self.text("未知"))[0][:7], "2026-03")
                zone("America/New_York")
        av.write_json(self.vault / av.NOTE_DATES, known)
        zone("Asia/Shanghai")
        self.chat([(at("2026-04-05"), "搬家", "好"), (self.ago(1), self.PROMPT, late)], "late")
        self.assertEqual(self.days(late), ("2026-04-05", "2026-04-05"))


if __name__ == "__main__":
    unittest.main()
