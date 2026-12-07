import sys
import psycopg
from openai import OpenAI

import config
import db

def query_embedding(text):
    """Fetch the embedding for a search query from LM Studio."""
    client = OpenAI(base_url=config.LM_STUDIO_BASE_URL, api_key="lm-studio")
    try:
        response = client.embeddings.create(
            input=text,
            model=config.EMBEDDING_MODEL
        )
        return response.data[0].embedding
    except Exception as e:
        # We raise the exception so the caller (like Streamlit UI) can handle it gracefully.
        raise RuntimeError(f"Failed to query LM Studio embedding API. Detail: {e}")

def search_documents(query_vector, source_paths=None, top_k=None):
    """Perform cosine similarity search using pgvector, with optional source_path filtering."""
    if top_k is None:
        top_k = config.TOP_K
        
    try:
        with db.get_connection() as conn:
            with conn.cursor() as cur:
                if source_paths:
                    # Filter matching ANY of the selected source paths
                    search_query = """
                    SELECT source_path, chunk_index, content, (embedding <=> %s::vector) as distance
                    FROM documents
                    WHERE source_path = ANY(%s)
                    ORDER BY distance ASC
                    LIMIT %s
                    """
                    cur.execute(search_query, (query_vector, list(source_paths), top_k))
                else:
                    search_query = """
                    SELECT source_path, chunk_index, content, (embedding <=> %s::vector) as distance
                    FROM documents
                    ORDER BY distance ASC
                    LIMIT %s
                    """
                    cur.execute(search_query, (query_vector, top_k))
                return cur.fetchall()
    except psycopg.Error as e:
        raise RuntimeError(f"Database query failed. Detail: {e}")

def retrieve(question, source_paths=None, top_k=None):
    """Refactored retrieval step to embed the query and retrieve matching document chunks."""
    # Prepend prefix if using the nomic-embed model as specified
    embed_input = question
    if "nomic" in config.EMBEDDING_MODEL.lower():
        embed_input = f"search_query: {question}"
        
    q_emb = query_embedding(embed_input)
    return search_documents(q_emb, source_paths, top_k)

def generate_answer(question, context_chunks, stream=False):
    """Generate an answer using LM Studio's chat completion API, optionally streaming the response."""
    client = OpenAI(base_url=config.LM_STUDIO_BASE_URL, api_key="lm-studio")
    
    # Format retrieved contexts
    context_str = "\n\n".join([
        f"--- Source: {path} (Chunk {idx}) ---\n{content}"
        for path, idx, content, _ in context_chunks
    ])
    
    system_prompt = (
        "You are a helpful and accurate assistant. Use the following context retrieved from "
        "documents to answer the user's question. If you do not know the answer, or if the "
        "context doesn't contain information to answer the question, state that clearly."
    )
    
    user_prompt = f"Context:\n{context_str}\n\nQuestion: {question}\n\nAnswer:"
    
    try:
        response = client.chat.completions.create(
            model=config.CHAT_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=0.7,
            stream=stream
        )
        if stream:
            def chunk_generator():
                for chunk in response:
                    content = chunk.choices[0].delta.content
                    if content:
                        yield content
            return chunk_generator()
        else:
            return response.choices[0].message.content
    except Exception as e:
        raise RuntimeError(f"Failed to query LM Studio chat completion API. Detail: {e}")

def answer(question, source_paths=None):
    """Retrieve matching chunks and generate a static answer. Used by the CLI."""
    results = retrieve(question, source_paths)
    if not results:
        return None, []
    ans = generate_answer(question, results, stream=False)
    return ans, results

def main():
    if len(sys.argv) < 2:
        print("Usage: python query.py \"your question\"", file=sys.stderr)
        sys.exit(1)
        
    question = sys.argv[1]
    print(f"Generating embedding & retrieving matching chunks...")
    try:
        ans, results = answer(question)
        
        if not results:
            print("\nNo matching document chunks found in database. Have you run 'python -m ingest'?")
            return
            
        print("\n" + "="*40 + " ANSWER " + "="*40)
        print(ans)
        print("="*88 + "\n")
        
        print("Cited Sources:")
        cited = set()
        for path, idx, _, dist in results:
            cited.add((path, dist))
        
        for path, dist in sorted(cited, key=lambda x: x[1]):
            print(f"- {path} (Distance: {dist:.4f})")
    except Exception as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
