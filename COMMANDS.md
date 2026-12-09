# Commands

Everyday commands, in the order you use them. Windows Command Prompt first; Mac/Linux differences are noted.
Run everything from the project folder:

```bat
cd C:\Users\jhasm\RAG
```

---

## 1. Virtual environment

| Step | Windows | Mac / Linux |
|---|---|---|
| Create it (once) | `python -m venv .venv` | `python3 -m venv .venv` |
| Activate it (every new terminal) | `.venv\Scripts\activate` | `source .venv/bin/activate` |
| Install / update packages | `pip install -r requirements.txt` | same |
| Leave it | `deactivate` | same |

When it's active, the prompt starts with `(.venv)`.

## 2. One-time setup

```bat
copy .env.example .env
```
Then open `.env` and fill in at least `DB_PASSWORD` and `GROQ_API_KEY` (`OPENROUTER_API_KEY` is optional).

| Tool | Install | Check |
|---|---|---|
| ffmpeg (audio/video) | `winget install Gyan.FFmpeg`, then open a new terminal | `ffmpeg -version` |
| LM Studio CLI (lets the start script start LM Studio) | `"%USERPROFILE%\.lmstudio\bin\lms.exe" bootstrap`, then open a new terminal | `lms version` |

In LM Studio: runtime **Vulkan llama.cpp**, models `llama-3.2-3b-instruct` (chat) and `qwen2.5-vl-3b-instruct` (images).

## 3. Start and stop the app

| | Windows | Mac / Linux |
|---|---|---|
| Start everything (PostgreSQL, LM Studio, database tables, app) | `start.bat` (as Administrator if PostgreSQL is stopped) | `./start.sh` |
| Stop the app | `stop.bat` | `./stop.sh` |

The scripts use the `.venv` automatically. To start only the app by hand:
```bat
.venv\Scripts\activate
streamlit run app.py
```

## 4. Add files: convert, then ingest

Put files in `data\` (or use `samples\`), then:

```bat
python -m converter                 :: everything in data\ -> data\markdown\
python -m converter samples         :: a specific folder or file
python -m ingest                    :: chunk, tag, summarise and embed everything in data\markdown\
```

Unchanged files are skipped by both. Missing tags and summaries (after a rate limit) are filled in automatically at the end of every ingest.

### Converter options

| Command | What it does |
|---|---|
| `python -m converter <files/folders> --force` | Convert again even if unchanged |
| `python -m converter --provider local` | Transcribe audio/video with local Whisper instead of Groq |
| `python -m converter --workers 2` | Fewer parallel workers for documents (default 4) |
| `python -m converter --reset <files/folders>` | Delete the converted Markdown of those files |
| `python -m converter --reset-all` | Delete all converted Markdown |

Image descriptions: `VISION_PROVIDER=local` in `.env` (LM Studio first, then OpenRouter, then OCR only).

### Ingest options

| Command | What it does |
|---|---|
| `python -m ingest <files/folders>` | Ingest specific converted files or folders |
| `python -m ingest --force` | Re-ingest even if unchanged, and ingest duplicates |
| `python -m ingest --provider local` | Tags and summaries with LM Studio first (default: Groq first) |
| `python -m ingest --no-tags` | Skip tags and summaries (faster) |
| `python -m ingest --no-summaries` | Skip summaries only |
| `python -m ingest --retag` | Retry unverified tags, add missing tags and summaries |
| `python -m ingest --resummarize [files/folders]` | Regenerate summaries (all files, or those given) |
| `python -m ingest --reset <files/folders>` | Remove those files from the database |
| `python -m ingest --reset-all` | Empty the database (chat history is kept) |

Original files are never deleted by any reset. The app's sidebar **Reset data** does both resets for chosen files.

### Rebuild everything

```bat
python -m converter --force
python -m ingest --reset-all
python -m ingest
```

## 5. Ask questions

In the app (`start.bat`), or from the command line:
```bat
python query.py "How many ATP does one glucose cost in the Calvin cycle?"
```
Questions with "summarise", "overview" or "main points" search the summaries; others search the chunks.

## 6. Database

| Command | What it does |
|---|---|
| `python db.py` | Create the local database if needed and apply new migrations (also run by `start.bat` and ingest) |
| `python db.py status` | Show which database is used and which migrations are applied |

Local PostgreSQL uses the `DB_` settings; set `DATABASE_URL` in `.env` to use a hosted database (Supabase) instead.

## 7. Checks

| Check | Command |
|---|---|
| Chunks, summaries and tag results | `python -c "import db;print(db.get_connection().execute(\"SELECT level,tag_status,count(*) FROM documents GROUP BY 1,2 ORDER BY 1\").fetchall())"` |
| Files in the database | `python -c "import db;[print(x) for x in db.get_connection().execute('SELECT source_path,count(*) FROM documents GROUP BY 1 ORDER BY 1').fetchall()]"` |
| OpenRouter free requests left today | `python -c "import os,json,urllib.request as u;from dotenv import load_dotenv;load_dotenv();r=u.Request('https://openrouter.ai/api/v1/key',headers={'Authorization':'Bearer '+os.getenv('OPENROUTER_API_KEY')});print(json.load(u.urlopen(r))['data']['free_model_daily_requests'])"` |
| Groq key works | `python -c "import os;from dotenv import load_dotenv;from openai import OpenAI;load_dotenv();c=OpenAI(base_url='https://api.groq.com/openai/v1',api_key=os.getenv('GROQ_API_KEY'));print(len(c.models.list().data),'models')"` |
| Installed package versions | `pip show transformers sentence-transformers torch | findstr "Name Version"` |

In Command Prompt, avoid `<` and `>` inside `python -c "..."` (it treats them as redirection).

## 8. Git

```bat
git status
git add -A
git commit -m "area: what changed and why"
git push
```
