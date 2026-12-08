"""One converter per file type. Each returns (markdown_body, extra_metadata).

Heavy libraries are imported inside the functions, so a document batch never loads Whisper or OCR.
"""
import ast
import base64
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

from dotenv import load_dotenv

load_dotenv()

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
GROQ_WHISPER_MODEL = os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo")
WHISPER_LOCAL_MODEL = os.getenv("WHISPER_LOCAL_MODEL", "small")
VISION_MODEL = os.getenv("VISION_MODEL", "")  # LM Studio id of the vision model; empty = skip LM Studio
# Which vision source goes first: local = LM Studio (laptop), selfhosted = own llama.cpp server (VM),
# api = OpenRouter free models. The others follow as fallbacks, then OCR only.
VISION_PROVIDER = os.getenv("VISION_PROVIDER", "local")
VISION_SELFHOSTED_URL = os.getenv("VISION_SELFHOSTED_URL", "")      # e.g. http://127.0.0.1:8080/v1
VISION_SELFHOSTED_MODEL = os.getenv("VISION_SELFHOSTED_MODEL", "")  # empty = first model the server lists
VISION_SELFHOSTED_KEY = os.getenv("VISION_SELFHOSTED_KEY", "none")  # only if the server was started with --api-key
VISION_TIMEOUT_SECONDS = int(os.getenv("VISION_TIMEOUT_SECONDS", "300"))  # CPU-only servers are slow
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
# Preferred models, tried first; every other free vision model OpenRouter offers right now is tried after them
OPENROUTER_VISION_MODELS = [m.strip() for m in os.getenv(
    "OPENROUTER_VISION_MODEL", "google/gemma-4-26b-a4b-it:free,google/gemma-4-31b-it:free").split(",") if m.strip()]
OPENROUTER_DISCOVERY = os.getenv("OPENROUTER_VISION_DISCOVERY", "1") != "0"
MAX_MODELS_PER_IMAGE = int(os.getenv("VISION_MAX_MODELS_PER_IMAGE", "15"))  # failed (429) calls did not use quota in testing
BUSY_RETRY_SECONDS = int(os.getenv("VISION_BUSY_RETRY_SECONDS", "15"))  # wait once when a free model is busy
AUDIO_CHUNK_SECONDS = 1200  # 20-minute mp3 pieces stay far below Groq's upload size limit
TRANSCRIPT_BLOCK_SECONDS = 60  # one Markdown heading (with timestamps) per ~minute of speech
VIDEO_FRAMES = os.getenv("VIDEO_FRAMES", "auto")  # auto = describe frames only for silent videos; always; never
MAX_VIDEO_FRAMES = int(os.getenv("MAX_VIDEO_FRAMES", "20"))


def _warn(msg):
    print(f"  warning: {msg}", file=sys.stderr)


# ---------- text ----------

def convert_text(path, **_):
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read(), {}


# ---------- OCR (shared by PDF and images) ----------

_ocr_engine = None


def _ocr(image_bytes):
    global _ocr_engine
    if _ocr_engine is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr_engine = RapidOCR()
    result, _ = _ocr_engine(image_bytes)
    return clean_ocr(line[1] for line in (result or []))


_JUNK_TOKEN = re.compile(r"^(?:(?=.*\d)[0-9a-fA-F|:_\-]{16,}"   # long hashes, IDs, tokens
                         r"|(?=.*\d)(?=.*[a-f])[0-9a-f]{4,15})$")  # short hex fragments (c14f)


_HEX_RUN = re.compile(r"(?=[0-9a-fA-F]*\d)[0-9a-fA-F]{12,}")


def clean_ocr(lines):
    """Drop OCR clutter from screenshots: hash-like strings, stray symbols, repeated lines."""
    kept, previous = [], None
    for line in lines:
        words = []
        for w in line.split():
            w = _HEX_RUN.sub("", w)            # hash glued to text: 2|2c81...b3mukesh@x.com
            w = re.sub(r"^\d\|", "", w).strip("|.")  # leftover "2|" prefixes and ".." tails
            if w and not _JUNK_TOKEN.match(w):
                words.append(w)
        line = " ".join(words).strip()
        if sum(ch.isalnum() for ch in line) < 3:  # single letters, icons read as text
            continue
        if line == previous:
            continue
        kept.append(line)
        previous = line
    return "\n".join(kept)


