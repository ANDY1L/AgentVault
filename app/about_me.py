#!/usr/bin/env python3
"""What the user has confirmed about themselves, kept on this computer.

STORE holds everything. What an AI concluded waits there until the user agrees.
SHARED is a copy, for AIs to read, of what is confirmed and not marked "this
computer only". Neither is a topic page, so other apps are never served them.

An agent can add things for the user to check, but cannot confirm them:

    python3 app/about_me.py suggest --source "Codex" --file found.md
        one per line in the format of prompt(), or the file that
        export_chatgpt_memory.js saves, whose entries have no chapter yet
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
EXPORTS = "knowledge/private/chatgpt-memory"  # files from export_chatgpt_memory.js, kept as they came; entries point into them
SCRIPT = Path(__file__).resolve().with_name("export_chatgpt_memory.js")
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
CHANGING = {"now", "work", "body", "home", "money", "fun", "goal", "mind", "how"}  # what may no longer be so later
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
            if not (all(isinstance(e[k], str) for k in ["id", "chapter", "text", "source", "day", "quote", "basis"]) and (e["chapter"] in KEYS or not e["chapter"] and not e["confirmed"]) and isinstance(e.get("chat", ""), str) and isinstance(e.get("past", False), bool) and all(isinstance(x, str) for x in e.get("refs", [])) and all(isinstance(e[k], bool) for k in ["confirmed", "local"]) and all(isinstance(o["day"], str) and isinstance(o["text"], str) for o in e["old"])):
                raise ValueError
        refused = saved.get("refused", [])
        if not all(isinstance(x, str) for x in refused):
            raise ValueError
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ValueError(L(f"The file about you is damaged, so nothing was changed: {STORE}", f"存放“关于我”的文件损坏了，没有改动它：{STORE}")) from None
    return {"entries": entries, "refused": refused}


def dated(e):
    """When it was said. For what changes with time, an AI is told that it held as of that month."""
    if not e["day"]:
        return ""
    month = re.match(r"(\d{4})-(\d\d)", e["day"])
    if month and e["chapter"] in CHANGING and not e.get("past"):
        return L(f" (as of {month[1]}-{month[2]})", f"（截至 {month[1]} 年 {int(month[2])} 月）")
    return L(f" ({e['day']})", f"（{e['day']}）")


def kept(e):
    """Confirmed now. Something that changes and has no date holds as of today."""
    e["confirmed"] = True
    if e["chapter"] in CHANGING and not e["day"]:
        e["day"] = today()


def shared(data):
    """The version an AI may read."""
    lines = [L("# About me", "# 关于我"), "", L("Confirmed by the user on the web page. This file is generated; edit it there. Background only: what the user says now comes first.", "用户在网页上逐条确认过的内容。本文件自动生成，请在网页里修改。只作背景，与用户现在说的冲突时，以现在说的为准。")]
    for key, en, zh, *_ in CHAPTERS:
        told = [e for e in data["entries"] if e["chapter"] == key and e["confirmed"] and not e["local"]]
        if told:
            lines += ["", "## " + L(en, zh), "", *("- " + " ".join(e["text"].split()) + dated(e) + (L(" [was true then; no longer the case]", "（以前如此，现在变了）") if e.get("past") else "") for e in told)]
    return "\n".join(lines) + "\n"


def store(data):
    # The version for an AI first: if only one of the two can be written, it must not be the one that keeps too much.
    av.atomic(av.VAULT / SHARED, shared(data))
    note = "Private. Do not repeat entries with \"local\": true to other apps. Change this file only through the web page."
    av.write_json(av.VAULT / STORE, {"note": note, **data})


def page():
    with changing, av.notes_lock():
        data = load()
        # An interrupted change is made good here.
        copy_file = av.VAULT / SHARED
        if (av.VAULT / STORE).exists() and (not copy_file.exists() or copy_file.read_text(encoding="utf-8") != shared(data)):
            av.atomic(copy_file, shared(data))
    saved = set()
    if any(e.get("chat") for e in data["entries"]) and (conn := av.reading()):
        with contextlib.closing(conn):
            saved = {r[0] for r in conn.execute("SELECT id FROM sessions")}
    entries = [{**e, "chat": chat_id(e) if chat_id(e) in saved else ""} for e in data["entries"]]  # only chats that can be opened
    return {"entries": entries, "chapters": [{"id": k, "name": L(en, zh), "local": local, "question": L(q_en, q_zh)} for k, en, zh, local, q_en, q_zh in CHAPTERS],
            "shared": shared(data), "prompt": prompt(), "agent_prompt": agent_prompt(), "script": SCRIPT.read_text(encoding="utf-8")}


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


def read_export(data, source, name):
    """Entries in a file of export_chatgpt_memory.js, and what was left out. Each names its place in the file.

    The text is taken as it is. Only the user wrote the custom instructions; the rest is ChatGPT's wording.
    """
    found, unread = [], [str(p)[:200] for p in data["problems"]]

    def take(text, ref, basis="inferred", part="", day="", chat=""):
        text = text.strip() if isinstance(text, str) else ""
        if not text:
            return
        if len(text) > LIMIT or without_numbers(text) != text:
            unread.append(L("Only in the original file, too long or it looks like it holds a password or a document number: ", "只留在原文件里，内容太长，或好像有密码、证件号：") + without_numbers(text)[:100])
            return
        found.append(entry("", text, source=(source + part)[:100], day=day, basis=basis, chat=chat, refs=[f"{name}#{ref}"]))

    for i, m in enumerate((data["memories"] or {}).get("memories") or []):
        changed = m.get("last_updated")
        stamp = av.utc(changed.get("timestamp") if isinstance(changed, dict) else None) or av.utc(m.get("created_timestamp")) or av.utc(m.get("updated_at"))  # the last is only a day, in UTC
        take(m.get("content"), f"memories.memories.{i}", day=av.local(stamp)[:10] if stamp else "", chat=str(m.get("conversation_id") or ""))
    for i, x in enumerate((data["summary"] or {}).get("sections") or []):
        for line in str(x.get("description") or "").splitlines():
            take(re.sub(r"^\s*(?:[-*•]\s+|#+\s+)?", "", line), f"summary.sections.{i}", part=L(", memory summary: ", " · 记忆总结：") + str(x.get("title") or ""))
    for key, value in (data["instructions"] or {}).items():
        if key.endswith("_message"):
            take(value, f"instructions.{key}", "said", L(", custom instructions", " · 自定义指令"))
    return found, unread


def opened(text):
    """The data of an export file, or None for an answer written in lines."""
    if not text.lstrip("\ufeff \r\n\t").startswith("{"):
        return None
    try:
        data = json.loads(text.lstrip("\ufeff"))
    except ValueError:
        raise ValueError(L("This file is incomplete. Export it again.", "这个文件不完整，请重新导出。")) from None
    lists = lambda part, name: part is None or isinstance(part, dict) and isinstance(part.get(name), list) and all(isinstance(x, dict) for x in part[name])
    if not (data.get("format") == "agentvault-chatgpt-memory" and data.get("version") == 1 and isinstance(data.get("problems"), list) and isinstance(data.get("account"), dict)
            and lists(data.get("memories", 0), "memories") and lists(data.get("summary", 0), "sections") and isinstance(data.get("instructions", 0), (dict, type(None)))):
        raise ValueError(L("This is not a file from the export script.", "这不是导出脚本存下的文件。"))
    return data


def original(ref=""):
    """The place in a kept export file that an entry came from."""
    name, _, place = ref.partition("#")
    if not re.fullmatch(r"[0-9a-f]{16}\.json", name) or not (av.VAULT / EXPORTS / name).is_file():
        raise LookupError(L("The original file was not found.", "没有找到原文件。"))
    data = part = json.loads((av.VAULT / EXPORTS / name).read_text(encoding="utf-8-sig"))
    try:
        for step in place.split("."):
            part = part[int(step)] if isinstance(part, list) else part[step]
    except (KeyError, IndexError, TypeError, ValueError):
        raise LookupError(L("This place was not found in the original file.", "在原文件里没有找到这一处。")) from None
    return {"file": f"{EXPORTS}/{name}", "account": str(data["account"].get("email") or ""), "exported": av.local(av.utc(data.get("exported_at"))), "text": json.dumps(part, ensure_ascii=False, indent=2)}


def chat_id(e):
    """The ID under which the vault keeps the ChatGPT chat an entry came from."""
    return av.digest("chatgpt\0" + e["chat"])[:24] if e.get("chat") else ""


LABELLED = r"(?:护照|身份证|驾照|驾驶证|社安|社会安全|银行卡|信用卡|卡号|账号|passport|driver'?s? licen[cs]e|social security|SSN|SEVIS|account number|card number)"
NUMBERS = [re.compile(p, re.I) for p in [
    r"(?<!\d)\d{6}(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dX](?![\dA-Z])",  # Chinese ID card
    r"(?<![\d-])\d{3}-\d{2}-\d{4}(?![\d-])",  # Social Security number
    r"(?<![A-Z\d])(?:IOE\d{10}|N\d{10})(?!\d)",  # case and student record numbers
    LABELLED + r"[^\n\dA-Z]{0,12}(?:(?:number|no\.?|is|号码?|是|为)[^\n\dA-Z]{0,4}){0,3}(?!(?:19|20)\d\d[-/. ]?(?:0?[1-9]|1[0-2])(?!\d{3}))[A-Z]{0,3}\d(?:[ -]?\d){5,}",
    # Written without a colon: only something with a digit or a sign in it, so that ordinary words stay.
    r"(?:密码|口令)[ \t]+(?=[!-~]*[\d!@#$%^&*])[!-~]{6,}",
    r"(?:密码|口令)(?=[A-Za-z0-9!@#$%^&*_]*\d)[A-Za-z0-9!@#$%^&*_]{6,}",
    r"\b(?:password|passwd|passcode)[ \t]+(?=[!-~]*[\d!@#$%^&*])(?![A-Za-z_]\w*[.(\[])(?![A-Za-z0-9]+-[a-z]+(?![!-~]))[!-~]{6,}",
    # A password inside an address, up to the last @. A port followed by a path is not one.
    r"(?<=://)[^/\s:@\"'<>]*:(?![$<{*])(?!\d{1,5}(?:[/?#\s]|$))[^\s\"'<>]+(?=@[\w.-])",
    r"Authorization[\"']?[ \t]*:[ \t]*[\"']?Basic[ \t]+[A-Za-z0-9+/=]{8,}",
    r"\btoken[\"']?[ \t]*[:=][ \t]*[\"']?(?=[A-Za-z_-]*\d)[\w-]{20,}",
    r"(?<![A-Za-z])Bearer[ \t]+(?![a-z]+(?:-[a-z0-9]+)+(?![\w.~+/-]))(?=[\w.~+/-]*\d)[\w.~+/-]{20,}=*",
    r"(?:api[_-]?key|secret[_-]?access[_-]?key|(?:client|app)[_-]?secret|(?:access|auth|api|refresh)[_-]?token|_(?:SECRET|TOKEN|PASSWORD|KEY)\b)[\"']?[ \t]*[:=][ \t]*[\"']?(?=[A-Za-z_+/=-]*\d)[\w+/=-]{12,}",
    r"(?-i:(?<![A-Za-z0-9])[EG][A-HJ-NP-Z0-9]\d{7}(?![A-Za-z0-9]))",  # Chinese passport without a label
    r"(?:密码|口令|password|passcode|passwd|\bPIN\b)[\"']?\s*(?:(?:[:：=]|是|为)\s*[「“\"'`]?(?![A-Za-z_]\w*(?:\.\w+)+[\[(]|[A-Za-z_]\w*\(\))[!-~]{4,}|is\s+[「“\"'`]?(?=[!-~]*[\d!@#$%^&*])[!-~]{4,})"]]
CARD = re.compile(r"(?<![\d.])\d(?:[ -]?\d){12,18}(?![\d.])")


def is_card(number):
    """Card numbers end in a check digit; most other long numbers do not fit it."""
    digits = [int(x) for x in re.sub(r"\D", "", number)][::-1]
    return digits[-1:] and digits[-1] in (2, 3, 4, 5, 6) and (sum(digits[::2]) + sum(sum(divmod(2 * x, 10)) for x in digits[1::2])) % 10 == 0


IBAN = re.compile(r"(?<![A-Z0-9])[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?(?![A-Z0-9])")


def is_iban(number):
    """A bank account number carries its own check digits."""
    plain = number.replace(" ", "")
    return 15 <= len(plain) <= 34 and int("".join(str(int(c, 36)) for c in plain[4:] + plain[:4])) % 97 == 1


def without_numbers(text):
    """The text with passwords and the numbers of documents and cards covered. The user wants none of them kept here."""
    for p in NUMBERS:
        text = p.sub("***", text)
    text = IBAN.sub(lambda m: "***" if is_iban(m.group()) else m.group(), text)
    return CARD.sub(lambda m: "***" if is_card(m.group()) else m.group(), av.masked(text))


def field(asked, name, limit=LIMIT):
    value = asked.get(name, "")
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(L("Not saved: the text is too long or has the wrong format.", "没有保存：内容太长或格式不对。"))
    if without_numbers(value) != value:
        raise ValueError(L("Not saved: this looks like it contains a password, a key, or the number of a document or card. Remove it and try again.", "没有保存：内容里好像有密码、密钥、证件号或卡号，请删掉再试。"))
    return value.strip()


def change(asked):
    """One change asked for on the page. Returns a token that can undo it until the next change."""
    global last
    if not isinstance(asked, dict):
        raise ValueError(L("The request has the wrong format.", "请求格式不对。"))
    action, raw = asked.get("do"), asked.get("text")
    # Its entries are checked one by one, so that a password in one does not keep out the others.
    exported = opened(raw) if action == "import" and isinstance(raw, str) and len(raw) <= av.SUMMARY_LIMIT * 4 else None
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
        if action in ("edit", "confirm", "past", "remove", "local") and not e:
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
                e.pop("past", None)
            e.update(chapter=chapter, confirmed=True, **({} if local is None else {"local": local}))
        elif action == "confirm":
            if not e["chapter"]:
                raise ValueError(L("Choose a chapter.", "请选择章节。"))
            kept(e)
        elif action == "past":  # it was true then: kept as the past, with its own day
            if not e["chapter"]:
                raise ValueError(L("Choose a chapter.", "请选择章节。"))
            e.update(confirmed=True, past=True)
        elif action == "confirm_many":  # the ones the user saw listed, in one click that one undo takes back
            ids = asked.get("ids")
            if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
                raise ValueError(L("The request has the wrong format.", "请求格式不对。"))
            chosen = set(ids)
            for x in data["entries"]:
                if x["id"] in chosen and x["chapter"]:
                    kept(x)
        elif action == "local" and local is not None:
            e["local"] = local
        elif action == "remove":
            data["entries"].remove(e)
            if not e["confirmed"]:
                data["refused"].append(same(e["text"]))  # so that the next import does not ask again
        elif action == "import":
            if exported:
                source = "ChatGPT " + str(exported["account"].get("email") or "") if exported["account"].get("email") else source
                name = av.digest(raw)[:16] + ".json"
                av.atomic(av.VAULT / EXPORTS / name, raw)
                found, unread = read_export(exported, source, name)
            else:
                found, unread = read_lines(text, source)
            if not found:
                raise ValueError(L("Nothing could be read. Paste the whole answer to the prompt.", "没有读到内容。请粘贴 AI 按提示词写的整段回答。"))
            known = {*data["refused"], *(same(x["text"]) for x in data["entries"]), *(same(o["text"]) for x in data["entries"] for o in x["old"])}
            fresh = []
            for x in found:
                if same(x["text"]) not in known:
                    known.add(same(x["text"]))
                    fresh.append(x)
            # What is already here keeps its wording and gains a pointer to the other place that says it.
            here = {same(t): e for e in data["entries"] for t in [*(o["text"] for o in e["old"]), e["text"]]}
            for x in found:
                if x.get("refs") and (e := here.get(same(x["text"]))):
                    e["refs"] = list(dict.fromkeys([*e.get("refs", []), *x["refs"]]))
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
7. Write each fact in the language I used for it, and do not translate my words. Keep the chapter names and the words basis, said, inferred, date and quote as they are.
8. End with one line saying whether anything was left out.""", f"""请把你记得的、关于我的一切逐条写出来，包括已保存的记忆，以及你从过去聊天里推断出来的内容。

1. 一行只写一件事，不要合并，不要省略，也不要美化。
2. 严格使用这个格式：
- [分类] 内容 | 依据：原话 或 推断 | 日期：YYYY-MM-DD 或 未知 | 原话：我当时说的话，没有就写 无
3. 分类只能从这些里选：{names}
4. 我亲口说过的写“原话”，你自己总结或猜的写“推断”。
5. 说法前后变过的，新旧都写，各占一行。
6. 不要写证件号、银行卡号、密码。
7. 我当时用什么语言说的，就用什么语言写，不要翻译我的话。分类名和“依据、原话、推断、日期”这几个词照抄。
8. 最后单独写一行：还有没有没列出来的内容。""")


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
    parser.add_argument("--include-private", action="store_true", help=L("also print entries kept on this computer; whatever is printed reaches the AI running this", "连“只留本机”的条目一起打印；打印出来的内容会到运行它的 AI 那里"))
    args = parser.parse_args()
    if args.command in ("suggest", "sort") and not args.file or args.command == "suggest" and not args.source:
        parser.error(L("suggest needs --source and --file; sort needs --file", "suggest 需要 --source 和 --file，sort 需要 --file"))
    os.umask(0o077)
    try:
        if args.command == "unsorted":
            waiting = [e for e in load()["entries"] if not e["chapter"]]
            shown = [e for e in waiting if args.include_private or not e["local"]]
            for e in shown:
                print(e["id"], " ".join(e["text"].split()), sep="\t")
            if left := len(waiting) - len(shown):
                print(L(f"{left} entries are not printed: they are kept on this computer, as everything not sorted yet is. Printing them sends them to your AI service. Ask the user first, then add --include-private.", f"还有 {left} 条没有打印：它们是“只留本机”的（还没分类的默认如此）。打印出来就会发给你背后的 AI 服务。先问用户，同意后加 --include-private。"), file=sys.stderr)
            return 0
        if args.command == "check":
            for e, places in check():
                if e["local"] and not args.include_private:
                    continue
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
