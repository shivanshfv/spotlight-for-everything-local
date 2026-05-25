# Spotlight for Everything

A local search tool for things macOS Spotlight doesn't handle well — PDFs you read once and forgot, screenshots piling up in `~/Desktop`, the notes folder you keep meaning to organize, code scattered across projects, and the browser bookmarks you no longer remember saving.

Everything is indexed into a single SQLite database on your machine. Search hits all of it at once. You can tag documents, see relationships, and open files with one click. Nothing leaves your computer.

## What gets indexed

| Kind         | Sources                                                                  |
|--------------|--------------------------------------------------------------------------|
| `pdf`        | `.pdf` files (text extracted via pypdf)                                  |
| `note`       | `.txt`, `.md`, `.markdown`, `.rst`, `.log`                               |
| `code`       | `.py`, `.js`, `.ts`, `.go`, `.rs`, `.java`, `.swift`, `.sql`, and more   |
| `screenshot` | files named "Screen Shot…", "Screenshot…", or "Screen Recording…"        |
| `image`      | other `.png` / `.jpg` / `.heic` (filename only)                          |
| `bookmark`   | Safari and Chrome bookmarks                                              |

For text-based files the content is extracted and searched. For images and screenshots only the filename and basic metadata are stored — there's no OCR.

## Install

Requires Python 3.10 or later.

```
git clone https://github.com/<you>/spotlight-for-everything.git
cd spotlight-for-everything
./run.sh
```

`run.sh` creates a virtual environment in `.venv/`, installs the two dependencies (Flask and pypdf), and starts the web UI at http://127.0.0.1:8765.

If you prefer to do it manually:

```
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m spotlight serve
```

## Building the index

Once the server is running, open a second terminal and tell Spotlight what to index:

```
source .venv/bin/activate

spotlight index ~/Documents
spotlight index ~/Desktop
spotlight bookmarks                  # Safari + Chrome
spotlight relate                     # derive sibling relationships
spotlight stats                      # show what's indexed
```

Re-running `index` on a folder is safe — it updates existing entries by path. The default database lives at `~/.spotlight/index.db`. To put it somewhere else, set `SPOTLIGHT_DB` before running.

## Using the web UI

Type a query into the search box. Results appear as you type. The sidebar lets you filter by kind and tag, and the view toggle in the lower-left switches to a graph view that shows how documents connect through shared tags and folder siblings.

Each result has:
- **Open** — launches the file with macOS `open`, which respects your default app for that file type.
- A tag input — type a name, hit Enter or click `+ tag`.

The search box accepts FTS5 query syntax:

```
"exact phrase"        — phrase match
foo OR bar            — either term
foo NOT bar           — exclude
foo*                  — prefix
title:foo             — restrict to the title column
```

Press `/` anywhere to jump back to the search box.

## CLI reference

```
spotlight index <path>                 walk and index a folder or file
spotlight bookmarks                    index Safari + Chrome bookmarks
spotlight search "marathon plan"       full-text search
spotlight search foo --kind pdf --kind note --tag work
spotlight tag 42 important             tag document #42
spotlight tag 42 important --remove
spotlight tags                         list all tags
spotlight stats                        index summary
spotlight relate                       derive sibling relationships
spotlight serve --port 8765            run the web UI
```

The document ID for `tag` comes from `spotlight search --json`.

## Where data lives

- Index database: `~/.spotlight/index.db` (single SQLite file, WAL-enabled)
- Override with environment variable `SPOTLIGHT_DB`
- That's the whole footprint. Move it, back it up, or delete it as you like.

## Project layout

```
spotlight/
├── __init__.py
├── __main__.py
├── cli.py        argparse CLI
├── db.py         SQLite + FTS5 schema and queries
├── indexer.py    file walkers, PDF/text extraction, bookmark parsing
├── web.py        Flask app
├── templates/
│   └── index.html
└── static/
    ├── app.js
    └── styles.css
```

## A note on hosting

Spotlight is a local-first tool. It needs access to your filesystem and runs against files that live on your own machine, so it's not something you deploy to a public host like Vercel. Run it on the machine whose files you want to search.

## License

MIT