# ---------- PDF ----------

def convert_pdf(path, **_):
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    parts, ocr_pages = [], 0
    with fitz.open(path) as doc:
        for number, page in enumerate(doc, start=1):
            text = page.get_text("text").strip()
            if not text:  # scanned page: render at 2x and OCR it
                pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
                text = _ocr(pix.tobytes("png")).strip()
                ocr_pages += 1
            parts.append(f"## Page {number}\n\n{text}")
        pages = len(doc)
    return "\n\n".join(parts), {"pages": pages, "ocr_pages": ocr_pages}


# ---------- DOCX / PPTX / XLSX / HTML / CSV ----------

def convert_office(path, **_):
    from markitdown import MarkItDown
    result = MarkItDown().convert(path)
    text = getattr(result, "markdown", None) or result.text_content
    # Slides become headings, so each slide is its own chunk with its number
    text = re.sub(r"^# ", "### ", text, flags=re.MULTILINE)  # keep the file name as the only H1
    text, slides = re.subn(r"<!--\s*Slide number:\s*(\d+)\s*-->", r"## Slide \1", text)
    extra = {"slides": slides} if slides else {}
    return text, extra


# ---------- images ----------

_CAPTION_PROMPT = ("Describe this image in 2-4 sentences for a search index. "
                   "If it is a chart or diagram, say what it shows and name its labels.")
_disabled_vision = set()  # providers that failed with a quota/connection error during this run


_discovered = None


def _openrouter_models():
    """Preferred models, then all free image-input models OpenRouter lists right now (fetched once per run)."""
    global _discovered
    if _discovered is None:
        _discovered = []
        if OPENROUTER_DISCOVERY:
            try:
                import json
                import urllib.request
                with urllib.request.urlopen(f"{OPENROUTER_BASE_URL}/models", timeout=20) as r:
                    data = json.load(r)["data"]
                found = [m["id"] for m in data if m["id"].endswith(":free")
                         and "image" in m.get("architecture", {}).get("input_modalities", [])
                         and "text" in m.get("architecture", {}).get("output_modalities", ["text"])]
                # Reasoning models think before answering: slower, so they go last
                _discovered = sorted(found, key=lambda m: bool(re.search(r"reason|think", m)))
            except Exception as e:  # noqa: BLE001 - discovery is optional
                _warn(f"could not fetch OpenRouter model list ({type(e).__name__}); using preferred models only")
    return OPENROUTER_VISION_MODELS + [m for m in _discovered if m not in OPENROUTER_VISION_MODELS]


_selfhosted_model = None


def _selfhosted():
    """The own llama.cpp (or any OpenAI-compatible) vision server, if configured."""
    global _selfhosted_model
    if not VISION_SELFHOSTED_URL or "selfhosted" in _disabled_vision:
        return []
    if _selfhosted_model is None:
        _selfhosted_model = VISION_SELFHOSTED_MODEL
        if not _selfhosted_model:  # ask the server which model it has loaded
            try:
                from openai import OpenAI
                client = OpenAI(base_url=VISION_SELFHOSTED_URL, api_key=VISION_SELFHOSTED_KEY, max_retries=0, timeout=10)
                _selfhosted_model = client.models.list().data[0].id
            except Exception as e:  # noqa: BLE001 - server down: skip it for this run
                _disabled_vision.add("selfhosted")
                _warn(f"self-hosted vision server unavailable ({type(e).__name__}); trying the next option")
                return []
    return [("selfhosted", VISION_SELFHOSTED_URL, VISION_SELFHOSTED_KEY, _selfhosted_model)]


def _vision_providers():
    """Ordered (name, base_url, api_key, model) to try, depending on VISION_PROVIDER."""
    import config
    local = [("lmstudio", config.LM_STUDIO_BASE_URL, "lm-studio", VISION_MODEL)] if VISION_MODEL else []
    key = os.getenv("OPENROUTER_API_KEY")
    online = [("openrouter", OPENROUTER_BASE_URL, key, m) for m in _openrouter_models()] if key else []
    own = _selfhosted()
    order = {
        "selfhosted": own + online + local,
        "api": online + own + local,
    }.get(VISION_PROVIDER, local + own + online)
    return [p for p in order if p[0] not in _disabled_vision and p[3] not in _disabled_vision]


