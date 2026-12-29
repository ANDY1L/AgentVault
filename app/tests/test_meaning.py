"""Searching by meaning. The model is replaced by a small table of related words, so this runs on any computer."""
import array
import contextlib
import importlib.util
import io
import json
import math
from pathlib import Path
import sqlite3
import unittest
from unittest import mock

import test_robustness
import test_review_fixes
from test_review_fixes import APP, NOTE, av, knowledge_mcp, web_ui

ALIKE = [["doctor", "clinic", "ill"], ["bike", "cycling", "wheels"], ["guitar", "music", "song"]]
PAGE = "Topic: {}\nIn one line: {}\n---\n\n## Current state\n\n{}\n\n## Next steps\n\n- nothing planned so far\n"


def model(program, mode, texts, words=None):
    if mode == "count":
        return json.dumps({"the": 1}).encode()
    out = b""
    for t in texts:
        v = [float(sum(w in t.casefold() for w in group)) for group in ALIKE] + [0.1] + [0.0] * 508
        size = math.sqrt(sum(x * x for x in v))
        out += array.array("f", [x / size for x in v]).tobytes()
    return out


class Meaning(unittest.TestCase):
    say = test_robustness.Robustness.say
    setUp0, settings, collect = (getattr(test_review_fixes.ReviewFixes, x) for x in ["setUp", "settings", "collect"])

    def setUp(self):
        self.setUp0()
        self.module = av.beside("meaning")
        self.module.run, self.module.tool = mock.Mock(side_effect=model), lambda av, build=False: Path("model-1")
        for where in {av, web_ui.av}:
            p = mock.patch.object(where, "beside", lambda name: self.module)
            p.start()
            self.addCleanup(p.stop)
        filler = "\n".join(f"- plain remark number {i} about nothing" for i in range(12))
        av.save_topic(PAGE.format("Clinic", "Saw a doctor", "- the clinic opens at nine\n" + filler), "test", 0)
        av.save_topic(PAGE.format("Bike", "Buying a bike", "- cycling to work every day\n" + filler), "test", 0)
        av.save_note(NOTE.format("Music", "Lessons", "I want to learn a song on the guitar."))
        self.say("a", "My wheels are broken again today", "ok")
        self.collect()

    def test_other_words_lead_to_the_matter_and_the_chat(self):
        self.assertFalse(av.by_meaning("ill")["ready"])
        self.assertEqual(av.learn_meaning(), 0)
        self.assertEqual(av.by_meaning("feeling ill")["matters"][0]["name"], "Clinic")
        self.assertEqual(av.by_meaning("a song")["matters"][-1]["name"], "Music")
        near = av.by_meaning("cycling")
        self.assertEqual(near["matters"][0]["name"], "Bike")
        self.assertIn("wheels are broken", near["chats"][0]["text"])
        shown = web_ui.meaning("cycling")
        self.assertEqual((shown["matters"][0]["doc"][:4], shown["chats"][0]["seq"]), ("主题页/", 1))
        web_ui.document(shown["matters"][0]["doc"])
        self.assertIn("Clinic", av.resume("ill"))
        with mock.patch.object(av.sys, "argv", ["agentvault.py", "search", "cycling", "--meaning"]), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(av.main(), 0)
        self.assertIn("Bike", out.getvalue())
        self.assertIn("#m-1", out.getvalue())

    def test_only_what_changed_is_read_again_and_what_is_gone_disappears(self):
        av.learn_meaning()
        self.module.run.reset_mock()
        self.assertEqual(av.learn_meaning(), 0)
        self.module.run.assert_not_called()
        av.save_topic(PAGE.format("Bike", "Sold it", "- took up the guitar instead of it"), "test", 1)
        av.learn_meaning()
        texts = " ".join(t for call in self.module.run.call_args_list for t in call.args[2])
        self.assertIn("took up the guitar", texts)
        self.assertNotIn("clinic opens", texts)
        next(p for p in (self.vault / av.TOPICS).glob("*.md") if "clinic" in p.name.casefold()).unlink()
        av.learn_meaning()
        with contextlib.closing(sqlite3.connect(self.vault / self.module.STORE)) as c:
            self.assertFalse(c.execute("SELECT 1 FROM pieces WHERE text LIKE '%clinic%'").fetchone())

    def test_a_short_time_limit_goes_on_later(self):
        self.module.BATCH = 1
        with mock.patch.object(self.module.time, "monotonic", side_effect=[0, 1, 100]):
            waiting = av.learn_meaning()
        self.assertGreater(waiting, 0)
        self.assertEqual(av.learn_meaning(), 0)

    def test_trouble_never_stops_anything(self):
        self.module.run.side_effect = RuntimeError("no model")
        self.assertIsNone(av.learn_meaning())
        self.assertIn("no model", (self.vault / "logs/events.jsonl").read_text())
        (self.vault / self.module.STORE).write_bytes(b"garbage" * 999)
        self.assertFalse(av.by_meaning("ill")["ready"])
        self.assertIn("Not confident", av.resume("remark"))
        self.module.run.side_effect = model
        av.learn_meaning()  # sets the damaged file aside
        self.assertEqual(av.learn_meaning(), 0)
        self.assertTrue(av.by_meaning("ill")["ready"])

    def test_half_a_key_is_never_kept_or_shown(self):
        self.say("k", "guitar " + "x" * 215 + " sk-ant-" + "a1B2" * 20, "ok")
        self.collect()
        av.learn_meaning()
        with contextlib.closing(sqlite3.connect(self.vault / self.module.STORE)) as c:
            kept = [x[0] for x in c.execute("SELECT text FROM pieces")]
        self.assertTrue(any(x.startswith("guitar xxx") for x in kept))
        self.assertNotIn("sk-ant", "".join(kept))

    def test_a_long_chat_is_known_by_its_beginning_and_end(self):
        rows = [{"type": "user", "sessionId": "long", "timestamp": f"2026-01-01T00:{i:02}:00Z", "message": {"role": "user", "content": f"remark number {i:02} of a long chat"}} for i in range(60)]
        (self.base / "claude/projects/p/long.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        self.collect()
        av.learn_meaning()
        with contextlib.closing(sqlite3.connect(self.vault / self.module.STORE)) as c:
            kept = " ".join(x[0] for x in c.execute("SELECT text FROM pieces"))
        self.assertIn("number 00", kept)
        self.assertIn("number 59", kept)
        self.assertNotIn("number 30", kept)

    def test_a_failed_compilation_is_not_repeated_all_day(self):
        spec = importlib.util.spec_from_file_location("meaning_third", APP / "meaning.py")
        fresh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fresh)
        (self.vault / "app").mkdir()
        (self.vault / "app/meaning.swift").write_text("x")
        results = [mock.Mock(returncode=0), mock.Mock(returncode=1, stderr=b"no")]
        with mock.patch.object(fresh.sys, "platform", "darwin"), mock.patch.object(fresh.subprocess, "run", side_effect=results):
            with self.assertRaises(RuntimeError):
                fresh.tool(av, build=True)
            self.assertIsNone(fresh.tool(av, build=True))

    def test_outside_apps_do_not_get_it(self):
        self.assertNotIn("meaning", (APP / "knowledge_mcp.py").read_text())

    def test_without_apples_tools_no_installation_window_opens(self):
        spec = importlib.util.spec_from_file_location("meaning_again", APP / "meaning.py")
        fresh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fresh)
        (self.vault / "app").mkdir()
        (self.vault / "app/meaning.swift").write_text("x")
        with mock.patch.object(fresh.sys, "platform", "darwin"), mock.patch.object(fresh.subprocess, "run", return_value=mock.Mock(returncode=2)) as ran:
            self.assertIsNone(fresh.tool(av, build=True))
        self.assertEqual(ran.call_count, 1)  # only the question whether the tools are there


if __name__ == "__main__":
    unittest.main()
