import os
from dotenv import load_dotenv

# Load optional .env file
load_dotenv()

# Database config
DB_NAME = os.getenv("DB_NAME", "rag")
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "postgres")

# LM Studio config
LM_STUDIO_BASE_URL = os.getenv("LM_STUDIO_BASE_URL", "http://localhost:1234/v1")
CHAT_MODEL = os.getenv("CHAT_MODEL", "meta-llama-3-8b-instruct")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-ai/nomic-embed-text-v1.5-GGUF")
EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "768"))

# Chunking and Retrieval config
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "500"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "50"))
TOP_K = int(os.getenv("TOP_K", "3"))
