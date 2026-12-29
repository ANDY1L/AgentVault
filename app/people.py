#!/usr/bin/env python3
"""People, schools, companies and places that come up in several matters, kept on this computer.

STORE holds names only. Where a name comes up is looked up afresh each time in the topic
pages and summaries. Nothing here is served to other apps or copied for them.

An agent can suggest names, but cannot confirm them:

    python3 app/people.py list
        every name with its kind, state and the matters it comes up in
    python3 app/people.py suggest --by "Codex" --file names.txt
        one per line: kind | name | other names, separated by commas (may be empty) | who or what it is
        kind is person, school, company or place
"""
import argparse
import importlib.util
import os
from pathlib import Path
import re
import secrets
import sys

spec = importlib.util.spec_from_file_location("about_me", Path(__file__).resolve().with_name("about_me.py"))
me = importlib.util.module_from_spec(spec)
spec.loader.exec_module(me)

STORE = "knowledge/private/people.json"
KINDS = ("person", "school", "company", "place")
STATES = ("suggested", "confirmed", "refused")
LIMIT = 200  # characters of a name or a note


def L(en, zh):
    return me.av.L(en, zh)


def load():
    # A damaged file raises ValueError here, so it is reported and never written over.
    try:
        found = me.av.read_json(me.av.VAULT / STORE, {}).get("names", [])
        if not all(all(isinstance(x[k], str) for k in ["id", "name", "note", "by", "day"]) and isinstance(x["aliases"], list) and all(isinstance(a, str) for a in x["aliases"])
                   and x["kind"] in KINDS and x["state"] in STATES for x in found):
            raise ValueError
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ValueError(L(f"The file with people and places is damaged, so nothing was changed: {STORE}", f"存放人物和地点的文件损坏了，没有改动它：{STORE}")) from None
    return found


def store(found):
    note = "Private. People, schools, companies and places. Change this file only through the web page or people.py."
    me.av.write_json(me.av.VAULT / STORE, {"note": note, "names": found})


def pattern(x):
    """Finds the name and its other names. Latin letters must stand alone: "Ann" is not in "planning"."""
    names = sorted({n for n in [x["name"], *x["aliases"]] if n.strip()}, key=len, reverse=True)
    latin = "[A-Za-z0-9À-ɏ]"
    return re.compile("|".join((f"(?<!{latin})" if re.match(latin, n) else "") + re.escape(n).replace(r"\ ", r"\s+") + (f"(?!{latin})" if re.search(latin + "$", n) else "") for n in names), re.I)


def texts():
    """[(matter, all that its topic page and summaries say)]"""
    av = me.av
    return [(m["name"], "\n".join([m["name"], *([m["page"]["summary"], m["page"]["body"]] if m["page"] else []), *(n["body"] for n in m["notes"])])) for m in av.by_matter(av.load_topics(), av.load_notes())]


FOUND = {}  # what page() found last time, kept while neither the name nor the text has changed


def mentions(find, name, text):
    """Where one name comes up in the text of one matter, or None."""
    hits = list(find.finditer(text))
    if not hits:
        return None
    start, end = text.rfind("\n", 0, hits[0].start()) + 1, text.find("\n", hits[0].end())
    line = me.av.masked(text[start:end if end >= 0 else len(text)])  # before it is cut: half a key is not recognised
    at = (find.search(line) or re.match("", line)).start()
    return {"matter": name, "times": len(hits), "text": line[max(0, at - 80):at + 120].strip(" -*#>|")}


def page():
    """Every name that was not refused, with the matters it comes up in and one sentence of each."""
    global FOUND
    result, all_texts, kept = [], texts(), {}
    for x in load():
        if x["state"] == "refused":
            continue
        find, matters = pattern(x), []
        for name, text in all_texts:
            key = (find.pattern, name, hash(text))
            kept[key] = FOUND[key] if key in FOUND else mentions(find, name, text)
            if kept[key]:
                matters.append(kept[key])
        result.append({**{k: x[k] for k in ["id", "kind", "name", "aliases", "note", "by"]}, "sure": x["state"] == "confirmed", "matters": sorted(matters, key=lambda m: -m["times"])})
    FOUND = kept
    return {"names": sorted(result, key=lambda x: (KINDS.index(x["kind"]), -len(x["matters"]), x["name"]))}


