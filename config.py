import os
import json
from dotenv import load_dotenv

# Load optional .env file
load_dotenv()

DEFAULT_CONFIG = {
    "DB_NAME": "rag",
    "DB_HOST": "localhost",
    "DB_PORT": "5432",
    "DB_USER": "postgres",
    "DB_PASSWORD": "",  # set in .env
    "LM_STUDIO_BASE_URL": "http://localhost:1234/v1",
    "CHAT_MODEL": "llama-3.2-3b-instruct",
    "EMBEDDING_MODEL": "nomic-ai/nomic-embed-text-v1.5-GGUF",
    "EMBEDDING_DIM": 768,
    "CHUNK_SIZE": 500,
    "CHUNK_OVERLAP": 50,
    "TOP_K": 30,
    "MAX_TURNS_PER_CHAT": 50,
    "MAX_CHATS": 5
}

SETTINGS_FILE = "settings.json"

def load_settings():
    """Load settings combining defaults, env variables, and settings.json."""
    config_dict = DEFAULT_CONFIG.copy()
    
    # Overwrite defaults with env variables if they exist
    for key in config_dict:
        env_val = os.getenv(key)
        if env_val is not None:
            try:
                if isinstance(config_dict[key], int):
                    config_dict[key] = int(env_val)
                else:
                    config_dict[key] = env_val
            except ValueError:
                pass
                
    # Overwrite with settings.json if it exists
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r") as f:
                saved = json.load(f)
                for k, v in saved.items():
                    if k in config_dict:
                        try:
                            config_dict[k] = type(config_dict[k])(v)
                        except ValueError:
                            pass
        except Exception:
            pass
            
    return config_dict

def save_settings(new_config):
    """Save user-updated configuration to settings.json."""
    to_save = {}
    for k, v in new_config.items():
        if k in DEFAULT_CONFIG:
            try:
                to_save[k] = type(DEFAULT_CONFIG[k])(v)
            except ValueError:
                to_save[k] = DEFAULT_CONFIG[k]
    with open(SETTINGS_FILE, "w") as f:
        json.dump(to_save, f, indent=4)

# Load configuration dict
current_config = load_settings()

# Expose settings as global variables for clean module level imports
DB_NAME = current_config["DB_NAME"]
DB_HOST = current_config["DB_HOST"]
DB_PORT = current_config["DB_PORT"]
DB_USER = current_config["DB_USER"]
DB_PASSWORD = current_config["DB_PASSWORD"]

LM_STUDIO_BASE_URL = current_config["LM_STUDIO_BASE_URL"]
CHAT_MODEL = current_config["CHAT_MODEL"]
EMBEDDING_MODEL = current_config["EMBEDDING_MODEL"]
EMBEDDING_DIM = current_config["EMBEDDING_DIM"]

CHUNK_SIZE = current_config["CHUNK_SIZE"]
CHUNK_OVERLAP = current_config["CHUNK_OVERLAP"]
TOP_K = current_config["TOP_K"]

MAX_TURNS_PER_CHAT = current_config["MAX_TURNS_PER_CHAT"]
MAX_CHATS = current_config["MAX_CHATS"]

def reload_config():
    """Dynamically reload global config parameters inside running sessions."""
    global DB_NAME, DB_HOST, DB_PORT, DB_USER, DB_PASSWORD
    global LM_STUDIO_BASE_URL, CHAT_MODEL, EMBEDDING_MODEL, EMBEDDING_DIM
    global CHUNK_SIZE, CHUNK_OVERLAP, TOP_K, MAX_TURNS_PER_CHAT, MAX_CHATS
    
    cfg = load_settings()
    DB_NAME = cfg["DB_NAME"]
    DB_HOST = cfg["DB_HOST"]
    DB_PORT = cfg["DB_PORT"]
    DB_USER = cfg["DB_USER"]
    DB_PASSWORD = cfg["DB_PASSWORD"]
    LM_STUDIO_BASE_URL = cfg["LM_STUDIO_BASE_URL"]
    CHAT_MODEL = cfg["CHAT_MODEL"]
    EMBEDDING_MODEL = cfg["EMBEDDING_MODEL"]
    EMBEDDING_DIM = cfg["EMBEDDING_DIM"]
    CHUNK_SIZE = cfg["CHUNK_SIZE"]
    CHUNK_OVERLAP = cfg["CHUNK_OVERLAP"]
    TOP_K = cfg["TOP_K"]
    MAX_TURNS_PER_CHAT = cfg["MAX_TURNS_PER_CHAT"]
    MAX_CHATS = cfg["MAX_CHATS"]
