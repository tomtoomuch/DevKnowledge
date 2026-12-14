"""Small, persistent, single-worker ingestion service for local Compose."""
from contextlib import closing, contextmanager
from csv import Error as CsvError
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import re
import secrets
import sqlite3
import threading
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
from xml.etree.ElementTree import ParseError

from parsers import extract, FORMATS, PARSER_VERSION, SQLITE

MAX_FILE = 1024 * 1024
MAX_FILES = 500
MAX_BYTES = 32 * MAX_FILE
STOP = threading.Event()
WAKE = threading.Event()
IGNORED = {"node_modules", "__pycache__", "dist", "build", "vendor"}
SECRET_NAMES = re.compile(r"(^|[._-])(secret|secrets|credentials|private[-_]?key|passwords?)([._-]|$)", re.I)
LOG = logging.getLogger("knowledge-ingest")


class Store:
    def __init__(self, path, source):
        self.path, self.source = path, Path(source)
        with self.db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS jobs (
              id TEXT PRIMARY KEY, owner TEXT NOT NULL, state TEXT NOT NULL,
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, result TEXT
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_active ON jobs ((1))
              WHERE state IN ('queued', 'running');
            CREATE INDEX IF NOT EXISTS jobs_owner ON jobs (owner, created_at);
            CREATE TABLE IF NOT EXISTS versions (
              seq INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT NOT NULL, version TEXT NOT NULL,
              sha256 TEXT NOT NULL, format TEXT NOT NULL, original BLOB NOT NULL,
              passages TEXT NOT NULL, UNIQUE (path, version)
            );
            CREATE TABLE IF NOT EXISTS publications (
              seq INTEGER PRIMARY KEY AUTOINCREMENT, version_seq INTEGER NOT NULL REFERENCES versions(seq)
            );
            CREATE INDEX IF NOT EXISTS publications_version ON publications (version_seq);
            """)
            db.execute("UPDATE jobs SET state='queued' WHERE state='running'")

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    def start(self, owner):
        job = uuid4().hex
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            active = db.execute("SELECT id, owner FROM jobs WHERE state IN ('queued','running')").fetchone()
            if active:
                return (200, self.view(owner, active["id"])) if active["owner"] == owner else (409, None)
            db.execute("INSERT INTO jobs (id, owner, state) VALUES (?, ?, 'queued')", (job, owner))
        WAKE.set()
        return 201, self.view(owner, job)

    def view(self, owner, job=None):
        with self.db() as db:
            rows = db.execute("""
                SELECT id, state, created_at, result FROM jobs WHERE owner=?
                AND (? IS NULL OR id=?) ORDER BY rowid DESC LIMIT 20
            """, (owner, job, job)).fetchall()
        def render(row):
            return {"job_id": row["id"], "source_id": "inbox", "state": row["state"],
                    "created_at": row["created_at"] + "Z",
                    "result": json.loads(row["result"]) if row["result"] else None}
        return (render(rows[0]) if rows else None) if job else {"items": [render(row) for row in rows]}

    def persist(self, name, suffix, raw):
        digest = hashlib.sha256(raw).hexdigest()
        version = f"{PARSER_VERSION}:{digest}"
        with self.db() as db:
            latest = db.execute("""
                SELECT v.version FROM publications p JOIN versions v ON v.seq=p.version_seq
                WHERE v.path=? ORDER BY p.seq DESC LIMIT 1
            """, (name,)).fetchone()
            if latest and latest["version"] == version:
                return False
            row = db.execute("SELECT seq FROM versions WHERE path=? AND version=?", (name, version)).fetchone()
            if row:
                seq = row["seq"]
            else:
                passages = extract(suffix, raw)
                seq = db.execute("""
                    INSERT INTO versions (path, version, sha256, format, original, passages)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (name, version, digest, suffix, raw, json.dumps(passages))).lastrowid
            db.execute("INSERT INTO publications (version_seq) VALUES (?)", (seq,))
        return True

    def feed(self, after):
        with self.db() as db:
            row = db.execute("""
                SELECT p.seq AS cursor, v.path, v.version, v.sha256, v.format, v.passages
                FROM publications p JOIN versions v ON v.seq=p.version_seq
                WHERE p.seq > ? ORDER BY p.seq LIMIT 1
            """, (after,)).fetchone()
        if not row:
            return {"items": [], "next_cursor": after}
        item = dict(row)
        item["passages"] = json.loads(item["passages"])
        item["source_id"] = "inbox"
        item["file_id"] = hashlib.sha256(("inbox\x00" + row["path"]).encode()).hexdigest()
        return {"items": [item], "next_cursor": row["cursor"]}

    def run_one(self):
        with self.db() as db:
            job = db.execute("SELECT id FROM jobs WHERE state='queued' LIMIT 1").fetchone()
            if job is None:
                return False
            db.execute("UPDATE jobs SET state='running' WHERE id=?", (job["id"],))
        try:
            result = self.scan()
            state = "partial" if result["error_count"] else "completed"
        except Exception:
            LOG.exception("Ingestion job failed")
            result, state = {"code": "INGESTION_FAILED"}, "failed"
        with self.db() as db:
            db.execute("UPDATE jobs SET state=?, result=? WHERE id=?", (state, json.dumps(result), job["id"]))
        return True

    def scan(self):
        root = self.source.resolve(strict=True)
        if not root.is_dir():
            raise ValueError("Invalid source mount")
        report = {"imported": 0, "unchanged": 0, "unsupported": 0, "error_count": 0, "errors": []}
        count, read_bytes = 0, 0

        def error(name, code):
            report["error_count"] += 1
            if len(report["errors"]) < 30:
                report["errors"].append({"path": name[:240], "code": code})

        for directory, dirs, names in os.walk(root, onerror=lambda _: error(".", "DIRECTORY_UNREADABLE")):
            folder = Path(directory)
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in IGNORED
                             and not (folder / d).is_symlink())
            for name in sorted(names):
                if name.startswith(".") or SECRET_NAMES.search(name):
                    continue
                count += 1
                path = folder / name
                rel = path.relative_to(root).as_posix()
                suffix = path.suffix.lower()
                try:
                    if count > MAX_FILES or read_bytes >= MAX_BYTES:
                        error(rel, "JOB_LIMIT")
                        return report
                    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
                        error(rel, "NOT_A_REGULAR_FILE")
                        continue
                    if suffix not in FORMATS:
                        report["unsupported"] += 1
                        continue
                    def has_sidecars():
                        return any(path.with_name(name + ext).exists() for ext in ("-wal", "-journal"))
                    if suffix in SQLITE and has_sidecars():
                        error(rel, "SQLITE_SNAPSHOT_REQUIRED")
                        continue
                    before = path.stat()
                    with path.open("rb") as stream:
                        raw = stream.read(min(MAX_FILE, MAX_BYTES - read_bytes) + 1)
                    read_bytes += len(raw)
                    after = path.stat()
                    if read_bytes > MAX_BYTES:
                        error(rel, "JOB_LIMIT")
                        return report
                    if len(raw) > MAX_FILE:
                        error(rel, "FILE_TOO_LARGE")
                        continue
                    if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size) or (
                            suffix in SQLITE and has_sidecars()):
                        error(rel, "SOURCE_CHANGED_RETRY")
                        continue
                    outcome = "imported" if self.persist(rel, suffix, raw) else "unchanged"
                    report[outcome] += 1
                except (ValueError, sqlite3.Error, OSError, RecursionError, CsvError, ParseError):
                    error(rel, "EXTRACTION_FAILED")
        return report



