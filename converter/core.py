"""Turn any supported file into Markdown with YAML front matter, one file or a whole folder."""
import hashlib
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone

DEFAULT_INPUT = "data"
DEFAULT_OUTPUT = os.path.join("data", "markdown")
ERROR_LOG = "errors.log"

TYPES = {
    "text": {".txt", ".md"},
    "pdf": {".pdf"},
    "office": {".docx", ".pptx", ".xlsx", ".html", ".htm", ".csv"},
    "image": {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"},
    "audio": {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac", ".wma"},
    "video": {".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv"},
    "code": {".py", ".c", ".h", ".cpp", ".hpp", ".cc", ".java", ".js", ".jsx", ".ts", ".tsx",
             ".go", ".rs", ".rb", ".php", ".cs", ".kt", ".swift", ".sql", ".sh", ".bat", ".ps1"},
}
# Images use the vision model and audio/video use ffmpeg + Whisper: run these one at a time.
SERIAL_TYPES = {"image", "audio", "video"}


def file_type(path):
    ext = os.path.splitext(path)[1].lower()
    for kind, exts in TYPES.items():
        if ext in exts:
            return kind
    return None


def norm(path):
    return os.path.normpath(path).replace(os.sep, "/")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def front_matter(meta):
    # JSON values are valid YAML, which keeps quoting safe without a YAML library
    lines = ["---"] + [f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in meta.items()] + ["---", ""]
    return "\n".join(lines)


def convert_file(path, provider="api"):
    """Return (markdown, meta) for one file. Raises ValueError for unsupported types."""
    from . import handlers

    kind = file_type(path)
    if kind is None:
        raise ValueError(f"Unsupported file type: {path}")
    body, extra = getattr(handlers, f"convert_{kind}")(path, provider=provider)
    meta = {
        "source": norm(path),
        "type": kind,
        "hash": sha256(path),
        **extra,
        "converted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    title = os.path.basename(path)
    if not body.lstrip().startswith("# "):
        body = f"# {title}\n\n{body.strip()}"
    return front_matter(meta) + body.strip() + "\n", meta


def output_path(path, root, out_dir):
    """data/notes/a.pdf -> data/markdown/notes/a.pdf.md (keeps the extension so a.pdf and a.docx don't clash)."""
    if root and os.path.isdir(root):
        rel = os.path.relpath(path, root)
    else:
        rel = os.path.basename(path)
    return os.path.join(out_dir, rel + ".md")


def convert_and_save(path, out_dir=DEFAULT_OUTPUT, root=None, provider="api", force=False):
    """Convert one file and write its Markdown, unless an up-to-date copy exists. Returns the output path."""
    out = output_path(path, root, out_dir)
    if not force and is_up_to_date(path, out):
        return norm(out)
    markdown, _ = convert_file(path, provider)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(markdown)
    return norm(out)


def collect(paths, out_dir):
    """Expand files/folders into (file, root) pairs of supported files, skipping the output folder."""
    out_abs = os.path.abspath(out_dir)
    found = []
    for p in paths:
        if os.path.isdir(p):
            for dirpath, dirnames, names in os.walk(p):
                dirnames[:] = [d for d in dirnames if not d.startswith(".")
                               and os.path.abspath(os.path.join(dirpath, d)) != out_abs]
                for name in names:
                    full = os.path.join(dirpath, name)
                    if file_type(full):
                        found.append((full, p))
        elif os.path.isfile(p):
            if file_type(p):
                found.append((p, None))
            else:
                print(f"Skipping unsupported file: {p}", file=sys.stderr)
        else:
            print(f"Warning: '{p}' not found. Skipping.", file=sys.stderr)
    return sorted(found)


def read_front_matter(md_path):
    """Return the metadata dict at the top of a converted Markdown file ({} if none)."""
    meta = {}
    try:
        with open(md_path, encoding="utf-8") as f:
            if f.readline().strip() != "---":
                return meta
            for line in f:
                line = line.rstrip("\n")
                if line == "---":
                    break
                key, _, value = line.partition(": ")
                try:
                    meta[key] = json.loads(value)
                except ValueError:
                    meta[key] = value
    except OSError:
        pass
    return meta


def is_up_to_date(path, out):
    """True if the Markdown output exists and was made from this exact file content."""
    return os.path.exists(out) and read_front_matter(out).get("hash") == sha256(path)


def remove_outputs(paths=None, out_dir=DEFAULT_OUTPUT):
    """Delete converted Markdown for the given files/folders, or all of it when paths is None."""
    removed = []
    if paths is None:
        for dirpath, _, names in os.walk(out_dir):
            for name in names:
                if name.endswith(".md") or name == ERROR_LOG:
                    os.remove(os.path.join(dirpath, name))
                    removed.append(norm(os.path.join(dirpath, name)))
        return removed
    for path, root in collect(paths, out_dir):
        out = output_path(path, root, out_dir)
        if os.path.exists(out):
            os.remove(out)
            removed.append(norm(out))
    # Markdown paths passed directly (e.g. from the app) are removed as-is
    for p in paths:
        if p.endswith(".md") and os.path.abspath(p).startswith(os.path.abspath(out_dir)) and os.path.exists(p):
            os.remove(p)
            removed.append(norm(p))
    return removed


def _work(args):
    """Worker for the process pool (must be top level for Windows)."""
    path, provider = args
    try:
        return path, convert_file(path, provider)[0], None
    except Exception as e:  # noqa: BLE001 - one bad file must not stop the batch
        return path, None, f"{type(e).__name__}: {e}"


def convert_batch(paths, out_dir=DEFAULT_OUTPUT, provider="api", workers=4, force=False):
    files = collect(paths, out_dir)
    todo, skipped = [], 0
    for path, root in files:
        out = output_path(path, root, out_dir)
        if not force and is_up_to_date(path, out):  # checks the hash stored in the existing Markdown
            skipped += 1
            continue
        todo.append((path, root, out))

    print(f"{len(files)} supported files: {len(todo)} to convert, {skipped} unchanged.")
    ok, failed = 0, []
    started = time.time()

    def record(path, root, out, markdown, error):
        nonlocal ok
        if error:
            failed.append((path, error))
            print(f"  FAILED {norm(path)}: {error}", file=sys.stderr)
            return
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            f.write(markdown)
        # Written file by file, so a stopped run resumes where it left off
        ok += 1
        print(f"  ok  {norm(path)} -> {norm(out)}")

    parallel = [t for t in todo if file_type(t[0]) not in SERIAL_TYPES]
    serial = [t for t in todo if file_type(t[0]) in SERIAL_TYPES]

    if parallel:
        lookup = {t[0]: t for t in parallel}
        if workers > 1 and len(parallel) > 1:
            with ProcessPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(_work, (t[0], provider)) for t in parallel]
                for fut in as_completed(futures):
                    path, markdown, error = fut.result()
                    _, root, out = lookup[path]
                    record(path, root, out, markdown, error)
        else:
            for path, root, out in parallel:
                record(path, root, out, *_work((path, provider))[1:])

    for path, root, out in serial:
        print(f"  ... {norm(path)}")
        record(path, root, out, *_work((path, provider))[1:])

    if failed:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, ERROR_LOG), "a", encoding="utf-8") as f:
            stamp = datetime.now().isoformat(timespec="seconds")
            for path, error in failed:
                f.write(f"{stamp}\t{norm(path)}\t{error}\n")

    print(f"Done in {time.time() - started:.0f}s: {ok} converted, {skipped} unchanged, {len(failed)} failed.")
    return ok, skipped, failed
