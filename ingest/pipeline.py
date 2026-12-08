import argparse
import hashlib
import os
import sys
import psycopg
from pypdf import PdfReader

import config
import db

DEFAULT_FOLDER = "data/markdown"  # output of: python -m converter
SUPPORTED_EXTENSIONS = (".txt", ".md", ".pdf")

def extract_text_via_ocr(file_path):
    """Render PDF pages as images in memory using PyMuPDF and perform text recognition via RapidOCR."""
    import fitz  # PyMuPDF
    from rapidocr_onnxruntime import RapidOCR
    
    print(f"No digital text found in '{file_path}'. Starting OCR extraction (this might take a minute)...")
    
    engine = RapidOCR()
    doc = fitz.open(file_path)
    full_text = []
    
    for page_num in range(len(doc)):
        page = doc[page_num]
        
        # Render page to high-quality image (pixmap) at 150 DPI (zoom 2x) for better OCR accuracy
        zoom = 2.0
        mat = fitz.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=mat)
        
        # Convert pixmap to PNG bytes
        img_bytes = pix.tobytes("png")
        
        # Perform OCR
        result, elapse = engine(img_bytes)
        
        page_text = []
        if result:
            for line in result:
                # RapidOCR format: [box, text_content, confidence]
                text_content = line[1]
                page_text.append(text_content)
                
        full_text.append("\n".join(page_text))
        print(f"OCR Progress: Page {page_num + 1}/{len(doc)} processed.")
        
    return "\n\n".join(full_text)

def extract_text(file_path):
    """Extract text content from a TXT, MD, or PDF file, falling back to OCR if empty."""
    _, ext = os.path.splitext(file_path.lower())
    if ext in ('.txt', '.md'):
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            text = f.read()
        # Drop the converter's YAML front matter so metadata isn't embedded as text
        if text.startswith('---\n'):
            end = text.find('\n---\n', 4)
            if end != -1:
                text = text[end + 5:]
        return text
    elif ext == '.pdf':
        reader = PdfReader(file_path)
        text = []
        for page_num, page in enumerate(reader.pages):
            page_text = page.extract_text()
            if page_text:
                text.append(page_text)
        extracted = "\n".join(text)
        
        # Trigger OCR fallback if no standard text was extracted
        if not extracted.strip():
            extracted = extract_text_via_ocr(file_path)
            
        return extracted
    else:
        raise ValueError(f"Unsupported file extension: {ext}")

def chunk_text(text, chunk_size, chunk_overlap):
    """Split text into chunks of chunk_size with chunk_overlap."""
    if not text:
        return []
    
    chunks = []
    start = 0
    text_len = len(text)
    
    while start < text_len:
        end = min(start + chunk_size, text_len)
        # Avoid splitting words if possible
        if end < text_len:
            # Search backward up to 20% of the chunk size for whitespace
            search_limit = max(start, end - int(chunk_size * 0.2))
            pos = end
            while pos > search_limit:
                if text[pos - 1] in (' ', '\n', '\r', '\t'):
                    end = pos
                    break
                pos -= 1
        
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
            
        start = end - chunk_overlap
        # Avoid infinite loop if overlap is too large or chunk size is small
        if start >= text_len or end >= text_len or start < 0:
            break
            
    return chunks

def get_embeddings(texts):
    """Embed chunk texts in batches (sentence-transformers by default; see embeddings.py)."""
    import embeddings
    try:
        return embeddings.embed_documents(texts)
    except Exception as e:
        raise ValueError(f"Embedding failed ({embeddings.describe()}): {e}")


def norm(path):
    return os.path.normpath(path).replace(os.sep, "/")


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


SCHEMA_COLUMNS = ("content_hash TEXT", "original_source TEXT", "file_type TEXT", "section TEXT", "location TEXT",
                  "level TEXT DEFAULT 'chunk'", "tag TEXT", "tag_keywords TEXT", "tag_confidence REAL",
                  "tag_status TEXT", "tag_model TEXT", "tagged BOOLEAN DEFAULT false", "source_hash TEXT")
TAGGING = True  # set False by --no-tags
SUMMARIES = True  # set False by --no-summaries

_schema_checked = False


def ensure_schema(conn):
    """Add the content_hash column used to skip unchanged files (safe to run repeatedly)."""
    global _schema_checked
    if not _schema_checked:
        with conn.cursor() as cur:
            for column in SCHEMA_COLUMNS:
                cur.execute(f"ALTER TABLE documents ADD COLUMN IF NOT EXISTS {column}")
        conn.commit()
        _unique_summary_index(conn)
        _backfill_source_hash(conn)
        _schema_checked = True


