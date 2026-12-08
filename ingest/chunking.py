"""Split converted Markdown into chunks along its headings.

Each chunk keeps the heading path it came from (e.g. "light_reactions.docx > Steps") and a location:
the nearest "Page N", "Slide N", timestamp, sheet or function heading. Long sections are split by size.
"""
import json
import re

_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_FENCE = re.compile(r"^(`{3,}|~{3,})")


def split_front_matter(text):
    """Return (metadata dict, body) for a converter output; ({}, text) if there is no front matter."""
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, text
    meta = {}
    for line in text[4:end].splitlines():
        key, _, value = line.partition(": ")
        try:
            meta[key] = json.loads(value)
        except ValueError:
            meta[key] = value
    return meta, text[end + 5:]


def sections(body):
    """Yield (heading_path list, section text) for each heading section, ignoring '#' inside code fences."""
    path, lines, fence = [], [], None
    for line in body.splitlines():
        marker = _FENCE.match(line.strip())
        if marker:
            tick = marker.group(1)[0]
            if fence is None:
                fence = tick
            elif fence == tick:
                fence = None
        heading = _HEADING.match(line) if fence is None else None
        if heading:
            if "".join(lines).strip():
                yield list(path), "\n".join(lines).strip()
            level = len(heading.group(1))
            path = path[: level - 1] + [heading.group(2)]
            lines = []
        else:
            lines.append(line)
    if "".join(lines).strip():
        yield list(path), "\n".join(lines).strip()


def split_by_size(text, chunk_size, overlap):
    """Size-based split that avoids cutting words (the original ingest logic)."""
    chunks, start, n = [], 0, len(text)
    while start < n:
        end = min(start + chunk_size, n)
        if end < n:
            limit = max(start, end - int(chunk_size * 0.2))
            pos = end
            while pos > limit:
                if text[pos - 1] in " \n\r\t":
                    end = pos
                    break
                pos -= 1
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return chunks


def chunk_markdown(text, chunk_size, overlap):
    """Return (metadata, [ {content, section, location} ... ]) for one converted file."""
    meta, body = split_front_matter(text)
    chunks = []
    for path, section_text in sections(body):
        section = " > ".join(path)
        location = path[1] if len(path) > 1 else (path[0] if path else "")
        for piece in split_by_size(section_text, chunk_size, overlap):
            chunks.append({"content": piece, "section": section, "location": location})
    return meta, chunks
