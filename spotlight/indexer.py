from __future__ import annotations

import json
import os
import plistlib
import re
import sqlite3
from pathlib import Path
from typing import Iterable

from . import db

TEXT_EXTS = {".txt", ".md", ".markdown", ".rst", ".log"}
CODE_EXTS = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java", ".kt", ".kts",
    ".swift", ".m", ".mm", ".c", ".h", ".hpp", ".cc", ".cpp", ".cs",
    ".rb", ".php", ".sh", ".zsh", ".bash", ".fish",
    ".html", ".css", ".scss", ".vue", ".svelte",
    ".yaml", ".yml", ".toml", ".json", ".xml", ".ini", ".cfg",
    ".sql", ".graphql", ".proto", ".dockerfile",
}
PDF_EXTS = {".pdf"}
SCREENSHOT_EXTS = {".png", ".jpg", ".jpeg", ".heic", ".heif", ".gif", ".tiff"}

DEFAULT_EXCLUDES = {
    ".git", "node_modules", "__pycache__", ".venv", "venv", "env",
    ".mypy_cache", ".pytest_cache", ".next", ".cache", "dist", "build",
    ".DS_Store", ".idea", ".vscode",
}

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_CONTENT_CHARS = 200_000


def classify(path: Path) -> str | None:
    ext = path.suffix.lower()
    name = path.name.lower()
    if ext in PDF_EXTS:
        return "pdf"
    if ext in TEXT_EXTS:
        return "note"
    if ext in CODE_EXTS or name in {"makefile", "dockerfile", "rakefile"}:
        return "code"
    if ext in SCREENSHOT_EXTS:
        if name.startswith("screen shot") or name.startswith("screenshot") or "screen recording" in name:
            return "screenshot"
        return "image"
    return None


def should_skip(path: Path, excludes: set[str]) -> bool:
    parts = set(path.parts)
    return bool(parts & excludes)


def read_text(path: Path, max_bytes: int = MAX_FILE_BYTES) -> str:
    try:
        size = path.stat().st_size
    except OSError:
        return ""
    if size > max_bytes:
        return ""
    try:
        with path.open("rb") as f:
            raw = f.read(max_bytes)
        return raw.decode("utf-8", errors="replace")[:MAX_CONTENT_CHARS]
    except OSError:
        return ""


