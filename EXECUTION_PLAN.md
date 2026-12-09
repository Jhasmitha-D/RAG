# Execution Plan: Multimodal, Agentic, Explainable RAG

From the current state of this repo to a hosted app. Tick each box as you go.

**Final architecture**

| Part | Runs on |
|---|---|
| Large batches: conversion, tags, summaries, embeddings, upload | Laptop (LM Studio + Groq) |
| Hosted uploads: conversion, tags (Groq), embeddings, upload | Oracle VM |
| Database (Postgres + pgvector) | Supabase |
| API (FastAPI) + UI (Streamlit) + query embedding + reranker | Oracle Always Free VM (ARM, 2 OCPU / 12 GB) |
| Image / silent-video descriptions | Laptop: LM Studio Qwen2.5-VL; VM: self-hosted Qwen2.5-VL (llama.cpp) -> OpenRouter free models -> OCR only |
| Transcription | Groq Whisper (fallback: local faster-whisper) |
| Answer generation | Groq (OpenAI-compatible API) |
| Answer checking | A different Groq model as judge (cross-model) + fact rules |

**Documents are shared:** every signed-in user searches the same corpus (non-commercial project). **Original files are never downloadable through the UI or API**: answers show cited excerpts, page/slide/timestamp and descriptions only.

**Supported inputs:** documents (PDF, DOCX, PPTX, XLSX, HTML, TXT, MD), images, audio, video, code (`.c`, `.py`, `.java`, `.js`, ...).

---

## Phase 0: Security and clean-up (do first, the repo is public)

- [x] ~~Change the Postgres password~~ Skipped by choice: old password kept (local-only database). It lives only in `.env` and `settings.json`, both ignored by git.
- [x] Move secrets to `.env`; removed the default password from `config.py`; added `.env.example` and README setup note.
- [x] Add `.gitignore`: `.env`, `settings.json`, `__pycache__/`, `*.pyc`, `.venv/`, `.rag_pids`, `null`, `data/`, `*.pdf`.
- [x] Delete stray files: `null`, stale `.rag_pids`, `__pycache__/`; stop tracking `__pycache__` in git.
- [x] Move the PDFs to `data/` (ignored by git); `sources.py` points to `data/...`.
- [x] Delete the duplicate `sources/ARES-BG.pdf` and the unused `sources/` folder.
- [x] Uploads in the Streamlit app now save to `data/` (`app.py`).
- [x] Commit your pending edits separately (`OCR fallback, upload and settings updates`).
- [x] Back up the repo before the rewrite: `data/RAG-backup-before-phase0.bundle`.
- [x] Rewrite git history (`git filter-branch`): removed all PDFs and `.pyc` files, replaced the old password, set every commit author to `Jhasmitha D <jhasmitha29@gmail.com>`. Verified: 0 password hits, 0 PDFs, `.git` = 89 KB.
- [x] Force-push to `github.com/Jhasmitha-D/RAG`.
- [x] Delete `data/RAG-backup-before-phase0.bundle` (push confirmed).
- [x] Clear old database rows stored under root paths (done by the Phase 3 rebuild: `python -m ingest --reset-all`).
- [x] Add an original, shareable sample set in `samples/` (one topic, photosynthesis): Markdown, PDF, DOCX, PPTX, XLSX, PNG diagram, Python file, plus a README with one test question per file. Tracked in git (`!samples/*.pdf` in `.gitignore`).
- [x] Add audio and video samples (`OD-Pass_demo_edited.mp4`, a WhatsApp voice note), approved for publishing.

## Phase 1: Restructure the project

- [x] Create a virtual environment (`python -m venv .venv`, Python 3.11 on Windows) and pin versions in `requirements.txt` (from `pip freeze`, saved in `data/freeze.txt`). App verified working inside the venv.
- [x] Split into modules (skeleton created; code moves in phase by phase. `ingest.py` moved to `ingest/pipeline.py` now to avoid a name clash; run it with `python -m ingest`):
  ```
  converter/   # file -> Markdown
  ingest/      # chunk, tag, summarise, embed, upload
  retrieval/   # hybrid search, rerank, router
  agents/      # answer + judge loop
  explain/     # highlights, confidence scores
  api/         # FastAPI
  ui/          # Streamlit (calls the API)
  eval/        # test set + benchmarks
  tests/
  ```
