from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable, Iterator

DEFAULT_DB_PATH = Path(os.environ.get("SPOTLIGHT_DB", Path.home() / ".spotlight" / "index.db"))


SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id           INTEGER PRIMARY KEY,
    path         TEXT NOT NULL UNIQUE,
    kind         TEXT NOT NULL,
    title        TEXT,
    size         INTEGER DEFAULT 0,
    modified_at  REAL,
    indexed_at   REAL NOT NULL,
    meta         TEXT
);

CREATE INDEX IF NOT EXISTS idx_documents_kind ON documents(kind);
CREATE INDEX IF NOT EXISTS idx_documents_modified ON documents(modified_at);

CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
    title,
    content,
    tokenize='porter unicode61'
);

CREATE TABLE IF NOT EXISTS tags (
    id    INTEGER PRIMARY KEY,
    name  TEXT NOT NULL UNIQUE COLLATE NOCASE
);

CREATE TABLE IF NOT EXISTS document_tags (
    document_id INTEGER NOT NULL,
    tag_id      INTEGER NOT NULL,
    PRIMARY KEY (document_id, tag_id),
    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE,
    FOREIGN KEY (tag_id) REFERENCES tags(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS relationships (
    source_id INTEGER NOT NULL,
    target_id INTEGER NOT NULL,
    kind      TEXT NOT NULL,
    PRIMARY KEY (source_id, target_id, kind),
    FOREIGN KEY (source_id) REFERENCES documents(id) ON DELETE CASCADE,
    FOREIGN KEY (target_id) REFERENCES documents(id) ON DELETE CASCADE
);
"""


def ensure_dirs(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)


def connect(db_path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    ensure_dirs(db_path)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    return conn


@contextmanager
def session(db_path: Path = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def upsert_document(
    conn: sqlite3.Connection,
    *,
    path: str,
    kind: str,
    title: str,
    content: str,
    size: int,
    modified_at: float,
    meta: dict | None = None,
) -> int:
    meta_json = json.dumps(meta or {})
    now = time.time()

    row = conn.execute("SELECT id FROM documents WHERE path = ?", (path,)).fetchone()
    if row is None:
        cur = conn.execute(
            "INSERT INTO documents (path, kind, title, size, modified_at, indexed_at, meta) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (path, kind, title, size, modified_at, now, meta_json),
        )
        doc_id = cur.lastrowid
        conn.execute(
            "INSERT INTO documents_fts (rowid, title, content) VALUES (?, ?, ?)",
            (doc_id, title or "", content or ""),
        )
    else:
        doc_id = row["id"]
        conn.execute(
            "UPDATE documents SET kind=?, title=?, size=?, modified_at=?, indexed_at=?, meta=? WHERE id=?",
            (kind, title, size, modified_at, now, meta_json, doc_id),
        )
        conn.execute("DELETE FROM documents_fts WHERE rowid = ?", (doc_id,))
        conn.execute(
            "INSERT INTO documents_fts (rowid, title, content) VALUES (?, ?, ?)",
            (doc_id, title or "", content or ""),
        )
    return doc_id


def delete_document(conn: sqlite3.Connection, doc_id: int) -> None:
    conn.execute("DELETE FROM documents_fts WHERE rowid = ?", (doc_id,))
    conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))


def get_or_create_tag(conn: sqlite3.Connection, name: str) -> int:
    name = name.strip()
    if not name:
        raise ValueError("tag name cannot be empty")
    row = conn.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
    if row:
        return row["id"]
    return conn.execute("INSERT INTO tags (name) VALUES (?)", (name,)).lastrowid


def tag_document(conn: sqlite3.Connection, doc_id: int, tag_name: str) -> None:
    tag_id = get_or_create_tag(conn, tag_name)
    conn.execute(
        "INSERT OR IGNORE INTO document_tags (document_id, tag_id) VALUES (?, ?)",
        (doc_id, tag_id),
    )


def untag_document(conn: sqlite3.Connection, doc_id: int, tag_name: str) -> None:
    conn.execute(
        "DELETE FROM document_tags WHERE document_id = ? "
        "AND tag_id = (SELECT id FROM tags WHERE name = ?)",
        (doc_id, tag_name),
    )


def list_tags(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT tags.name, COUNT(document_tags.document_id) AS count "
        "FROM tags LEFT JOIN document_tags ON tags.id = document_tags.tag_id "
        "GROUP BY tags.id ORDER BY count DESC, tags.name"
    ).fetchall()


def tags_for_document(conn: sqlite3.Connection, doc_id: int) -> list[str]:
    rows = conn.execute(
        "SELECT tags.name FROM tags "
        "JOIN document_tags ON tags.id = document_tags.tag_id "
        "WHERE document_tags.document_id = ? ORDER BY tags.name",
        (doc_id,),
    ).fetchall()
    return [r["name"] for r in rows]


def search(
    conn: sqlite3.Connection,
    query: str,
    *,
    kinds: Iterable[str] | None = None,
    tag: str | None = None,
    limit: int = 50,
) -> list[dict]:
    sql = [
        "SELECT d.id, d.path, d.kind, d.title, d.modified_at, d.meta, "
        "       snippet(documents_fts, 1, '<mark>', '</mark>', ' … ', 12) AS snippet, "
        "       bm25(documents_fts) AS score "
        "FROM documents_fts "
        "JOIN documents d ON d.id = documents_fts.rowid",
    ]
    params: list = []
    where = ["documents_fts MATCH ?"]
    params.append(query)
    if kinds:
        kinds_list = list(kinds)
        where.append("d.kind IN (" + ",".join("?" * len(kinds_list)) + ")")
        params.extend(kinds_list)
    if tag:
        sql.append(
            "JOIN document_tags dt ON dt.document_id = d.id "
            "JOIN tags t ON t.id = dt.tag_id AND t.name = ?"
        )
        params.append(tag)
    sql.append("WHERE " + " AND ".join(where))
    sql.append("ORDER BY score LIMIT ?")
    params.append(limit)

    rows = conn.execute(" ".join(sql), params).fetchall()
    out = []
    for r in rows:
        meta = json.loads(r["meta"] or "{}")
        out.append({
            "id": r["id"],
            "path": r["path"],
            "kind": r["kind"],
            "title": r["title"],
            "modified_at": r["modified_at"],
            "snippet": r["snippet"],
            "score": r["score"],
            "meta": meta,
            "tags": tags_for_document(conn, r["id"]),
        })
    return out


def stats(conn: sqlite3.Connection) -> dict:
    total = conn.execute("SELECT COUNT(*) AS c FROM documents").fetchone()["c"]
    by_kind = {
        r["kind"]: r["c"]
        for r in conn.execute("SELECT kind, COUNT(*) AS c FROM documents GROUP BY kind").fetchall()
    }
    tag_count = conn.execute("SELECT COUNT(*) AS c FROM tags").fetchone()["c"]
    rel_count = conn.execute("SELECT COUNT(*) AS c FROM relationships").fetchone()["c"]
    return {"total": total, "by_kind": by_kind, "tags": tag_count, "relationships": rel_count}


def add_relationship(conn: sqlite3.Connection, source_id: int, target_id: int, kind: str) -> None:
    if source_id == target_id:
        return
    conn.execute(
        "INSERT OR IGNORE INTO relationships (source_id, target_id, kind) VALUES (?, ?, ?)",
        (source_id, target_id, kind),
    )


def graph_data(conn: sqlite3.Connection, limit: int = 300) -> dict:
    nodes = conn.execute(
        "SELECT id, path, kind, title FROM documents ORDER BY indexed_at DESC LIMIT ?", (limit,)
    ).fetchall()
    node_ids = {r["id"] for r in nodes}

    explicit_edges = conn.execute(
        "SELECT source_id, target_id, kind FROM relationships"
    ).fetchall()

    tag_edges = conn.execute(
        "SELECT a.document_id AS s, b.document_id AS t, tags.name AS tag "
        "FROM document_tags a "
        "JOIN document_tags b ON a.tag_id = b.tag_id AND a.document_id < b.document_id "
        "JOIN tags ON tags.id = a.tag_id"
    ).fetchall()

    edges = []
    for e in explicit_edges:
        if e["source_id"] in node_ids and e["target_id"] in node_ids:
            edges.append({"source": e["source_id"], "target": e["target_id"], "kind": e["kind"]})
    for e in tag_edges:
        if e["s"] in node_ids and e["t"] in node_ids:
            edges.append({"source": e["s"], "target": e["t"], "kind": f"tag:{e['tag']}"})

    return {
        "nodes": [
            {"id": r["id"], "path": r["path"], "kind": r["kind"], "title": r["title"]}
            for r in nodes
        ],
        "edges": edges,
    }