def _unique_summary_index(conn):
    """Database rule: at most one file summary per file, so no code path can store two."""
    try:
        with conn.cursor() as cur:
            cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS documents_one_file_summary
                           ON documents (source_path) WHERE level = 'file'""")
        conn.commit()
    except Exception as e:  # noqa: BLE001 - existing duplicates: report, keep working
        conn.rollback()
        print(f"  warning: could not add the one-summary-per-file rule ({type(e).__name__}); "
              "run python -m ingest --resummarize to rebuild summaries", file=sys.stderr)


def _backfill_source_hash(conn):
    """Rows ingested before duplicate detection have no source_hash: read it from their Markdown front matter."""
    from .chunking import split_front_matter
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT source_path FROM documents WHERE source_hash IS NULL")
        paths = [r[0] for r in cur.fetchall()]
    filled = 0
    for path in paths:
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                meta, _ = split_front_matter(f.read())
            value = meta.get("hash") or file_hash(path)
        except OSError:
            continue  # file gone: nothing to compare against
        with conn.cursor() as cur:
            cur.execute("UPDATE documents SET source_hash = %s WHERE source_path = %s AND source_hash IS NULL",
                        (value, path))
        filled += 1
    if filled:
        conn.commit()
        print(f"Filled in duplicate-check fingerprints for {filled} older file(s).", file=sys.stderr)


def is_ingested(conn, file_path, content_hash):
    """True if the database already holds this exact version of the file."""
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM documents WHERE source_path = %s AND content_hash = %s LIMIT 1",
                    (file_path, content_hash))
        return cur.fetchone() is not None


def _like_escape(text):
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _match_patterns(paths):
    """Turn files/folders (original or Markdown paths) into LIKE patterns for source_path."""
    import converter
    md_root = norm(converter.DEFAULT_OUTPUT)
    patterns = set()
    for p in paths:
        n = norm(p)
        if os.path.isdir(p):
            patterns.add(_like_escape(n.rstrip("/")) + "/%")
            if not n.startswith(md_root):  # data/notes -> data/markdown/notes/%
                md_dir = norm(os.path.join(converter.DEFAULT_OUTPUT, os.path.relpath(p, converter.DEFAULT_INPUT)))
                patterns.add(_like_escape(md_dir) + "/%")
        else:
            patterns.add(_like_escape(n))
            if not n.startswith(md_root):  # data/a.pdf -> data/markdown/a.pdf.md
                md_file = norm(converter.core.output_path(p, converter.DEFAULT_INPUT, converter.DEFAULT_OUTPUT))
                patterns.add(_like_escape(md_file))
    return sorted(patterns)


def delete_rows(conn, paths=None):
    """Remove ingested chunks for the given files/folders, or everything when paths is None.
    Returns the number of chunks removed."""
    with conn.transaction():
        with conn.cursor() as cur:
            if paths is None:
                cur.execute("SELECT COUNT(*) FROM documents")
                count = cur.fetchone()[0]
                cur.execute("TRUNCATE documents RESTART IDENTITY")
                return count
            count = 0
            for pattern in _match_patterns(paths):
                cur.execute("DELETE FROM documents WHERE source_path LIKE %s", (pattern,))
                count += cur.rowcount
            return count


def _tag_values(tag):
    """Database values for one chunk's tag (all empty when untagged)."""
    if not tag:
        return None, None, None, None, None, False
    return (tag["line"], "; ".join(tag["keywords"]), tag["confidence"], tag["status"], tag["model"], True)


