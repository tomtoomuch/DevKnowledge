import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from parsers import extract
from server import Store


class IngestionTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        home = Path(self.temp.name)
        self.source = home / "sources"
        self.source.mkdir()
        self.store = Store(home / "test.sqlite3", self.source)

    def complete(self, owner="alice"):
        code, job = self.store.start(owner)
        self.assertEqual(code, 201)
        self.assertTrue(self.store.run_one())
        return self.store.view(owner, job["job_id"])

    def test_persistent_replay_change_and_return_to_prior_version(self):
        source = self.source / "note.md"
        source.write_text("# A\noriginal", encoding="utf-8")
        first = self.complete()
        self.assertEqual(first["result"]["imported"], 1)
        self.assertIsNone(self.store.view("bob", first["job_id"]))
        cursor = self.store.feed(0)["next_cursor"]
        self.assertEqual(self.complete()["result"]["unchanged"], 1)
        self.assertEqual(self.store.feed(cursor)["items"], [])
        source.write_text("# A\nupdated", encoding="utf-8")
        self.assertEqual(self.complete()["result"]["imported"], 1)
        updated = self.store.feed(cursor)
        self.assertIn("updated", updated["items"][0]["passages"][0]["text"])
        source.write_text("# A\noriginal", encoding="utf-8")
        self.assertEqual(self.complete()["result"]["imported"], 1)
        restored = self.store.feed(updated["next_cursor"])["items"][0]
        self.assertEqual(restored["file_id"], updated["items"][0]["file_id"])
        self.assertIn("original", restored["passages"][0]["text"])
        self.store = Store(self.store.path, self.source)
        self.assertEqual(self.store.feed(cursor), updated)

    def test_failed_or_hidden_files_do_not_publish_or_delete_prior_contents(self):
        source = self.source / "doc.xml"
        source.write_text("<root>original</root>", encoding="utf-8")
        good = self.complete()
        self.assertEqual(good["state"], "completed")
        before = self.store.feed(0)
        source.write_text("<!DOCTYPE foo><root>bad</root>", encoding="utf-8")
        (self.source / ".env").write_text("never import", encoding="utf-8")
        failed = self.complete()
        self.assertEqual(failed["state"], "partial")
        self.assertEqual(failed["result"]["error_count"], 1)
        self.assertEqual(self.store.feed(before["next_cursor"])["items"], [])

    def test_active_import_is_reused_or_denied_by_owner(self):
        created, first = self.store.start("alice")
        self.assertEqual(201, created)
        reused, second = self.store.start("alice")
        self.assertEqual(200, reused)
        self.assertEqual(first["job_id"], second["job_id"])
        self.assertEqual(self.store.start("bob"), (409, None))

    def test_format_registry_returns_citations_without_executing_code(self):
        samples = {
            ".md": "# Title\nbody",
            ".txt": "plain",
            ".py": "def foo():\n    return 1",
            ".ts": "export class Demo {}",
            ".js": "function hello() {}",
            ".php": "<?php\nfunction hello() {}",
            ".sql": "CREATE TABLE demo (id INTEGER);",
            ".json": '{"a/b": 1}',
            ".csv": "name,age\nAlice,5",
            ".html": "<p>Hello</p><script>doNotInclude()</script>",
            ".xml": "<a><b>hello</b></a>",
            ".svg": '<svg xmlns="http://www.w3.org/2000/svg"><title>Hello</title><path d="M1 1"/></svg>',
        }
        for suffix, sample in samples.items():
            with self.subTest(suffix=suffix):
                parts = extract(suffix, sample.encode())
                self.assertTrue(parts[0]["location"])
                self.assertNotIn("doNotInclude", json.dumps(parts))
        self.assertEqual(extract(".json", b'{"a/b": 1}')[0]["location"], "#/a~1b")

    def test_sqlite_reads_schema_not_records(self):
        source = self.source / "app.sqlite3"
        db = sqlite3.connect(source)
        try:
            db.execute("CREATE TABLE sample (body TEXT)")
            db.execute("INSERT INTO sample VALUES ('not indexed')")
            db.commit()
        finally:
            db.close()
        self.assertEqual(self.complete()["result"]["imported"], 1)
        item = self.store.feed(0)["items"][0]
        self.assertEqual(item["passages"][0]["location"], "#table=sample")
        self.assertNotIn("not indexed", json.dumps(item))
