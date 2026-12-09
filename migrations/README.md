# Migrations

Numbered SQL files, applied in order by `python db.py` (also run by `start.bat` and by ingest).
Each file runs once per database and is recorded in the `schema_migrations` table;
`python db.py status` lists what's applied.

Rules:
- Never edit a file that has been applied anywhere; add a new numbered file instead.
- Write statements so they are safe on an existing database (`IF NOT EXISTS`).
- `{EMBEDDING_DIM}` is replaced with the configured embedding size (768 for nomic).
