import psycopg
from psycopg import sql
import sys
import time
import config

def get_system_connection():
    """Establish a connection to the default postgres database (to perform admin tasks like creating the rag db)."""
    return psycopg.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        user=config.DB_USER,
        password=config.DB_PASSWORD,
        dbname="postgres",  # Default system DB
        autocommit=True     # Required for CREATE DATABASE
    )

def get_connection():
    """Establish a connection to the configured RAG database."""
    return psycopg.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        user=config.DB_USER,
        password=config.DB_PASSWORD,
        dbname=config.DB_NAME
    )

def create_database_if_not_exists():
    """Verify and create the RAG database if it does not exist."""
    try:
        with get_system_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (config.DB_NAME,))
                exists = cur.fetchone()
                if not exists:
                    print(f"Database '{config.DB_NAME}' does not exist. Creating...")
                    # DB names must be sanitized safely if dynamic, but since it is from config we use SQL composition
                    cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(config.DB_NAME)))
                    print(f"Database '{config.DB_NAME}' created successfully.")
                else:
                    print(f"Database '{config.DB_NAME}' already exists.")
    except psycopg.Error as e:
        print(f"Database connection/creation error: {e}", file=sys.stderr)
        sys.exit(1)

def init_db():
    """Initialize extension, tables, and indexes in the RAG database."""
    print("Initializing database schema...")
    try:
        # Create database if it doesn't exist
        create_database_if_not_exists()
        
        # Connect to the target DB to create extensions and tables
        with get_connection() as conn:
            conn.autocommit = True
            with conn.cursor() as cur:
                # 1. Create pgvector extension
                try:
                    cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
                    print("Extension 'vector' initialized.")
                except psycopg.Error as ext_err:
                    print("Error: Failed to create extension 'vector'. Ensure pgvector is installed in your PostgreSQL instance.", file=sys.stderr)
                    print(ext_err, file=sys.stderr)
                    sys.exit(1)

                # 2. Create documents table
                create_table_query = f"""
                CREATE TABLE IF NOT EXISTS documents (
                    id SERIAL PRIMARY KEY,
                    source_path TEXT NOT NULL,
                    chunk_index INT NOT NULL,
                    content TEXT NOT NULL,
                    embedding vector({config.EMBEDDING_DIM}) NOT NULL,
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                );
                """
                cur.execute(create_table_query)
                for column in ("content_hash TEXT", "original_source TEXT", "file_type TEXT", "section TEXT",
                               "location TEXT", "level TEXT DEFAULT 'chunk'", "tag TEXT", "tag_keywords TEXT",
                               "tag_confidence REAL", "tag_status TEXT", "tag_model TEXT",
                               "tagged BOOLEAN DEFAULT false", "source_hash TEXT"):
                    cur.execute(f"ALTER TABLE documents ADD COLUMN IF NOT EXISTS {column};")
                print("Table 'documents' verified/created.")

                # Create chat_sessions table
                create_sessions_table_query = """
                CREATE TABLE IF NOT EXISTS chat_sessions (
                    id SERIAL PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    turn_index INT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                );
                """
                cur.execute(create_sessions_table_query)
                print("Table 'chat_sessions' verified/created.")

                # 3. Create index (HNSW index for cosine distance)
                # We compose the index name to include dimension for safety
                index_name = "documents_embedding_hnsw_idx"
                # Check if index already exists
                cur.execute("""
                    SELECT 1 FROM pg_class c 
                    JOIN pg_namespace n ON n.oid = c.relnamespace 
                    WHERE c.relname = %s
                """, (index_name,))
                if not cur.fetchone():
                    print("Creating HNSW index on 'embedding' column...")
                    create_index_query = f"""
                    CREATE INDEX {index_name} 
                    ON documents USING hnsw (embedding vector_cosine_ops);
                    """
                    cur.execute(create_index_query)
                    print("HNSW index created successfully.")
                else:
                    print("HNSW index already exists.")

    except psycopg.Error as e:
        print(f"Failed to initialize database schema: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    init_db()
