"""Search by meaning: finds a matter when its exact words are forgotten.

The model is the one built into macOS, reached through meaning.swift. Everything stays on this computer, and what is
found is a guess: it is always shown apart from exact matches. STORE can be deleted at any time and is made again.
Without macOS or Apple's command line tools this is simply off, and searching for words works as before.
"""
import array
import contextlib
import json
import operator
import os
import re
import sqlite3
import subprocess
import sys
import time

try:
    import fcntl
except ImportError:
    fcntl = None

STORE = "index/meaning.sqlite"
SHORT, LONG = 12, 240  # characters of one piece; the model reads about 256 at most
PER_CHAT, PER_NOTE = 40, 20  # pieces of one chat or summary; whole summaries drown out the topic pages
RULE = "3"  # raise it when other pieces are chosen, so that everything is read again
WIDTH = 512
BATCH = 64


def tool(av, build=False):
    """The compiled helper, or None. Compiling takes a few seconds, once for each version."""
    source = av.VAULT / "app/meaning.swift"
    if sys.platform != "darwin" or not source.exists():
        return None
    path = av.VAULT / "index" / ("meaning-" + av.digest(source.read_bytes())[:12])
    if path.exists() or not build:
        return path if path.exists() else None
    failed = av.VAULT / "index/meaning.failed"  # tried again only once a day
    today = f"{path.name} {time.strftime('%Y-%m-%d')}"
    if failed.exists() and failed.read_text() == today:
        return None
    # Without the tools, calling the compiler would open an installation window.
    if subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True).returncode:
        return None
    new = path.with_name(path.name + ".new")
    failed.write_text(today)
    done = subprocess.run(["/usr/bin/swiftc", "-O", str(source), "-o", str(new)], capture_output=True, timeout=300)
    if done.returncode:
        raise RuntimeError(done.stderr.decode("utf-8", "replace")[:300])
    for old in path.parent.glob("meaning-*"):
        if old != new:
            old.unlink()
    new.replace(path)
    failed.unlink()
    return path


def run(program, mode, texts, words=None):
    done = subprocess.run([str(program), mode], input=json.dumps({"texts": texts, "words": words}).encode("utf-8", "replace"), capture_output=True, timeout=300)
    if done.returncode:
        raise RuntimeError(f"meaning.swift: {done.returncode}")
    return done.stdout


def vectors(program, texts, words):
    data = run(program, "embed", texts, words)
    size = WIDTH * 4
    if len(data) != size * len(texts):
        raise RuntimeError("meaning.swift: unexpected size")
    return [data[i:i + size] for i in range(0, len(data), size)]


def opened(av):
    c = sqlite3.connect(av.VAULT / STORE, timeout=10)
    os.chmod(av.VAULT / STORE, 0o600)
    c.executescript("""
      CREATE TABLE IF NOT EXISTS sources (source TEXT PRIMARY KEY, version TEXT);
      CREATE TABLE IF NOT EXISTS pieces (source TEXT, place INTEGER, text TEXT, vector BLOB);
      CREATE INDEX IF NOT EXISTS piece_source ON pieces(source);
      CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
    """)
    return c


def split(av, head, body):
    """The heading of a document, then its entries and paragraphs, without lists of sources. Keys are covered before
    anything is cut, because half a key is no longer recognised."""
    head, body = av.masked(head), av.masked(body)
    body = re.sub(r"^##\s*(?:来源|Sources)\b.*?(?=^##\s|\Z)", "", body, flags=re.M | re.S)
    found = [re.sub(r"\s+", " ", x).strip(" -*#>|") for x in [head, *re.split(r"\n\s*\n|\n(?=\s*(?:[-*]|\d+\.)\s|#)", body)]]
    return [(i, x[:LONG]) for i, x in enumerate(found) if len(x) >= SHORT or not i]


