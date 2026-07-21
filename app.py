import streamlit as st
import sys
import os
import psycopg
import urllib.request
import json
from openai import OpenAI

import config
import db
import query

# Set Page Config
st.set_page_config(
    page_title="Local RAG System",
    page_icon="🧠",
    layout="wide"
)

# Ensure configuration matches settings.json
config.reload_config()

# Ensure local sources directory exists
os.makedirs("sources", exist_ok=True)

# --- Database Helpers ---
def get_ingested_files():
    """Retrieve distinct ingested document paths from PostgreSQL."""
    try:
        with db.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT DISTINCT source_path FROM documents ORDER BY source_path;")
                return [row[0] for row in cur.fetchall()]
    except Exception:
        return []

# --- Diagnostics Module ---
def run_diagnostics():
    """Verify that PostgreSQL database and LM Studio local server are online and properly configured."""
    status = {"db": "OK", "lm_studio": "OK", "errors": []}
    
    # 1. Check PostgreSQL connection
    try:
        conn = psycopg.connect(
            host=config.DB_HOST,
            port=config.DB_PORT,
            user=config.DB_USER,
            password=config.DB_PASSWORD,
            dbname=config.DB_NAME,
            connect_timeout=2
        )
        # Check if table exists
        with conn.cursor() as cur:
            cur.execute("""
                SELECT EXISTS (
                    SELECT FROM information_schema.tables 
                    WHERE table_name = 'documents'
                );
            """)
            table_exists = cur.fetchone()[0]
            if not table_exists:
                status["db"] = "ERROR_SCHEMA"
                status["errors"].append(
                    "Schema not initialized. Run start script or `db.py` to create the pgvector extension and tables."
                )
        conn.close()
    except psycopg.OperationalError as e:
        status["db"] = "ERROR"
        err_str = str(e)
        if "connection refused" in err_str.lower() or "timeout" in err_str.lower():
            status["errors"].append(
                f"Can't connect to the database. PostgreSQL is offline on {config.DB_HOST}:{config.DB_PORT}."
            )
        elif "password authentication failed" in err_str.lower():
            status["errors"].append(
                "PostgreSQL authentication failed: Invalid username or password. Check credentials in Settings."
            )
        elif f'database "{config.DB_NAME}" does not exist' in err_str.lower():
            status["errors"].append(
                f"Database '{config.DB_NAME}' does not exist. Run the startup script to create it."
            )
        else:
            status["errors"].append(f"PostgreSQL connection error: {err_str}")
    except Exception as e:
        status["db"] = "ERROR"
        status["errors"].append(f"Unexpected database error: {e}")

    # 2. Check LM Studio Local Server
    try:
        url = f"{config.LM_STUDIO_BASE_URL}/models"
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=2) as response:
            data = json.loads(response.read().decode())
            models = data.get("data", [])
            if not models:
                status["lm_studio"] = "ERROR_NO_MODELS"
                status["errors"].append(
                    "No models are loaded in LM Studio. Load chat and embedding models in LM Studio and try again."
                )
            else:
                loaded_ids = [m.get("id") for m in models]
                
                # Check for chat model
                chat_loaded = any(config.CHAT_MODEL in m_id for m_id in loaded_ids)
                if not chat_loaded:
                    status["lm_studio"] = "ERROR_CHAT_MODEL"
                    status["errors"].append(
                        f"Chat model '{config.CHAT_MODEL}' is not loaded in LM Studio. "
                        f"Currently loaded: {loaded_ids}. Please load it or update settings."
                    )
                
                # Check for embedding model
                embed_loaded = any(config.EMBEDDING_MODEL in m_id for m_id in loaded_ids)
                if not embed_loaded:
                    status["lm_studio"] = "ERROR_EMBED_MODEL"
                    status["errors"].append(
                        f"Embedding model '{config.EMBEDDING_MODEL}' is not loaded in LM Studio. "
                        f"Currently loaded: {loaded_ids}. Please load it or update settings."
                    )
    except urllib.error.URLError as e:
        status["lm_studio"] = "ERROR_UNREACHABLE"
        status["errors"].append(
            f"Can't reach LM Studio at {config.LM_STUDIO_BASE_URL}. "
            "Open LM Studio -> Developer -> Local Server and ensure it is Running."
        )
    except Exception as e:
        status["lm_studio"] = "ERROR"
        status["errors"].append(f"Unexpected LM Studio error: {e}")
        
    return status

# Run diagnostics
diag_status = run_diagnostics()

# Title
st.title("🧠 Local RAG Chat Interface")

