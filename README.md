# Simple RAG System with LM Studio and PostgreSQL

A complete, lightweight Retrieval-Augmented Generation (RAG) system built in Python, using local LM Studio APIs and PostgreSQL with the `pgvector` extension.


**All everyday commands (venv, start/stop, convert, ingest, resets, checks) are in [COMMANDS.md](COMMANDS.md).**

## Features
- **Vector Storage**: Uses PostgreSQL + `pgvector` with HNSW indexing for highly efficient cosine similarity searches.
- **Local AI Models**: Connects to LM Studio's OpenAI-compatible local server.
- **Multi-format Support**: Ingests `.txt`, `.md`, and `.pdf` files.
- **Intelligent Chunking**: Splitting mechanism that avoids splitting words mid-sentence.
- **Startup & Shutdown Automation**: Automation scripts (`start` and `stop`) for services check, database creation, schema migrations, and clean background process lifecycle management.

---

## Prerequisites

1. **Python 3.10+** installed.
2. **PostgreSQL** installed locally.
3. **pgvector extension** installed in PostgreSQL.
   - *On Windows:* Clone the `pgvector` repo, open **x64 Native Tools Command Prompt for VS** as Administrator, set `PGROOT` environment variable to your PostgreSQL path, and run `nmake /F Makefile.win install`.
4. **LM Studio** installed and running.
   - Load an embedding model (e.g., `nomic-embed-text`) and a chat completion model (e.g., `meta-llama-3-8b-instruct`).
   - Enable the Local Server at `http://localhost:1234`.

---

## Installation

1. Clone or copy this repository to your workspace.
2. Install the Python dependencies:
   ```bash
   pip install -r requirements.txt
   ```

---

## Configuration

Copy `.env.example` to `.env` and set your database password there. Never commit `.env`.

Modify the configuration files to fit your environment:

1. **Documents**: put the files to ingest (`.txt`, `.md`, `.pdf`) in the `data/` folder (ignored by git), or pass files/folders to the ingest command.
2. **`config.py`**: Configure database credentials, models, and chunk sizes:
   ```python
   DB_NAME = "rag"
   DB_HOST = "localhost"
   DB_PORT = "5432"
   DB_USER = "postgres"
   # DB_PASSWORD is read from .env (copy .env.example to .env)
   
   LM_STUDIO_BASE_URL = "http://localhost:1234/v1"
   CHAT_MODEL = "meta-llama-3-8b-instruct"          # Must match model loaded in LM Studio
   EMBEDDING_MODEL = "nomic-ai/nomic-embed-text-v1.5-GGUF" # Must match embedding model loaded in LM Studio
   EMBEDDING_DIM = 768                               # nomic-embed is 768
   ```

---

## Database (local PostgreSQL or Supabase)

- **Local:** the `DB_` settings in `.env`; `python db.py` creates the database and applies the migrations in `migrations/`.
- **Supabase:** set `DATABASE_URL` in `.env` to the **Session pooler** connection string (Connect -> Direct -> Session pooler, type URI). The session pooler works over IPv4; the direct connection needs IPv6 or a paid add-on. `DATABASE_URL` takes priority over the `DB_` fields.
- `python db.py status` shows which database is in use and which migrations are applied.

**Supabase free-plan limits** (checked December 2026):

| Limit | Free plan |
|---|---|
| Database size | 500 MB per project (very roughly 80-100k chunks with vectors and index) |
| File storage | 1 GB |
| Egress | 5 GB per month |
| Compute | Shared CPU, 500 MB RAM (Nano) |
| Projects | 2 active |
| Inactivity | Paused after 1 week of low database activity (warning email about a week before) |
| Backups | Not included: take your own with `pg_dump` |

## Usage

### 1. Start Services and Initialize DB
Run the startup script to check PostgreSQL and LM Studio services, create the `rag` database if missing, and initialize schemas:
- **Windows:** `start.bat`
- **Unix:** `./start.sh`

### 2. Convert Files to Markdown
Converts documents (PDF, DOCX, PPTX, XLSX, HTML, CSV, TXT, MD), images (OCR + optional description), audio and video (transcripts with timestamps) and code files in `data/` into `data/markdown/`:
```bash
python -m converter                          # everything in data/
python -m converter lectures/ --provider local   # local Whisper instead of Groq
```
Files whose Markdown already exists and matches (by content hash) are skipped; failures are logged to `data/markdown/errors.log`. Use `--force` to reconvert. Needs `ffmpeg` on PATH for audio/video.

### 3. Ingest Documents
Process the source files, chunk them, fetch embeddings, and save them in PostgreSQL:
```bash
python -m ingest                 # everything in data/markdown/
python -m ingest docs/ notes.md  # specific folders or files
```
Files already in the database with the same content are skipped (`--force` to re-ingest).

**Reset** (files, folders or everything; originals are never deleted):
```bash
python -m ingest --reset data/report.pdf      # remove its chunks from the database
python -m converter --reset data/report.pdf   # remove its converted Markdown
python -m ingest --reset-all                  # empty the database
python -m converter --reset-all               # remove all converted Markdown
```
The app's sidebar has the same options under **Reset data**.
*Note: Ingestion is idempotent. Re-running the script clears previous chunks of the same files before re-inserting.*

### 4. Query the RAG System (CLI)
Ask questions based on your ingested documents:
```bash
python query.py "Your question here"
```

### 5. Run the Streamlit GUI
Start the graphical chat user interface (incorporating file uploaders, corpus search filters, dynamic settings editing, and session managers):
```bash
streamlit run app.py
```

### 6. Stop Services
Clean up background processes started by the startup script:
- **Windows:** `stop.bat`
- **Unix:** `./stop.sh`