def read_pdf(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""
    try:
        reader = PdfReader(str(path))
    except Exception:
        return ""
    chunks: list[str] = []
    total = 0
    for page in reader.pages:
        try:
            txt = page.extract_text() or ""
        except Exception:
            continue
        chunks.append(txt)
        total += len(txt)
        if total >= MAX_CONTENT_CHARS:
            break
    return "\n".join(chunks)[:MAX_CONTENT_CHARS]


def first_nonempty_line(text: str) -> str:
    for line in text.splitlines():
        line = line.strip().lstrip("# ").strip()
        if line:
            return line[:200]
    return ""


def index_path(
    root: Path,
    db_path: Path = db.DEFAULT_DB_PATH,
    excludes: Iterable[str] = (),
    *,
    follow_symlinks: bool = False,
    verbose: bool = False,
) -> dict:
    root = root.expanduser().resolve()
    exclude_set = DEFAULT_EXCLUDES | set(excludes)

    counts = {"pdf": 0, "note": 0, "code": 0, "screenshot": 0, "image": 0, "skipped": 0, "errors": 0}

    with db.session(db_path) as conn:
        if root.is_file():
            paths = [root]
        else:
            paths = []
            for dirpath, dirnames, filenames in os.walk(root, followlinks=follow_symlinks):
                dirnames[:] = [d for d in dirnames if d not in exclude_set and not d.startswith(".")]
                for fn in filenames:
                    if fn.startswith(".") or fn in exclude_set:
                        continue
                    paths.append(Path(dirpath) / fn)

        for p in paths:
            if should_skip(p, exclude_set):
                counts["skipped"] += 1
                continue
            kind = classify(p)
            if not kind:
                counts["skipped"] += 1
                continue
            try:
                _index_file(conn, p, kind)
                counts[kind] += 1
                if verbose:
                    print(f"  + {kind:11} {p}")
            except Exception as exc:
                counts["errors"] += 1
                if verbose:
                    print(f"  ! {p}: {exc}")

    return counts


def _index_file(conn: sqlite3.Connection, path: Path, kind: str) -> int:
    stat = path.stat()
    meta: dict = {"ext": path.suffix.lower()}
    content = ""
    title = path.stem

    if kind == "pdf":
        content = read_pdf(path)
        derived = first_nonempty_line(content)
        if derived:
            title = derived
    elif kind in {"note", "code"}:
        content = read_text(path)
        if kind == "note":
            derived = first_nonempty_line(content)
            if derived:
                title = derived
        meta["lines"] = content.count("\n") + 1 if content else 0
    elif kind in {"screenshot", "image"}:
        content = path.name

    return db.upsert_document(
        conn,
        path=str(path),
        kind=kind,
        title=title,
        content=content,
        size=stat.st_size,
        modified_at=stat.st_mtime,
        meta=meta,
    )


SAFARI_BOOKMARKS = Path.home() / "Library" / "Safari" / "Bookmarks.plist"
CHROME_BOOKMARKS = Path.home() / "Library" / "Application Support" / "Google" / "Chrome" / "Default" / "Bookmarks"


def index_bookmarks(db_path: Path = db.DEFAULT_DB_PATH, *, verbose: bool = False) -> dict:
    counts = {"safari": 0, "chrome": 0, "errors": 0}
    with db.session(db_path) as conn:
        if SAFARI_BOOKMARKS.exists():
            try:
                counts["safari"] = _index_safari(conn, SAFARI_BOOKMARKS, verbose)
            except Exception as exc:
                counts["errors"] += 1
                if verbose:
                    print(f"  ! safari: {exc}")
        if CHROME_BOOKMARKS.exists():
            try:
                counts["chrome"] = _index_chrome(conn, CHROME_BOOKMARKS, verbose)
            except Exception as exc:
                counts["errors"] += 1
                if verbose:
                    print(f"  ! chrome: {exc}")
    return counts


def _walk_safari(item: dict, out: list[dict]) -> None:
    t = item.get("WebBookmarkType")
    if t == "WebBookmarkTypeLeaf":
        out.append({
            "url": item.get("URLString", ""),
            "title": (item.get("URIDictionary") or {}).get("title") or item.get("URLString", ""),
        })
    for child in item.get("Children", []) or []:
        _walk_safari(child, out)


def _index_safari(conn: sqlite3.Connection, plist_path: Path, verbose: bool) -> int:
    with plist_path.open("rb") as f:
        root = plistlib.load(f)
    bookmarks: list[dict] = []
    _walk_safari(root, bookmarks)
    for b in bookmarks:
        if not b["url"]:
            continue
        db.upsert_document(
            conn,
            path=b["url"],
            kind="bookmark",
            title=b["title"][:200],
            content=f"{b['title']}\n{b['url']}",
            size=0,
            modified_at=plist_path.stat().st_mtime,
            meta={"source": "safari", "url": b["url"]},
        )
        if verbose:
            print(f"  + bookmark   {b['title'][:60]}")
    return len(bookmarks)


def _walk_chrome(node: dict, out: list[dict]) -> None:
    if node.get("type") == "url":
        out.append({"url": node.get("url", ""), "title": node.get("name", node.get("url", ""))})
    for child in node.get("children", []) or []:
        _walk_chrome(child, out)


def _index_chrome(conn: sqlite3.Connection, json_path: Path, verbose: bool) -> int:
    with json_path.open() as f:
        data = json.load(f)
    bookmarks: list[dict] = []
    for root_key in ("bookmark_bar", "other", "synced"):
        node = data.get("roots", {}).get(root_key)
        if node:
            _walk_chrome(node, bookmarks)
    for b in bookmarks:
        if not b["url"]:
            continue
        db.upsert_document(
            conn,
            path=b["url"],
            kind="bookmark",
            title=b["title"][:200],
            content=f"{b['title']}\n{b['url']}",
            size=0,
            modified_at=json_path.stat().st_mtime,
            meta={"source": "chrome", "url": b["url"]},
        )
        if verbose:
            print(f"  + bookmark   {b['title'][:60]}")
    return len(bookmarks)


def derive_sibling_relationships(db_path: Path = db.DEFAULT_DB_PATH, *, max_siblings: int = 20) -> int:
    added = 0
    with db.session(db_path) as conn:
        rows = conn.execute("SELECT id, path FROM documents WHERE kind != 'bookmark'").fetchall()
        by_dir: dict[str, list[int]] = {}
        for r in rows:
            d = str(Path(r["path"]).parent)
            by_dir.setdefault(d, []).append(r["id"])
        for ids in by_dir.values():
            if len(ids) < 2 or len(ids) > max_siblings:
                continue
            for i in range(len(ids)):
                for j in range(i + 1, len(ids)):
                    db.add_relationship(conn, ids[i], ids[j], "sibling")
                    added += 1
    return added
