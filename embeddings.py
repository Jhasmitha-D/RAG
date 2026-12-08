"""Embeddings for ingest and search, the same on laptop and VM.

Default: nomic-embed-text-v1.5 through sentence-transformers (no LM Studio needed).
EMBEDDING_BACKEND=lmstudio keeps the old LM Studio route.
"""
import os
import sys

from dotenv import load_dotenv

load_dotenv()

BACKEND = os.getenv("EMBEDDING_BACKEND", "sentence-transformers")
ST_MODEL = os.getenv("EMBEDDING_ST_MODEL", "nomic-ai/nomic-embed-text-v1.5")
REVISION = os.getenv("EMBEDDING_REVISION") or None  # pin a commit hash so laptop and VM match exactly
BATCH_SIZE = int(os.getenv("EMBEDDING_BATCH_SIZE", "16"))
DOC_PREFIX, QUERY_PREFIX = "search_document: ", "search_query: "  # nomic expects these

_model = None


def _st_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        print(f"Loading embedding model {ST_MODEL} (first run downloads it)...", file=sys.stderr)
        # Transformers 5 has NomicBERT built in, and nomic's own bundled code no longer runs on it
        # ("no attribute get_extended_attention_mask"). Try the built-in version first.
        errors = []
        for remote_code in (False, True):
            try:
                _model = SentenceTransformer(ST_MODEL, revision=REVISION, trust_remote_code=remote_code, device="cpu")
                _model.encode([QUERY_PREFIX + "test"])  # fail here, not on the first real question
                print(f"Embedding model loaded ({'bundled' if remote_code else 'built-in'} model code).", file=sys.stderr)
                break
            except Exception as e:  # noqa: BLE001
                _model = None
                errors.append(f"{'bundled' if remote_code else 'built-in'} code: {type(e).__name__}: {e}")
        if _model is None:
            raise RuntimeError("Could not load the embedding model. " + " | ".join(errors) +
                               " | Fix: pip install \"transformers<5\"")
    return _model


def _lmstudio(texts):
    from openai import OpenAI
    import config
    client = OpenAI(base_url=config.LM_STUDIO_BASE_URL, api_key="lm-studio")
    out = []
    for i in range(0, len(texts), BATCH_SIZE):
        reply = client.embeddings.create(input=texts[i:i + BATCH_SIZE], model=config.EMBEDDING_MODEL)
        out.extend(d.embedding for d in reply.data)
    return out


def _embed(texts):
    if BACKEND == "lmstudio":
        return _lmstudio(texts)
    vectors = _st_model().encode(texts, batch_size=BATCH_SIZE, normalize_embeddings=True,
                                 show_progress_bar=len(texts) > BATCH_SIZE)
    return [v.tolist() for v in vectors]


def embed_documents(texts):
    """Vectors for chunks being stored, in batches."""
    return _embed([DOC_PREFIX + t for t in texts]) if texts else []


def embed_query(text):
    """Vector for a search question."""
    return _embed([QUERY_PREFIX + text])[0]


def describe():
    """Short name of the embedding setup, e.g. for health checks and logs."""
    return f"lmstudio:{__import__('config').EMBEDDING_MODEL}" if BACKEND == "lmstudio" else \
        f"sentence-transformers:{ST_MODEL}@{REVISION or 'latest'}"
