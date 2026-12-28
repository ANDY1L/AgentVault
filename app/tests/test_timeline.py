import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "web_ui.py"
spec = importlib.util.spec_from_file_location("web_ui", SCRIPT)
ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui)
SECRET = "sk-ant-" + "a" * 40
# Noon UTC is the same day in nearly every time zone.
NOON, NEXT = "2026-05-02T12:00:00Z", "2026-05-03T12:00:00Z"


class Timeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = ui.av.VAULT = Path(tmp.name).resolve()
        (self.vault / "index").mkdir()

    def write(self, name, text):
        p = self.vault / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def chat(self, id, messages, hidden=""):
        conn = ui.av.db()
        conn.execute("INSERT INTO sessions(id,tool,session_id,project,title,updated,transcript,source,hidden) VALUES(?,'chatgpt',?,'',?,?,'t.md','s',?)", (id, id, "Chat " + id, NEXT, hidden))
        for i, (role, body, when, kind) in enumerate(messages, 1):
            conn.execute("INSERT INTO messages VALUES(?,?,?,?,?,?)", (id, i, role, body, when, kind))
        conn.commit()
        conn.close()

    def test_without_an_index_there_are_no_chats(self):
        self.assertEqual(ui.timeline(), {"chats": []})
        self.assertEqual(ui.timeline_day("2026-05-02"), {"chats": {}, "quotes": {}})

    def test_each_day_of_a_chat_counts_only_what_the_user_typed(self):
        self.chat("a", [("user", "first", NOON, ""), ("assistant", "reply", NOON, ""), ("user", "again", NOON, ""),
                        ("user", "replaced", NOON, ui.av.ASIDE), ("user", "next day", NEXT, ""), ("user", "no time", "", "")])
        self.chat("hidden", [("user", "a copy", NOON, "")], hidden="copy")
        self.chat("silent", [("assistant", "only the AI", NOON, "")])
        self.assertEqual([(x["day"], x["id"], x["n"], x["seq"]) for x in ui.timeline()["chats"]], [("2026-05-02", "a", 2, 1), ("2026-05-03", "a", 1, 5)])
        day = ui.timeline_day("2026-05-02")["chats"]
        self.assertEqual(list(day), ["a"])
        self.assertEqual([m["text"] for m in day["a"]], ["first", "again"])

    def test_long_messages_are_cut_after_keys_are_masked(self):
        self.chat("a", [("user", "x" * (ui.SAID - 10) + " " + SECRET + " and more", NOON, "")])
        text = ui.timeline_day("2026-05-02")["chats"]["a"][0]["text"]
        self.assertNotIn("sk-ant-", text)
        self.assertLessEqual(len(text), ui.SAID + 1)

    def test_quotes_and_the_original_chat_of_a_summary(self):
        self.write("summaries/bike.md", "---\nTopic: Bike\nTitle: Folding bikes\nConversation date: 2026-05-02 (confirmed)\n---\n\n## My words that best show my thinking\n\n- “it has to fold”\n")
        found = ui.timeline_day("2026-05-02")["quotes"]
        self.assertEqual(list(found.values()), [["“it has to fold”"]])
        talk = ui.knowledge()["talks"][0]
        self.assertEqual((talk["day"], talk["chat"]), ("2026-05-02", ""))
        self.assertEqual(list(found), [talk["id"]])

    def test_a_date_is_required(self):
        for bad in ["", "2026-05", "yesterday", "2026-13-01"]:
            with self.assertRaises(ValueError):
                ui.timeline_day(bad)

    def test_entries_from_other_sources(self):
        entry = lambda **x: json.dumps({"title": "t", "sources": ["school-mail"], **x})
        self.write("knowledge/private/timeline/10-checked.jsonl", "\n".join(['{"covers": ["2024-01"]}', entry(id="a", date="2024-01-05", title="checked", auto=True)]))
        self.write("knowledge/private/timeline/20-mail.jsonl", "\n".join([
            entry(id="hidden", date="2024-01-09", auto=True), entry(id="kept", date="2024-01-09"), entry(id="b", date="2024-02", title="month only", auto=True),
            entry(id="c", date="2024-02-03", title="old"), "not json", entry(id="d", date="2024-13-01"), entry(id="e", date="yesterday")]))
        self.write("knowledge/private/timeline/30-fix.jsonl", entry(id="c", date="2024-02-03", title="new", minor=True, refs=["R1"]))
        found = ui.life()
        self.assertEqual([(x["id"], x["title"]) for x in found["entries"]], [("a", "checked"), ("kept", "t"), ("c", "new")])
        self.assertEqual([x["id"] for x in found["pending"]], ["b"])
        self.assertEqual(found["damaged"], 3)
        self.assertTrue(found["entries"][-1]["minor"])

    def test_text_where_a_list_belongs_is_damaged(self):
        entry = lambda **x: json.dumps({"date": "2025-03-03", "title": "t", **x})
        self.write("knowledge/private/timeline/10-a.jsonl", "\n".join([entry(id="a", details="abc"), entry(id="b", sources="ai"), entry(id="c", refs="R1"), entry(id="d", details=None), entry(id="ok", details=["abc"])]))
        found = ui.life()
        self.assertEqual([x["id"] for x in found["entries"]], ["ok"])
        self.assertEqual(found["damaged"], 4)

    def test_only_a_known_day_goes_into_the_timeline(self):
        entry = lambda **x: json.dumps({"title": "t", **x})
        self.write("knowledge/private/timeline/10-a.jsonl", "\n".join([entry(id="month", date="2024-03"), entry(id="guess", date="2024-03-02", unsure="day of the mail"), entry(id="sure", date="2024-03-02")]))
        found = ui.life()
        self.assertEqual([x["id"] for x in found["entries"]], ["sure"])
        self.assertEqual([x["id"] for x in found["pending"]], ["month", "guess"])
        self.write("knowledge/private/timeline/50-confirmed.jsonl", entry(id="guess", date="2024-03-05"))
        self.assertEqual([x["id"] for x in ui.life()["entries"]], ["sure", "guess"])

    def test_original_records(self):
        self.assertEqual(ui.life(), {"entries": [], "pending": [], "damaged": 0})
        with self.assertRaises(LookupError):
            ui.life_record("R1")
        self.write("knowledge/private/timeline/records.json", json.dumps({"R1": {"title": "Ticket", "text": "body"}}))
        self.assertEqual(ui.life_record("R1")["title"], "Ticket")
        with self.assertRaises(LookupError):
            ui.life_record("R2")


if __name__ == "__main__":
    unittest.main()