def ingest_file(file_path, conn, force=False):
    """Chunk, embed, and upsert a single file. Returns "skipped" if this version is already ingested."""
    if not os.path.exists(file_path):
        print(f"Warning: File not found at '{file_path}'. Skipping ingestion for this source.", file=sys.stderr)
        return "missing"

    file_path = norm(file_path)
    ensure_schema(conn)
    content_hash = file_hash(file_path)
    if not force and is_ingested(conn, file_path, content_hash):
        print(f"Unchanged, already ingested: '{file_path}'")
        return "skipped"

    print(f"Reading '{file_path}'...")
    try:
        text = extract_text(file_path)
    except Exception as e:
        raise ValueError(f"Failed to read/parse '{file_path}': {e}")

    if file_path.lower().endswith(".md"):
        # Converter output: split on headings, keep page/slide/timestamp per chunk
        from .chunking import chunk_markdown
        with open(file_path, encoding="utf-8", errors="ignore") as f:
            meta, pieces = chunk_markdown(f.read(), config.CHUNK_SIZE, config.CHUNK_OVERLAP)
    else:  # plain .txt / .pdf passed directly
        meta = {}
        pieces = [{"content": c, "section": "", "location": ""}
                  for c in chunk_text(text, config.CHUNK_SIZE, config.CHUNK_OVERLAP)]
    # Duplicate check on the ORIGINAL file's content (the converter's hash), so the same file
    # converted under two paths (e.g. laptop and VM uploads) is stored once
    source_hash = meta.get("hash") or content_hash
    if not force:
        with conn.cursor() as cur:
            cur.execute("SELECT source_path FROM documents WHERE source_hash = %s AND source_path <> %s LIMIT 1",
                        (source_hash, file_path))
            twin = cur.fetchone()
        if twin:
            print(f"Duplicate of '{twin[0]}' (same original content): skipped '{file_path}'")
            return "duplicate"

    chunks = [p["content"] for p in pieces]
    if not chunks:
        raise ValueError(f"No text could be extracted or chunked from '{file_path}'. The file might be empty, scanned (image-only), or in an unsupported format.")

    print(f"Embedding {len(chunks)} chunks...")
    # The heading path goes into the embedded text, so a chunk "knows" which slide/page it is from
    embeddings = get_embeddings([f"{p['section']}\n{p['content']}" if p["section"] else p["content"] for p in pieces])
    tags = [None] * len(pieces)
    if TAGGING:
        from .tagging import tag_chunks
        try:
            # The heading path carries the subject (e.g. a slide title), so the tagger and checker need it
            tags = tag_chunks([f"{p['section']}\n{p['content']}" if p["section"] else p["content"] for p in pieces],
                              embeddings)
        except Exception as e:  # noqa: BLE001 - tags are optional: store untagged, --retag later
            print(f"  warning: tagging skipped ({type(e).__name__}: {e}); run --retag later", file=sys.stderr)
    original = meta.get("source", file_path)
    file_type = meta.get("type", os.path.splitext(file_path)[1].lstrip(".").lower())

    summary_rows, summary_vectors = [], []
    if SUMMARIES and TAGGING:
        from .summaries import summarise_file
        try:
            summary_rows = summarise_file(os.path.basename(original), file_type, pieces, tags)
            summary_vectors = get_embeddings([f"{r['section']}\n{r['content']}" for r in summary_rows])
        except Exception as e:  # noqa: BLE001 - summaries are optional
            print(f"  warning: summaries skipped ({type(e).__name__}: {e})", file=sys.stderr)
            summary_rows, summary_vectors = [], []

    # Use a transaction to delete existing chunks for the same source path and insert new ones
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (file_path,))  # one writer per file
            # Prevent duplication by deleting existing records for this source path
            cur.execute("DELETE FROM documents WHERE source_path = %s", (file_path,))
            
            # Insert the new chunks and embeddings
            insert_query = """
            INSERT INTO documents (source_path, chunk_index, content, embedding, content_hash, source_hash,
                                   original_source, file_type, section, location, level,
                                   tag, tag_keywords, tag_confidence, tag_status, tag_model, tagged)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """
            for idx, (piece, embedding, tag) in enumerate(zip(pieces, embeddings, tags)):
                cur.execute(insert_query, (file_path, idx, piece["content"], embedding, content_hash, source_hash,
                                           original, file_type, piece["section"], piece["location"], "chunk",
                                           *_tag_values(tag)))
            # Summaries: same table, level 'section' or 'file'; their check result goes in the tag columns
            for n, (row, vector) in enumerate(zip(summary_rows, summary_vectors)):
                check = row["tag"]
                cur.execute(insert_query, (file_path, len(pieces) + n, row["content"], vector, content_hash,
                                           source_hash, original, file_type, row["section"], row["location"],
                                           row["level"], None, None, check["confidence"], check["status"],
                                           check["model"], True))

    extra = f" + {len(summary_rows)} summaries" if summary_rows else ""
    print(f"Ingested {len(chunks)} chunks{extra} for '{file_path}' successfully.")
    return "ingested"

def collect_files(paths):
    """Expand files and folders (recursively) into a sorted list of supported files."""
    files = []
    for path in paths:
        if os.path.isdir(path):
            for root, _, names in os.walk(path):
                for name in names:
                    if name.lower().endswith(SUPPORTED_EXTENSIONS):
                        files.append(os.path.join(root, name))
        elif os.path.isfile(path):
            if path.lower().endswith(SUPPORTED_EXTENSIONS):
                files.append(path)
            else:
                print(f"Skipping unsupported file: {path}", file=sys.stderr)
        else:
            print(f"Warning: '{path}' not found. Skipping.", file=sys.stderr)
    # Same path style as the app's uploads (data/name.pdf) so database entries match
    return sorted({os.path.normpath(f).replace(os.sep, "/") for f in files})

