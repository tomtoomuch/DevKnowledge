"""Versioned extraction adapters. Content is always data, never executed."""
from contextlib import closing
import csv
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

PARSER_VERSION = "1"
PASSAGE_CHARS = 3500


def text_blocks(text, *, boundary=None):
    lines = text.splitlines(keepends=True)
    start, group, size = 1, [], 0
    for n, line in enumerate(lines, 1):
        if group and (size + len(line) > PASSAGE_CHARS or (boundary and boundary.match(line))):
            yield f"L{start}-L{n-1}", "".join(group)
            start, group, size = n, [], 0
        if len(line) > PASSAGE_CHARS:
            for i in range(0, len(line), PASSAGE_CHARS):
                yield f"L{n}:C{i+1}", line[i:i+PASSAGE_CHARS]
            start = n + 1
        else:
            group.append(line)
            size += len(line)
    if group:
        yield f"L{start}-L{len(lines)}", "".join(group)


def json_objects(text):
    data = json.loads(text)
    if not isinstance(data, (dict, list)):
        yield "#", json.dumps(data, ensure_ascii=False)
        return
    for key, value in (data.items() if isinstance(data, dict) else enumerate(data)):
        pointer = str(key).replace("~", "~0").replace("/", "~1")
        yield f"#/{pointer}", json.dumps(value, ensure_ascii=False)


def csv_rows(text):
    reader = csv.reader(io.StringIO(text))
    headers = next(reader, None)
    if not headers:
        return
    for _ in range(1000):
        start = reader.line_num + 1
        row = next(reader, None)
        if row is None:
            return
        if len(row) != len(headers):
            raise ValueError("CSV_COLUMNS")
        yield f"L{start}-L{reader.line_num}", json.dumps(
            list(zip(headers, row)), ensure_ascii=False)
    if next(reader, None) is not None:
        raise ValueError("CSV_ROWS_LIMIT")


class HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = None
        self.excerpts = []

    def handle_starttag(self, tag, attrs):
        if self.hidden is None and tag in {"script", "style", "template"}:
            self.hidden = tag

    def handle_endtag(self, tag):
        if tag == self.hidden:
            self.hidden = None

    def handle_data(self, data):
        if self.hidden is None and data.strip():
            self.excerpts.append((f"L{self.getpos()[0]}", data.strip()))


def html_elements(text):
    parser = HTMLText()
    parser.feed(text)
    parser.close()
    yield from parser.excerpts


def xml_elements(text, *, svg=False):
    if re.search(r"<!DOCTYPE|<!ENTITY", text, re.I):
        raise ValueError("XML_DTD_NOT_ALLOWED")
    root = ElementTree.fromstring(text)
    stack = [(root, f"/{root.tag}[1]", 0)]
    while stack:
        node, path, depth = stack.pop()
        if depth > 40:
            raise ValueError("XML_DEPTH")
        local = node.tag.rsplit("}", 1)[-1]
        if local in {"script", "style", "foreignObject"}:
            continue
        if svg and local in {"title", "desc", "text"}:
            yield path, " ".join(x.strip() for x in node.itertext() if x.strip())
            continue
        if not svg and node.text and node.text.strip():
            yield path, node.text.strip()
        seen = {}
        children = []
        for child in node:
            seen[child.tag] = seen.get(child.tag, 0) + 1
            children.append((child, f"{path}/{child.tag}[{seen[child.tag]}]", depth + 1))
        stack.extend(reversed(children))


def sqlite_schema(raw):
    if not raw.startswith(b"SQLite format 3\x00"):
        raise ValueError("INVALID_SQLITE")
    with TemporaryDirectory() as directory:
        path = Path(directory) / "snapshot.sqlite"
        path.write_bytes(raw)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA trusted_schema = OFF")
            db.execute("PRAGMA query_only = ON")
            db.set_progress_handler(lambda: 1, 200_000)
            for kind, name, statement in db.execute(
                "SELECT type, name, sql FROM sqlite_schema "
                "WHERE type IN ('table', 'view', 'index', 'trigger') "
                "AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL ORDER BY type, name"
            ):
                yield f"#{kind}={name}", statement


MARKDOWN = re.compile(r"^#{1,6}\s")
PYTHON = re.compile(r"^\s*(?:async\s+)?(?:def|class)\s+")
CODE = re.compile(r"^\s*(?:(?:export|default|async|public|private|protected|static|abstract|final)\s+)*"
                  r"(?:function|class|interface|type|enum|namespace|trait)\s+")
SQL = re.compile(r"^\s*(?:CREATE|ALTER|DROP|INSERT|UPDATE|DELETE)\s", re.I)

TEXT_PARSERS = {
    ".md": lambda text: text_blocks(text, boundary=MARKDOWN),
    ".txt": text_blocks,
    ".py": lambda text: text_blocks(text, boundary=PYTHON),
    ".ts": lambda text: text_blocks(text, boundary=CODE),
    ".js": lambda text: text_blocks(text, boundary=CODE),
    ".php": lambda text: text_blocks(text, boundary=CODE),
    ".sql": lambda text: text_blocks(text, boundary=SQL),
    ".json": json_objects,
    ".csv": csv_rows,
    ".html": html_elements,
    ".xml": xml_elements,
    ".svg": lambda text: xml_elements(text, svg=True),
}
for alias, canonical in {".markdown": ".md", ".htm": ".html", ".mjs": ".js",
                         ".cjs": ".js", ".tsx": ".ts", ".jsx": ".js"}.items():
    TEXT_PARSERS[alias] = TEXT_PARSERS[canonical]
SQLITE = {".sqlite", ".sqlite3", ".db"}
FORMATS = sorted(TEXT_PARSERS.keys() | SQLITE)


def extract(suffix, raw):
    source = sqlite_schema(raw) if suffix in SQLITE else TEXT_PARSERS[suffix](raw.decode("utf-8-sig"))
    result = []
    for location, text in source:
        for i in range(0, len(text), PASSAGE_CHARS):
            value = text[i:i+PASSAGE_CHARS]
            if value.strip():
                result.append({"location": location, "offset": i, "text": value})
                if len(result) > 4000:
                    raise ValueError("PASSAGE_LIMIT")
    return result
