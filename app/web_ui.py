#!/usr/bin/env python3
"""Local web page for browsing the vault. Standard library only.

It listens on this computer only (127.0.0.1) and every data request needs a
private key that is new each time it starts, so other users and websites cannot
read the vault.
It can add a new summary, change the display language, and keep what the user
writes on the page (thoughts, favourites, settled questions, About me and its links) in files of its
own. It never changes or deletes chats, summaries, topic pages or rules.
"""
import argparse
import datetime as dt
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
from urllib.parse import parse_qs, urlsplit
import webbrowser

spec = importlib.util.spec_from_file_location("agentvault", Path(__file__).resolve().with_name("agentvault.py"))
av = importlib.util.module_from_spec(spec)
spec.loader.exec_module(av)
L = av.L
spec = importlib.util.spec_from_file_location("memory_links", Path(__file__).resolve().with_name("memory_links.py"))
memory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(memory)
profile = memory.me
profile.av = av  # one vault and one language for all
spec = importlib.util.spec_from_file_location("people", Path(__file__).resolve().with_name("people.py"))
people = importlib.util.module_from_spec(spec)
spec.loader.exec_module(people)
people.me = profile

PAGE = Path(__file__).resolve().with_name("web_ui.html")
PORT = 8737
BATCH = 60  # messages in one page of a chat
LONG = 6000  # characters of a message shown before “显示全部”
FOUND = 40


def topic_item(t):
    return {"id": "主题页/" + t["path"].name, "title": t["name"], "summary": t["summary"], "when": t["when"], "aliases": t["aliases"], "time": t["updated"], "by": t["by"]}


def note_item(n):
    f = n["fields"]
    return {"id": "总结/" + n["path"].name, "title": n["title"], "topic": n["topic"], "category": n["category"], "status": f.get("状态", ""), "source": f.get("来源", ""), "date": n["date"]["label"], "basis": n["date"]["basis"], "origin": f"{n['date']['chat']}/{n['date']['message']}" if n["date"]["chat"] else "", "keywords": f.get("关键词", ""), "gist": av.note_gist(n["body"]), "time": n["saved"]}


def cleaned(value):
    """Mask anything that looks like a key, everywhere in a reply."""
    if isinstance(value, str):
        return av.masked(value)
    if isinstance(value, list):
        return [cleaned(x) for x in value]
    if isinstance(value, dict):
        return {k: cleaned(v) for k, v in value.items()}
    return value


def warning(status):
    if errors := status.get("errors"):
        return L(f"The last automatic save had {len(errors)} problems, so the latest content may be missing: {errors[0][:200]}", f"最近一次自动保存有 {len(errors)} 个问题，可能缺少最新内容：{errors[0][:200]}")
    try:
        hours = (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(status["finished_at"])).total_seconds() / 3600
    except (KeyError, ValueError):
        return L("No automatic save has finished yet.", "还没有完成过自动保存。")
    return L(f"No chats have been saved automatically for {hours:.0f} hours, so the latest content may be missing.", f"聊天已经有 {hours:.0f} 小时没有自动保存，可能缺少最新内容。") if hours > 24 else ""


def overview():
    status = av.read_json(av.VAULT / "index/status.json", {})
    return {"unsorted": av.unsorted(), "topics": [topic_item(t) for t in av.load_topics()], "notes": [note_item(n) for n in av.load_notes()],
            "rules": [{k: r.get(k, "") for k in ["id", "rule", "date", "topic", "quote", "wrong", "by"]} for r in reversed(av.load_rules()) if not r.get("retired") and not r.get("pending")],
            "collected": av.local(status["finished_at"]) if status.get("finished_at") else "", "warning": warning(status), "cloud": av.cloud_note(status)}


def document(id):
    for t in av.load_topics():
        if topic_item(t)["id"] == id:
            return {**topic_item(t), "body": t["body"], "folder": av.TOPICS}
    for n in av.load_notes():
        if note_item(n)["id"] == id:
            return {**note_item(n), "body": n["body"], "folder": av.N("notes")}
    raise LookupError(L("This document was not found. It may have been renamed or moved.", "没有找到这篇内容，可能已经改名或移走。"))


def with_index(work, empty):
    conn = av.reading()
    if not conn:
        return empty
    try:
        return work(conn)
    finally:
        conn.close()


def chat_item(conn, s):
    return {"id": s["id"], "title": av.readable_title(conn, s), "tool": s["tool"], "project": s["project"] or "", "time": av.local(s["updated"]), "transcript": s["transcript"]}


def chats():
    return with_index(lambda conn: {"chats": [chat_item(conn, s) for s in conn.execute("SELECT * FROM sessions WHERE ifnull(hidden,'')='' ORDER BY updated DESC").fetchall()]}, {"chats": []})


def message(row, full=False):
    body = row["body"]
    if row["role"] == "user":
        body = av.typed(body) or body
    # Mask before cutting: half a key no longer looks like one.
    body = av.masked(body)
    return {"seq": row["seq"], "role": row["role"], "replaced": row["kind"] == av.ASIDE, "time": av.local(row["timestamp"]) if row["timestamp"] else "", "body": body if full else body[:LONG], "length": len(body), "cut": not full and len(body) > LONG}


