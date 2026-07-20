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
        print(f"Error querying LM Studio embedding API: {e}", file=sys.stderr)
        print("Please ensure LM Studio is running and the embedding model is loaded.", file=sys.stderr)
        sys.exit(1)

def search_documents(query_vector, top_k):
    """Perform cosine similarity search using pgvector (<=> operator)."""
    try:
        with db.get_connection() as conn:
            with conn.cursor() as cur:
                # pgvector <=> operator computes cosine distance (1 - cosine_similarity).
                # Sorting ascending retrieves the most similar (closest distance).
                # We cast the query_vector list to vector type using %s and passing a list or tuple
                search_query = """
                SELECT source_path, chunk_index, content, (embedding <=> %s::vector) as distance
                FROM documents
                ORDER BY distance ASC
                LIMIT %s
                """
                cur.execute(search_query, (query_vector, top_k))
                return cur.fetchall()
    except psycopg.Error as e:
        print(f"Database query error: {e}", file=sys.stderr)
        sys.exit(1)

def generate_answer(question, context_chunks):
    """Use LM Studio's chat completions API to generate an answer based on context."""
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
            temperature=0.7
        )
        return response.choices[0].message.content
    except Exception as e:
        print(f"Error querying LM Studio chat API: {e}", file=sys.stderr)
        print("Please ensure LM Studio is running and the chat model is loaded.", file=sys.stderr)
        sys.exit(1)

def main():
    if len(sys.argv) < 2:
        print("Usage: python query.py \"your question\"", file=sys.stderr)
        sys.exit(1)
        
    question = sys.argv[1]
    print(f"Generating embedding for question: '{question}'...")
    q_emb = query_embedding(question)
    
    print(f"Retrieving top {config.TOP_K} matching chunks from PostgreSQL...")
    results = search_documents(q_emb, config.TOP_K)
    
    if not results:
        print("\nNo matching document chunks found in database. Have you run ingest.py?")
        return
        
    print("Generating answer from LM Studio LLM...")
    answer = generate_answer(question, results)
    
    print("\n" + "="*40 + " ANSWER " + "="*40)
    print(answer)
    print("="*88 + "\n")
    
    print("Cited Sources:")
    cited = set()
    for path, idx, _, dist in results:
        cited.add((path, dist))
    
    for path, dist in sorted(cited, key=lambda x: x[1]):
        print(f"- {path} (Distance: {dist:.4f})")

if __name__ == "__main__":
    main()
