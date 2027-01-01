"""What waits for the user, and the warnings when collecting gets slow or a chat format changes. All made up."""
import json
from pathlib import Path
import sys
import unittest

import test_robustness
import test_review_fixes
from test_review_fixes import av, web_ui

PAGE = "Topic: Flat\nIn one line: x\n---\n\n## Current state\n\n- a\n\n## Conflicting claims\n\n- Rent: 900 in one chat, 950 in another\n- Moved in May or June\n\n## Next steps\n\n- b\n"


class Waiting(unittest.TestCase):
    say = test_robustness.Robustness.say
    setUp, settings, collect = (getattr(test_review_fixes.ReviewFixes, x) for x in ["setUp", "settings", "collect"])

    def test_conflicts_wait_until_settled_and_the_answer_reaches_other_agents(self):
        av.save_topic(PAGE, "test", 0)
        first, second = web_ui.waiting()["conflicts"]
        self.assertEqual((first["matter"], first["text"]), ("Flat", "Rent: 900 in one chat, 950 in another"))
        web_ui.change({"do": "add", "matter": "Flat", "question": first["text"], "text": "It is 950, from the lease."})
        web_ui.change({"do": "settle", "matter": "Flat", "text": first["text"]})
        self.assertEqual(web_ui.waiting()["conflicts"], [second])
        told = av.resume("Flat")
        self.assertIn("It is 950, from the lease.", told)
        self.assertIn("Written by the user", told)

    def test_unconfirmed_facts_and_links_are_counted(self):
        me = web_ui.profile
        me.store({**me.load(), "entries": [{**me.entry("now", "a"), "id": "1", "confirmed": True}, {**me.entry("now", "b"), "id": "2"}]})
        web_ui.memory.store([{"entry": e, "matter": "Flat", "why": "", "by": "x", "day": "", "state": "suggested"} for e in "12"])
        found = web_ui.waiting()
        self.assertEqual((found["facts"], found["links"], found["conflicts"]), (1, 1, []))  # the link of 2 is shown with 2
        (self.vault / me.STORE).write_text("{broken")
        self.assertTrue(any("damaged" in x for x in web_ui.waiting()["problems"]))

    def test_a_group_is_kept_at_once_and_the_past_stays_apart(self):
        me = web_ui.profile
        me.store({**me.load(), "entries": [{**me.entry("now", x), "id": x} for x in "abc"]})
        token = me.change({"do": "confirm_many", "ids": ["a", "b"]})["undo"]
        self.assertEqual([e["confirmed"] for e in me.load()["entries"]], [True, True, False])
        me.change({"do": "undo", "id": token})
        self.assertEqual(web_ui.waiting()["facts"], 3)
        me.change({"do": "past", "id": "c"})
        self.assertIn("- c [was true then; no longer the case]", me.shared(me.load()))
        me.change({"do": "edit", "id": "c", "text": "d", "chapter": "now"})
        self.assertNotIn("no longer the case", me.shared(me.load()))

    def test_prepared_answers_are_offered_only_for_the_words_they_answer(self):
        av.save_topic(PAGE, "test", 0)
        choices = self.vault / web_ui.CHOICES
        choices.parent.mkdir(parents=True, exist_ok=True)
        option = {"label": "950", "answer": "It is 950."}
        choices.write_text(json.dumps({"choices": [{"matter": "Flat", "text": "Rent: 900 in one chat, 950 in another", "ask": "Which rent?", "options": [option]}]}))
        first, second = web_ui.waiting()["conflicts"]
        self.assertEqual((first["ask"], first["options"]), ("Which rent?", [option]))
        self.assertNotIn("options", second)
        choices.write_text("{broken")
        found = web_ui.waiting()
        self.assertTrue(any("damaged" in x for x in found["problems"]))
        self.assertNotIn("options", found["conflicts"][0])

    def test_skipped_is_neither_kept_nor_refused_and_can_be_taken_back(self):
        av.save_topic(PAGE, "test", 0)
        me = web_ui.profile
        me.store({**me.load(), "entries": [{**me.entry("goal", "a"), "id": "1", "day": "2026-11-05"}]})
        first = web_ui.waiting()["conflicts"][0]
        for which in [{"id": "fact:1"}, {"matter": "Flat", "text": first["text"]}]:
            web_ui.change({"do": "later", **which})
        found = web_ui.waiting()
        self.assertEqual((found["facts"], len(found["conflicts"]), found["put_off"]), (0, 1, [first]))
        self.assertFalse(me.load()["entries"][0]["confirmed"])
        web_ui.change({"do": "back", "id": "fact:1"})
        self.assertEqual(web_ui.waiting()["facts"], 1)
        me.change({"do": "confirm", "id": "1"})
        self.assertIn("- a (as of 2026-11)", me.shared(me.load()))

    def test_a_clicked_ready_answer_is_not_passed_on_as_the_users_words(self):
        av.save_topic(PAGE, "test", 0)
        first = web_ui.waiting()["conflicts"][0]
        web_ui.change({"do": "add", "matter": "Flat", "question": first["text"], "text": "It is 950.", "ready": True})
        self.assertIn("not the user's own wording] It is 950.", web_ui.mine()["thoughts"][0]["text"])
        told = av.resume("Flat")
        self.assertIn("ready answer written by an AI; not the user's own wording", told)
        self.assertIn("except entries marked as a ready answer", told)

    # Collection

    def chat(self, name, day, broken=False, scheduled=False, clock="timestamp"):
        path = self.base / "claude/projects/p" / (name + ".jsonl")
        rows = []
        for i in range(24):
            role = "assistant" if i % 2 else "user"
            row = {"type": role, "sessionId": name, "timestamp": f"2026-01-{day:02}T00:00:{i:02}Z", "message": {"role": role, "content": f"m{i}"}}
            if scheduled:
                row["isMeta"] = role == "user"
            rows.append({"type": "turn-v2", clock: row["timestamp"], "data": row} if broken and (i or clock != "timestamp") else row)
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def notices(self):
        self.collect()
        return av.read_json(self.vault / "index/status.json")["notices"]

    def test_a_changed_chat_format_is_noticed(self):
        for day in range(1, 5):
            self.chat(f"good{day}", day)
        self.chat("job", 5, scheduled=True)
        self.assertEqual(self.notices(), [])
        self.chat("bad1", 6, broken=True)
        self.chat("bad2", 7, broken=True)
        self.assertEqual(self.notices(), [])
        self.chat("bad3", 8, broken=True)
        self.assertIn("claude-code", self.notices()[0])
        self.assertIn("file format", (self.vault / "STATUS.md").read_text())
        self.assertIn("file format", av.stale_note())
        self.assertIn("file format", web_ui.waiting()["problems"][0])
        self.collect()  # nothing new: the warning stays
        self.assertTrue(av.read_json(self.vault / "index/status.json")["notices"])
        self.chat("good9", 9)
        self.assertEqual(self.notices(), [])

    def test_a_format_that_also_renames_the_time_is_noticed(self):
        for day in range(1, 5):
            self.chat(f"good{day}", day)
        self.notices()
        for n in range(3):
            self.chat(f"bad{n}", 6 + n, broken=True, clock="at")
        self.assertIn("claude-code", " ".join(self.notices()))

    def test_a_difference_that_does_not_matter_is_not_told_as_an_answer(self):
        av.save_topic(PAGE, "test", 0)
        first = web_ui.waiting()["conflicts"][0]
        web_ui.change({"do": "settle", "matter": "Flat", "text": first["text"], "dismissed": True})
        self.assertNotIn(first, web_ui.waiting()["conflicts"])
        told = av.resume("Flat")
        self.assertIn("I did not say which is right", told)
        self.assertNotIn("Questions I have settled", told)

    def test_a_thought_without_a_matter_is_found_by_other_agents(self):
        web_ui.change({"do": "add", "text": "Maybe learn the violin some day"})
        told = av.resume("violin")
        self.assertIn("Maybe learn the violin", told)
        self.assertNotIn("Nothing found", told)
        self.assertNotIn("violin", av.resume("trumpet"))

    def test_slowness_is_noticed_only_when_it_lasts(self):
        log = self.vault / "logs/events.jsonl"
        log.parent.mkdir()
        runs = lambda *xs: log.write_text("".join(json.dumps({"event": "collect", "seconds": x}) + "\n" for x in xs))
        runs(*[20] * 12, 500)
        self.assertEqual(av.speed_notes(20, 300), [])
        runs(*[20] * 12, 90, 95)
        self.assertIn("90", av.speed_notes(99, 300)[0])
        self.assertEqual(av.speed_notes(30, 300), [])
        runs(400, 400)
        self.assertTrue(av.speed_notes(400, 300))  # longer than the time between two runs
        runs(90)
        self.assertEqual(av.speed_notes(90, 300), [])
        log.write_text('{"event": "collect"}\nbroken\n')  # written by an earlier version
        self.assertEqual(av.speed_notes(90, 300), [])


if __name__ == "__main__":
    unittest.main()
