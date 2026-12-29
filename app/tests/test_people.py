"""People, schools, companies and places on the map. Everything here is made up."""
import http.client
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

import test_review_fixes
from test_review_fixes import APP, NOTE, av, knowledge_mcp, web_ui

people = web_ui.people
PAGE = "Topic: {}\nIn one line: {}\n---\n\n## Current state\n\n{}\n\n## Next steps\n\n- nothing planned so far\n"


class People(unittest.TestCase):
    setUp0, settings, collect = (getattr(test_review_fixes.ReviewFixes, x) for x in ["setUp", "settings", "collect"])

    def setUp(self):
        self.setUp0()
        av.save_topic(PAGE.format("Trip", "planning a trip", "- Ann  Lee drives\n- 小王 books the hotel in Springfield"), "test", 0)
        av.save_note(NOTE.format("Degree", "Choosing", "Springfield University is my first choice."))

    def names(self):
        return {x["name"]: x for x in people.page()["names"]}

    def test_an_ai_suggests_and_the_user_decides(self):
        r = people.suggest("person | Ann Lee | Ann | drives\nperson｜小王｜｜a friend\nschool | Springfield University | SU |\nperson | Nobody Here | | x\nanimal | Rex | | dog\nnonsense", "Codex")
        self.assertEqual((r["added"], r["nowhere"], len(r["unread"])), (3, ["Nobody Here"], 2))
        found = self.names()
        self.assertEqual([m["matter"] for m in found["Ann Lee"]["matters"]], ["Trip"])  # not in "planning"
        self.assertEqual(found["Ann Lee"]["matters"][0]["times"], 1)
        self.assertEqual([m["matter"] for m in found["Springfield University"]["matters"]], ["Degree"])
        self.assertFalse(found["小王"]["sure"])
        self.assertEqual(web_ui.waiting()["people"], 3)
        people.change({"do": "confirm", "id": found["小王"]["id"]})
        people.change({"do": "refuse", "id": found["Ann Lee"]["id"]})
        self.assertEqual(web_ui.waiting()["people"], 1)
        self.assertNotIn("Ann Lee", self.names())
        self.assertEqual(people.suggest("person | ann lee | | again", "Codex")["known"], 1)  # refused stays refused
        self.assertNotIn("Ann Lee", self.names())

    def test_the_user_adds_renames_and_takes_back_a_refusal(self):
        id = people.change({"do": "add", "kind": "place", "name": "Springfield", "aliases": "", "note": ""})["id"]
        self.assertEqual({m["matter"] for m in self.names()["Springfield"]["matters"]}, {"Trip", "Degree"})
        with self.assertRaises(ValueError):
            people.change({"do": "add", "kind": "place", "name": "springfield"})
        people.change({"do": "edit", "id": id, "kind": "person", "name": "小王", "aliases": "王先生，Wang"})
        self.assertEqual(self.names()["小王"]["aliases"], ["王先生", "Wang"])
        people.change({"do": "refuse", "id": id})
        people.change({"do": "add", "kind": "person", "name": "小王"})
        self.assertTrue(self.names()["小王"]["sure"])
        for bad in [{"do": "add", "kind": "x", "name": "Fine"}, {"do": "add", "kind": "person", "name": "A"}, {"do": "fly", "id": id}, None]:
            with self.assertRaises((ValueError, LookupError)):
                people.change(bad)

    def test_a_damaged_file_is_reported_and_kept(self):
        path = self.vault / people.STORE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"names": [{"id": 5}]}')
        with self.assertRaises(ValueError):
            people.change({"do": "add", "kind": "person", "name": "小王"})
        self.assertEqual(path.read_text(), '{"names": [{"id": 5}]}')
        self.assertIn("damaged", web_ui.waiting()["problems"][-1])

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_the_page_script_can_be_read(self):
        # One mistake in it leaves the whole page empty.
        for script in re.findall(r"<script[^>]*>(.*?)</script>", (APP / "web_ui.html").read_text(encoding="utf-8"), re.S):
            with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8") as f:
                f.write(script)
                f.flush()
                self.assertEqual(subprocess.run(["node", "--check", f.name], capture_output=True, text=True).stderr, "")

    def test_one_name_never_belongs_to_two(self):
        add = lambda name, also="": people.change({"do": "add", "kind": "person", "name": name, "aliases": also})
        people.change({"do": "refuse", "id": add("Ann Lee")["id"]})
        add("Wang")
        with self.assertRaises(ValueError):
            add("Boss", "Ann Lee, Wang")
        self.assertEqual(set(self.names()), {"Wang"})
        add("Boss", "Ann Lee")
        self.assertEqual(set(self.names()), {"Wang", "Boss"})

    def test_a_decision_can_be_taken_back(self):
        people.suggest("person | 小王 | | a friend", "Codex")
        id = self.names()["小王"]["id"]
        people.change({"do": "refuse", "id": id})
        people.change({"do": "suggested", "id": id})
        self.assertFalse(self.names()["小王"]["sure"])

    def test_the_texts_are_searched_again_only_when_they_change(self):
        people.change({"do": "add", "kind": "person", "name": "小王"})
        self.names()
        with mock.patch.object(people, "mentions", side_effect=AssertionError):
            self.assertEqual(len(self.names()["小王"]["matters"]), 1)
        av.save_note(NOTE.format("Food", "Dinner", "小王 cooks very well."))
        self.assertEqual(len(self.names()["小王"]["matters"]), 2)

    def test_half_a_key_is_never_shown(self):
        key = "sk-ant-" + "a1B2" * 20
        path = next(x["path"] for x in av.load_topics() if x["name"] == "Trip")
        text = path.read_text()
        self.assertIn("- 小王", text)
        path.write_text(text.replace("- 小王", "- 小王 " + "x" * 90 + " " + key))
        people.change({"do": "add", "kind": "person", "name": "小王"})
        self.assertNotIn("sk-ant", str(people.page()))

    def test_private_words_stay_on_this_computer(self):
        shared = self.base / "shared"
        self.settings(shared_copy_folder=str(shared))
        people.change({"do": "add", "kind": "person", "name": "小王", "aliases": "ALIAS77", "note": "NOTE77"})
        web_ui.change({"do": "add", "text": "THOUGHT77", "matter": "Trip"})
        self.collect()
        given = [str(knowledge_mcp.documents()), knowledge_mcp.list_topics(), knowledge_mcp.summary_format()]
        given += [p.read_text() for p in [*shared.rglob("*.md"), *(self.vault / "logs").glob("*")]]
        self.assertGreater(len(given), 4)
        for word in ["ALIAS77", "NOTE77", "THOUGHT77"]:
            self.assertNotIn(word, "".join(given))

    def test_the_addresses_need_the_key_and_this_computer(self):
        server = web_ui.serve(0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def ask(method, path, **headers):
            c = http.client.HTTPConnection("127.0.0.1", server.server_address[1])
            c.request(method, path, None, {k.replace("_", "-"): v for k, v in headers.items()})
            return c.getresponse().status
        for method, path in [("GET", "/api/people"), ("GET", "/api/waiting"), ("GET", "/api/phone"), ("GET", "/api/meaning?q=x"), ("POST", "/api/people"), ("POST", "/api/phone")]:
            self.assertEqual((ask(method, path), ask(method, path, Host="evil.example", X_Vault_Key=server.key)), (401, 403), path)
        self.assertEqual(ask("GET", "/api/people", X_Vault_Key=server.key), 200)


if __name__ == "__main__":
    unittest.main()