def cleaned(kind, name, aliases, note):
    one = me.av.same_name
    name, note = " ".join(name.split()), " ".join(note.split())
    aliases = [a for a in dict.fromkeys(" ".join(a.split()) for a in aliases) if a and one(a) != one(name)]
    if kind not in KINDS or not name or max(map(len, [name, note, *aliases])) > LIMIT or any(len(one(n)) < 2 for n in [name, *aliases]) or me.without_numbers(name + note + " ".join(aliases)) != name + note + " ".join(aliases):
        raise ValueError(L("A name needs at least two characters, a kind, and no private numbers.", "名字至少两个字，要选类别，也不能带证件号之类的号码。"))
    return {"kind": kind, "name": name, "aliases": aliases, "note": note}


def taken(found, new, but=""):
    one = me.av.same_name
    mine = {one(n) for n in [new["name"], *new["aliases"]]}
    return [x for x in found if x["id"] != but and mine & {one(n) for n in [x["name"], *x["aliases"]]}]


def change(asked):
    """One change asked for on the page."""
    if not isinstance(asked, dict):
        raise ValueError(L("The request has the wrong format.", "请求格式不对。"))
    action, id = asked.get("do"), me.field(asked, "id", 100)
    with me.changing, me.av.notes_lock():
        found = load()
        x = next((x for x in found if x["id"] == id), None)
        if action in ("confirm", "refuse", "suggested", "edit") and not x:
            raise LookupError(L("This name was not found.", "没有找到这个名字。"))
        if action in ("confirm", "refuse", "suggested"):  # the last one takes back a decision
            x["state"] = {"confirm": "confirmed", "refuse": "refused"}.get(action, action)  # a refused one is kept, so that it is not suggested again
        elif action in ("add", "edit"):
            new = cleaned(me.field(asked, "kind", 20), me.field(asked, "name", LIMIT), re.split(r"[,，、;；\n]", me.field(asked, "aliases", 2000)), me.field(asked, "note", LIMIT))
            others = taken(found, new, id)
            if owner := next((o for o in others if o["state"] != "refused"), None):
                raise ValueError(L(f"This name already belongs to {owner['name']}.", f"这个名字已经属于“{owner['name']}”。"))
            found = [o for o in found if o not in others]
            if action == "add":
                x = {"id": secrets.token_hex(6), "by": "user", "day": me.today()}
                found.append(x)
            x.update(new, state="confirmed")
        else:
            raise ValueError(L("The request has the wrong format.", "请求格式不对。"))
        store(found)
    return {"id": x["id"]}


def suggest(text, by):
    """Names proposed by an AI. What the user already decided is left as it is."""
    with me.changing, me.av.notes_lock():
        found, added, there, unread, nowhere, all_texts = load(), 0, 0, [], [], texts()
        for line in filter(str.strip, text.splitlines()):
            parts = [x.strip() for x in line.replace("｜", "|").split("|", 3)]
            try:
                new = cleaned(parts[0].lower(), parts[1], re.split(r"[,，、]", parts[2]), parts[3])
            except (ValueError, IndexError):
                unread.append(line.strip()[:200])
                continue
            if taken(found, new):
                there += 1
            elif not any(pattern(new).search(t) for _, t in all_texts):
                nowhere.append(new["name"])  # it would stand alone on the map
            else:
                found.append({"id": secrets.token_hex(6), **new, "by": by, "day": me.today(), "state": "suggested"})
                added += 1
        if added:
            store(found)
    return {"added": added, "known": there, "unread": unread, "nowhere": nowhere}


def main():
    parser = argparse.ArgumentParser(description=L("suggest people, schools, companies and places for the map", "为关联图提议人物、学校、公司和地点"))
    parser.add_argument("command", choices=["list", "suggest"])
    parser.add_argument("--by", help=L("the name of your tool", "你的工具名"))
    parser.add_argument("--file")
    args = parser.parse_args()
    if args.command == "suggest" and not (args.by and args.file):
        parser.error(L("suggest needs --by and --file", "suggest 需要 --by 和 --file"))
    os.umask(0o077)
    try:
        if args.command == "list":
            for x in page()["names"]:
                print(x["kind"], x["name"], ", ".join(x["aliases"]), "confirmed" if x["sure"] else "suggested", "; ".join(m["matter"] for m in x["matters"]), sep="\t")
            return 0
        r = suggest(Path(args.file).expanduser().read_text(encoding="utf-8"), args.by)
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    print(L(f"{r['added']} suggested, {r['known']} already there or decided by the user.", f"提议了 {r['added']} 个，{r['known']} 个已经有了或用户已经决定过。"))
    for title, names in [(L("Not in any topic page or summary:", "主题页和总结里没有提到："), r["nowhere"]), (L("Not read:", "没读懂："), r["unread"])]:
        if names:
            print(title, *names, sep="\n- ")
    return 0


if __name__ == "__main__":
    sys.exit(main())
