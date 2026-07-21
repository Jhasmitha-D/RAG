import os
import sys
import psycopg
from openai import OpenAI
from pypdf import PdfReader

import config
import sources
import db

def extract_text(file_path):
    """Extract text content from a TXT, MD, or PDF file."""
    _, ext = os.path.splitext(file_path.lower())
    if ext in ('.txt', '.md'):
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            return f.read()
    elif ext == '.pdf':
        reader = PdfReader(file_path)
        text = []
        for page_num, page in enumerate(reader.pages):
            page_text = page.extract_text()
            if page_text:
                text.append(page_text)
        return "\n".join(text)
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
    """Fetch embeddings from LM Studio for a list of text chunks."""
    client = OpenAI(base_url=config.LM_STUDIO_BASE_URL, api_key="lm-studio")
    embeddings = []
    for text in texts:
        # Prepend prefix for document chunks if using the nomic-embed model
        embed_input = text
        if "nomic" in config.EMBEDDING_MODEL.lower():
            embed_input = f"search_document: {text}"
            
        try:
            response = client.embeddings.create(
                input=embed_input,
                model=config.EMBEDDING_MODEL
            )
            embeddings.append(response.data[0].embedding)
        except Exception as e:
            print(f"Error querying LM Studio embeddings API: {e}", file=sys.stderr)
            print("Please ensure LM Studio is running and the embedding model is loaded.", file=sys.stderr)
            sys.exit(1)
    return embeddings

def ingest_file(file_path, conn):
    """Chunk, embed, and upsert a single file into the database."""
    if not os.path.exists(file_path):
        print(f"Warning: File not found at '{file_path}'. Skipping ingestion for this source.", file=sys.stderr)
        return

    print(f"Reading '{file_path}'...")
    try:
        text = extract_text(file_path)
    except Exception as e:
        print(f"Warning: Failed to read/parse '{file_path}': {e}. Skipping.", file=sys.stderr)
        return

    chunks = chunk_text(text, config.CHUNK_SIZE, config.CHUNK_OVERLAP)
    if not chunks:
        print(f"No text extracted or chunks generated for '{file_path}'.")
        return

    print(f"Generating embeddings for {len(chunks)} chunks using model '{config.EMBEDDING_MODEL}'...")
    embeddings = get_embeddings(chunks)

    # Use a transaction to delete existing chunks for the same source path and insert new ones
    with conn.transaction():
        with conn.cursor() as cur:
            # Prevent duplication by deleting existing records for this source path
            cur.execute("DELETE FROM documents WHERE source_path = %s", (file_path,))
            
            # Insert the new chunks and embeddings
            insert_query = """
            INSERT INTO documents (source_path, chunk_index, content, embedding)
            VALUES (%s, %s, %s, %s)
            """
            for idx, (chunk, embedding) in enumerate(zip(chunks, embeddings)):
                cur.execute(insert_query, (file_path, idx, chunk, embedding))
                
    print(f"Ingested {len(chunks)} chunks for '{file_path}' successfully.")

def main():
    if not hasattr(sources, 'SOURCE_PATHS') or not sources.SOURCE_PATHS:
        print("No source paths specified in sources.py. Please configure documents to ingest.")
        return

    # Check database and table structure
    db.init_db()

    try:
        with db.get_connection() as conn:
            for file_path in sources.SOURCE_PATHS:
                ingest_file(file_path, conn)
            # psycopg connection automatically commits when exiting the context manager 
            # if no transaction was explicitly rolled back
    except psycopg.Error as e:
        print(f"Database error: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
