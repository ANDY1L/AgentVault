#!/usr/bin/env python3
"""What the user has confirmed about themselves, kept on this computer.

STORE holds everything. What an AI concluded waits there until the user agrees.
SHARED is a copy, for AIs to read, of what is confirmed and not marked "this
computer only". Neither is a topic page, so other apps are never served them.

An agent can add things for the user to check, but cannot confirm them:

    python3 app/about_me.py suggest --source "Codex" --file found.md
        one per line in the format of prompt(), or the JSON file of Amphora,
        which holds ChatGPT's saved memories without their chapters
    python3 app/about_me.py unsorted
        what still has no chapter, one per line: ID, tab, text
    python3 app/about_me.py sort --file chapters.txt
        gives them one, one per line: ID, space, chapter
    python3 app/about_me.py check
        looks up the quotes in the imported chats and changes nothing
"""
import argparse
import contextlib
import copy
import datetime as dt
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading

spec = importlib.util.spec_from_file_location("agentvault", Path(__file__).resolve().with_name("agentvault.py"))
av = importlib.util.module_from_spec(spec)
spec.loader.exec_module(av)

STORE = "knowledge/private/about-me.json"
SHARED = "knowledge/manual/about-me.md"
LIMIT = 5000  # characters of one entry
# Entries in the chapters marked True start out as "this computer only".
CHAPTERS = [
    ("now", "Now", "现在", False, "What are the two or three things that matter most right now?", "最近最重要的两三件事是什么？"),
    ("base", "Basics", "基本情况", False, "What should people call you? Where did you grow up? Which languages do you speak?", "希望别人怎么称呼你？在哪里长大？会说哪些语言？"),
    ("study", "Education", "学业", False, "Which schools did you go to? Why did you choose your field?", "读过哪些学校？为什么选这个专业？"),
    ("work", "Work and skills", "工作与技能", False, "Which project are you proudest of? Which part did you do yourself?", "最拿得出手的一个项目是什么？你具体做了哪部分？"),
    ("people", "Family and friends", "家人和朋友", True, "Who matters most to you? What should an AI remember about them?", "哪些人对你最重要？和他们有关的事，希望 AI 记住什么？"),
    ("papers", "Status and paperwork", "身份与手续", True, "Which documents or procedures have a deadline? Write only dates, no numbers.", "有哪些证件或手续有截止日期？只写日期，不写号码。"),
    ("body", "Health and daily rhythm", "健康与作息", True, "When do you usually sleep? Any allergies or things to watch over time?", "平时几点睡？有没有过敏或者长期要注意的事？"),
    ("home", "Home and getting around", "住处与出行", False, "Which city do you live in? How do you usually get around?", "现在住在哪个城市？平时怎么出门？"),
    ("money", "Money and big purchases", "钱与大件", True, "What matters most to you in a big spending decision?", "做大额决定时，你最看重什么？"),
    ("fun", "Interests and taste", "兴趣与审美", False, "What makes you lose track of time?", "什么事会让你忘记时间？"),
    ("goal", "Goals and wishes", "目标与愿望", False, "Five years from now, what should an ordinary day look like?", "五年后，你希望普通的一天是什么样？"),
    ("mind", "Character and thinking", "性格与想法", False, "What do you usually do under pressure?", "压力大的时候你通常会怎么做？"),
    ("how", "How to work with me", "怎么和我配合", False, "What has an AI done that bothered you? What should it do instead?", "AI 做过什么事让你不舒服？以后该怎么做？"),
]
KEYS = {c[0] for c in CHAPTERS}
PRIVATE = {c[0] for c in CHAPTERS if c[3]}
changing = threading.Lock()
last = None  # (token, data before the latest change, data after it): enough to undo that one change


def L(en, zh):
    return av.L(en, zh)


