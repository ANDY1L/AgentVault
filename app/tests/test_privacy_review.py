"""Gaps found in the privacy review of 2027-01-01. All names, numbers and keys here are made up."""
import contextlib
import io
import sys
import unittest
from unittest import mock

import test_review_fixes
from test_review_fixes import BODY, NOTE, av, knowledge_mcp, web_ui

# Put together here so that no scanner takes this file for a leak.
SECRETS = {
    "wifi password Hunter2xyz!": "Hunter2xyz",
    "密码 qwer1234": "qwer1234",
    "passport E12345678": "E12345678",
    "card 4111 1111 1111 1111": "4111 1111",
    "postgres://admin:" + "s3cretpass@db.example.com/x": "s3cretpass",
    "Authorization: Bearer " + "abc123" * 6: "abc123abc123",
    "aws_secret_access_key = " + "Ab1/" * 10: "Ab1/Ab1/",
    "DB_PASSWORD=" + "pl4inpassw0rd": "pl4inpassw0rd",
    "hf_" + "a1" * 17: "a1a1a1a1",
    "npm_" + "b2" * 18: "b2b2b2b2",
    "sk-" + "c3" * 12: "c3c3c3c3",
    "IBAN GB82 WEST 1234 5698 7654 32": "WEST 1234",
    '{"password": "hunter2abc"}': "hunter2abc",
    "SECRET_KEY=" + "k9" * 10: "k9k9k9",
    "token: " + "9f8e" * 8: "9f8e9f8e",
    "Authorization: Basic " + "dXNlcjpwYXNz": "dXNlcjpw",
    "postgres://u:" + "p@ssw0rd1@host.example/x": "ssw0rd1",
    "mysql://u:" + "ab/cd9efg@host.example": "cd9efg",
    "密码abc12345": "abc12345",
}
PLAIN = ["密码SHA-256算法", "密码-2026-plan", "password 2FA-enabled login", "Bearer tokens-are-used-in-oauth2-flows", "http://localhost:3000/?to=a@b.example", "the password field (v2) is required", "password reset link", "token = os.environ['API_TOKEN']", "max_tokens: 4096", "see https://example.com:8080/a@b", "password managers help", "order AB12 CDEF 3456 7890"]


class PrivacyReview(unittest.TestCase):
    say = test_review_fixes.ReviewFixes.say
    setUp = test_review_fixes.ReviewFixes.setUp
    settings = test_review_fixes.ReviewFixes.settings
    collect = test_review_fixes.ReviewFixes.collect

    def test_more_ways_of_writing_secrets_are_covered(self):
        for text, part in SECRETS.items():
            self.assertNotIn(part, av.hide(text), text)
        for text in PLAIN:
            self.assertEqual(av.hide(text), text)

    def test_outside_apps_get_no_passwords_or_numbers(self):
        av.save_note(NOTE.format("Errands", "Trip", "wifi password Hunter2xyz! passport E12345678"))
        av.save_topic("Topic: Errands\n\n" + BODY.format("card 4111 1111 1111 1111"), "codex", 0)
        shown = [knowledge_mcp.list_topics("all"), knowledge_mcp.search_knowledge("errands"), *av.shared_files().values()]
        shown += [knowledge_mcp.read_document(d["id"]) for d in knowledge_mcp.documents()]
        for part in ["Hunter2xyz", "E12345678", "4111 1111"]:
            self.assertNotIn(part, "\n".join(shown))

    def test_covered_ids_can_still_be_read(self):
        av.save_topic("Topic: card 4111 1111 1111 1111\n\n" + BODY.format("x"), "codex", 0)
        listed = knowledge_mcp.list_topics("all")
        self.assertNotIn("4111 1111", listed)
        shown = next(line.split("ID: ")[1] for line in listed.splitlines() if "ID: " in line)
        self.assertIn("Current state", knowledge_mcp.read_document(shown))

    def test_changing_a_waiting_rule_leaves_one_version_in_force(self):
        self.say("r", "always water the garden at night", "never mind the night, water at dawn", "actually water at noon instead")
        web_ui.change({"do": "rule", "id": av.learn("Water at night", "always water the garden at night", "codex")["id"], "yes": True})
        av.learn("Water at dawn", "never mind the night, water at dawn", "codex", replace="R1")
        av.learn("Water at noon", "actually water at noon instead", "codex", replace="R2")
        self.assertEqual([(r["id"], r["instead_of"]) for r in web_ui.waiting()["rules"]], [("R3", "Water at night")])
        web_ui.change({"do": "rule", "id": "R3", "yes": True})
        self.assertEqual([r["rule"] for r in av.active_rules()], ["Water at noon"])

    def test_a_private_page_stays_private_when_renamed_by_hand(self):
        av.save_note(NOTE.format("Health", "Check", "knee"))
        av.save_topic("Topic: Health\n\n" + BODY.format("knee"), "codex", 0)
        av.keep_private("Health")
        page = av.load_topics()[0]["path"]
        page.write_text(page.read_text().replace("Health", "Wellbeing"))
        av.save_note(NOTE.format("Wellbeing", "Later", "knee again"))
        self.assertEqual(av.outside(av.load_topics(), av.load_notes()), ([], []))
        self.assertIn("now called \"Wellbeing\"", " ".join(av.private_problems()))
        av.keep_private("Wellbeing", undo=True)
        self.assertEqual(av.private_names(), [])
        self.assertEqual(len(av.outside(av.load_topics(), av.load_notes())[0]), 1)

    def test_entries_kept_on_this_computer_are_not_printed(self):
        me = web_ui.profile
        me.change({"do": "add", "text": "Likes tea", "chapter": "fun"})
        me.change({"do": "add", "text": "Invented health fact", "chapter": "body"})
        me.change({"do": "add", "text": "Invented unsorted fact", "chapter": "fun"})
        data = me.load()
        data["entries"][-1].update(chapter="", confirmed=False, local=True)
        me.store(data)

        def run(module, *args):
            with mock.patch.object(sys, "argv", ["x.py", *args]), contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                module.main()
            return out.getvalue()
        listed = run(web_ui.memory, "list")
        self.assertIn("Likes tea", listed)
        self.assertNotIn("health fact", listed)
        self.assertNotIn("unsorted fact", run(me, "unsorted"))
        self.assertIn("unsorted fact", run(me, "unsorted", "--include-private"))

    def test_a_new_rule_waits_for_the_user(self):
        self.say("r", "always water the garden at night", "never mind the night, water at dawn")
        av.learn("Water at night", "always water the garden at night", "codex")
        self.assertEqual(av.active_rules(), [])
        self.assertNotIn("Water at night", knowledge_mcp.instructions())
        self.assertEqual([r["id"] for r in web_ui.waiting()["rules"]], ["R1"])
        web_ui.change({"do": "rule", "id": "R1", "yes": True})
        self.assertIn("Water at night", knowledge_mcp.instructions())
        av.learn("Water at dawn", "never mind the night, water at dawn", "codex", replace="R1")
        self.assertIn("Water at night", knowledge_mcp.instructions())
        web_ui.change({"do": "rule", "id": "R2", "yes": False})
        self.assertEqual([r["rule"] for r in av.active_rules()], ["Water at night"])
        self.assertEqual(web_ui.waiting()["rules"], [])


if __name__ == "__main__":
    unittest.main()