def _error_detail(e):
    """OpenRouter hides the provider's real reason in body.error.metadata.raw: show it."""
    body = getattr(e, "body", None) or {}
    err = body.get("error", body) if isinstance(body, dict) else {}
    raw = (err.get("metadata") or {}).get("raw") if isinstance(err, dict) else None
    return f"{e} | {raw}" if raw else str(e)


def _promote(name, model):
    """Put the model that just worked first, so the next image/frame uses it straight away."""
    global OPENROUTER_VISION_MODELS
    if name == "openrouter" and OPENROUTER_VISION_MODELS[:1] != [model]:
        OPENROUTER_VISION_MODELS = [model] + [m for m in OPENROUTER_VISION_MODELS if m != model]


def _caption(image_bytes, path):
    """Return (description, model) or (None, None). Falls back provider by provider, then to OCR only."""
    from openai import OpenAI, APIConnectionError, NotFoundError, RateLimitError
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    mime = "jpeg" if ext in ("jpg", "jpeg") else ext
    url = f"data:image/{mime};base64,{base64.b64encode(image_bytes).decode()}"
    attempts = 0
    for name, base_url, key, model in _vision_providers():
        if name in _disabled_vision or model in _disabled_vision:  # disabled earlier in this loop
            continue
        if name == "openrouter":  # only online attempts count: they use the daily free quota
            if attempts >= MAX_MODELS_PER_IMAGE:
                _warn(f"tried {attempts} online models for {os.path.basename(path)}; using OCR only")
                break
            attempts += 1
        try:
            client = OpenAI(base_url=base_url, api_key=key, max_retries=0, timeout=VISION_TIMEOUT_SECONDS)  # retries below
            # Reasoning models spend tokens "thinking" first: give them room, and ask for low effort
            reasoning = bool(re.search(r"reason|think|nemotron", model))
            request = dict(model=model, temperature=0, max_tokens=1500 if reasoning else 300,
                           messages=[{"role": "user", "content": [
                {"type": "text", "text": _CAPTION_PROMPT},
                {"type": "image_url", "image_url": {"url": url}},
            ]}])
            if reasoning and name == "openrouter":
                request["extra_body"] = {"reasoning": {"effort": "low", "exclude": True}}
            try:
                reply = client.chat.completions.create(**request)
            except RateLimitError as busy:
                if "per-day" in str(busy) or "per day" in str(busy).lower() or not BUSY_RETRY_SECONDS:
                    raise
                time.sleep(BUSY_RETRY_SECONDS)  # upstream limits on free models usually clear quickly
                reply = client.chat.completions.create(**request)
            text = (reply.choices[0].message.content or "").strip()
            if text:
                _promote(name, model)
                print(f"  described by {name}: {model}", file=sys.stderr)
                return text, model
            _disabled_vision.add(model)  # answered with no text (e.g. ran out of tokens while reasoning)
            _warn(f"{name} model '{model}' returned an empty description; trying the next option")
        except RateLimitError as e:
            detail = _error_detail(e)
            if "per-day" in detail or "per day" in detail.lower():
                _disabled_vision.add(name)  # account's daily free quota used up: stop using this provider
                _warn(f"{name} daily limit reached; trying the next option")
            else:
                _disabled_vision.add(model)  # this model is busy upstream: try the next model
                _warn(f"{name} model '{model}' rate-limited ({detail[:160]}); trying the next option")
        except APIConnectionError as e:
            _disabled_vision.add(name)  # LM Studio not running / no network: stop trying it this run
            _warn(f"{name} vision unavailable ({type(e).__name__}); trying the next option")
        except NotFoundError:
            _disabled_vision.add(model)  # model retired or renamed: skip it for the rest of the run
            _warn(f"{name} model '{model}' not found; trying the next option")
        except Exception as e:  # noqa: BLE001 - one bad image must not stop the batch
            _warn(f"{name} could not describe {os.path.basename(path)} ({type(e).__name__}: {e})")
    return None, None


def convert_image(path, **_):
    with open(path, "rb") as f:
        data = f.read()
    text = _ocr(data).strip()
    caption, model = _caption(data, path)
    parts = []
    if caption:
        parts.append(f"## Description\n\n{caption}")
    parts.append("## Text in image (OCR)\n\n" + (text or "_No text found._"))
    return "\n\n".join(parts), {"caption_model": model}