def resummarize(conn, paths=None, redo=False):
    """Summaries from the stored chunks and tags (no re-embedding of chunks).
    Default: only files that have enough chunks but no file summary (what a rate limit left out).
    redo=True: regenerate for the given paths (patterns as for --reset), or for every file if paths is None.
    Returns the number of files summarised."""
    from .summaries import FILE_MIN_CHUNKS, summarise_file
    with conn.cursor() as cur:
        if redo:
            if paths:
                found = set()
                for pattern in _match_patterns(paths):
                    cur.execute("SELECT DISTINCT source_path FROM documents WHERE source_path LIKE %s", (pattern,))
                    found.update(r[0] for r in cur.fetchall())
                paths = sorted(found)
            else:
                cur.execute("SELECT DISTINCT source_path FROM documents ORDER BY 1")
                paths = [r[0] for r in cur.fetchall()]
        else:
            cur.execute("""SELECT source_path FROM documents GROUP BY source_path
                           HAVING count(*) FILTER (WHERE COALESCE(level, 'chunk') = 'chunk') >= %s
                              AND NOT bool_or(level = 'file')""", (FILE_MIN_CHUNKS,))
            paths = [r[0] for r in cur.fetchall()]
    fixed = 0
    for path in paths:
        with conn.cursor() as cur:
            cur.execute("""SELECT section, location, content, tag, tag_keywords, tag_status, tag_model, tag_confidence,
                                  original_source, file_type, content_hash, source_hash, chunk_index
                           FROM documents WHERE source_path = %s AND COALESCE(level, 'chunk') = 'chunk'
                           ORDER BY chunk_index""", (path,))
            rows = cur.fetchall()
        if not rows:
            continue
        pieces = [{"section": r[0] or "", "location": r[1] or "", "content": r[2]} for r in rows]
        tags = [{"line": r[3], "keywords": (r[4] or "").split("; "), "status": r[5], "model": r[6],
                 "confidence": r[7]} if r[3] else None for r in rows]
        original, file_type, content_hash, source_hash = rows[0][8], rows[0][9], rows[0][10], rows[0][11]
        summary_rows = summarise_file(os.path.basename(original or path), file_type, pieces, tags)
        if not summary_rows or (not redo and not any(r["level"] == "file" for r in summary_rows)):
            continue
        vectors = get_embeddings([f"{r['section']}\n{r['content']}" for r in summary_rows])
        start = max(r[12] for r in rows) + 1
        with conn.transaction():
            with conn.cursor() as cur:
                # One writer per file at a time (app upload catch-up and a CLI run could overlap)
                cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (path,))
                if not redo:
                    cur.execute("SELECT 1 FROM documents WHERE source_path = %s AND level = 'file' LIMIT 1", (path,))
                    if cur.fetchone():
                        continue  # another process added it meanwhile
                cur.execute("DELETE FROM documents WHERE source_path = %s AND level IN ('section', 'file')", (path,))
                for n, (row, vector) in enumerate(zip(summary_rows, vectors)):
                    check = row["tag"]
                    cur.execute("""INSERT INTO documents (source_path, chunk_index, content, embedding, content_hash,
                                   source_hash, original_source, file_type, section, location, level,
                                   tag_confidence, tag_status, tag_model, tagged)
                                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true)""",
                                (path, start + n, row["content"], vector, content_hash, source_hash, original,
                                 file_type, row["section"], row["location"], row["level"], check["confidence"],
                                 check["status"], check["model"]))
        fixed += 1
    return fixed


def catch_up(conn):
    """Fill in whatever a rate limit left out: missing/unverified tags first, then missing summaries.
    Runs automatically after every ingest and app upload."""
    # Only missing tags: unverified ones were already retried once at ingest, and retrying them on
    # every run would spend the daily quota on chunks that keep failing (use --retag for those)
    done, tried = retag(conn, include_unverified=False)
    fixed = resummarize(conn) if SUMMARIES else 0
    if tried or fixed:
        print(f"Catch-up: {done} of {tried} tag(s) updated, {fixed} file summary(ies) added.")
    return done, tried, fixed


