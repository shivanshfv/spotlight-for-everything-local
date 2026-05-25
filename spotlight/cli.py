from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import db, indexer, web


def cmd_index(args: argparse.Namespace) -> int:
    root = Path(args.path)
    if not root.exists():
        print(f"path not found: {root}", file=sys.stderr)
        return 1
    print(f"indexing {root}...")
    counts = indexer.index_path(root, verbose=args.verbose)
    print("done:", ", ".join(f"{k}={v}" for k, v in counts.items() if v))
    if args.relate:
        added = indexer.derive_sibling_relationships()
        print(f"derived {added} sibling relationships")
    return 0


def cmd_bookmarks(args: argparse.Namespace) -> int:
    counts = indexer.index_bookmarks(verbose=args.verbose)
    print("done:", ", ".join(f"{k}={v}" for k, v in counts.items() if v))
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    with db.session() as conn:
        results = db.search(
            conn,
            args.query,
            kinds=args.kind or None,
            tag=args.tag,
            limit=args.limit,
        )
    if args.json:
        print(json.dumps(results, indent=2, default=str))
        return 0
    if not results:
        print("no results")
        return 0
    for r in results:
        snippet = (r["snippet"] or "").replace("<mark>", "\x1b[1;33m").replace("</mark>", "\x1b[0m")
        tags = f"  [{', '.join(r['tags'])}]" if r["tags"] else ""
        print(f"\x1b[1m{r['title']}\x1b[0m  \x1b[2m({r['kind']})\x1b[0m{tags}")
        print(f"  \x1b[2m{r['path']}\x1b[0m")
        if snippet.strip():
            print(f"  {snippet}")
        print()
    return 0


def cmd_tag(args: argparse.Namespace) -> int:
    with db.session() as conn:
        if args.remove:
            db.untag_document(conn, args.document_id, args.tag)
            print(f"removed tag '{args.tag}' from doc {args.document_id}")
        else:
            db.tag_document(conn, args.document_id, args.tag)
            print(f"tagged doc {args.document_id} with '{args.tag}'")
    return 0


def cmd_tags(args: argparse.Namespace) -> int:
    with db.session() as conn:
        rows = db.list_tags(conn)
    if not rows:
        print("no tags yet")
        return 0
    width = max(len(r["name"]) for r in rows)
    for r in rows:
        print(f"  {r['name']:<{width}}  {r['count']}")
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    with db.session() as conn:
        s = db.stats(conn)
    print(f"total documents:  {s['total']}")
    print(f"tags:             {s['tags']}")
    print(f"relationships:    {s['relationships']}")
    if s["by_kind"]:
        print("by kind:")
        for k, v in sorted(s["by_kind"].items(), key=lambda x: -x[1]):
            print(f"  {k:<12} {v}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    web.run(host=args.host, port=args.port, debug=args.debug)
    return 0


def cmd_relate(args: argparse.Namespace) -> int:
    added = indexer.derive_sibling_relationships()
    print(f"derived {added} sibling relationships")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="spotlight",
        description="Local search over PDFs, notes, code, bookmarks, and screenshots.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("index", help="index a folder or file")
    sp.add_argument("path")
    sp.add_argument("-v", "--verbose", action="store_true")
    sp.add_argument("--relate", action="store_true", help="also derive sibling relationships after indexing")
    sp.set_defaults(func=cmd_index)

    sp = sub.add_parser("bookmarks", help="index Safari + Chrome bookmarks")
    sp.add_argument("-v", "--verbose", action="store_true")
    sp.set_defaults(func=cmd_bookmarks)

    sp = sub.add_parser("search", help="full-text search the index")
    sp.add_argument("query")
    sp.add_argument("--kind", action="append", help="filter by kind (repeatable): pdf, note, code, screenshot, image, bookmark")
    sp.add_argument("--tag", help="filter by tag")
    sp.add_argument("--limit", type=int, default=20)
    sp.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    sp.set_defaults(func=cmd_search)

    sp = sub.add_parser("tag", help="tag (or untag) a document")
    sp.add_argument("document_id", type=int)
    sp.add_argument("tag")
    sp.add_argument("--remove", action="store_true")
    sp.set_defaults(func=cmd_tag)

    sp = sub.add_parser("tags", help="list all tags with counts")
    sp.set_defaults(func=cmd_tags)

    sp = sub.add_parser("stats", help="show index stats")
    sp.set_defaults(func=cmd_stats)

    sp = sub.add_parser("relate", help="derive sibling relationships for indexed files")
    sp.set_defaults(func=cmd_relate)

    sp = sub.add_parser("serve", help="run the web UI")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8765)
    sp.add_argument("--debug", action="store_true")
    sp.set_defaults(func=cmd_serve)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