- [x] Replace `sources.py` with a folder argument: `python -m ingest [files/folders]` (default `data/`, recursive; later changed to `data/markdown/`, the converter's output). Removed `sources.py` and the app's write to it; one failed file no longer stops the batch.

**Local start/stop scripts (follow-up, added 2026-12-08)**
- [x] `start.bat` / `start.sh`: activate `.venv` first and run everything with the venv's Python (stops with setup instructions if `.venv` is missing).
- [x] Startup checks, as warnings: `.env` exists, `GROQ_API_KEY` set, `ffmpeg` on PATH, optional `OPENROUTER_API_KEY`. PostgreSQL service name can be overridden with `PG_SERVICE`.
- [x] LM Studio check: a warning instead of a hard stop; no longer asks for the embedding model; says it's needed for chat answers (until Phase 7) and as the vision / tag fallback.
- [x] `stop.bat`: fixed the `eq` bug; `.rag_pids` now stores "PID program" and a PID is only stopped if it still belongs to that program (no closing unrelated processes); stops child processes too.
- [x] Mirrored in `start.sh` / `stop.sh` (also tries `brew services` on macOS). Shell scripts syntax-checked; batch files need a run on Windows.
- [x] Laptop check: `start.bat` and `stop.bat` work (after fixing a cmd parsing error, key checks with spaces around `=`, and finding `lms` in `~/.lmstudio/bin` with a 30 s wait). **Phase 1 done.**

## Phase 2: Check laptop hardware

- [x] Check for an NVIDIA GPU. Result: **no NVIDIA GPU**; only Intel Iris Xe (integrated). Laptop is treated as **CPU only**.
- [x] Choose model sizes: **CPU-only column** below. faster-whisper `small` (`int8`); OCR kept for images; image captions with Moondream (optional, slow) or skipped (later: Moondream failed, replaced by Qwen2.5-VL-3B, see Phase 3); tags/summaries with the 3B model on CPU as an overnight batch. Both optional speed-ups accepted (items below).

| | NVIDIA GPU | CPU only |
|---|---|---|
| faster-whisper | `medium`, `float16` | `small`, `int8` |
| Vision captions | Qwen2.5-VL 3B in LM Studio | Skip captions or use Moondream; keep OCR |
| Tags/summaries (3B) | LM Studio GPU offload | LM Studio CPU, run overnight |

- [x] Speed-up 1 (**result: Vulkan is faster; kept Vulkan llama.cpp v2.86.1**; 3B model: 15.92 tok/s on Vulkan vs 6.32 tok/s on CPU, about 2.5× faster): in LM Studio, switch the runtime to the **Vulkan** llama.cpp backend (Runtime settings), load the 3B model with GPU offload on the Iris Xe, and compare tokens/second with the CPU backend. Keep whichever is faster.
- [x] Speed-up 2: Groq account and API key created, stored as `GROQ_API_KEY` in `.env`; key tested (model list returned). Groq also offers `whisper-large-v3-turbo`, usable for fast audio/video transcription in `--provider api` mode.
- [x] Record Groq free-tier limits. No Llama text models on this account. Chosen:
  - Answers: `openai/gpt-oss-20b` (primary) → `openai/gpt-oss-120b` → `qwen/qwen3.8-27b` (fallbacks on HTTP 429). Each: 30 req/min, 1K req/day, 8K tokens/min, 200K tokens/day; limits are per model, so about 600K tokens/day in total (roughly 300 questions/day at ~2K tokens each; about 150/day once every answer is also checked by a judge model, Phase 7). Use `reasoning_effort="low"` on gpt-oss to save tokens.
  - Transcription: `whisper-large-v3-turbo`: 20 req/min, 2K req/day, 7.2K audio-seconds/hour (2 h), 28.8K/day (8 h).
  - Tagging via API: batch about 10 chunks per request to stay under 1K requests/day.
- [x] Online vision: OpenRouter account and key created (`OPENROUTER_API_KEY` in `.env`). Free tier: **50 free-model requests per UTC day** (resets 05:30 IST; about 2 silent videos + 10 images), **20 requests/minute**; 1,000/day after buying about $10 of credits (one-time, all-time total); 429 when exceeded; 402 if the balance goes negative. $5 key budget unused by free models. Fixed an invalid `.env` line 5 (commented out).

## Phase 3: Multimodal converter (`converter/`)

Run: `python -m converter [files/folders] [--out data/markdown] [--provider api|local] [--workers 4] [--force]`

- [x] One handler per type, all returning Markdown + metadata (`converter/handlers.py`):
  - [x] PDF: `pymupdf` text with a `## Page N` heading per page; RapidOCR for pages with no text.
  - [x] DOCX/PPTX/XLSX/HTML/CSV: MarkItDown (chosen over separate libraries: same text accuracy, less code). Slides become `## Slide N`, sheets `## <sheet name>`.
  - [x] Images: RapidOCR text + optional description from an LM Studio vision model (`VISION_MODEL` in `.env`).
  - [x] Audio: Groq `whisper-large-v3-turbo` by default (decided), falls back to local faster-whisper `small` (int8) on errors/limits; one `## [hh:mm:ss - hh:mm:ss]` heading per ~minute.
  - [x] Video: ffmpeg extracts mono 16 kHz audio (20-minute pieces), then the audio handler.
  - [x] Silent videos (no audio track, found when testing `OD-Pass_demo_edited.mp4`): up to 20 evenly spaced frames, each described by the vision model + OCR, with a `## [hh:mm:ss] Frame` heading. `VIDEO_FRAMES=auto|always|never`.
  - [x] Code: fenced block tagged with the language; Python split into one section per top-level function/class.
- [x] YAML front matter per file: `source`, `type`, `hash`, `pages`/`slides`/`duration_seconds`/`language`, `converted_at`.
- [x] Skip files whose hash is unchanged (first via `.manifest.json`; later replaced by the hash in each Markdown file's front matter, see below); files are written one by one so stopped runs resume; log failures to `errors.log` and continue.
- [x] Parallel workers for documents; images, audio and video one at a time.
- [x] Output to `data/markdown/` (`a.pdf` -> `a.pdf.md`, sub-folders kept).
- [x] Ingest now reads `data/markdown/` by default and strips the front matter; the app's upload converts first, then ingests, and accepts all supported types.
- [x] Tested here on the samples: DOCX, PPTX, XLSX, MD, PY convert correctly; PDF/PNG/audio need the packages below (test on laptop).
- [x] Installed on the laptop and pinned: `markitdown[docx,pptx,xlsx]==0.1.10`, `faster-whisper==1.2.1`.
- [x] Install ffmpeg (`winget install Gyan.FFmpeg`, ffmpeg 9.1).
- [x] Vision model: Moondream2 (ggml-org GGUF) failed in LM Studio ("Failed to tokenize prompt", non-standard chat template) and was deleted. Using **Qwen2.5-VL-3B-Instruct (Q8)**, which works in chat.
- [x] Put the Qwen2.5-VL model id in `.env` as `VISION_MODEL` (`qwen2.5-vl-3b-instruct`).
- [x] Online vision provider: `VISION_PROVIDER=local` (laptop: LM Studio -> OpenRouter -> OCR only) or `api` (cloud VM: OpenRouter -> LM Studio -> OCR only), models: preferred `google/gemma-4-26b-a4b-it:free` -> `google/gemma-4-31b-it:free`, then **every free image-input model OpenRouter lists at run time** (fetched once per run, reasoning models last; no test calls: the real image is sent and errors fall back to the next model; the model that works is used first for the next image; max 15 online models per image, since failed 429 calls did not use the daily quota in testing: 0 of 50 used after ~10 rejected calls). The free Qwen2.5-VL-3B was retired by OpenRouter on 2026-12-08, which prompted this. A busy model (upstream 429) is retried once after 15 s (`VISION_BUSY_RETRY_SECONDS`); hidden SDK retries are off so failed calls don't use up the daily quota. `OPENROUTER_VISION_MODEL` takes a comma-separated list; a retired model (404) is skipped and the next tried. Rate limits are split: account daily limit -> OpenRouter skipped for the rest of the run; a busy model (upstream 429) -> only that model skipped, next model tried. Offline providers are skipped for the run. The model used is recorded in the front matter. Fallback order tested with a stubbed API.
- [x] Laptop check 1 (online vision): fallback chain worked (LM Studio off -> OpenRouter 404, model retired -> OCR only, no failure).
- [x] Laptop check 2: both Gemma models returned 429 "Provider returned error" (Google's shared free pool busy; account quota fine); file still converted with OCR only.
- [x] Laptop check 3: passed at 19:06 with LM Studio closed: both Gemma models and particle-1 were rate-limited upstream, then the discovered `nvidia/nemotron-3.5-super-vl:free` described the Calvin cycle diagram correctly. Discovery found a model the fixed list didn't have. Successful descriptions are now logged (`described by ...`).
- [x] Self-hosted vision provider: `VISION_SELFHOSTED_URL` (e.g. `http://127.0.0.1:8080/v1`) + optional `VISION_SELFHOSTED_MODEL` (empty = first model the server lists) + optional `VISION_SELFHOSTED_KEY`; `VISION_TIMEOUT_SECONDS` (default 300, CPU servers are slow). Orders: `selfhosted` = own server -> OpenRouter -> LM Studio -> OCR; `local` = LM Studio -> own server -> OpenRouter -> OCR; `api` = OpenRouter -> own server -> LM Studio -> OCR. Server down = skipped for the run. Same OpenAI-compatible code path. Tested with a stubbed server (model auto-detected, fallbacks correct).
- [ ] (Deferred to Phase 11, test on the VM instead) Laptop check: use LM Studio's server as the "self-hosted" one (`VISION_PROVIDER=selfhosted`, `VISION_SELFHOSTED_URL=http://localhost:1234/v1`, `VISION_SELFHOSTED_MODEL=qwen2.5-vl-3b-instruct`) and confirm `caption_model` in the output.
- [x] Laptop test: `python -m converter samples`: all 10 samples converted (PDF, DOCX, PPTX, XLSX, MD, PY, PNG with Qwen-VL description, WhatsApp voice note via Groq, 9-minute silent video with 20 frame descriptions in ~12 min, about 36 s per frame).
- [x] Clean up OCR noise (`clean_ocr` in `converter/handlers.py`): drops hash-like tokens (long hex strings, short hex fragments like `c14f`), lines with fewer than 3 letters/digits, and repeated lines. Applies to PDFs, images and video frames. Re-run with `python -m converter --force` to apply to files already converted.
- [x] Converter skips a file when its Markdown already exists in `data/markdown/` with the same source hash (read from the front matter; manifest file removed). `--force` reconverts.
- [x] Ingest skips a file when the database already holds that exact version (new `content_hash` column); changed files are replaced. `--force` re-ingests.
- [x] Reset for one file, a set of files/folders, or everything: `python -m ingest --reset ...` / `--reset-all` (database), `python -m converter --reset ...` / `--reset-all` (Markdown); app sidebar **Reset data** does both.
- [x] Deleted the old test PDFs from `data/` (two novels, ARES-BG.pdf, brief.pdf); `samples/` is the test corpus for now.
- [x] Clear old rows and rebuild: `python -m ingest --reset-all` -> `python -m converter samples --force` -> `python -m ingest`. Verified empty before re-ingest (0 chunks, no novel data); all 10 samples converted and ingested.
- [x] OCR clean-up, round 2: also strips hashes glued to text (`2|2c81...b3mukesh@...` -> `mukesh@...`), `2|` prefixes and `..` tails (about 20 noisy lines left in the video output).
- [ ] Optional: re-run `python -m converter samples\OD-Pass_demo_edited.mp4 --force` then `python -m ingest` to apply round 2 to the video (~12 min).

## Phase 4: Ingest (`ingest/`, laptop)

**Stage A: chunks and embeddings**
- [x] Chunk on Markdown headings, then by size (`ingest/chunking.py`; keeps the word-boundary logic; ignores `#` inside code blocks). Samples: 84 chunks from 10 files.
- [x] Store per chunk: original source, file type, heading path (`section`), page/slide/timestamp/sheet/function (`location`), chunk index, `level='chunk'` (new columns added automatically). The heading path is embedded with the chunk and shown to the answer model.
- [x] **Tags** (`ingest/tagging.py`, decided 2026-12-08): per chunk, one plain line (8-20 words, shown in answers, fact-checked by rules) **plus 3-5 keywords** (for keyword search; kept only if they really occur in the chunk). One request per 10 chunks on Groq, 4 on the local 3B.
- [x] `--provider api|local` (`INGEST_PROVIDER`, default **api on the laptop too**, decided 2026-12-08): `api` = Groq `gpt-oss-20b` -> `gpt-oss-120b` -> `qwen3.8-27b` -> LM Studio; `local` = LM Studio first. Rate-limited or retired models are skipped for the run. If nothing answers, chunks are stored **untagged** (`tagged=false`); `python -m ingest --retag` tags them later (the VM's background job will call the same function). `--no-tags` skips tagging.
- [x] **Validate tags** (first version): NLI (`cross-encoder/nli-deberta-v3-small`) + embedding similarity + format rules; failed tags regenerated once, else stored as `unverified`. Columns: `tag, tag_keywords, tag_confidence, tag_status, tag_model, tagged`. Tested with stubbed models.
- [x] Laptop test: rebuilt with tags. 6 random tags checked: all verified (confidence 0.79-0.95), keywords all real terms from the chunks; Groq fell back from gpt-oss-20b to gpt-oss-120b and qwen3.8-27b during the run (per-minute token limit), as designed.
- [x] First full count: 65 verified / 19 unverified (77%). Cause of most failures: the tagger and checker saw only the chunk body, not its heading path, so correct tags naming a slide title (e.g. "RuBisCO" on Slide 4) looked invented. Fixed: both now get heading path + chunk; `--retag` also retries unverified tags and keeps the better one.
- [x] Re-ran `python -m ingest --retag`: **72 verified / 12 unverified (86%)**, up from 77%. Remaining: 10 noisy video-frame OCR chunks (expected; some tags also break the "The excerpt..." format rule), 1 spreadsheet chunk, and the chemical equation in the notes (correct tag, but NLI can't match `6 CO2 + 6 H2O -> C6H12O6` to words). Left as is: unverified tags are kept with their lower confidence and get less weight in ranking (Phase 6).
- [x] Finding: the small NLI checker was weaker than the Groq models it judged: it rejected correct tags (formulas, slide titles) and passed the one real error (a blended claim on Page 1, 0.95).
- [x] **Tag checks, version 2** (decided 2026-12-08): **rules for every tag** (format; every number and every name/term in the tag must occur in the chunk or its heading; keywords must occur in the chunk) **+ NLI only for tags written by the local 3B model**. Embedding similarity only feeds the confidence score. Tested: correct tags pass (RuBisCO slide, the formula), invented numbers and names are caught ("30 ATP", "Robotics Expo 2026").
- [x] Rebuild once so all tags use the new checks: **77 verified / 7 unverified (92%)** after `--retag` filled 2 untagged chunks. 6 of the 7 were correct tags rejected only for starting with "The excerpt...", 1 had a garbled name ("atsApp" for WhatsApp).
- [x] Check refinements: "The excerpt lists X" is repaired to "Lists X" before checking (instead of rejecting the tag); numbers are compared digit group by digit group (`3.38.22` = `3:38:22`); names must match whole words (so "atsApp" doesn't pass inside "WhatsApp").
- [x] Ran `python -m ingest --retag` once more: **84 / 84 verified (100%)** (the garbled WhatsApp tag was regenerated correctly). **Stage B done.**
- [ ] Known weakness: rules can't catch a tag that blends two true facts into a wrong claim (Page 1). Measure how often in the Phase 9 hand-check of 50 tags.
**Stage C: summaries and duplicates**
- [x] **Summary layer** (`ingest/summaries.py`): a 2-4 sentence summary for each section of at least 2,000 characters (`SECTION_SUMMARY_MIN_CHARS`) and a 3-5 sentence overview for each file with 2+ chunks, built from the section summaries and chunk tags (cheap: no full text re-read). Stored in `documents` with `level = section | file`, embedded like chunks. Same providers as tags (Groq -> LM Studio) and the same fact rules (numbers and names must occur in the file); the result goes in `tag_status`. `--no-summaries` skips them; `--retag` ignores them.
- [x] Interim router in `query.py` (until Phase 6): overview questions ("summarise", "overview", "main points", "what is this video about") search `file`/`section` summaries, all others search chunks; falls back to chunks if no summaries exist.
- [x] **Embeddings:** `nomic-embed-text-v1.5` through `sentence-transformers` (`embeddings.py`, shared by ingest and search) on both laptop and VM, not the LM Studio GGUF version, so both sides produce the same vectors; `search_document:` / `search_query:` prefixes; `EMBEDDING_BACKEND=lmstudio` keeps the old route. Ingest and search no longer need LM Studio (the app's LM Studio check skips the embedding model).
- [x] Batch the embedding calls (`EMBEDDING_BATCH_SIZE`, default 16).
- [x] Laptop: installed and pinned `sentence-transformers==6.3.0`, `transformers==5.27.0`, `torch==2.15.0`, `einops==0.8.2`.
- [x] Pin the model revision: `EMBEDDING_REVISION=e9b6763023c676ca8431644204f50c2b100d9aab` in `.env` and `.env.example` (use the same value on the VM). **Stage A done.**
- [x] Switching from LM Studio's nomic (GGUF) to `sentence-transformers` changes the vectors: rebuilt and tested in the app. Loading fix: nomic's bundled model code fails on Transformers 5 (`get_extended_attention_mask`), so Transformers' built-in NomicBERT is tried first. Retrieval found the right chunk (Slide 3) for "How many ATP does one glucose cost?".
- [x] Interim answer fix (until Phase 7): temperature 0.7 -> 0 and a stricter prompt (answer directly, no invented totals, excerpts are data). The local 3B had answered with a contradiction and an invented "30 energy units".

**Stage B: tags** / **Stage C: summaries and duplicates**
- [x] Duplicates: a file is skipped when another path already holds the same **original** content (new `source_hash` column = the converter's hash of the original file; Markdown hashes differ because the front matter differs). `--force` ingests anyway. Summary of the run shows the duplicate count.
- [x] Laptop test 1: duplicate detection worked (first file seen is kept, so the copy `notes_copy.md` was kept and the original skipped; remove test copies before ingesting). Older rows now get their fingerprint filled in automatically.
- [x] Fixes from test 1: summaries' sentence-initial words ("Key", "Finally", "Its") were flagged as invented names: only capitals that don't start a sentence count as names now, and the file name counts as part of the file. A model reply with no usable tags now prints a warning (pondweed got 0 tags silently while Groq was at its per-minute limit). Trade-off: an invented name at the very start of a sentence isn't caught by the rules.
- [x] Laptop test 2: rebuilt; 84 chunks + 8 file + 1 section summaries, all verified. One file (pondweed) had no summary: its tags failed during ingest and `--retag` didn't create summaries.
- [x] **Automatic recovery (no user commands needed)** (decided 2026-12-08):
  - Per-minute rate limits: wait as long as Groq says (Retry-After header or "try again in 7.5s"), up to 60 s (`RATE_LIMIT_MAX_WAIT`), then retry the same model; longer limits move to the next model.
  - Catch-up after every ingest run and every app upload: missing tags are added, and files with no summary get one (built from their stored chunks and tags). Unverified tags are not retried automatically (that would spend the daily quota on chunks that keep failing); `--retag` still retries them by hand.
  - `--retag` now also adds missing summaries.
  - `--resummarize [files/folders]` regenerates existing summaries (all files, or the ones given), e.g. after a prompt change; built from stored chunks and tags, about one Groq request per file.
  - No duplicate summaries: a per-file database lock (advisory lock) lets only one process write a file at a time (ingest, catch-up, re-summarise), the catch-up re-checks inside the lock, and a unique index allows at most one file summary per file.
- [ ] VM: the background worker runs the same catch-up every 15 minutes (for daily limits), and the UI shows "tags pending" / "summary pending" until then (Phase 8 states).
- [x] Laptop test 3: test copy removed (the original `photosynthesis_notes.md` is ingested again), catch-up added the missing pondweed summary, and "Summarise the Calvin cycle slides" answered from the summaries. **Phase 4 done** (2026-12-09).
- [x] One transaction per file (old rows for that source deleted first, under a per-file lock); applies unchanged once the database is Supabase (Phase 5).

## Phase 5: Database (Supabase)

- [x] Create a Supabase project: `RAG`, free plan, Nano compute, region **Southeast Asia (Singapore), `ap-southeast-1`** (2026-12-09).
- [x] Copy the **Session pooler** connection string into `.env` as `DATABASE_URL` (Connect -> Direct -> Session pooler, type URI).
- [x] `python db.py` on Supabase: all 3 migrations applied (pgvector created by migration 001). Times in `schema_migrations` are UTC.
- [x] `create extension if not exists vector;` (in migration 001).
- [ ] `documents` columns: `id, source_path, original_name, file_type, level, location, chunk_index, content, tag, tag_confidence, tagged, caption_pending, content_hash, uploaded_by, created_at, embedding vector(768), tsv tsvector`.
- [ ] Other tables: `chat_sessions` (exists), `users`, `admins`, `settings`, `models` (registry), `jobs` (background queue), `usage` (per-user quotas), `answer_cache` (semantic cache).
- [x] Schema migrations as numbered SQL files in `migrations/` (`001_documents`, `002_chat_sessions`, `003_one_file_summary`), each applied once and recorded in `schema_migrations`; `python db.py` applies new ones (also run by `start.bat` and ingest), `python db.py status` lists them. They replace the scattered add-column code in `db.py` and ingest, and are safe on the existing database. (Folder is `migrations/`, not `db/migrations/`, since a `db/` folder would clash with `db.py`.)
- [ ] Later migrations add `original_name`, `caption_pending`, `uploaded_by`, `tsv` and the other tables as their phases need them.
- [ ] Move existing local data to Supabase (or re-ingest `samples/` there).
- [ ] Indexes: HNSW on `embedding` (cosine), GIN on `tsv`.
- [x] Latency: `localhost` is replaced with `127.0.0.1` automatically when connecting (avoids the Windows IPv6 lookup delay; no `.env` change needed).
- [x] Latency: one shared connection pool (`psycopg-pool`, `db.connection()`) for the app and search instead of a new connection per query; scripts and one-line checks still use `db.get_connection()`. Pool is reset when DB settings change in the app.
- [x] `DATABASE_URL` in `.env` (e.g. Supabase) takes priority over the `DB_` fields; prepared statements are off so it also works through Supabase's transaction-mode pooler.
- [x] Laptop: installed and pinned `psycopg-pool==3.3.4`.
- [ ] Laptop: `python db.py status` shows the 3 migrations applied, and the app still answers through the pool.
- [x] Free-plan limits (checked 2026-12-09): 500 MB database per project, shared CPU, 500 MB RAM, 5 GB egress, 1 GB file storage, 2 active projects; **paused after 1 week of low activity** (warning email about a week before); **no automatic backups**. 500 MB fits very roughly 80-100k chunks with their vectors and index (estimate).
- [x] Note these limits in the README (new "Database" section, with the Session pooler setup).
- [x] Supabase connection: Supabase's own docs say to use the **Session pooler** connection string; the direct connection is only for IPv6 environments or with the paid IPv4 add-on. Laptop and Oracle VM (both IPv4) use the Session pooler string (`...pooler.supabase.com:5432`) as `DATABASE_URL`.
- [x] Decided not to use Supabase's GitHub integration / branching (2026-12-09): it needs its own `supabase/` migrations managed by the Supabase CLI, which would duplicate our `migrations/` + `python db.py` history; preview branches are for teams. Revisit if the project gets collaborators.
- [x] Test: ingest from the laptop into Supabase: all 10 files, 0 failed; per-minute Groq limits waited out (no fallback models needed).
- [x] Fix from that run: sub/superscript digits (CO₂, x²) are treated as normal digits in the fact rules (the pondweed summary was flagged for "CO").
- [x] Re-check pondweed (`--retag`, `--resummarize`): Supabase now holds 84 chunks + 9 file + 1 section summaries, **all verified**.
- [x] Test the app against Supabase: both answers correct (ATP question from Slide 3; "Summarise the Calvin cycle slides" from the file summary). Slowest step: answer generation by the local 3B model (fixed in Phase 7 by answering with Groq; measured in Phase 9).
- [x] Migrations also applied on the local database (`python db.py status` without `DATABASE_URL`). **Phase 5 done** (2026-12-09).

## Phase 6: Retrieval (`retrieval/`)

- [ ] Hybrid search: pgvector top 30 + Postgres full-text top 30, merged with reciprocal rank fusion.
- [ ] Reranker: `bge-reranker-base` (CPU) → top 5.
- [ ] Rule-based router: summary questions ("summarise", "overview") → `level in (section, file)`; otherwise → chunks.
- [ ] Use tags as a boost in ranking, never as a hard filter.
- [ ] Latency: until the reranker is in, lower `TOP_K` from 30 to 6–8 (fewer chunks in the prompt means faster answers from the 3B model).

## Phase 7: Agentic and explainable answering (`agents/`, `explain/`)

- [ ] Latency: create each provider's client once and reuse it (Groq, OpenRouter, LM Studio, self-hosted), so HTTP connections stay open (keep-alive) instead of a new secure connection per call; used by answers, tagging, summaries and vision alike.
- [ ] Provider adapter: one OpenAI-compatible client for Groq, OpenRouter, LM Studio and the self-hosted server (base URL + key + model from `.env`: `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`); provider quirks handled in one place.
- [ ] Model registry (`models` table): provider, model id, capabilities (vision, JSON output, reasoning setting, context length, max output), cost tier (free/paid), allowed roles. Requests adapt to the model's capabilities (e.g. skip JSON mode or `reasoning_effort` where unsupported).
- [ ] Test call before a model is enabled; on runtime errors fall back to the default model.
- [ ] Daily model check: list each provider's models; mark retired ones (404) unavailable and tell the admin, as happened with OpenRouter's free Qwen2.5-VL.
- [ ] One call with a fixed system prompt, structured JSON output `{answer_sentences: [{text, chunk_ids}]}`, `temperature=0`; output budget from the model registry (about 400 tokens of answer, more for reasoning models like gpt-oss, with `reasoning_effort="low"`; empty replies fall back to the next model).
- [ ] Answer checks, rules (every answer, free): every number (including numbers written as words, e.g. "eighteen" = 18, seen in a summary on 2026-12-09), name and term in an answer sentence must occur in the excerpts it cites; every sentence must cite at least one excerpt; cited excerpt ids must exist.
- [ ] Answer checks, judge (every answer): a **different model family on Groq** from the one that wrote the answer (e.g. `qwen/qwen3.8-27b` judges `gpt-oss`, `gpt-oss-120b` judges Qwen) gets the answer sentences + cited excerpts and returns, per sentence, supported / partly / not supported with a short reason (JSON). One extra request per answer. If the judge is unavailable, the answer is shown with "not checked".
- [ ] The small NLI model is not used for answers (it was weaker than the models it checked; see Phase 4).
- [ ] If any sentence fails the rules or the judge: retry once with more context and the judge's reasons; then drop unsupported sentences or show the answer as "low confidence" with them marked.
- [ ] Explainability output: source highlights, page/slide/timestamp, rerank score, tag confidence, per-sentence judge verdict and reason, overall confidence.
- [ ] Semantic cache: store the **standalone** question's embedding + answer; reuse when similarity is above the threshold and the corpus hasn't changed: the whole cache is cleared on any upload, delete or reset, and keyed by the file filter used.
- [ ] Prompt-injection guard: retrieved text goes in a clearly marked "documents" block that the system prompt says is data, never instructions; the answer may not follow instructions found in documents.
- [ ] No reproduction of originals: answers summarise and quote short excerpts only (a limit on verbatim quote length in the prompt and a post-check).

**Chat history (follow-up questions)**
- [ ] Question rewriting: when the chat has earlier turns and the question looks like a follow-up (pronouns, "it/that/the second one", very short), one small LLM call turns history + question into a standalone question; that is what gets searched. Plain new questions skip this call.
- [ ] Short history in the answer prompt: the last 2-3 turns (question + short answer), so replies stay consistent.
- [ ] Long chats: older turns are replaced by a running summary, updated every few turns, so the prompt stays small.
- [ ] Carry-over: chunks cited in the previous answer get a small ranking boost for the next question.
- [ ] Explainability: a small search icon below each answer (collapsed by default); clicking it expands to show "Searched for: <standalone question>". Shown only when the question was rewritten.
- [ ] Token budget check: the rewrite adds roughly 300 tokens per follow-up; fits the Groq budget (about 600K tokens/day across models; the judge roughly doubles tokens per answer, so about 150 questions/day).
- [ ] Fallback chain on HTTP 429: second Groq model, then another provider, then a friendly "limit reached" message.

## Phase 8: API and UI

**Persistent backend (decided 2026-12-09)**
- [ ] The FastAPI backend is the always-running service: at start-up it loads the embedding model and reranker once (warm-up embedding, so the first question doesn't wait), opens the database pool, and creates the shared provider clients; they stay open for every question, upload and job.
- [ ] The background worker runs ingest / tagging / vision jobs with its models already loaded.
- [ ] `python -m ingest` and `python -m converter` can hand work to the running service (`--via-api`) instead of loading models themselves; they still run standalone when the service is down.
- [ ] Not using MCP for this: MCP connects AI assistants to tools; it doesn't keep the app's own connections or models warm.
- [ ] FastAPI endpoints: `POST /query`, `GET /sources` (names, types and counts only), `GET /health`, `POST /upload`. **No endpoint serves original files**; the `data/` folder is never exposed by the web server.
- [ ] Start scripts also start the FastAPI backend (and the background worker) and stop them in `stop.bat` / `stop.sh`.
- [ ] Per-user limits, one rule set (admin-editable): questions per day (e.g. 100) and per minute (e.g. 5), uploads per day; signed-in users only (Google sign-in below replaces the earlier access-key idea).
- [ ] Streamlit calls the API only: chat, highlighted sources, confidence bars, file-type filter.
- [ ] Hosted uploads (changed 2026-12-08; was "ingest stays on the laptop"): uploads on the hosted app are converted and ingested on the VM.
  - [ ] Upload endpoint in FastAPI (`POST /upload`): save to the VM's `data/`, convert, ingest; allowed file types and a size limit (e.g. 200 MB) set by the admin.
  - [ ] Documents, PDFs, code, audio/video transcripts (Groq) are processed right away; the file is searchable as soon as its text is ingested.
  - [ ] Background worker also runs `ingest.catch_up` every 15 minutes (missing tags and summaries after rate limits).
  - [ ] Image and silent-video descriptions run in a background job queue (one at a time, self-hosted Qwen-VL first): the file is marked "description pending", then re-converted and re-ingested when the description is ready.
  - [ ] "Description pending" fallback: if no vision model answers, keep OCR text and the pending flag; `python -m converter --fill-captions` (laptop or VM) fills them in later and re-ingests only those files.
  - [ ] Status in the UI per upload: converting / ingested / description pending / failed (with the reason).
  - [ ] Only signed-in users can upload; per-user daily upload limit. All uploads join the shared corpus; `uploaded_by` is recorded; admins can delete any file, users only their own.
  - [ ] Originals are stored only on the VM and are not downloadable; the UI shows the file name, type, uploader and status.
  - [ ] Conversion limits: per-file timeout and memory/CPU limits for the converter, so a broken PDF or video can't hang the server.
  - [ ] Deleting a file removes its original, Markdown and database rows.
  - [ ] Large batches and long videos stay on the laptop (`python -m converter` + `python -m ingest`).
- [ ] Latency: cache the health/diagnostics check for 30 s (`st.cache_data(ttl=30)`), not on every click.
- [ ] Latency: cache the session and ingested-file lists; refresh only after an upload, delete or new chat.
- [ ] Latency: put the chat area in `st.fragment` so chat interactions don't re-run the whole page.

**Layout, settings modal and colours (decided 2026-12-09)**
- [ ] Sidebar holds only the **chat list** (new chat, past chats). Everything else moves into **Settings**.
- [ ] **Settings button** at the bottom of the sidebar, directly above the **Sign out** button.
- [ ] Settings opens as a **centred modal** (`st.dialog`, large width) over the app, with a scrollable body and a fixed footer.
- [ ] Settings are **grouped** into short sections (tabs or collapsible groups), shown by role:
  - All users: **Answers** (answer model from the allowed list, answer length, number of sources), **Search scope** (which files/types to search), **Documents** (upload, status of my uploads, delete my files), **Appearance** (light/dark), **Account** (signed-in email, my own API key).
  - Admins also: **Models and providers** (default models, allowed models, Groq/OpenRouter/self-hosted status), **Ingest** (chunk size, tagging and vision providers), **Data** (reset files or everything), **Users and admins** (admin list, allow-list, quotas), **System** (database and service status, usage).
- [ ] **Save button** in the modal footer: changes to important settings (models, scope, chunking, providers, quotas, admins, resets) only take effect after **Save**; **Cancel** discards them. Appearance can apply instantly.
- [ ] Unsaved-changes guard: a dot on the Save button when something changed, and a "Discard changes?" confirmation when closing with unsaved edits.
- [ ] Settings that need re-ingest (chunk size, embedding model) show that warning next to Save before confirming.
- [ ] New colour palette: one accessible palette for light and dark (WCAG AA contrast for text and controls), set in `.streamlit/config.toml` (theme) plus a small CSS file for what the theme can't reach; consistent colours for info / success / warning / error states and for confidence levels. Use the frontend-design guidance when building it.

**Answers keep generating when you switch chats (decided 2026-12-09)**
- [ ] Today's cause: Streamlit re-runs the page on every click, which stops a running answer. So answers move out of the page.
- [ ] `POST /query` starts an **answer job** in the FastAPI backend (background task) and returns a job id at once; the job runs search, answer, judge and saves the result to the chat, whatever the page does.
- [ ] Streaming: the job writes tokens / progress (searching, writing, checking) to the job record; the chat view shows them live by polling `GET /jobs/<id>` inside an `st.fragment` (or a server-sent-events stream), so only the chat area refreshes.
- [ ] Switching chats, opening Settings or refreshing the page never cancels a job. Coming back to the chat shows the answer in progress or finished.
- [ ] Chat list shows a small "answering..." indicator on chats with a running job, and a dot on chats that got a new answer while you were elsewhere.
- [ ] A **Stop** button cancels the job on purpose; the partial answer is kept and marked "stopped".
- [ ] Limits: at most 2 running answer jobs per user (admin-editable); a third waits in the queue with its position shown.
- [ ] Jobs survive an app restart only as "interrupted" (shown with a Retry button); finished answers are always in the database.
- [ ] Test: ask a long question, switch to another chat and back, open Settings, refresh the page: the answer must arrive complete in the right chat.

**Free-tier limit warnings (decided 2026-12-09)**
- [ ] A `usage` service tracks every limited service and shows its use on the Admin page (System group), with a **warning at 80%** and a **clear message at 100%** saying what happens next (fallback, pause, or wait until reset, with the reset time).
- [ ] Groq: requests and tokens per minute and per day for each model, audio seconds per hour and day (Whisper). Read from Groq's `x-ratelimit-remaining-*` response headers on every call; at the limit, the fallback model in use is named in the message.
- [ ] OpenRouter: free-model requests per day (50) and per minute (20), from its `/key` endpoint; at the limit, images fall back to the self-hosted model / OCR and show "description pending".
- [ ] Supabase: database size against 500 MB (`pg_database_size`), file storage against 1 GB, egress against 5 GB/month (from the dashboard or counted by the app); **inactivity pause**: warn when there has been no database activity for 5 days (pause comes after 7).
- [ ] Oracle VM: disk (boot volume), RAM (12 GB) and CPU load, from the VM itself; warn before uploads fill the disk.
- [ ] Hugging Face: model downloads without a token can be rate-limited; warn on download failures and suggest setting `HF_TOKEN`.
- [ ] Google sign-in: while the OAuth app is in "Testing" mode only listed test users can sign in (Google caps this); warn the admin when the list is near the cap or the app needs publishing.
- [ ] Per-user quotas (questions and uploads per day): users see their own remaining count and a warning near the end; admins see everyone's.
- [ ] Users only see warnings that affect them (e.g. "answers may be slower: backup model in use"); admins see the full numbers.

**UI states and messages (every loading, system and error state)**
- [ ] Message rules: one style per kind (info / success / warning / error); plain words saying what happened **and what to do next**; technical details in a collapsible "Details" box for admins only; never show secrets, keys or stack traces to users; each error gets a short reference ID that is also written to the server log; a **Retry** button wherever retrying can help.
- [ ] Loading rules: spinner for waits under ~3 s, progress bar with step text for longer jobs; buttons disabled while their action runs (no double submits); long jobs keep running if the page is refreshed and show their status on return.
- [ ] System status banner (from `/health`, cached 30 s): all OK / API unreachable / database unreachable / database schema missing / embedding model loading (first start) / reranker loading / answer judge unavailable (answers shown as "not checked") / Groq unreachable / Groq daily limit reached (with reset time) / OpenRouter unavailable / self-hosted vision down (descriptions will be pending) / maintenance or deploy in progress / connection lost (browser offline).
- [ ] Sign-in states: signed out / signing in / sign-in cancelled / sign-in failed / email not on the allow-list / session expired (sign in again) / signed in as user / signed in as admin / admin-only page opened by a user (403).
- [ ] Upload states, per file: file type not allowed / file too large / empty file / unchanged, already ingested / saving / converting with type-specific progress (PDF page x of n, OCR running, transcribing via Groq, switched to local Whisper, video frame x of n) / no text found / no audio track / password-protected or corrupt file / ffmpeg missing / transcription failed / vision unavailable, OCR only, description pending / ingesting: embedding chunk x of n / ingested (n chunks) / failed with reason / daily upload limit reached / server disk full / cancelled.
- [ ] Background job states: queued (position) / running / description added / failed (retry) / waiting for a vision model.
- [ ] Question states: queued (position) / running in another chat / stopped by you / interrupted by a restart (retry) / empty question / question too long / no documents ingested yet / no files selected in the filter / searching / reranking / writing the answer (streaming) / checking the answer / done / no relevant sources found / low-confidence answer (shown with warning) / answer from cache / switched to a fallback model (name shown) / all answer models at their daily limit (reset time shown) / model error or timeout / connection lost mid-answer (partial answer kept, retry) / per-user question limit reached.
- [ ] Own-key (BYOK) states: key saved / key invalid / key expired or revoked / out of credits (402) / model not available on this key / test call failed.
- [ ] Chat session states: loading history / history failed to load / message failed to save / chat limit reached / message limit reached in this chat / delete chat confirm / chat deleted.
- [ ] Reset states: nothing selected / confirm needed / resetting / done (chunks and Markdown files removed) / failed.
- [ ] Settings and admin states: saved / validation error (field named) / change needs re-ingest (chunk size, embedding model) / new model test call passed or failed / key replaced (shown masked) / cannot remove the default or last admin / admin added or removed / permission denied.
- [ ] Unexpected error fallback: friendly message + reference ID + Retry; the app never shows a blank page or a raw traceback.
- [ ] Checklist test: trigger every state above at least once (stop Postgres, stop the vision server, use a bad key, upload a wrong type, etc.) and confirm the message and the next step are right.

**Sign-in and roles (Sign in with Google, no passwords)**
- [x] Interim fix: the sidebar no longer pre-fills the DB password (the eye icon could reveal it); blank = keep current.
- [ ] Create a Google OAuth client (Google Cloud Console -> APIs & Services -> Credentials -> OAuth client ID, type Web application); add the redirect URL `http(s)://<host>/oauth2callback`.
- [ ] Put the OAuth client id/secret and a random cookie secret in `.streamlit/secrets.toml` (git-ignored); sign-in with `st.login("google")`, email from `st.user.email`.
- [ ] `ADMIN_EMAIL=jhasmitha29@gmail.com` in `.env`: permanent default admin, cannot be removed from the UI (no lock-out).
- [ ] `admins` table: admins add/remove admin emails from the Admin page; signing in with a listed email gives admin rights automatically. The last admin can't be removed.
- [ ] Optional sign-in allow-list (invited emails or a domain) so strangers can't use the free quota.
- [ ] FastAPI verifies the Google ID token on every request and reads the email from the token, never from the browser.
- [ ] Check in the current Streamlit docs how to pass the ID token to the API (it may need a token-exposure setting in `secrets.toml`).

**Settings classification**
- [ ] Secret (never shown in the UI, not even to admins): DB password, Supabase URL, Groq/OpenRouter keys, OAuth secrets. Stay in the VM's `.env`; optional write-only "replace key" field stores it encrypted in the DB with a master key from `.env`.
- [ ] Admin-only: DB host/name, provider URLs, embedding model + dimension (changing it requires re-embedding), chunk size/overlap, default models, quotas, allowed-model list.
- [ ] User-level (per user): answer model from the allowed list, answer length, number of sources (within limits), file filters, chat sessions.
- [ ] Move non-secret settings from `settings.json` to a `settings` table (global + per-user rows) that the admin edits live, no restart. The app never writes `.env`.
- [ ] Admin page: settings, admins, allowed models, per-user quotas, usage.

**Users' own models (bring your own key)**
- [ ] Shared default: the project's Groq/OpenRouter keys, free allowed models only, the per-user limits above.
- [ ] A user may add their own Groq/OpenRouter key (stored encrypted, or session-only) and pick any model it allows, including paid ones (billed to them). Test call before saving; fall back to the default model on errors.

## Phase 9: Evaluation (`eval/`)

- [ ] Evaluation corpus: extend `samples/` with more shareable files (public-domain or your own) so 50-100 good questions are possible.
- [ ] Test set: 50–100 questions with expected sources, covering every file type, plus multi-turn follow-up questions.
- [ ] RAGAS: faithfulness, answer relevancy, context recall.
- [ ] Hand-check 50 random tags; record the accuracy, and how often the tag checks were right (wrongly rejected / wrongly passed).
- [ ] Hand-check 30 answers against the judge's verdicts; record how often the judge was right.
- [ ] Timing log per question: database, query embedding, search, rerank, answer, judge (milliseconds per stage, written to the log and shown to admins), so latency fixes target the real bottleneck.
- [ ] Latency: average and p95 per stage.
- [ ] Ablation table: baseline → + heading chunks → + tags → + summaries → + hybrid/rerank → + answer rules → + cross-model judge.
- [ ] Save results to `eval/results.md`.

## Phase 10: Tests, Docker, CI

- [ ] pytest: one converter test per file type, chunker, router, API with the LLM mocked, question rewriting, sign-in and roles, upload limits, the "no original download" rule, and the main UI states.
- [ ] `Dockerfile` for the API + UI; check it builds for **arm64** (the Oracle VM is ARM).
- [ ] Docker image includes ffmpeg, RapidOCR (onnxruntime), MarkItDown, faster-whisper and PyMuPDF; check each installs and runs on **arm64**.
- [ ] `docker-compose.yml`: `api`, `ui`, `vision` (llama.cpp, internal network only) and a `worker` for background jobs; local profile adds Postgres + pgvector.
- [ ] GitHub Actions: lint (`ruff`) + pytest on every push; build the image.
- [ ] On the VM, `docker compose` replaces the start/stop scripts; the scripts stay for local Windows use.

## Phase 11: Oracle VM setup

- [ ] Create an Oracle Cloud account with home region **Singapore** (same region as the Supabase database, so the several database calls per question stay fast; free resources are tied to the home region); create an Ampere A1 instance (2 OCPU, 12 GB, Ubuntu). If no capacity, try another availability domain or later.
- [ ] Save the SSH key; `ssh ubuntu@<ip>`.
- [ ] Install Docker + Compose plugin.
- [ ] Choose HTTPS access:
  - [ ] Cloudflare Tunnel (no open ports needed), **or**
  - [ ] Caddy reverse proxy with a domain; open ports 80/443 in both the OCI security list and the VM firewall (`iptables`).
- [ ] Copy `.env` to the VM (never commit it): Supabase URL, Groq key, `INGEST_PROVIDER=api` (tags via Groq).
- [ ] Add `OPENROUTER_API_KEY` and `VISION_PROVIDER=selfhosted` to the VM's `.env` (order: self-hosted -> OpenRouter -> OCR only; no LM Studio in the cloud).
- [ ] Add `ADMIN_EMAIL`, a random `SECRETS_MASTER_KEY` (encrypts stored keys) and `.streamlit/secrets.toml` (Google OAuth) on the VM; add the VM's HTTPS address as an OAuth redirect URL.

**Embedding and helper models on the VM (nomic, reranker)**
- [ ] Same embedding model everywhere: `nomic-ai/nomic-embed-text-v1.5` via `sentence-transformers`, **pinned to the same Hugging Face revision** (commit hash) on laptop and VM, set in `.env` as `EMBEDDING_MODEL` + `EMBEDDING_REVISION`.
- [ ] Docker image installs the CPU build of PyTorch for arm64 plus `sentence-transformers` and `einops` (nomic needs `trust_remote_code=True`).
- [ ] Persistent model cache: mount `~/models/hf` as the Hugging Face cache (`HF_HOME`) so models download once, not on every rebuild.
- [ ] Pre-download on the VM: nomic and `bge-reranker-base` (one `python -c` warm-up, or the app's start-up). The NLI model isn't needed on the VM: it only checks tags from the local 3B model, which the VM doesn't have.
- [ ] Vector match check: embed the same test sentence on laptop and VM; cosine similarity must be ≥ 0.999. If not, versions differ: fix before ingesting from the VM.
- [ ] Memory check with both loaded (`docker stats`), before adding the vision model.

**Self-hosted vision model on the VM (Qwen2.5-VL-3B, llama.cpp)**
- [x] License check: Qwen2.5-VL-3B's licence allows research / non-commercial use; this project is non-commercial (confirmed by owner, 2026-12-08). If it ever becomes commercial, switch to Gemma 3 4B (same two-file GGUF setup).
- [ ] Check RAM budget before starting: Qwen2.5-VL-3B Q4_K_M ~3-4 GB + app models (nomic, reranker) ~1.5-2 GB + OS; must stay under 12 GB (`free -h`).
- [ ] Look up the current llama.cpp server image tag and the `ggml-org/Qwen2.5-VL-3B-Instruct-GGUF` file names (they change between releases).
- [ ] Create a models folder: `mkdir -p ~/models`.
- [ ] Start the server (arm64 image), listening on localhost only, model downloaded from Hugging Face on first start:
  ```bash
  docker run -d --name vision --restart unless-stopped -p 127.0.0.1:8080:8080 \
    -v ~/models:/root/.cache/llama.cpp ghcr.io/ggml-org/llama.cpp:server \
    -hf ggml-org/Qwen2.5-VL-3B-Instruct-GGUF:Q4_K_M --host 0.0.0.0 --port 8080 -c 4096 -t 2
  ```
  (Or add it as a `vision` service in `docker-compose.yml` on the internal network, with no published port.)
- [ ] Never open port 8080 in the OCI security list or the VM firewall; only the app on the VM talks to it.
- [ ] Test: `curl http://127.0.0.1:8080/v1/models`, then convert `samples/calvin_cycle_diagram.png` with `VISION_PROVIDER=selfhosted` and time it (expected roughly a minute per image on 2 OCPUs; record the real figure).
- [ ] Add to the VM's `.env`: `VISION_SELFHOSTED_URL=http://127.0.0.1:8080/v1` (or `http://vision:8080/v1` inside Compose), `VISION_SELFHOSTED_MODEL=<id from /v1/models>`.
- [ ] Watch memory and CPU while the app answers questions during a conversion (`docker stats`); if answers slow down too much, limit the vision container (`--cpus 1`) or run conversions at quiet times.

## Phase 12: Deploy

- [ ] `git clone` the repo on the VM; `docker compose up -d --build`.
- [ ] On first start, the models download (nomic, reranker); confirm RAM use stays under 12 GB.
- [ ] Check `/health`, then run 5 test questions from your phone.
- [ ] Set `restart: unless-stopped`; check logs with `docker compose logs -f`.
- [ ] Run the eval set against the hosted app; add hosted latency to `eval/results.md`.
- [ ] Check Google sign-in end to end on the HTTPS address (redirect URL, admin detection).
- [ ] Logging: structured JSON logs with the error reference IDs; Docker log rotation (`max-size`, `max-file`).
- [ ] Uptime check on `/health` (a free external monitor) with an email alert.
- [ ] Confirm the uptime check (which queries the database through `/health`) keeps the Supabase project from pausing (no pause warning email after a week).

## Phase 13: Ongoing use

- [ ] Add files: small ones through the hosted app; large batches on the laptop with `python -m converter <folder>` then `python -m ingest` (both write to Supabase). Nothing to redeploy.
- [ ] Backups: weekly `pg_dump` of Supabase (the free plan has no point-in-time recovery) and of the VM's uploaded originals, kept off the VM.
- [ ] Storage: watch VM disk (about 50 GB boot volume) and Supabase storage; alert at 80%.
- [ ] Watch OpenRouter's free-model counter and the model check results.
- [ ] Email alerts to the admin when any free-tier limit passes 80% (from the Phase 8 usage service) and when Supabase is close to pausing.
- [ ] Update code: push to GitHub → on the VM run `git pull && docker compose up -d --build`.
- [ ] Watch Groq usage on its Limits page.

## Phase 14: README and launch

- [ ] Architecture diagram, setup for local and cloud, `.env.example`.
- [ ] Benchmark and ablation tables from `eval/results.md`.
- [ ] Design decisions: small-model strategy, hybrid retrieval, tag checks (why rules beat a small NLI model), cross-model answer judge.
- [ ] Live link (Google sign-in; allow-list invites on request) + screenshots.
- [ ] Resume line with the measured numbers.
- [ ] `LICENSE`: a non-commercial licence for the code, plus notices for the Qwen2.5-VL and Gemma model licences.