# Error/Warning Banner Displays
if diag_status["errors"]:
    for err in diag_status["errors"]:
        st.error(err)
    st.info("💡 You can fix configuration issues in the Settings panel in the sidebar.")

# --- Sidebar: File Upload & Ingestion ---
st.sidebar.header("📁 Document Management")

# Multiple File Uploader
uploaded_files = st.sidebar.file_uploader(
    "Upload Files (.txt, .md, .pdf)",
    type=["txt", "md", "pdf"],
    accept_multiple_files=True,
    disabled=diag_status["db"] != "OK"
)

if uploaded_files:
    for uploaded_file in uploaded_files:
        save_path = os.path.join("sources", uploaded_file.name)
        # Avoid unnecessary re-writes
        file_bytes = uploaded_file.getbuffer()
        with open(save_path, "wb") as f:
            f.write(file_bytes)
            
        # Ingest file dynamically
        try:
            with st.sidebar.spinner(f"Ingesting {uploaded_file.name}..."):
                with db.get_connection() as conn:
                    import ingest
                    ingest.ingest_file(save_path, conn)
            st.sidebar.success(f"Ingested: {uploaded_file.name}")
        except Exception as e:
            st.sidebar.error(f"Failed to ingest {uploaded_file.name}: {e}")

st.sidebar.divider()

# --- Sidebar: Ingested File Selection & Constraints ---
st.sidebar.subheader("🔍 Search Scope Settings")
search_all = st.sidebar.checkbox("Search all files", value=True)

selected_files = []
ingested_list = get_ingested_files()

if ingested_list:
    if not search_all:
        st.sidebar.caption("Filter corpus search selection:")
        for file_path in ingested_list:
            basename = os.path.basename(file_path)
            if st.sidebar.checkbox(basename, value=True, key=f"filter_{file_path}"):
                selected_files.append(file_path)
    else:
        # Show all files checked and disabled
        for file_path in ingested_list:
            basename = os.path.basename(file_path)
            st.sidebar.checkbox(basename, value=True, disabled=True, key=f"disabled_{file_path}")
else:
    st.sidebar.info("No documents ingested yet. Upload some above.")

# --- Session State Initialization ---
if "messages" not in st.session_state:
    st.session_state.messages = []

# --- Render Chat History ---
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.write(msg["content"])
        if msg.get("citations"):
            st.markdown("**Cited Sources:**")
            for source, dist in msg["citations"]:
                st.caption(f"📁 {source} (Distance: {dist:.4f})")

# --- User Input & Retrieval Execution ---
input_disabled = len(diag_status["errors"]) > 0 or (not search_all and not selected_files)
if question := st.chat_input("Ask a question...", disabled=input_disabled):
    # Append user question to chat
    st.session_state.messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.write(question)
        
    # Generate RAG response
    with st.chat_message("assistant"):
        response_placeholder = st.empty()
        citations_placeholder = st.empty()
        
        try:
            with st.spinner("Searching knowledge base..."):
                # Retrieve relevant context using chosen search filters
                source_paths_filter = None if search_all else selected_files
                results = query.retrieve(question, source_paths=source_paths_filter)
                
            if not results:
                answer_text = "No matching document chunks found in the selected files. Please adjust search filters or ingest more text."
                response_placeholder.write(answer_text)
                st.session_state.messages.append({"role": "assistant", "content": answer_text})
            else:
                # Streaming answer generation
                with st.spinner("Reasoning and generating answer..."):
                    stream = query.generate_answer(question, results, stream=True)
                    
                    answer_text = ""
                    for chunk in stream:
                        answer_text += chunk
                        response_placeholder.write(answer_text)
                
                # Format citations
                citations = []
                cited_set = set()
                for path, idx, _, dist in results:
                    cited_set.add((path, dist))
                
                sorted_citations = sorted(cited_set, key=lambda x: x[1])
                
                # Render Citations below answer
                with citations_placeholder.container():
                    st.markdown("**Cited Sources:**")
                    for path, dist in sorted_citations:
                        st.caption(f"📁 {path} (Distance: {dist:.4f})")
                        citations.append((path, dist))
                
                # Save answer & citations to session state
                st.session_state.messages.append({
                    "role": "assistant",
                    "content": answer_text,
                    "citations": citations
                })
                
        except Exception as e:
            st.error(f"An error occurred during query execution: {e}")
            
# Show error warning if Search All is disabled and no files are selected
if not search_all and not selected_files and ingested_list:
    st.warning("⚠️ Search scope is restricted but no files are selected. Please check at least one file in the sidebar to enable chat.")