# ---------- audio / video ----------

def _ffmpeg():
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg not found on PATH. Install it (winget install Gyan.FFmpeg) and reopen the terminal.")
    return exe


def _probe(path, entries, streams=None):
    exe = shutil.which("ffprobe")
    if not exe:
        return None
    cmd = [exe, "-v", "error"] + (["-select_streams", streams] if streams else []) + \
          ["-show_entries", entries, "-of", "csv=p=0", path]
    return subprocess.run(cmd, capture_output=True, text=True).stdout.strip()


def _has_audio(path):
    out = _probe(path, "stream=index", streams="a")
    return True if out is None else bool(out)  # without ffprobe, try anyway


def _duration(path):
    try:
        return float(_probe(path, "format=duration") or 0)
    except ValueError:
        return 0.0


def _audio_chunks(path, tmpdir):
    """Extract mono 16 kHz speech audio as 20-minute mp3 pieces (works for audio and video files)."""
    pattern = os.path.join(tmpdir, "part%03d.mp3")
    subprocess.run(
        [_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", path, "-vn",
         "-ac", "1", "-ar", "16000", "-b:a", "32k",
         "-f", "segment", "-segment_time", str(AUDIO_CHUNK_SECONDS), pattern],
        check=True,
    )
    chunks = sorted(glob.glob(os.path.join(tmpdir, "part*.mp3")))
    if not chunks:
        raise RuntimeError("no audio track found")
    return chunks


def _field(obj, key):
    return obj[key] if isinstance(obj, dict) else getattr(obj, key)


def _transcribe_groq(chunks):
    from openai import OpenAI
    key = os.getenv("GROQ_API_KEY")
    if not key:
        raise RuntimeError("GROQ_API_KEY is not set in .env")
    client = OpenAI(base_url=GROQ_BASE_URL, api_key=key, max_retries=2)
    segments = []
    for i, chunk in enumerate(chunks):
        offset = i * AUDIO_CHUNK_SECONDS
        with open(chunk, "rb") as f:
            reply = client.audio.transcriptions.create(
                file=f, model=GROQ_WHISPER_MODEL, response_format="verbose_json", temperature=0)
        items = getattr(reply, "segments", None) or []
        if not items and getattr(reply, "text", "").strip():
            segments.append((offset, offset + AUDIO_CHUNK_SECONDS, reply.text))
        for s in items:
            segments.append((offset + _field(s, "start"), offset + _field(s, "end"), _field(s, "text")))
    return segments, f"groq:{GROQ_WHISPER_MODEL}"


_whisper = None


def _transcribe_local(chunks):
    global _whisper
    if _whisper is None:
        from faster_whisper import WhisperModel
        _whisper = WhisperModel(WHISPER_LOCAL_MODEL, device="cpu", compute_type="int8")
    segments = []
    for i, chunk in enumerate(chunks):
        offset = i * AUDIO_CHUNK_SECONDS
        items, _ = _whisper.transcribe(chunk, vad_filter=True)
        segments.extend((offset + s.start, offset + s.end, s.text) for s in items)
    return segments, f"local:faster-whisper-{WHISPER_LOCAL_MODEL}"