def chat(id="", transcript="", start="", before="", tools=""):
    """One page of a chat. start: from this message; before: the page ending there; before=end: the last page."""
    def work(conn):
        s = conn.execute("SELECT * FROM sessions WHERE id=? OR transcript=?", (id or None, transcript or None)).fetchone()
        if not s:
            raise LookupError(L("This chat was not found.", "没有找到这个聊天。"))
        backwards = bool(before)
        limit = "" if before in ("", "end") else " AND seq<%d" % int(before)
        if start:
            limit += " AND seq>=%d" % int(start)
        roles = "" if tools == "1" else " AND role IN ('user','assistant')"
        shown, more = [], False
        for row in conn.execute(f"SELECT * FROM messages WHERE session_id=?{limit}{roles} ORDER BY seq {'DESC' if backwards else 'ASC'}", (s["id"],)):
            if tools != "1" and (not row["body"].strip() or row["role"] == "user" and not av.typed(row["body"])):
                continue  # only text that a tool added
            if len(shown) == BATCH:
                more = True
                break
            shown.append(message(row))
        if backwards:
            shown.reverse()
        first = shown[0]["seq"] if shown else 0
        earlier = more if backwards else bool(conn.execute(f"SELECT 1 FROM messages WHERE session_id=? AND seq<?{roles} LIMIT 1", (s["id"], first)).fetchone())
        last = shown[-1]["seq"] if shown else 0
        later = bool(conn.execute(f"SELECT 1 FROM messages WHERE session_id=? AND seq>?{roles} LIMIT 1", (s["id"], last)).fetchone()) if backwards else more
        return {**chat_item(conn, s), "messages": shown, "earlier": earlier, "later": later}
    return with_index(work, {"messages": [], "title": L("No chats yet", "还没有聊天"), "earlier": False, "later": False})


def whole_message(id, seq):
    def work(conn):
        row = conn.execute("SELECT * FROM messages WHERE session_id=? AND seq=?", (id, int(seq))).fetchone()
        if not row:
            raise LookupError(L("This message was not found.", "没有找到这条消息。"))
        return message(row, full=True)
    return with_index(work, {})


def excerpt(body, words):
    return " ".join(re.sub(r"^#{1,6}\s+", "", av.excerpt_of(body, words), flags=re.M).split())[:260]


def search_docs(q):
    words, ranked = q.casefold().split(), []
    if not words:
        return {"results": []}
    docs = [(topic_item(t), [t["name"], *t["aliases"]], t["summary"] + " " + t["when"], t["raw"], t["body"]) for t in av.load_topics()]
    docs += [(note_item(n), [n["topic"]], " ".join([n["title"], n["category"], n["fields"].get("关键词", "")]), n["raw"], n["body"]) for n in av.load_notes()]
    for order, (item, names, about, raw, body) in enumerate(docs):
        sure, text = av.closeness(q, names, about), raw.casefold()
        if sure or all(w in text for w in words):
            ranked.append((-sure, -min(sum(text.count(w) for w in words), 50), order, {**item, "excerpt": excerpt(body, words)}))
    return {"results": [x[3] for x in sorted(ranked, key=lambda x: x[:3])]}


def search_chats(q, tools=""):
    words = q.lower().split()
    if not words:
        return {"results": [], "more": False}

    def work(conn):
        scope = "s.hidden IS NOT 'copy'" if tools == "1" else "ifnull(s.hidden,'')='' AND m.role IN ('user','assistant')"
        rows = conn.execute("SELECT s.*,m.seq,m.role,m.body,m.timestamp FROM messages m JOIN sessions s ON m.session_id=s.id WHERE " + scope + av.contains("m.body", words) + " ORDER BY m.timestamp DESC", words)
        found, titles = [], {}
        for r in rows:
            body = av.typed(r["body"]) if r["role"] == "user" else r["body"]
            if not all(w in body.lower() for w in words):
                continue
            if len(found) == FOUND:
                return {"results": found, "more": True}
            if r["id"] not in titles:
                titles[r["id"]] = av.readable_title(conn, r)
            found.append({"id": r["id"], "title": titles[r["id"]], "seq": r["seq"], "role": r["role"], "tool": r["tool"], "time": av.local(r["timestamp"]) if r["timestamp"] else "", "excerpt": excerpt(body, words)})
        return {"results": found, "more": False}
    return with_index(work, {"results": [], "more": False})


# What the knowledge page shows, and the headings it comes from (summaries and topic pages, Chinese and English).
PARTS = {
    "gist": ["一句话", "一句话总结", "In one line"],
    "now": ["现状", "Current state"],
    "background": ["当时的情况", "背景和目标", "The situation at the time"],
    "steps": ["我是怎么一步步想过来的", "我的思考过程", "How my thinking developed"],
    "turns": ["想法转变的关键时刻", "Key moments when my thinking changed"],
    "changes": ["想法的变化", "Changes of mind"],
    "decisions": ["决定和原因", "已经决定的事", "Decisions and reasons"],
    "ended": ["最后停在哪里", "Where it ended"],
    "cares": ["我反复在意的事", "What I kept coming back to"],
    "facts": ["已确认的事实", "Confirmed facts"],
    "cards": ["事实卡片", "Fact cards"],
    "open": ["未解决的问题", "Open questions"],
    "next": ["下一步", "Next steps"],
    "unsure": ["当时还没想明白的", "还没想清楚的问题", "What I had not worked out yet"],
    "undone": ["还没做完的事", "Not done yet"],
    "quotes": ["最能代表我当时想法的原话", "值得保留的我的原话", "My words that best show my thinking"],
}
THINKING, KEY, OPEN = ["background", "steps", "turns", "changes"], ["gist", "now", "ended", "decisions", "cares", "facts", "cards", "quotes"], ["open", "next", "unsure", "undone"]
NOTHING = re.compile(r"\W*(无|暂无|没有|none|nothing)\W*", re.I)
ASIDE = re.compile(r"来源|已过期|继续阅读|留给我自己补充|sources|expired|outdated|left for me", re.I)
MENTIONS = 5  # passages of each kind shown for one matter


def parts(body, others=False):
    """The sections of a document that the knowledge page knows, by the names in PARTS; others adds the rest under their own headings."""
    found = {}
    for m in re.finditer(r"^##[ \t]+([^\n]+)\n(.*?)(?=^##[ \t]|\Z)", body, re.M | re.S):
        title, text = m.group(1).strip().casefold(), m.group(2).strip()
        part = next((k for k, names in PARTS.items() for x in names if re.match(re.escape(x.casefold()) + r"(?!\w)", title)), None)
        part = part or others and m.group(1).strip()
        if part and text and not NOTHING.fullmatch(text):
            found[part] = (found[part] + "\n\n" if part in found else "") + text
    return found