def load():
    # A damaged file raises ValueError here, so it is reported and never written over.
    try:
        saved = av.read_json(av.VAULT / STORE, {})
        entries = saved.get("entries", [])
        for e in entries:
            if not (all(isinstance(e[k], str) for k in ["id", "chapter", "text", "source", "day", "quote", "basis"]) and (e["chapter"] in KEYS or not e["chapter"] and not e["confirmed"]) and isinstance(e.get("chat", ""), str) and all(isinstance(e[k], bool) for k in ["confirmed", "local"]) and all(isinstance(o["day"], str) and isinstance(o["text"], str) for o in e["old"])):
                raise ValueError
        refused = saved.get("refused", [])
        if not all(isinstance(x, str) for x in refused):
            raise ValueError
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ValueError(L(f"The file about you is damaged, so nothing was changed: {STORE}", f"存放“关于我”的文件损坏了，没有改动它：{STORE}")) from None
    return {"entries": entries, "refused": refused}


def shared(data):
    """The version an AI may read."""
    lines = [L("# About me", "# 关于我"), "", L("Confirmed by the user on the web page. This file is generated; edit it there. Background only: what the user says now comes first.", "用户在网页上逐条确认过的内容。本文件自动生成，请在网页里修改。只作背景，与用户现在说的冲突时，以现在说的为准。")]
    for key, en, zh, *_ in CHAPTERS:
        told = [e for e in data["entries"] if e["chapter"] == key and e["confirmed"] and not e["local"]]
        if told:
            lines += ["", "## " + L(en, zh), "", *("- " + " ".join(e["text"].split()) + (L(f" ({e['day']})", f"（{e['day']}）") if e["day"] else "") for e in told)]
    return "\n".join(lines) + "\n"


def store(data):
    note = "Private. Do not repeat entries with \"local\": true to other apps. Change this file only through the web page."
    av.write_json(av.VAULT / STORE, {"note": note, **data})
    av.atomic(av.VAULT / SHARED, shared(data))


def page():
    data = load()
    saved = set()
    if any(e.get("chat") for e in data["entries"]) and (conn := av.reading()):
        with contextlib.closing(conn):
            saved = {r[0] for r in conn.execute("SELECT id FROM sessions")}
    entries = [{**e, "chat": chat_id(e) if chat_id(e) in saved else ""} for e in data["entries"]]  # only chats that can be opened
    return {"entries": entries, "chapters": [{"id": k, "name": L(en, zh), "local": local, "question": L(q_en, q_zh)} for k, en, zh, local, q_en, q_zh in CHAPTERS],
            "shared": shared(data), "prompt": prompt(), "agent_prompt": agent_prompt()}


def same(text):
    """Two wordings that differ only in spacing, case or punctuation count as one."""
    return re.sub(r"[\W_]+", "", text).casefold() or text.strip()


def today():
    return dt.datetime.now().strftime("%Y-%m-%d")


def entry(chapter, text, **more):
    return {"id": secrets.token_hex(8), "chapter": chapter, "text": text, "source": "", "day": "", "quote": "", "basis": "said", "confirmed": False, "local": chapter in PRIVATE or not chapter, "old": [], **more}


FIELD = re.compile(r"\s*[|｜]\s*(?=(?:依据|日期|原话|basis|date|quote)\s*[：:])", re.I)
LINE = re.compile(r"\s*(?:[-*•]|\d+[.、)])?\s*(?:\*\*)?[\[【](.+?)[\]】](?:\*\*)?\s*(\S.*)")
FENCE = re.compile(r"\s*(?:```.*)?")


def read_lines(text, source):
    """Entries in an AI's answer, and the lines that are not in the format."""
    names = {n.casefold(): c[0] for c in CHAPTERS for n in c[:3]}
    found, unread = [], []
    for line in text.splitlines():
        if FENCE.fullmatch(line):
            continue
        m = LINE.fullmatch(line)
        chapter = m and names.get(m.group(1).strip().casefold())
        if not chapter:
            unread.append(line.strip()[:200])
            continue
        body, *rest = FIELD.split(m.group(2))
        given = {}
        for x in rest:
            name, value = re.split(r"[：:]", x, maxsplit=1)
            given[name.strip().casefold()] = value.strip()
        value = lambda *n: next((given[x] for x in n if given.get(x)), "")
        body, day, quote = body.strip(), value("日期", "date"), value("原话", "quote").strip("「」“”\"")
        if not body or len(body) > LIMIT or len(quote) > LIMIT:
            unread.append(line.strip()[:200])
            continue
        found.append(entry(chapter, body, source=source, day=day if re.fullmatch(r"\d{4}(-\d\d){0,2}", day) else "", quote="" if quote.casefold() in {"无", "没有", "none", "n/a"} else quote, basis="said" if value("依据", "basis").casefold() in {"原话", "said"} else "inferred"))
    return found, unread


