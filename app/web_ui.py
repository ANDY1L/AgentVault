#!/usr/bin/env python3
"""Local web page for browsing the vault. Standard library only.

It listens on this computer only (127.0.0.1) and every data request needs a
private key that is new each time it starts, so other users and websites cannot
read the vault.
It can add a new summary and change the display language; it never changes or
deletes chats, summaries, topic pages or rules.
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
from urllib.parse import parse_qs, urlsplit
import webbrowser

spec = importlib.util.spec_from_file_location("agentvault", Path(__file__).resolve().with_name("agentvault.py"))
av = importlib.util.module_from_spec(spec)
spec.loader.exec_module(av)
L = av.L

PAGE = Path(__file__).resolve().with_name("web_ui.html")
PORT = 8737
BATCH = 60  # messages in one page of a chat
LONG = 6000  # characters of a message shown before “显示全部”
FOUND = 40


def topic_item(t):
    return {"id": "主题页/" + t["path"].name, "title": t["name"], "summary": t["summary"], "when": t["when"], "aliases": t["aliases"], "time": t["updated"], "by": t["by"]}


def note_item(n):
    f = n["fields"]
    return {"id": "总结/" + n["path"].name, "title": n["title"], "topic": n["topic"], "category": n["category"], "status": f.get("状态", ""), "source": f.get("来源", ""), "date": f.get("对话日期", ""), "keywords": f.get("关键词", ""), "gist": av.note_gist(n["body"]), "time": n["saved"]}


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
            "rules": [{k: r.get(k, "") for k in ["id", "rule", "date", "topic", "quote", "wrong", "by"]} for r in reversed(av.load_rules()) if not r.get("retired")],
            "collected": av.local(status["finished_at"]) if status.get("finished_at") else "", "warning": warning(status)}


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


def bundle(topic):
    text, _, skipped = av.recall_notes(topic)
    return {"text": text, "skipped": skipped}


GET = {"overview": overview, "doc": document, "chats": chats, "chat": chat, "message": whole_message, "search-docs": search_docs, "search-chats": search_chats, "prompt": lambda: {"text": av.note_prompt()}, "bundle": bundle}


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
            return self.data({"error": L("Double-click \"Open AgentVault\" to open it again.", "请双击「打开知识库界面」重新打开。")}, 401)
        self.handle_api(lambda: GET[name](**{k: v[-1] for k, v in parse_qs(url.query).items()}))

    def do_POST(self):
        if not self.local_only():
            return self.data({"error": L("Access denied.", "拒绝访问。")}, 403)
        if not self.allowed():
            return self.data({"error": L("Double-click \"Open AgentVault\" to open it again.", "请双击「打开知识库界面」重新打开。")}, 401)
        if self.path not in ("/api/save", "/api/language"):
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

        def save():
            markdown = received()["markdown"]
            if not isinstance(markdown, str):
                raise ValueError(L("Not saved: the content is not text.", "没有保存：内容不是文字。"))
            result = av.accept_summary(markdown)
            return {"message": result["message"], "id": "总结/" + Path(result["path"]).name}
        self.handle_api(save if self.path == "/api/save" else switch)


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