def wanted(av, conn):
    """[(source, version, function that returns its pieces)], what matters most first."""
    found = []
    for t in av.load_topics():
        found.append(("topic:" + t["path"].name, av.digest(t["raw"]), lambda t=t: split(av, "。".join([t["name"], *t["aliases"], t["summary"], t["when"]]), t["body"])))
    notes = av.load_notes()
    alone = {id(n) for m in av.by_matter(av.load_topics(), notes) if not m["page"] for n in m["notes"]}
    for n in (n for n in notes if id(n) in alone):  # a topic page already sums up its summaries
        found.append(("note:" + n["path"].name, av.digest(n["raw"]), lambda n=n: split(av, "。".join([n["topic"], n["title"], n["fields"].get("关键词", "")]), n["body"])[:PER_NOTE]))

    def said(sid):
        rows = conn.execute(f"SELECT seq,body FROM messages WHERE session_id=? AND role='user' AND ifnull(kind,'')<>'{av.ASIDE}' ORDER BY seq", (sid,))
        texts = ((seq, re.sub(r"\s+", " ", av.masked(av.without_labels(av.typed(body)))).strip()) for seq, body in rows)
        found = [(seq, x[:LONG]) for seq, x in texts if len(x) >= SHORT and not av.FILLER.fullmatch(x)]
        return found if len(found) <= PER_CHAT else found[:PER_CHAT // 2] + found[-PER_CHAT // 2:]  # how it began and where it ended
    for sid, sha in conn.execute("SELECT id,raw_sha FROM sessions WHERE ifnull(hidden,'')='' ORDER BY updated DESC").fetchall() if conn else []:
        found.append(("chat:" + sid, sha or "", lambda sid=sid: said(sid)))
    return [(source, version + RULE, pieces) for source, version, pieces in found]


def update(av, seconds=60):
    """Take in what is new, for a limited time; the next run goes on. Returns how many sources are still waiting, or None when off."""
    if fcntl is None or not (program := tool(av, build=True)):
        return None
    end = time.monotonic() + seconds
    with (av.VAULT / ".tmp/meaning.lock").open("a+") as busy:
        try:
            fcntl.flock(busy, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return None
        with contextlib.closing(opened(av)) as c, contextlib.closing(av.reading() or sqlite3.connect(":memory:")) as chats:
            if (c.execute("SELECT value FROM meta WHERE key='program'").fetchone() or [""])[0] != program.name:
                c.executescript("DELETE FROM pieces; DELETE FROM sources; DELETE FROM meta;")  # numbers of two versions cannot be compared
            everything = wanted(av, chats if (av.VAULT / "index/search.sqlite").exists() else None)
            have = dict(c.execute("SELECT source,version FROM sources"))
            for gone in have.keys() - {x[0] for x in everything}:
                c.execute("DELETE FROM pieces WHERE source=?", (gone,))
                c.execute("DELETE FROM sources WHERE source=?", (gone,))
            c.commit()
            left = [x for x in everything if have.get(x[0]) != x[1]]
            if not left:
                return 0
            row = c.execute("SELECT value FROM meta WHERE key='words'").fetchone()
            if row:
                words = json.loads(row[0])
            else:
                # Counted once and then kept, so that all numbers stay comparable.
                texts = [text for source, _, pieces in everything if not source.startswith("chat:") for _, text in pieces()]
                if len(texts) < 20:
                    return len(left)  # too little to tell a common word from a rare one
                words = json.loads(run(program, "count", texts[:3000]))
                c.execute("INSERT OR REPLACE INTO meta VALUES ('words',?)", (json.dumps(words, ensure_ascii=False),))
                c.execute("INSERT OR REPLACE INTO meta VALUES ('program',?)", (program.name,))
                c.commit()
            done = 0
            while done < len(left) and time.monotonic() < end:
                batch, texts = [], 0
                while done < len(left) and texts < BATCH:
                    source, version, pieces = left[done]
                    batch.append((source, version, pieces()))
                    texts += len(batch[-1][2])
                    done += 1
                flat = [(source, place, text) for source, _, found in batch for place, text in found]
                numbers = vectors(program, [x[2] for x in flat], words) if flat else []
                for source, version, _ in batch:
                    c.execute("DELETE FROM pieces WHERE source=?", (source,))
                    c.execute("INSERT OR REPLACE INTO sources VALUES (?,?)", (source, version))
                c.executemany("INSERT INTO pieces VALUES (?,?,?,?)", [(*x, v) for x, v in zip(flat, numbers)])
                c.commit()
            return len(left) - done


def find(av, query, matters=3, others=2, chats=5):
    """{"matters": [...], "chats": [...], "ready": bool}, closest first; matters without a topic page come after the others."""
    empty = {"matters": [], "chats": [], "ready": False}
    query, program = " ".join(query.split())[:LONG], tool(av)
    if not query or not program or not (av.VAULT / STORE).exists():
        return empty
    with contextlib.closing(opened(av)) as c:
        words = c.execute("SELECT value FROM meta WHERE key='words'").fetchone()
        rows = c.execute("SELECT source,place,text,vector FROM pieces").fetchall() if words else []
    if not rows:
        return empty
    asked = array.array("f", vectors(program, [query], json.loads(words[0]))[0])
    scored = {}
    for source, place, text, vector in rows:
        scored.setdefault(source, []).append((sum(map(operator.mul, asked, memoryview(vector).cast("f"))), place, text))
    home = {}
    for m in av.by_matter(av.load_topics(), av.load_notes()):
        for kind, docs in [("topic:", [m["page"]] if m["page"] else []), ("note:", m["notes"])]:
            home.update({kind + d["path"].name: m["name"] for d in docs})
    groups, talks = {}, []
    for source, found in scored.items():
        kind, _, name = source.partition(":")
        if kind == "chat":
            score, place, text = max(found)
            talks.append({"score": score, "id": name, "seq": place, "text": text})
        elif source in home:
            groups.setdefault(home[source], []).extend((s, kind, name, text) for s, _, text in found)
    result = []
    for name, found in groups.items():
        best = sorted(found, reverse=True)[:3]  # one lucky sentence is weaker evidence than several
        result.append({"score": sum(x[0] for x in best) / len(best), "name": name, "kind": best[0][1], "file": best[0][2], "text": best[0][3]})
    order = lambda x: -x["score"]
    result.sort(key=order)
    pages, rest = [x for x in result if x["kind"] == "topic"], [x for x in result if x["kind"] != "topic"]
    return {"matters": pages[:matters] + rest[:others], "chats": sorted(talks, key=order)[:chats], "ready": True}