def stages(text):
    """[(heading, text)] of a section divided by ### headings; text before the first has no heading."""
    pieces = re.split(r"^###[ \t]+(.+)$", text, flags=re.M)
    result = [("", pieces[0].strip())] + [(re.sub(r"^(\d+[.、)）]|[一二三四五六七八九十]+、)\s*", "", h.strip()), t.strip()) for h, t in zip(pieces[1::2], pieces[2::2])]
    return [x for x in result if any(x)]


def points(text):
    """Separate items of a section: its list entries with what is indented under them, otherwise its paragraphs."""
    if re.search(r"^([-*+]|\d+[.)])\s+\S", text, re.M):
        found = re.findall(r"^(?:[-*+]|\d+[.)])\s+(.+(?:\n[ \t]+\S.*)*)", text, re.M)
    else:
        found = [x for x in re.split(r"\n\s*\n", text) if not x.startswith(("#", "```", "|"))]
    return [x.strip() for x in found if x.strip() and not NOTHING.fullmatch(x)]


def matters():
    """Every matter, with whether it is held back from outside apps and which of its summaries are."""
    topics, notes = av.load_topics(), av.load_notes()
    try:
        served = {x["path"] for kind in av.outside(topics, notes) for x in kind}
    except ValueError:
        served = set()  # with a damaged list nothing is served; the user still sees everything here
    result = av.by_matter(topics, notes)
    for m in result:
        m["private"] = not any(x["path"] in served for x in [*([m["page"]] if m["page"] else []), *m["notes"]])
    return result


SAID = 300  # characters of one message shown on a day of the timeline
QUOTES = 6  # of each summary, on a day of the timeline


def said(conn, where="", args=()):
    """What the user typed themselves, with the local day. Hidden copies, sub-agents and replaced versions are left out."""
    for r in conn.execute("SELECT s.*,m.seq,m.body,m.timestamp FROM messages m JOIN sessions s ON s.id=m.session_id WHERE ifnull(s.hidden,'')='' AND m.role='user' AND m.timestamp!='' AND ifnull(m.kind,'')!=?" + where + " ORDER BY m.session_id,m.seq", (av.ASIDE, *args)):
        when = av.local(r["timestamp"])
        if re.match(r"\d{4}-\d\d-\d\d ", when) and (text := av.typed(r["body"])):
            yield r, when[:10], when[11:16], text


def timeline():
    """For each day, the chats the user said something in. A conversation without a summary shows up here too."""
    def work(conn):
        found, titles = {}, {}
        for r, on, at, _ in said(conn):
            x = found.get((on, r["id"]))
            if x:
                x["n"] += 1
                continue
            if r["id"] not in titles:
                titles[r["id"]] = av.readable_title(conn, r)
            found[on, r["id"]] = {"day": on, "id": r["id"], "title": titles[r["id"]], "tool": r["tool"], "seq": r["seq"], "time": at, "n": 1}
        return {"chats": sorted(found.values(), key=lambda x: (x["day"], x["time"]))}
    return with_index(work, {"chats": []})


def timeline_day(d=""):
    """One day in detail: the user's own words in each chat, and the quotes in the summaries of conversations that began then."""
    try:
        date = dt.date.fromisoformat(d)
    except ValueError:
        raise ValueError(L("This is not a date.", "这不是一个日期。")) from None

    def work(conn):
        chats = {}
        # Stored times are in UTC, so the neighbouring days are read too and then compared in local time.
        span = (str(date - dt.timedelta(days=1)), str(date + dt.timedelta(days=2)))
        for r, on, at, text in said(conn, " AND m.timestamp>=? AND m.timestamp<?", span):
            if on == d:
                text = " ".join(av.masked(text).split())  # masked before cutting, as in message()
                chats.setdefault(r["id"], []).append({"seq": r["seq"], "time": at, "text": text[:SAID] + ("…" if len(text) > SAID else "")})
        return chats
    notes = {}
    for n in av.load_notes():
        if n["date"]["day"] == d:
            found = points(parts(n["body"], others=True).get("quotes", ""))
            if found:
                notes[note_item(n)["id"]] = found[:QUOTES]
    return {"chats": with_index(work, {}), "quotes": notes}


# Things that happened, gathered from outside the chats (mail, recordings and so on) by scripts or an AI: one JSON
# object per line in any .jsonl file here. It is private: only this page reads it, and no outside app is given it.
LIFE = "knowledge/private/timeline"
LIFE_DATE = re.compile(r"\d{4}-\d\d(-\d\d)?")