def read_amphora(data, source):
    """Entries in the JSON file of Amphora, a browser extension that saves ChatGPT's memory, and what was left out.

    ChatGPT does not sort its memories, so they come without a chapter. They are its wording, not the user's.
    """
    if data.get("platform") != "chatgpt" or not isinstance(data.get("saved") or [], list) or not isinstance(data.get("summary") or {}, dict):
        raise ValueError(L("Only Amphora's JSON file of a ChatGPT memory can be read.", "只能读 Amphora 从 ChatGPT 导出的 JSON 文件。"))
    found, unread = [], [p[:200] for p in data.get("problems") or [] if isinstance(p, str)]

    def take(text, where, day="", chat=""):
        text = text.strip() if isinstance(text, str) else ""
        if not text or len(text) > LIMIT or av.SECRET.search(text):
            unread.append(L("Left out: empty, too long, or it looks like it holds a password: ", "没有放进来，内容是空的、太长，或好像有密码：") + av.masked(text)[:100])
            return
        cid = re.search(r"/c/([\w-]+)$", chat) if isinstance(chat, str) else None
        day = day if isinstance(day, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", day) else ""
        found.append(entry("", text, source=where[:100], day=day, basis="inferred", chat=cid.group(1) if cid else ""))

    for m in data.get("saved") or []:
        m = m if isinstance(m, dict) else {}
        take(m.get("content"), source, m.get("date"), m.get("chat"))
    for s in (data.get("summary") or {}).get("sections") or []:
        s = s if isinstance(s, dict) else {}
        where = source + L(", memory summary: ", " · 记忆总结：") + str(s.get("title") or "")
        for line in str(s.get("text") or "").splitlines():
            if line := re.sub(r"^\s*(?:[-*•]\s+|#+\s+)?", "", line).strip():
                take(line, where)
    return found, unread


def amphora(text):
    """The data of a JSON file, or None for an answer written in lines."""
    if text.lstrip("\ufeff \r\n\t").startswith("{"):
        with contextlib.suppress(ValueError):
            data = json.loads(text.lstrip("\ufeff"))
            return data if isinstance(data, dict) else None
        raise ValueError(L("This file is incomplete. Export it again.", "这个文件不完整，请重新导出。"))


def chat_id(e):
    """The ID under which the vault keeps the ChatGPT chat an entry came from."""
    return av.digest("chatgpt\0" + e["chat"])[:24] if e.get("chat") else ""


def field(asked, name, limit=LIMIT):
    value = asked.get(name, "")
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(L("Not saved: the text is too long or has the wrong format.", "没有保存：内容太长或格式不对。"))
    if av.SECRET.search(value):
        raise ValueError(L("Not saved: this looks like it contains a password or key. Remove it and try again.", "没有保存：内容里好像有密码或密钥，请删掉再试。"))
    return value.strip()


def change(asked):
    """One change asked for on the page. Returns a token that can undo it until the next change."""
    global last
    if not isinstance(asked, dict):
        raise ValueError(L("The request has the wrong format.", "请求格式不对。"))
    action, raw = asked.get("do"), asked.get("text")
    # Its memories are checked one by one, so that a password in one does not keep out the others.
    exported = amphora(raw) if action == "import" and isinstance(raw, str) and len(raw) <= av.SUMMARY_LIMIT else None
    text = "" if exported else field(asked, "text", av.SUMMARY_LIMIT if action in ("import", "sort") else LIMIT)
    id, chapter = field(asked, "id", 100), field(asked, "chapter", 100)
    source, local, result = field(asked, "source", 100), asked.get("local"), {}
    if local is not None and not isinstance(local, bool):
        raise ValueError(L("The request has the wrong format.", "请求格式不对。"))
    with changing, av.notes_lock():
        data = load()
        before = copy.deepcopy(data)
        if action == "undo":
            if not last or last[0] != id or last[2] != data:
                raise LookupError(L("This can no longer be undone.", "已经无法撤销。"))
            store(last[1])
            last = None
            return {}
        e = next((e for e in data["entries"] if e["id"] == id), None)
        if action in ("edit", "confirm", "remove", "local") and not e:
            raise LookupError(L("This entry was not found. It may have been deleted.", "没有找到这一条，可能已经删除。"))
        if action in ("add", "edit"):
            if not text:
                raise ValueError(L("Write something first.", "请先写点内容。"))
            if chapter not in KEYS:
                raise ValueError(L("Choose a chapter.", "请选择章节。"))
        if action == "add":
            data["entries"].append(entry(chapter, text, source="user", day=today(), confirmed=True, **({} if local is None else {"local": local})))
        elif action == "edit":
            if text != e["text"]:
                if e["confirmed"]:
                    e["old"].insert(0, {"day": e["day"], "text": e["text"]})
                e.update(text=text, source="user", day=today(), quote="", basis="said")
            e.update(chapter=chapter, confirmed=True, **({} if local is None else {"local": local}))
        elif action == "confirm":
            if not e["chapter"]:
                raise ValueError(L("Choose a chapter.", "请选择章节。"))
            e["confirmed"] = True
        elif action == "local" and local is not None:
            e["local"] = local
        elif action == "remove":
            data["entries"].remove(e)
            if not e["confirmed"]:
                data["refused"].append(same(e["text"]))  # so that the next import does not ask again
        elif action == "import":
            found, unread = read_amphora(exported, source) if exported else read_lines(text, source)
            if not found:
                raise ValueError(L("Nothing could be read. Paste the whole answer to the prompt.", "没有读到内容。请粘贴 AI 按提示词写的整段回答。"))
            known = {*data["refused"], *(same(x["text"]) for x in data["entries"]), *(same(o["text"]) for x in data["entries"] for o in x["old"])}
            fresh = []
            for x in found:
                if same(x["text"]) not in known:
                    known.add(same(x["text"]))
                    fresh.append(x)
            data["entries"] += fresh
            result = {"added": len(fresh), "known": len(found) - len(fresh), "unread": unread}
        elif action == "sort":
            names, waiting = {n.casefold(): c[0] for c in CHAPTERS for n in c[:3]}, {e["id"]: e for e in data["entries"] if not e["chapter"]}
            result = {"sorted": 0, "unread": []}
            for line in filter(str.strip, text.splitlines()):
                key, _, name = line.strip().partition(" ")
                found = names.get(name.strip().casefold())
                if not found or key not in waiting:
                    result["unread"].append(line.strip()[:200])
                    continue
                waiting.pop(key).update(chapter=found, local=found in PRIVATE)
                result["sorted"] += 1
        else:
            raise ValueError(L("The request has the wrong format.", "请求格式不对。"))
        if data != before:
            store(data)
            last = (secrets.token_hex(8), before, copy.deepcopy(data))
            result["undo"] = last[0]
    return result


def check():
    """Every quote with the user's own messages that hold it, compared as the rules are: [(entry, [(day, chat)])]."""
    quoted = [(e, av.squeeze(e["quote"]), []) for e in load()["entries"] if e["quote"]]
    conn = av.reading()
    with contextlib.closing(conn) if conn else contextlib.nullcontext():
        for body, stamp, sid in conn.execute("SELECT body,timestamp,session_id FROM messages WHERE role='user' ORDER BY timestamp") if conn else []:
            said = av.squeeze(av.typed(body))
            for _, quote, places in quoted:
                if quote and quote in said:
                    places.append((av.local(stamp)[:10] if stamp else "", sid))
    return [(e, places) for e, _, places in quoted]


def prompt():
    names = L(", ".join(c[1] for c in CHAPTERS), "、".join(c[2] for c in CHAPTERS))
    return L(f"""Please write out everything you remember about me, item by item, including saved memories and whatever you have concluded from our past chats.

1. One fact per line. Do not merge, leave out, or flatter.
2. Use exactly this format:
- [chapter] fact | basis: said or inferred | date: YYYY-MM-DD or unknown | quote: my exact words, or none
3. The chapter is one of: {names}
4. Use "said" only if I said it myself. Anything you summed up or guessed is "inferred".
5. If something changed over time, write both the old and the new, on separate lines.
6. No ID numbers, card numbers or passwords.
7. End with one line saying whether anything was left out.""", f"""请把你记得的、关于我的一切逐条写出来，包括已保存的记忆，以及你从过去聊天里推断出来的内容。

1. 一行只写一件事，不要合并，不要省略，也不要美化。
2. 严格使用这个格式：
- [分类] 内容 | 依据：原话 或 推断 | 日期：YYYY-MM-DD 或 未知 | 原话：我当时说的话，没有就写 无
3. 分类只能从这些里选：{names}
4. 我亲口说过的写“原话”，你自己总结或猜的写“推断”。
5. 说法前后变过的，新旧都写，各占一行。
6. 不要写证件号、银行卡号、密码。
7. 最后单独写一行：还有没有没列出来的内容。""")


def agent_prompt():
    command = f"{av.shlex_quote(sys.executable)} {av.shlex_quote(str(Path(__file__).resolve()))} suggest --source '%s' --file '%s'"
    start = av.VAULT / "START-HERE.md"
    return L(f"""Please look through my vault for what it says about me as a person. Read {start} first, then the topic pages, summaries and my rules, and the original chats where needed.

Write what you find to a temporary file in the format below, then run this command and delete the file. Everything goes to "Waiting for you"; I decide what is true. Do not edit the stored files directly.

    {command % ('your tool name', 'temporary-file.md')}

Check quotes against the original chat, word for word.

{prompt()}""", f"""请从我的知识库里找出和我这个人有关的内容。先读 {start}，再看主题页、对话总结和我的规则，需要时回到聊天原文。

把找到的内容按下面的格式写到临时文件，再运行这条命令，成功后删除临时文件。内容会进入“等你确认”，由我决定对不对。不要直接改存好的文件。

    {command % ('你的工具名', '临时文件.md')}

原话要回聊天原文核对，一字不差。

{prompt()}""")


def main():
    parser = argparse.ArgumentParser(description=L("add things about the user for them to check on the web page", "把关于用户的内容放进网页，等用户确认"))
    parser.add_argument("command", choices=["suggest", "unsorted", "sort", "check"])
    parser.add_argument("--source", help=L("where it comes from, such as the name of your tool", "来源，例如你的工具名"))
    parser.add_argument("--file")
    args = parser.parse_args()
    if args.command in ("suggest", "sort") and not args.file or args.command == "suggest" and not args.source:
        parser.error(L("suggest needs --source and --file; sort needs --file", "suggest 需要 --source 和 --file，sort 需要 --file"))
    os.umask(0o077)
    try:
        if args.command == "unsorted":
            for e in load()["entries"]:
                if not e["chapter"]:
                    print(e["id"], " ".join(e["text"].split()), sep="\t")
            return 0
        if args.command == "check":
            for e, places in check():
                where = ", ".join(f"{day or '?'} {sid}" for day, sid in places[:3]) or L("not found in the user's messages", "在用户说过的话里没找到")
                print(e["id"], e["quote"], where, sep="\t")
            return 0
        if args.command == "sort":
            r = change({"do": "sort", "text": Path(args.file).expanduser().read_text(encoding="utf-8")})
            print(L(f"{r['sorted']} given a chapter.", f"已给 {r['sorted']} 条分好章节。"), *(L("Not read: ", "没读懂：") + x for x in r["unread"]), sep="\n")
            return 0
        r = change({"do": "import", "text": Path(args.file).expanduser().read_text(encoding="utf-8"), "source": args.source})
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    print(L(f"{r['added']} added for the user to check, {r['known']} already known or refused.", f"放进 {r['added']} 条等用户确认，{r['known']} 条已经有了或用户说过不对。"))
    if r["unread"]:
        print(L("Not in the format:", "格式不对，没有读到："), *r["unread"], sep="\n- ")
    return 0


if __name__ == "__main__":
    sys.exit(main())