def retag(conn, batch=50, include_unverified=True):
    """Tag chunks stored untagged (e.g. Groq was at its limit) and retry unverified tags.
    Returns (number updated, number tried)."""
    from .tagging import tag_chunks
    with conn.cursor() as cur:
        cur.execute("""SELECT id, CASE WHEN section <> '' THEN section || E'\n' || content ELSE content END,
                              embedding::text, tag_confidence
                       FROM documents WHERE (tagged IS NOT TRUE OR (%s AND tag_status = 'unverified'))
                         AND COALESCE(level, 'chunk') = 'chunk' ORDER BY id""", (include_unverified,))
        rows = cur.fetchall()
    done = 0
    for start in range(0, len(rows), batch):
        part = rows[start:start + batch]
        vectors = [[float(x) for x in v.strip("[]").split(",")] for _, _, v, _ in part]
        tags = tag_chunks([c for _, c, _, _ in part], vectors)
        with conn.transaction():
            with conn.cursor() as cur:
                for (row_id, _, _, old_conf), tag in zip(part, tags):
                    # keep the old tag unless the new one is verified or scores higher
                    if tag and (tag["status"] == "verified" or old_conf is None or tag["confidence"] > old_conf):
                        cur.execute("""UPDATE documents SET tag=%s, tag_keywords=%s, tag_confidence=%s,
                                       tag_status=%s, tag_model=%s, tagged=%s WHERE id=%s""",
                                    (*_tag_values(tag), row_id))
                        done += 1
    return done, len(rows)


def main():
    parser = argparse.ArgumentParser(prog="python -m ingest", description="Chunk, embed and store converted files.")
    parser.add_argument("paths", nargs="*", help=f"files or folders (default: {DEFAULT_FOLDER})")
    parser.add_argument("--force", action="store_true", help="re-ingest even if unchanged")
    parser.add_argument("--reset", action="store_true", help="delete stored chunks for the given files/folders (no ingest)")
    parser.add_argument("--reset-all", action="store_true", help="delete ALL stored chunks (no ingest)")
    parser.add_argument("--provider", choices=["api", "local"], help="tags: api = Groq first (default), local = LM Studio first")
    parser.add_argument("--no-tags", action="store_true", help="skip tagging and summaries (faster; run --retag later)")
    parser.add_argument("--no-summaries", action="store_true", help="skip section/file summaries")
    parser.add_argument("--resummarize", action="store_true",
                        help="regenerate summaries for the given files/folders, or all files (no ingest)")
    parser.add_argument("--retag", action="store_true", help="tag untagged chunks and retry unverified tags (no ingest)")
    args = parser.parse_args()

    global TAGGING, SUMMARIES
    TAGGING = not args.no_tags
    SUMMARIES = not args.no_summaries
    if args.provider:
        from . import tagging
        tagging.PROVIDER = args.provider

    db.init_db()

    if args.reset or args.reset_all:
        if args.reset and not args.reset_all and not args.paths:
            parser.error("--reset needs the files/folders to reset (or use --reset-all)")
        with db.get_connection() as conn:
            ensure_schema(conn)
            removed = delete_rows(conn, None if args.reset_all else args.paths)
        print(f"Removed {removed} chunk(s) from the database.")
        return

    if args.resummarize:
        with db.get_connection() as conn:
            ensure_schema(conn)
            n = resummarize(conn, args.paths or None, redo=True)
        print(f"Regenerated summaries for {n} file(s).")
        return

    if args.retag:
        with db.get_connection() as conn:
            ensure_schema(conn)
            done, total = retag(conn)
        print(f"Updated {done} of {total} untagged/unverified chunk(s).")
        if SUMMARIES:
            with db.get_connection() as conn:
                print(f"Added summaries for {resummarize(conn)} file(s).")
        return

    files_to_ingest = collect_files(args.paths or [DEFAULT_FOLDER])
    if not files_to_ingest:
        print(f"No supported files ({', '.join(SUPPORTED_EXTENSIONS)}) found.")
        return

    counts = {"ingested": 0, "skipped": 0, "missing": 0, "duplicate": 0}
    failed = []
    try:
        with db.get_connection() as conn:
            for file_path in files_to_ingest:
                try:
                    counts[ingest_file(file_path, conn, force=args.force)] += 1
                except ValueError as e:
                    print(f"Error: {e}", file=sys.stderr)
                    failed.append(file_path)
    except psycopg.Error as e:
        print(f"Database error: {e}", file=sys.stderr)
        sys.exit(1)

    print(f"Done: {counts['ingested']} ingested, {counts['skipped']} unchanged, "
          f"{counts['duplicate']} duplicates, {len(failed)} failed.")
    if TAGGING:
        try:
            with db.get_connection() as conn:
                catch_up(conn)
        except Exception as e:  # noqa: BLE001 - catch-up is best effort; it runs again next time
            print(f"  warning: catch-up skipped ({type(e).__name__}: {e})", file=sys.stderr)
    if failed:
        sys.exit(1)

if __name__ == "__main__":
    main()