def life():
    """The entries of every file, by date. Of two with one id the later file wins. A line {"covers": [months]} hides
    the entries that other files marked "auto" for those months, as someone has since gone through them by hand.
    Only a known day goes into the timeline: an entry with "unsure" (why) or a month alone is returned apart, as pending."""
    found, covered, damaged = {}, {}, 0
    for path in sorted((av.VAULT / LIFE).glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                x = json.loads(line)
                if "covers" in x:
                    covered.update({str(m): path.name for m in x["covers"]})
                    continue
                if not (x["id"] and x["title"] and isinstance(x["title"], str) and LIFE_DATE.fullmatch(x["date"])):
                    raise ValueError
                if x["date"][8:]:
                    dt.date.fromisoformat(x["date"])
                # A string would pass an item by item check and then break the page, which expects a list.
                if not all(isinstance(x.get(k, []), list) and all(isinstance(y, str) for y in x.get(k, [])) for k in ["details", "refs", "sources"]):
                    raise ValueError
            except (ValueError, TypeError, KeyError):
                damaged += 1
                continue
            text = lambda k: x[k] if isinstance(x.get(k), str) else ""
            found[str(x["id"])] = ({"id": str(x["id"]), "date": x["date"], "title": x["title"], **{k: text(k) for k in ["time", "end", "category", "note", "unsure"]},
                                    "sources": x.get("sources") or ["other"], "details": x.get("details", []), "refs": x.get("refs", []), "minor": x.get("minor") is True}, x.get("auto") is True, path.name)
    entries = [x for x, auto, name in found.values() if not (auto and covered.get(x["date"][:7], name) != name)]
    entries.sort(key=lambda x: (x["date"], x["time"]))
    known = lambda x: len(x["date"]) == 10 and not x["unsure"]
    return {"entries": [x for x in entries if known(x)], "pending": [x for x in entries if not known(x)], "damaged": damaged}


def life_record(ref):
    """One original record that an entry points to."""
    try:
        found = av.read_json(av.VAULT / LIFE / "records.json", {}).get(ref)
    except (ValueError, AttributeError):
        found = None
    if not isinstance(found, dict):
        raise LookupError(L("The original record was not found.", "没有找到这条原始记录。"))
    return {k: str(found.get(k, "")) for k in ["date", "source", "title", "text", "link", "note"]}


def day(note):
    """The day a conversation began, or no day at all: the day of saving would be a wrong answer."""
    return note["date"]["day"] or L("date unknown", "日期未知")


def by_day(note):
    """For sorting. A conversation without a date took place on the day it was saved at the latest."""
    return note["date"]["day"] or note["saved"][:10]


def keywords(m):
    """{casefolded: (keyword, when last used)} of a matter, the latest first.

    A keyword is used by the conversations whose summary has it. One that only the topic page has
    counts as used when the matter was last talked about.
    """
    when = lambda n: (by_day(n), n["saved"])
    notes = sorted(m["notes"], key=when, reverse=True)
    found = {}
    for n in notes:
        for w in av.split_names(n["fields"].get("关键词", "")):
            found.setdefault(w.casefold(), (w, when(n)))
    if m["page"]:
        latest = when(notes[0]) if notes else (m["page"]["updated"][:10], m["page"]["updated"])
        for w in m["page"]["aliases"]:
            found.setdefault(w.casefold(), (w, latest))
    found.pop(m["name"].casefold(), None)
    return dict(sorted(found.items(), key=lambda x: x[1][1], reverse=True))


def recent_keywords(all):
    """The keywords of every matter together, the most recently used first."""
    found = {}
    for m in all:
        for key, (w, when) in keywords(m).items():
            if key not in found or when > found[key][1]:
                found[key] = (w, when)
    return [w for w, _ in sorted(found.values(), key=lambda x: x[1], reverse=True)]


MINE, mine = av.MINE, av.own_words  # what the user writes on the page
THOUGHT_LIMIT = 20000
UNDO_DAYS = 30
WORDS = "knowledge/manual/old-words.json"  # the user's own words worth meeting again, each with the situation it was said in, written by an AI
IDEAS = "knowledge/manual/thinking-topics.json"  # topics worth thinking about, drawn from the records by an AI; what the user does with them is kept in MINE
writing = threading.Lock()


def ideas():
    """Topics to choose from when there is time to think, with the one chosen now and those thought through."""
    try:
        saved = av.read_json(av.VAULT / IDEAS, {})
        text = lambda x, names: all(isinstance(x.get(n, ""), str) for n in names)
        topics = saved.get("topics", [])
        for t in topics:
            if not (t["id"] and t["title"] and text(t, ["id", "title", "group", "why", "matter"]) and isinstance(t.get("minutes", 15), int) and all(isinstance(q, str) for q in t["questions"]) and all(q["text"] and text(q, ["text", "day", "chat", "doc"]) for q in t.get("quotes", []))):
                raise ValueError
        if len({t["id"] for t in topics}) < len(topics):
            raise ValueError
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ValueError(L(f"The file with the topics is damaged. Ask an AI to repair it: {IDEAS}", f"存放选题的文件损坏了，请让 AI 修好它：{IDEAS}")) from None
    own = mine()
    blank = {"group": "", "why": "", "matter": "", "minutes": 15, "quotes": []}
    return {"topics": [{**blank, **t} for t in topics], "updated": saved.get("updated", ""), "picked": own["picked"], "finished": own["finished"]}


def ideas_prompt():
    """What to tell an AI that can read this folder, so the topics keep up with the records."""
    path, start = av.VAULT / IDEAS, av.VAULT / "START-HERE.md"
    shape = '{"updated": "2026-01-31 20:00", "by": "", "topics": [{"id": "short-name", "group": "", "minutes": 15, "title": "", "why": "", "matter": "", "quotes": [{"text": "", "day": "2026-01-31", "chat": "transcripts/…/….md", "message": 12}], "questions": ["", "", ""]}]}'
    return {"text": L(f"""Please refresh the topics I can choose from when I have time to think.

1. Read {start} first, then my recent chats, summaries and topic pages. Look for what I keep coming back to, contradict myself on, or left without an answer. Skip chores and anything a search can settle.
2. Update {path}. Keep the topics that still fit and never change their id. Remove a topic only if it no longer makes sense and I have written nothing about it (see my-thoughts.json next to it, which you must not change). Aim for 15 to 25 topics.
3. For each topic: a title that is a real question; "why" in one or two sentences, based only on the records; one or two exact quotes from me, with the chat file and message number, checked against the original; three short questions that open the thinking. No advice, no plans, no guesses about my feelings.
4. Write each topic in the language I used for the matter. "minutes" is 5, 15 or 30. "matter" is the exact name of a topic page, or empty. Never include passwords, ID numbers or addresses.
5. Keep this shape, valid JSON: {shape}
6. Also add to {av.VAULT / WORDS}, keeping its shape and its other entries: exact sentences of mine worth meeting again months later, not commands to an AI. For each, "background" says in two or three sentences what was going on, what I was replying to, and what came of it, using only the records. Then set its "updated" to now.

Then tell me briefly which topics are new and which you removed.""", f"""请帮我更新「选题」，就是我有空思考时可以挑的那些题目。

1. 先读 {start}，再看我最近的聊天、对话总结和主题页。找我反复提到的、前后矛盾的、没有想出答案的事。琐事和查一下就有答案的不要。
2. 更新 {path}。还合适的选题留着，id 不要改。只有已经不成立、而且我没写过想法的才能删（我写的在旁边的 my-thoughts.json 里，不要改它）。总数保持在 15 到 25 个。
3. 每个选题：标题是一个真正的问题；why 用一两句话说明为什么值得想，只根据记录写；附一两句我的原话，写明聊天文件和消息编号，并回原文核对一字不差；再写三个能打开思路的小问题。不要给建议、不要列计划、不要猜我的心情。
4. 我当时用什么语言谈的，选题就用什么语言写。minutes 填 5、15 或 30。matter 填主题页的准确名字，没有就留空。不要写入密码、证件号和住址。
5. 保持这个格式，必须是有效的 JSON：{shape}
6. 顺便补充 {av.VAULT / WORDS}，保持原来的格式和已有内容：挑几句隔几个月再看仍有意思的我的原话，不要挑给 AI 下的指令。background 用两三句话写清当时在做什么、在回应什么、后来怎样，只根据记录写。写完把它的 updated 改成现在。

最后简短告诉我新增了哪些、删了哪些。""")}


def field(asked, name, limit=THOUGHT_LIMIT):
    value = asked.get(name, "")
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(L("Not saved: the text is too long or has the wrong format.", "没有保存：内容太长或格式不对。"))
    if av.SECRET.search(value):
        raise ValueError(L("Not saved: this looks like it contains a password or key. Remove it and try again.", "没有保存：内容里好像有密码或密钥，请删掉再试。"))
    return value.strip()


def change(asked):
    """One change to the user's own thoughts, favourites or settled questions."""
    if not isinstance(asked, dict):
        raise ValueError(L("The request has the wrong format.", "请求格式不对。"))
    action, id = asked.get("do"), field(asked, "id")
    if action == "rule":
        with writing:
            av.confirm_rule(id, asked.get("yes") is True)
        return {"id": id}
    matter, text, question = field(asked, "matter", 300), field(asked, "text"), field(asked, "question")
    topic = field(asked, "topic", 100)
    chosen = next((t for t in ideas()["topics"] if t["id"] == topic), None) if topic and action in ("pick", "finish") else None
    if topic and not chosen and action in ("pick", "finish"):
        raise LookupError(L("This topic was not found. The list may have been refreshed.", "没有找到这个选题，可能已经更新过了。"))
    now = dt.datetime.now()
    stamp = now.strftime("%Y-%m-%d %H:%M")
    with writing, av.notes_lock():
        data = mine()
        thought = next((t for t in data["thoughts"] if t["id"] == id), None)
        if action in ("add", "edit") and not text:
            raise ValueError(L("Write something first.", "请先写点内容。"))
        if action in ("edit", "remove") and not thought:
            raise LookupError(L("This thought was not found. It may have been deleted.", "没有找到这条想法，可能已经删除。"))
        if action == "add":
            if asked.get("ready") is True:  # a click on words an AI wrote: say so wherever the text goes
                text = L("[Clicked a ready answer written by an AI; not the user's own wording] ", "［点选了 AI 备好的答案，不是用户原话］") + text
            id = secrets.token_hex(8)
            data["thoughts"].insert(0, {"id": id, "matter": matter, "question": question, "text": text, "at": stamp, "edited": "", **({"topic": topic} if topic else {})})
        elif action == "edit":
            thought.update(matter=matter, text=text, edited=stamp)
        elif action == "remove":
            data["thoughts"].remove(thought)
            data["removed"].insert(0, {**thought, "removed": stamp})
        elif action == "restore":
            back = next((t for t in data["removed"] if t["id"] == id), None)
            if not back:
                raise LookupError(L("This thought can no longer be restored.", "这条想法已经无法恢复。"))
            data["removed"].remove(back)
            back.pop("removed")
            data["thoughts"] = sorted([back, *data["thoughts"]], key=lambda t: t["at"], reverse=True)
        elif action in ("star", "unstar") and matter:
            data["stars"] = [x for x in data["stars"] if x != matter] + ([matter] if action == "star" else [])
        elif action in ("settle", "reopen") and matter and text:
            data["settled"] = [x for x in data["settled"] if (x["matter"], x["text"]) != (matter, text)]
            if action == "settle":
                data["settled"].insert(0, {"matter": matter, "text": text, "at": stamp, **({"dismissed": True} if asked.get("dismissed") is True else {})})
        elif action in ("later", "back") and (id or matter and text):
            key = id or "conflict:" + matter + "\n" + av.masked(text).strip()
            data["later"] = [x for x in data.get("later", []) if x != key] + ([key] if action == "later" else [])
        elif action == "pick" and topic:
            data["picked"] = {"id": topic, "at": stamp}
        elif action == "unpick":
            data["picked"] = None
        elif action in ("finish", "unfinish") and topic:
            data["finished"] = [x for x in data["finished"] if x["id"] != topic]
            if action == "finish":
                data["finished"].insert(0, {"id": topic, "title": chosen["title"], "at": stamp})
                if data["picked"] and data["picked"]["id"] == topic:
                    data["picked"] = None
        else:
            raise ValueError(L("The request has the wrong format.", "请求格式不对。"))
        data["removed"] = [t for t in data["removed"] if t["removed"] > (now - dt.timedelta(days=UNDO_DAYS)).strftime("%Y-%m-%d %H:%M")]
        path = av.VAULT / MINE
        av.write_json(path, data)
        av.atomic(path.with_suffix(".md"), av.thoughts_page(data))
    return {"id": id}


def still_open(m):
    """Questions and next steps. The topic page is the newer word on them, so summaries count only without one."""
    if m["page"]:
        found = parts(m["page"]["body"])
        return [{"kind": k, "text": x} for k in ["open", "next"] for x in points(found.get(k, ""))]
    return [{"kind": k, "text": x} for n in m["notes"] for f in [parts(n["body"])] for k in ["open", "unsure", "next", "undone"] for x in points(f.get(k, ""))]


def matter_item(m, own=None):
    own = own or mine()
    settled = {x["text"] for x in own["settled"] if x["matter"] == m["name"]}
    page, notes = m["page"], m["notes"]
    named = [n["category"] for n in notes if n["category"] != av.unsorted()]
    return {"name": m["name"], "category": named[0] if named else av.unsorted(), "summary": page["summary"] if page and page["summary"] else av.note_gist(notes[0]["body"]) or notes[0]["title"] if notes else "",
            "time": max([*([page["updated"]] if page else []), *(n["saved"] for n in notes)], default=""), "keywords": [w for w, _ in keywords(m).values()], "notes": len(notes), "open": [o for o in still_open(m) if av.masked(o["text"]).strip() not in settled],
            "related": page["related"] if page else [], "starred": m["name"] in own["stars"], "private": m["private"], "thoughts": sum(t["matter"] == m["name"] for t in own["thoughts"])}


def knowledge():
    own, all = mine(), matters()
    talks = [{"day": n["date"]["day"], "end": n["date"]["end"], "when": n["date"]["label"], "basis": n["date"]["basis"], "saved": n["saved"], "matter": m["name"], "id": note_item(n)["id"], "title": n["title"], "gist": av.note_gist(n["body"]), "chat": n["date"]["chat"]} for m in all for n in m["notes"]]
    return {"matters": sorted((matter_item(m, own) for m in all), key=lambda m: m["time"], reverse=True), "words": recent_keywords(all), "talks": talks, "thoughts": own["thoughts"], "settled": own["settled"]}


def quotes():
    """The user's own words, to meet again later, each with what was going on at the time.

    Those in WORDS have a background written for them. Summaries saved after it was written, or all of them
    without it, give their own words with the one-line gist and the step in which they were said.
    """
    try:
        saved = av.read_json(av.VAULT / WORDS, {})
        chosen, since = saved.get("quotes", []), saved.get("updated", "") if saved.get("quotes") else ""
        if not isinstance(since, str) or not all(q["text"] and q["day"] and all(isinstance(q.get(k, ""), str) for k in ["text", "day", "background", "matter", "chat", "doc"]) for q in chosen):
            raise ValueError
    except (ValueError, TypeError, KeyError, AttributeError):
        chosen, since = [], ""  # still something to show; the file itself is left alone
    everything = matters()
    known, squeeze = {m["name"] for m in everything}, lambda s: re.sub(r"\s+", "", s)
    found = [{"background": "", "chat": "", "message": 0, "doc": "", **q, "matter": q["matter"] if q.get("matter") in known else ""} for q in chosen]
    seen = {squeeze(q["text"]) for q in found}
    for m in everything:
        for n in m["notes"]:
            if since and n["saved"] <= since or len(n["date"]["day"]) < 10:
                continue  # already chosen from, or the page could not say how long ago it was said
            told = parts(n["body"], others=True)
            for x in points(told.get("quotes", "")):
                said = re.search(r"「(.+)」|“(.+)”", x, re.S)
                if said and 8 <= len(text := (said.group(1) or said.group(2)).strip()) <= 140 and "http" not in text and squeeze(text) not in seen:
                    seen.add(squeeze(text))
                    step = next((h for h, inside in stages(told.get("steps", "")) if h and squeeze(text) in squeeze(inside)), "")
                    found.append({"text": text, "day": day(n), "matter": m["name"], "background": "\n".join(s for s in [av.note_gist(n["body"]) or n["title"], step] if s), "chat": "", "message": 0, "doc": note_item(n)["id"]})
    return {"quotes": found}


def export(name):
    """Everything saved on one matter as a single Markdown text."""
    m = next((m for m in matters() if m["name"] == name), None)
    if not m:
        raise LookupError(L("Nothing is saved under this name. It may have been renamed.", "没有找到这件事，可能已经改名。"))
    pieces = [f"# {name}", matter_item(m)["summary"], *([m["page"]["body"]] if m["page"] else []), av.own_on(name)]
    pieces += [f"# {day(n)} · {n['title']}\n\n{n['body']}" for n in sorted(m["notes"], key=by_day)]
    return {"text": "\n\n".join(x for x in pieces if x) + "\n"}


def matter(name):
    m = next((m for m in matters() if m["name"] == name), None)
    if not m:
        raise LookupError(L("Nothing is saved under this name. It may have been renamed.", "没有找到这件事，可能已经改名。"))
    talks = []
    for n in sorted(m["notes"], key=by_day):
        found = parts(n["body"], others=True)
        # A summary written freely has no such section; its own headings then tell how the thinking went.
        steps = stages(found["steps"]) if "steps" in found else [(h, t) for h, t in found.items() if h not in PARTS and not ASIDE.match(h)]
        talks.append({**note_item(n), "day": day(n), "gist": found.get("gist", ""), "stages": [{"title": h, "text": t} for h, t in steps],
                      **{k: found.get(k, "") for k in ["background", "turns", "ended", "cares", "cards", "unsure", "undone", "quotes"]}})
    page = m["page"]
    found = parts(page["body"]) if page else {}
    return {**matter_item(m), "talks": talks, "page": topic_item(page)["id"] if page else "", "mine": [t for t in mine()["thoughts"] if t["matter"] == name], "folder": av.TOPICS, "note_folder": av.N("notes"), **{k: found.get(k, "") for k in ["now", "changes", "decisions", "facts"]}}


def mentions(m, words):
    """Where the words were said, sorted into how the thinking went, what matters, and what is still open."""
    result = {"thinking": [], "key": [], "open": []}
    docs = ([(topic_item(m["page"])["id"], m["page"]["updated"][:10], m["page"]["body"])] if m["page"] else []) + [(note_item(n)["id"], day(n), n["body"]) for n in sorted(m["notes"], key=by_day)]
    for id, when, body in docs:
        for part, text in parts(body, others=True).items():
            if ASIDE.match(part):
                continue
            kind = "thinking" if part in THINKING else "open" if part in OPEN else "key"
            for heading, inside in stages(text):
                for x in points(inside) if part not in THINKING else re.split(r"\n\s*\n", inside):
                    if all(w in (heading + " " + x).casefold() for w in words) and any(w in x.casefold() for w in words):
                        result[kind].append({"part": part, "stage": heading, "text": excerpt(x, words), "doc": id, "day": when})
    return {k: {"count": len(v), "shown": v[:MENTIONS]} for k, v in result.items()}


def keyword(q):
    """Every matter a keyword touches, surest first, with the passages that mention it."""
    words, ranked = q.casefold().split(), []
    if not words:
        return {"matters": [], "thoughts": []}
    own = mine()
    for order, m in enumerate(matters()):
        item = matter_item(m, own)
        sure = av.closeness(q, [m["name"], *item["keywords"]], " ".join([item["summary"], *(n["title"] for n in m["notes"])]))
        said = mentions(m, words)
        total = sum(x["count"] for x in said.values())
        if sure >= 2 or total:
            named = av.closeness(q, [m["name"]])
            ranked.append((-(named if named >= 3 else 0), -(sure if sure >= 2 else 0), -total, order, {**item, "said": said, "total": total}))
    return {"matters": [x[-1] for x in sorted(ranked, key=lambda x: x[:-1])],
            "thoughts": [t for t in own["thoughts"] if all(w in " ".join([t["text"], t["question"], t["matter"]]).casefold() for w in words)]}


def bundle(topic, detail="standard", about=""):
    warnings = []
    text, _, skipped = av.recall_notes(topic, detail=detail, about=about == "1", warnings=warnings)
    if added := av.own_on(topic):
        text += "\n\n==========\n\n" + av.hide(added) + "\n"
    return {"text": text, "skipped": skipped, "warnings": warnings}


CHOICES = "knowledge/private/choices.json"  # answers an AI prepared, so that a conflict can be settled with one click


def offer(conflicts):
    """Attach the prepared answers to the conflicts they were written for. Changed wording gets none."""
    same = lambda matter, text: (matter, av.masked(text).strip())
    ready = {same(x["matter"], x["text"]): x for x in av.read_json(av.VAULT / CHOICES, {}).get("choices", [])}
    for c in conflicts:
        if x := ready.get(same(c["matter"], c["text"])):
            options = [{"label": o["label"], "answer": o["answer"]} for o in x["options"]]
            if options and all(isinstance(v, str) and v.strip() for o in options for v in o.values()):
                c.update(ask=str(x["ask"]), options=options)


def waiting():
    """What only the user can decide, for the first page. Facts and links themselves come from "about" and "links"."""
    status, own = av.read_json(av.VAULT / "index/status.json", {}), mine()
    settled = {(x["matter"], x["text"]) for x in own["settled"]}
    conflicts = [{"matter": t["name"], "kind": "conflict", "text": x} for t in av.load_topics() for x in points(av.topic_section(t["body"], "说法冲突")) if (t["name"], av.masked(x).strip()) not in settled]
    result, damaged, later = {"facts": 0, "links": 0, "people": 0}, [], set(own.get("later", []))
    put_off = [c for c in conflicts if "conflict:" + c["matter"] + "\n" + av.masked(c["text"]).strip() in later]
    conflicts = [c for c in conflicts if c not in put_off]
    try:
        offer(conflicts)
    except (ValueError, TypeError, KeyError, AttributeError):
        damaged.append(L(f"The file of ready answers is damaged and was left alone: {CHOICES}", f"存放现成答案的文件损坏了，没有使用：{CHOICES}"))
    try:
        entries = profile.load()["entries"]
        sure = {e["id"] for e in entries if e["confirmed"]}
        result["facts"] = sum(not e["confirmed"] and "fact:" + e["id"] not in later for e in entries)
        result["links"] = len({x["entry"] for x in memory.load() if x["state"] == "suggested" and x["entry"] in sure and "link:" + x["entry"] not in later})
    except ValueError as e:
        damaged.append(str(e))
    try:
        result["people"] = sum(x["state"] == "suggested" and "who:" + x["id"] not in later for x in people.load())
    except ValueError as e:
        damaged.append(str(e))
    dates = len(life()["pending"]) + sum(not n["date"]["day"] or n["date"]["basis"] == "written" for n in av.load_notes())
    saved = av.load_rules()
    rules = [{**{k: r.get(k, "") for k in ["id", "rule", "topic", "quote", "by", "wrong"]}, "instead_of": (old := av.in_force(saved, r.get("replaces"))) and old["rule"] or ""} for r in saved if r.get("pending") and not r.get("retired")]
    return {**result, "rules": rules, "conflicts": conflicts, "put_off": put_off, "later": sorted(later), "dates": dates, "problems": [*filter(None, [warning(status)]), *status.get("notices", []), *av.phone_refused(), *damaged], "folder": av.TOPICS}


def meaning(q):
    """What may be meant although the words differ."""
    near = av.by_meaning(q)
    kinds = {"topic": "主题页/", "note": "总结/"}

    def work(conn):
        found = []
        for x in near["chats"]:
            if s := conn.execute("SELECT * FROM sessions WHERE id=?", (x["id"],)).fetchone():
                found.append({"id": x["id"], "seq": x["seq"], "title": av.readable_title(conn, s), "tool": s["tool"], "time": av.local(s["updated"]), "text": x["text"]})
        return found
    return {"ready": near["ready"], "matters": [{"name": x["name"], "doc": kinds[x["kind"]] + x["file"], "text": x["text"]} for x in near["matters"]], "chats": with_index(work, []) if near["chats"] else []}


def phone():
    """Whether notes from the phone are on, and what came last."""
    sent = [t for t in mine()["thoughts"] if t.get("from") == "phone"]
    return {"on": bool(av.config().get("phone_notes")), "possible": av.phone_folders()[0].parent.is_dir(), "folder": av.PHONE, "count": len(sent), "last": sent[0]["at"] if sent else "", "minutes": max(1, round(int(av.config().get("collect_interval_seconds", 7200)) / 60))}


GET = {"people": people.page, "phone": phone, "meaning": meaning, "waiting": waiting, "about": profile.page, "about-original": profile.original, "links": memory.page, "overview": overview, "knowledge": knowledge, "timeline": timeline, "day": timeline_day, "life": life, "record": life_record, "matter": matter, "keyword": keyword, "quotes": quotes, "ideas": ideas, "ideas-prompt": ideas_prompt, "export": export, "doc": document, "chats": chats, "chat": chat, "message": whole_message, "search-docs": search_docs, "search-chats": search_chats, "prompt": lambda: {"text": av.note_prompt()}, "bundle": bundle}


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "AgentVault", ""

    def log_message(self, *args):
        pass  # searches are private; keep them out of the terminal

    def reply(self, code, body, kind, nonce=""):
        self.send_response(code)
        for name, value in {
            "Content-Type": kind + "; charset=utf-8", "Content-Length": str(len(body)), "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cross-Origin-Resource-Policy": "same-origin",
            "Content-Security-Policy": f"default-src 'none'; connect-src 'self'; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        }.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def data(self, value, code=200):
        self.reply(code, json.dumps(cleaned(value), ensure_ascii=False).encode("utf-8", "replace"), "application/json")

    def local_only(self):
        """A website whose name was pointed at this computer would send its own name here."""
        port = self.server.server_address[1]
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def allowed(self):
        given = self.headers.get("X-Vault-Key", "").encode("utf-8", "replace")
        return hmac.compare_digest(given, self.server.key.encode())

    def handle_api(self, work):
        try:
            self.data(work())
        except LookupError as e:
            self.data({"error": str(e)}, 404)
        except (ValueError, TypeError) as e:
            self.data({"error": str(e) if type(e) is ValueError else L("The request has the wrong format.", "请求格式不对。")}, 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            print(f"{type(e).__name__}: {e}", file=sys.stderr, flush=True)
            self.data({"error": L("Something went wrong while reading. Try again in a moment.", "读取时出错了，请稍后再试。")}, 500)

    def do_GET(self):
        url = urlsplit(self.path)
        if not self.local_only():
            return self.data({"error": L("Access denied.", "拒绝访问。")}, 403)
        if url.path == "/":
            nonce = secrets.token_urlsafe(16)
            return self.reply(200, PAGE.read_text(encoding="utf-8").replace("__NONCE__", nonce).replace("__LANG__", av.language()).encode(), "text/html", nonce)
        name = url.path.removeprefix("/api/")
        if name == url.path or name not in GET:
            return self.data({"error": L("There is no such page.", "没有这个页面。")}, 404)
        if not self.allowed():
            return self.data({"error": L("Double-click \"Open AgentVault\" to open it again.", "请双击「Open AgentVault」重新打开。")}, 401)
        self.handle_api(lambda: GET[name](**{k: v[-1] for k, v in parse_qs(url.query).items()}))

    def do_POST(self):
        if not self.local_only():
            return self.data({"error": L("Access denied.", "拒绝访问。")}, 403)
        if not self.allowed():
            return self.data({"error": L("Double-click \"Open AgentVault\" to open it again.", "请双击「Open AgentVault」重新打开。")}, 401)
        if self.path not in ("/api/save", "/api/language", "/api/mine", "/api/about", "/api/links", "/api/phone", "/api/people"):
            return self.data({"error": L("There is no such page.", "没有这个页面。")}, 404)

        def received():
            size = self.headers.get("Content-Length", "")
            if not re.fullmatch(r"\d{1,8}", size) or int(size) > av.SUMMARY_LIMIT * 6:
                self.close_connection = True
                raise ValueError(L("Not saved: the text is too long.", "没有保存：内容太长。"))
            return json.loads(self.rfile.read(int(size)))

        def switch():
            chosen = received()["language"]
            with av.lock():
                return {"message": av.set_language(chosen)}

        def phone_switch():
            chosen = received()["on"] is True
            with av.lock():
                return {"message": av.set_phone_notes(chosen)}

        def save():
            markdown = received()["markdown"]
            if not isinstance(markdown, str):
                raise ValueError(L("Not saved: the content is not text.", "没有保存：内容不是文字。"))
            result = av.accept_summary(markdown)
            return {"message": result["message"], "id": "总结/" + Path(result["path"]).name}
        self.handle_api({"/api/save": save, "/api/language": switch, "/api/phone": phone_switch, "/api/people": lambda: people.change(received()), "/api/mine": lambda: change(received()), "/api/about": lambda: profile.change(received()), "/api/links": lambda: memory.change(received())}[self.path])


def serve(port=PORT):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    # Never reused: after this page stops, another program could take its address and read the key the browser kept.
    server.key = secrets.token_urlsafe(32)
    (av.VAULT / "index/web-ui.key").unlink(missing_ok=True)  # kept by earlier versions
    return server


def main():
    parser = argparse.ArgumentParser(description=L("open the vault's web page", "打开知识库的网页界面"))
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--no-open", action="store_true", help=L("do not open the browser", "不自动打开浏览器"))
    args = parser.parse_args()
    os.umask(0o077)
    try:
        server = serve(args.port)
    except OSError:
        # Usually this page is already running in another window. A stranger on
        # this port must not be handed the key, so do not open the page there.
        print(L("Not started: the page may already be open from another window. Go back to that browser page, or close that window and try again.", "没有启动：界面可能已经在另一个窗口里开着。请回到那个浏览器页面，或关掉那个窗口再试。"), file=sys.stderr)
        return 1
    address = f"http://127.0.0.1:{server.server_address[1]}/#key={server.key}"
    print(L("The vault is open in your browser. Keep this window open while you use it; close it when you are done.", "知识库界面已打开。用的时候不要关这个窗口；用完关掉它，界面就停止。"), flush=True)
    if not args.no_open and not webbrowser.open(address):
        print(L("The browser did not open by itself. Open this address: ", "浏览器没有自动打开，请手动打开：") + address, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
