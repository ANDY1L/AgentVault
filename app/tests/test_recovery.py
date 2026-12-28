"""Offline regressions for archive integrity and desktop handovers."""
import contextlib
import io
import json
import sqlite3
import unittest

import test_import
from test_import import av, chat


class Recovery(unittest.TestCase):
    setUp = test_import.Import.setUp
    export = test_import.Import.export
    zip = test_import.Import.zip

    def test_early_rows_arrive_before_end_of_utf8_array(self):
        data = json.dumps([chat("one"), chat("two", title="买车"*50000)], ensure_ascii=False).encode("utf-8-sig")
        stream = io.BytesIO(data)
        rows = av.chat_rows(lambda: stream, len(data))
        self.assertEqual(next(rows)["conversation_id"], "one")
        self.assertLess(stream.tell(), len(data))
        self.assertEqual(next(rows)["title"], "买车"*50000)
        self.assertEqual(list(rows), [])

    def test_invalid_tail_does_not_allow_partial_import(self):
        bad = self.zip("bad.zip", conversations__json=json.dumps([chat()])[:-1] + ",]")
        with self.assertRaises(ValueError):
            av.import_chats([bad])
        self.assertFalse((self.vault / "raw/catalogue.json").exists())

    def test_check_is_read_only_and_batches_do_not_cover_each_others_gaps(self):
        x = self.zip("x.zip", **{"conversations-000__json":[chat()], "conversations-002__json":[chat("two")]})
        y = self.zip("y.zip", **{"conversations-001__json":[chat("one")]})
        _, problems = av.inspect_exports([x,y], {})
        self.assertIn("x.zip: missing conversations-001.json", problems)
        self.assertFalse((self.vault / "raw/catalogue.json").exists())

    def test_visible_snapshot_is_independent_of_an_export(self):
        page = {"thread":{"id":"c1", "title":"trip", "kind":"chatgpt", "updatedAt":1700000300},
                "turns":[{"id":"1","startedAt":1700000000,"items":[
                    {"type":"userMessage","id":"u","content":[{"type":"text","text":"first question"}]},
                    {"type":"agentMessage","id":"a","text":"answer with gaps","truncated":True}]}]}
        r = av.import_thread([page,page])
        self.assertEqual((r["visible_messages"],r["truncated"],r["full_export"]),(2,1,False))
        self.assertEqual(av.import_chats([self.export([chat()])])["new"],1)
        self.assertTrue(av.search("answer with gaps"))
        self.assertTrue(av.search("answer electric"))
        self.assertIn("Truncated", (self.vault/"transcripts/desktop-snapshot"/(r["source_id"]+".md")).read_text())

    def test_missing_source_chunk_blocks_publication(self):
        av.import_chats([self.export([chat()])])
        ext = self.base/"ext"
        av.backup(ext)
        old = (ext/"LATEST").read_bytes()
        next((self.vault/"raw/objects").rglob("*.gz")).unlink()
        with self.assertRaisesRegex(ValueError, "Missing raw chunk"):
            av.backup(ext)
        self.assertEqual(old,(ext/"LATEST").read_bytes())

    def test_omitted_chunk_fails_both_verify_and_restore(self):
        av.import_chats([self.export([chat()])])
        ext = self.base/"ext"
        av.backup(ext)
        m = av.external_manifest(ext)
        m["raw_objects"].pop()
        av.write_json(ext/"snapshots"/(m["snapshot_id"]+".json"),m)
        with self.assertRaisesRegex(ValueError, "Missing raw chunk"):
            av.verify(ext)
        with self.assertRaisesRegex(ValueError, "Missing raw chunk"):
            av.restore_backup(ext,self.base/"restored")
        self.assertTrue((self.base/"restored/RESTORE-IN-PROGRESS").exists())

    def test_same_size_corruption_cannot_replace_latest(self):
        av.import_chats([self.export([chat()])])
        ext = self.base/"ext"
        av.backup(ext)
        old = (ext/"LATEST").read_bytes()
        with contextlib.closing(sqlite3.connect(ext/"object-store.sqlite")) as db,db:
            db.execute("UPDATE objects SET data=zeroblob(length(data)) WHERE namespace='raw'")
        with self.assertRaises(OSError):
            av.backup(ext)
        self.assertEqual((ext/"LATEST").read_bytes(),old)

    def test_changed_destination_and_failed_collection(self):
        av.import_chats([self.export([chat()])])
        av.backup(self.base/"first")
        cfg = av.config()
        cfg["external_backup"] = {"enabled":True,"destination":str(self.base/"second")}
        self.assertTrue(av.backup_due(cfg))
        cfg["sources"][0]["root"] = str(self.base/"gone")
        av.write_json(self.vault/"config/config.json",cfg)
        result = av.collect()
        self.assertTrue(result["errors"])
        self.assertFalse((self.base/"second/LATEST").exists())
        self.assertTrue(av.backup_due(cfg))

    def test_common_prefix_still_checks_each_file(self):
        store = self.vault/"store"
        store.mkdir()
        from unittest import mock
        with mock.patch.object(av,"CHUNK",4):
            rows = [av.put_stream(io.BytesIO(data),store) for data in (b"abcd",b"abcdefgh",b"abcdwxyz")]
        with mock.patch.object(av,"object_bytes",wraps=av.object_bytes) as blocks:
            av.verify_entries(rows,store,[],store)
            self.assertEqual(blocks.call_count,3)
        rows[1]["sha256"] = rows[0]["sha256"]
        with self.assertRaises(ValueError):
            av.verify_entries(rows,store,[],store)

    def test_check_detects_broken_attachment_without_writing(self):
        p = self.export([chat()], **{"file-XYZ__png": b"payload-not-chat"})
        p.write_bytes(p.read_bytes().replace(b"payload-not-chat", b"payloaD-not-chat"))
        exports, problems, ok = av.check_export([p])
        self.assertEqual((exports[0]["chats"], ok), (1, 2))
        self.assertIn("file-XYZ.png", str(problems))
        self.assertFalse((self.vault/"raw/catalogue.json").exists())

    def test_download_error_page_and_truncated_zip(self):
        path = self.base/"data.zip"
        for data, error in [(b"<!DOCTYPE html><html>Sign in", "web or error page"), (b"PK"+bytes(1024), "incomplete")]:
            path.write_bytes(data)
            with self.assertRaisesRegex(ValueError, error):
                av.check_export([path])