def create_handler(store, control_token, feed_token=""):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def reply(self, status, value):
            payload = json.dumps(value, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def allowed(self, token):
            value = self.headers.get("Authorization", "")
            return bool(token) and secrets.compare_digest(value.encode(), ("Bearer " + token).encode())

        def control(self):
            if not self.allowed(control_token):
                self.reply(403, {"detail": "Access denied"})
                return None
            owner = self.headers.get("X-Ingestion-Principal", "")
            if not re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", owner):
                self.reply(400, {"detail": "Invalid principal"})
                return None
            return owner

        def do_GET(self):
            route = urlsplit(self.path)
            if route.path == "/health":
                return self.reply(200, {"status": "ok"})
            if route.path == "/index-feed":
                if not self.allowed(feed_token):
                    return self.reply(403, {"detail": "Access denied"})
                params = parse_qs(route.query, keep_blank_values=True)
                values = params.get("after", ["0"])
                if set(params) - {"after"} or len(values) != 1 or not re.fullmatch(r"[0-9]{1,18}", values[0]):
                    return self.reply(400, {"detail": "Invalid cursor"})
                return self.reply(200, store.feed(int(values[0])))
            owner = self.control()
            if not owner:
                return
            if route.path == "/sources" and not route.query:
                return self.reply(200, {"items": [{"source_id": "inbox", "label": "Dossier d’import"}],
                                        "formats": FORMATS})
            match = re.fullmatch(r"/ingestions(?:/([a-f0-9]{32}))?", route.path)
            if match and not route.query:
                value = store.view(owner, match.group(1))
                if value is not None:
                    return self.reply(200, value)
            self.reply(404, {"detail": "Not found"})

        def do_POST(self):
            owner = self.control()
            if not owner:
                return
            if self.path != "/ingestions":
                return self.reply(404, {"detail": "Not found"})
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1024:
                    raise ValueError
                payload = json.loads(self.rfile.read(size))
            except (ValueError, OSError):
                return self.reply(400, {"detail": "Invalid request"})
            if payload != {"source_id": "inbox"}:
                return self.reply(422, {"detail": "Source not allowed"})
            status, job = store.start(owner)
            self.reply(status, job or {"detail": "Ingestion already running"})

    return Handler


def main():
    logging.basicConfig(level=logging.INFO)
    control = os.environ.get("INGEST_SERVICE_TOKEN", "")
    feed = os.environ.get("INGEST_FEED_TOKEN", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", control) or (
        feed and (not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", feed) or feed == control)
    ):
        raise SystemExit("Configure distinct ingestion tokens (32-128 URL-safe characters)")
    store = Store("/state/ingest.sqlite3", "/sources/inbox")
    def work():
        while not STOP.is_set():
            if not store.run_one():
                WAKE.wait(2)
                WAKE.clear()
    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    try:
        ThreadingHTTPServer(("0.0.0.0", 8010), create_handler(store, control, feed)).serve_forever()
    finally:
        STOP.set()
        WAKE.set()


if __name__ == "__main__":
    main()
