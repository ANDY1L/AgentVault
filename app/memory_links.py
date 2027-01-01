#!/usr/bin/env python3
"""Which matters the entries of "About me" belong to, kept on this computer.

STORE holds only IDs, names and reasons, never the text of an entry. An entry that
is removed from "About me" is therefore gone from here as well, and deleting STORE
loses nothing but the links. Nothing here is served to other apps or copied for them.

An agent can suggest links, but cannot confirm them:

    python3 app/memory_links.py list
        every entry with its ID, then the matters it can be linked to
    python3 app/memory_links.py suggest --by "Codex" --file links.txt
        one per line: ID | matter | why
"""
import argparse
import importlib.util
import os
from pathlib import Path
import sys

spec = importlib.util.spec_from_file_location("about_me", Path(__file__).resolve().with_name("about_me.py"))
me = importlib.util.module_from_spec(spec)
spec.loader.exec_module(me)

STORE = "knowledge/private/links.json"
LIMIT = 300  # characters of a reason


def L(en, zh):
    return me.av.L(en, zh)


def load():
    # A damaged file raises ValueError here, so it is reported and never written over.
    try:
        links = me.av.read_json(me.av.VAULT / STORE, {}).get("links", [])
        if not all(all(isinstance(x[k], str) for k in ["entry", "matter", "why", "by", "day"]) and x["state"] in ("suggested", "confirmed", "refused") for x in links):
            raise ValueError
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ValueError(L(f"The file with the links is damaged, so nothing was changed: {STORE}", f"存放关联的文件损坏了，没有改动它：{STORE}")) from None
    return links


def store(links):
    note = "Private. Links between entries of about-me.json and matters. Change this file only through the web page or memory_links.py."
    me.av.write_json(me.av.VAULT / STORE, {"note": note, "links": links})


def names():
    """{any name of a matter, in one form: the name it is shown under}. A matter's own name wins over an alias."""
    found = me.av.by_matter(me.av.load_topics(), me.av.load_notes())
    alias = {me.av.same_name(a): m["name"] for m in found if m["page"] for a in m["page"]["aliases"]}
    return {**alias, **{me.av.same_name(m["name"]): m["name"] for m in found}}


def page():
    """Every entry with its links and how far back it can be traced."""
    about, links, known, places = me.page(), load(), names(), {c[0]: L(c[1], c[2]) for c in me.CHAPTERS}
    pointers = {e["id"]: e.get("chat", "") for e in me.load()["entries"]}
    of = {}
    for x in links:
        if x["state"] != "refused":
            shown = known.get(me.av.same_name(x["matter"]))
            of.setdefault(x["entry"], []).append({"matter": shown or x["matter"], "found": bool(shown), "why": x["why"], "by": x["by"], "sure": x["state"] == "confirmed"})
    return {"chapters": [{"id": k, "name": name} for k, name in places.items()],
            "entries": [{**{k: e[k] for k in ["id", "chapter", "text", "source", "day", "basis", "confirmed", "local", "chat"]}, "export": bool(e.get("refs")), "quoted": bool(e["quote"]),
                         "waiting": bool(pointers.get(e["id"])) and not e["chat"], "links": of.get(e["id"], [])} for e in about["entries"]]}


def change(asked):
    """One change asked for on the page: confirm, refuse or add links of one entry."""
    if not isinstance(asked, dict):
        raise ValueError(L("The request has the wrong format.", "请求格式不对。"))
    action, id, matter = asked.get("do"), me.field(asked, "id", 100), me.field(asked, "matter", 300)
    with me.changing, me.av.notes_lock():
        links, known = load(), names()
        if id not in {e["id"] for e in me.load()["entries"]}:
            raise LookupError(L("This entry was not found. It may have been deleted.", "没有找到这一条，可能已经删除。"))
        one = me.av.same_name
        shown = lambda name: one(known.get(one(name), name))  # an alias and the name are one matter
        here = [x for x in links if x["entry"] == id and (not matter or shown(x["matter"]) == shown(matter))]
        if action == "confirm":
            for x in here:
                if x["state"] == "suggested":
                    x["state"] = "confirmed"
        elif action == "suggested" and matter:  # takes back a confirmation
            for x in here:
                x["state"] = "suggested"
        elif action == "refuse" and matter:
            if not here:
                raise LookupError(L("This link was not found.", "没有找到这条关联。"))
            for x in here:
                x["state"] = "refused"  # so that it is not suggested again
        elif action == "add" and matter:
            if one(matter) not in known:
                raise ValueError(L("Choose one of the existing matters.", "请从已有的事情里选一件。"))
            links = [x for x in links if x not in here] + [{"entry": id, "matter": known[one(matter)], "why": "", "by": "user", "day": me.today(), "state": "confirmed"}]
        else:
            raise ValueError(L("The request has the wrong format.", "请求格式不对。"))
        store(links)
    return {}


def suggest(text, by):
    """Links proposed by an AI. What the user already decided is left as it is."""
    with me.changing, me.av.notes_lock():
        links, known, entries = load(), names(), {e["id"] for e in me.load()["entries"]}
        one = me.av.same_name
        have = {(x["entry"], known.get(one(x["matter"]), x["matter"])) for x in links}
        added, there, unread = 0, 0, []
        for line in filter(str.strip, text.splitlines()):
            parts = [x.strip() for x in line.replace("｜", "|").split("|", 2)]
            matter = known.get(one(parts[1])) if len(parts) == 3 else None
            if not matter or parts[0] not in entries or not parts[2] or len(parts[2]) > LIMIT or me.without_numbers(parts[2]) != parts[2]:
                unread.append(line.strip()[:200])
            elif (parts[0], matter) in have:
                there += 1
            else:
                have.add((parts[0], matter))
                links.append({"entry": parts[0], "matter": matter, "why": parts[2], "by": by, "day": me.today(), "state": "suggested"})
                added += 1
        if added:
            store(links)
    return {"added": added, "known": there, "unread": unread}


def main():
    parser = argparse.ArgumentParser(description=L("suggest which matters the entries of About me belong to", "提议“关于我”的条目和哪些事情有关"))
    parser.add_argument("command", choices=["list", "suggest"])
    parser.add_argument("--by", help=L("the name of your tool", "你的工具名"))
    parser.add_argument("--file")
    args = parser.parse_args()
    if args.command == "suggest" and not (args.by and args.file):
        parser.error(L("suggest needs --by and --file", "suggest 需要 --by 和 --file"))
    os.umask(0o077)
    try:
        if args.command == "list":
            entries = me.load()["entries"]
            for e in entries:
                if not e["local"]:
                    print(e["id"], e["chapter"] or "-", " ".join(e["text"].split()), sep="\t")
            if left := sum(e["local"] for e in entries):
                print(L(f"({left} entries kept on this computer are not listed.)", f"（{left} 条“只留本机”的没有列出。）"))
            print("\n" + L("Matters:", "事情："), *sorted(set(names().values())), sep="\n")
            return 0
        r = suggest(Path(args.file).expanduser().read_text(encoding="utf-8"), args.by)
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    print(L(f"{r['added']} suggested, {r['known']} already there or decided by the user.", f"提议了 {r['added']} 条关联，{r['known']} 条已经有了或用户已经决定过。"))
    if r["unread"]:
        print(L("Not read:", "没读懂："), *r["unread"], sep="\n- ")
    return 0


if __name__ == "__main__":
    sys.exit(main())