def _timestamp(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def _format_transcript(segments):
    blocks, words, start = [], [], None
    for seg_start, seg_end, text in segments:
        if start is None:
            start = seg_start
        words.append(text.strip())
        if seg_end - start >= TRANSCRIPT_BLOCK_SECONDS:
            blocks.append((start, seg_end, " ".join(words)))
            words, start = [], None
    if words:
        blocks.append((start, segments[-1][1], " ".join(words)))
    return "\n\n".join(f"## [{_timestamp(a)} - {_timestamp(b)}]\n\n{t}" for a, b, t in blocks)


def convert_audio(path, provider="api", **_):
    if not _has_audio(path):
        return "_No audio track._", {"duration_seconds": round(_duration(path)), "audio": False}
    tmpdir = tempfile.mkdtemp(prefix="rag_audio_")
    try:
        chunks = _audio_chunks(path, tmpdir)
        if provider == "api":
            try:
                segments, engine = _transcribe_groq(chunks)
            except Exception as e:  # noqa: BLE001 - rate limit, no key, network: fall back to local
                _warn(f"Groq transcription failed ({type(e).__name__}: {e}); using local Whisper")
                segments, engine = _transcribe_local(chunks)
        else:
            segments, engine = _transcribe_local(chunks)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    if not segments:
        return "_No speech found._", {"duration_seconds": 0, "transcribed_with": engine}
    body = _format_transcript(segments)
    return body, {"duration_seconds": round(segments[-1][1]), "transcribed_with": engine}


def _describe_frames(path, duration):
    """Grab evenly spaced frames and describe each (vision model + OCR), for videos with no speech."""
    if duration <= 0:
        return "", 0
    step = max(10.0, duration / MAX_VIDEO_FRAMES)
    times = [t for t in (step / 2 + i * step for i in range(MAX_VIDEO_FRAMES)) if t < duration]
    tmpdir = tempfile.mkdtemp(prefix="rag_frames_")
    sections, models = [], set()
    try:
        for t in times:
            frame = os.path.join(tmpdir, f"{int(t)}.png")
            subprocess.run([_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.2f}", "-i", path,
                            "-frames:v", "1", "-vf", "scale=-2:720", frame], check=True)
            if not os.path.exists(frame):
                continue
            with open(frame, "rb") as f:
                data = f.read()
            caption, model = _caption(data, frame)
            if model:
                models.add(model)
            text = _ocr(data).strip()
            parts = [caption] if caption else []
            if text:
                parts.append("Text on screen:\n" + text)
            if parts:
                sections.append(f"## [{_timestamp(t)}] Frame\n\n" + "\n\n".join(parts))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return "\n\n".join(sections), len(sections), sorted(models)


def convert_video(path, provider="api", **_):
    has_audio = _has_audio(path)
    if has_audio:
        body, extra = convert_audio(path, provider=provider)
    else:
        body, extra = "", {"duration_seconds": round(_duration(path)), "audio": False}
    if VIDEO_FRAMES == "always" or (VIDEO_FRAMES == "auto" and not has_audio):
        frames, count, models = _describe_frames(path, _duration(path))
        if frames:
            body = (body + "\n\n" + frames).strip() if body else frames
        extra["frames_described"] = count
        extra["caption_models"] = models
    return body or "_No speech or readable frames found._", extra


# ---------- code ----------

LANGUAGES = {
    ".py": "python", ".c": "c", ".h": "c", ".cpp": "cpp", ".hpp": "cpp", ".cc": "cpp", ".java": "java",
    ".js": "javascript", ".jsx": "jsx", ".ts": "typescript", ".tsx": "tsx", ".go": "go", ".rs": "rust",
    ".rb": "ruby", ".php": "php", ".cs": "csharp", ".kt": "kotlin", ".swift": "swift", ".sql": "sql",
    ".sh": "bash", ".bat": "bat", ".ps1": "powershell",
}


def _fence(code, lang):
    ticks = "`" * max(3, max((len(m) for m in re.findall(r"`+", code)), default=0) + 1)
    return f"{ticks}{lang}\n{code.rstrip()}\n{ticks}"


def _python_sections(source):
    """Split a Python file into module header + one section per top-level function/class."""
    tree = ast.parse(source)
    lines = source.splitlines()
    nodes = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    if not nodes:
        return None
    sections = []
    first = min((n.decorator_list[0].lineno if n.decorator_list else n.lineno) for n in nodes)
    header = "\n".join(lines[: first - 1]).strip()
    if header:
        sections.append(("Module header", header))
    for n in nodes:
        start = n.decorator_list[0].lineno if n.decorator_list else n.lineno
        kind = "class" if isinstance(n, ast.ClassDef) else "function"
        sections.append((f"{kind} `{n.name}` (lines {start}-{n.end_lineno})", "\n".join(lines[start - 1: n.end_lineno])))
    tail = "\n".join(lines[max(n.end_lineno for n in nodes):]).strip()
    if tail:
        sections.append(("Module footer", tail))
    return sections


def convert_code(path, **_):
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        source = f.read()
    ext = os.path.splitext(path)[1].lower()
    lang = LANGUAGES.get(ext, "")
    sections = None
    if lang == "python":
        try:
            sections = _python_sections(source)
        except SyntaxError:
            sections = None
    if not sections:
        sections = [("Code", source)]
    body = "\n\n".join(f"## {title}\n\n{_fence(code, lang)}" for title, code in sections)
    return body, {"language": lang, "lines": source.count("\n") + 1}
