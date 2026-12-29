"""Importing Gemini chats from Google Takeout. All records here are made up."""
import contextlib
import io
import json
import unittest
from unittest import mock
import zipfile

import test_import
from test_import import av

FILE = "Takeout/My Activity/Gemini Apps/MyActivity.json"


def asked(text, at, answer="<p>fine</p>", start="Prompted ", day="2025-03-01", header="Gemini Apps", **more):
    row = {"header": header, "title": start + text, "time": f"{day}T{at}:00.123Z", "products": [header], **more}
    return {**row, "safeHtmlItem": [{"html": answer}]} if answer else row


class GeminiImport(unittest.TestCase):
    def setUp(self):
        test_import.Import.setUp(self)

    def rows(self, *args):
        return test_import.Import.rows(self, *args)

    def zipped(self, rows, name="takeout-20250301T100000Z-001.zip", at=FILE, **others):
        path = self.base / name
        with zipfile.ZipFile(path, "w") as z:
            if rows is not None:
                z.writestr(at, json.dumps(rows, ensure_ascii=False))
            for key, text in others.items():
                z.writestr("Takeout/" + key.replace("__", "/").replace("_dot_", "."), text)
        return path

    def test_questions_answers_and_chats(self):
        table = "<h2>Plan</h2><p>Eat <b>well</b> &amp; sleep.</p><ul><li><p>eggs</p></li><li>fish</li></ul><script>bad()</script>"
        r = av.import_chats([self.zipped([
            asked("what about fish", "10:20"), asked("a healthy breakfast", "10:00", table, attachedFiles=["photo.png"]),
            asked("plan a trip", "15:00"), asked("cheaper please", "15:10"),
            asked("linked one", "10:05", titleUrl="https://gemini.google.com/app/1a2b3c4d5e"), asked("linked two", "20:00", titleUrl="https://gemini.google.com/app/1a2b3c4d5e"),
            asked("Used Gemini Apps", "09:00", "", start=""), asked("watched a film", "10:01", start="", header="YouTube")], Mail__all_dot_mbox="private mail")])
        self.assertEqual((r["chats"], r["new"], r["searchable"], r["not_questions"], r["problems"]), (3, 3, 3, 1, []))
        self.assertEqual({x[0] for x in self.rows("SELECT title FROM sessions WHERE tool='gemini' AND project='Gemini'")}, {"a healthy breakfast", "plan a trip", "linked one"})
        said = self.rows("SELECT m.role,m.body FROM messages m JOIN sessions s ON s.id=m.session_id WHERE s.title='a healthy breakfast' ORDER BY seq")
        self.assertEqual([x[0] for x in said], ["user", "assistant", "user", "assistant"])
        self.assertEqual(said[0][1], "a healthy breakfast\n\n[Attached: photo.png]")
        self.assertEqual(said[1][1], "## Plan\n\nEat well & sleep.\n\n- eggs\n\n- fish")
        kept = {x["relative_path"] for x in av.load_catalogue().values()}
        self.assertIn(FILE, kept)
        self.assertFalse([x for x in kept if "mbox" in x])  # the rest of the Google account is not taken
        self.assertTrue(av.search("fish"))
        self.assertTrue(av.proven("cheaper please"))

    def test_again_later_and_after_google_deleted_the_beginning(self):
        first = [asked("one", "10:00"), asked("two", "10:10")]
        av.import_chats([self.zipped(first)])
        before = self.rows("SELECT id,raw_sha FROM sessions")
        self.assertEqual(av.import_chats([self.zipped(first)])["same"], 1)
        self.assertEqual(self.rows("SELECT id,raw_sha FROM sessions"), before)
        r = av.import_chats([self.zipped([first[1], asked("three", "10:30"), asked("new day", "10:00", day="2025-03-02")], name="later.zip")])
        self.assertEqual((r["new"], r["updated"]), (1, 1))
        self.assertEqual([x[0] for x in self.rows("SELECT body FROM messages WHERE role='user' ORDER BY timestamp")], ["one", "two", "three", "new day"])

    def test_another_language_and_a_single_file(self):
        path = self.base / "MeineAktivitaeten.json"
        rows = [asked(f"{'abcdefghijkl'[i]} question", f"10:{i:02}", start="Eingegeben: ", header="Gemini-Apps") for i in range(12)]
        path.write_text(json.dumps(rows + [asked("Gemini-Apps verwendet", "11:00", "", start="", header="Gemini-Apps")]), encoding="utf-8")
        r = av.import_chats([path])
        self.assertEqual((r["chats"], r["not_questions"]), (1, 1))
        self.assertIn(("Eingegeben: a question",), self.rows("SELECT body FROM messages"))

    def test_a_wrong_choice_says_what_to_do_and_saves_nothing(self):
        for path, words in [(self.zipped(None, name="a.zip", **{"My Activity__Gemini Apps__MyActivity_dot_html": "<html>"}), "HTML"),
                            (self.zipped(None, name="b.zip", Photos__a_dot_jpg="x"), "only Gemini Apps"),
                            (self.zipped({"gems": []}, name="c.zip", at="Takeout/Gemini/gems.json"), "only Gemini Apps")]:
            with self.assertRaisesRegex(ValueError, words):
                av.import_chats([path])
        self.assertFalse((self.vault / "raw/catalogue.json").exists())

    def test_odd_records_do_not_stop_the_import(self):
        odd = [None, 5, {"title": "Prompted no time", "header": "Gemini Apps"}, asked("fine", "10:00", titleUrl=None, details="x", subtitles=None),
               {**asked("bad answer", "10:01"), "safeHtmlItem": [None, {"html": None}, 3]}, asked("", "10:02"), {**asked("long ago", "10:00"), "time": "0001-01-01T00:00:00Z"}]
        r = av.import_chats([self.zipped(odd)])
        self.assertEqual((r["chats"], r["problems"]), (1, []))

    def test_the_users_words_are_never_cut_off(self):
        words = [f"帮我翻译第{i}段" for i in range(12)]
        av.import_chats([self.zipped([asked(w, f"10:{i:02}", start="") for i, w in enumerate(words)])])
        self.assertEqual([x[0] for x in self.rows("SELECT body FROM messages WHERE role='user' ORDER BY seq")], words)

    def test_an_answer_that_comes_later_is_added_once(self):
        av.import_chats([self.zipped([asked("is it done", "10:00", "")])])
        later = self.zipped([asked("is it done", "10:00", "<p>yes</p>"), asked("is it done", "10:00", "<p>a second try</p>")], name="later.zip")
        self.assertEqual(av.import_chats([later])["updated"], 1)
        self.assertEqual(av.import_chats([later])["same"], 1)
        self.assertEqual([x[0] for x in self.rows("SELECT body FROM messages ORDER BY seq")], ["is it done", "yes", "a second try"])

    def test_checking_first_shows_examples(self):
        path = self.zipped([asked("what is rain", "10:00", "<p>water</p>")])
        with mock.patch.object(av.sys, "argv", ["agentvault.py", "check-export", str(path)]), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(av.main(), 0)
        self.assertIn("You: what is rain", out.getvalue())
        self.assertIn("Gemini: water", out.getvalue())
        self.assertFalse((self.vault / "raw/catalogue.json").exists())


if __name__ == "__main__":
    unittest.main()
