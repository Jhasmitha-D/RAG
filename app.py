import streamlit as st
import sys
import os
import psycopg
import urllib.request
import json
from openai import OpenAI

import config
import converter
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

# Ensure local data directory exists (uploads and documents, ignored by git)
DATA_DIR = "data"
os.makedirs(DATA_DIR, exist_ok=True)

# --- Database & Session Helpers ---
def get_ingested_files():
    """Retrieve distinct ingested document paths from PostgreSQL."""
    try:
        with db.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT DISTINCT source_path FROM documents ORDER BY source_path;")
                return [row[0] for row in cur.fetchall()]
    except Exception:
        return []

def get_all_sessions():
    """Retrieve all unique session IDs from the PostgreSQL database."""
    try:
        with db.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT DISTINCT session_id FROM chat_sessions ORDER BY session_id;")
                sessions = [row[0] for row in cur.fetchall()]
                if not sessions:
                    sessions = ["Chat 1"]
                return sessions
    except Exception:
        return ["Chat 1"]

def get_session_messages(session_id):
    """Fetch history for a session ordered by turn index and creation date."""
    try:
        with db.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT role, content FROM chat_sessions 
                    WHERE session_id = %s 
                    ORDER BY turn_index ASC, created_at ASC;
                """, (session_id,))
                return [{"role": row[0], "content": row[1]} for row in cur.fetchall()]
    except Exception:
        return []

def save_message_to_db(session_id, role, content):
    """Save a message, enforcing the rolling window limit of 50 turns (100 messages)."""
    try:
        with db.get_connection() as conn:
            with conn.cursor() as cur:
                # 1. Count existing messages
                cur.execute("SELECT COUNT(*) FROM chat_sessions WHERE session_id = %s;", (session_id,))
                count = cur.fetchone()[0]
                
                # 2. If count >= 100 (50 turns), delete the oldest turn (2 messages)
                if count >= (config.MAX_TURNS_PER_CHAT * 2):
                    cur.execute("""
                        DELETE FROM chat_sessions 
                        WHERE id IN (
                            SELECT id FROM chat_sessions 
                            WHERE session_id = %s AND role != 'system'
                            ORDER BY turn_index ASC, created_at ASC 
                            LIMIT 2
                        );
                    """, (session_id,))
                
                # 3. Fetch max turn index to append
                cur.execute("SELECT COALESCE(MAX(turn_index), -1) FROM chat_sessions WHERE session_id = %s;", (session_id,))
                max_idx = cur.fetchone()[0]
                next_idx = max_idx + 1
                
                # 4. Insert message
                cur.execute("""
                    INSERT INTO chat_sessions (session_id, turn_index, role, content)
                    VALUES (%s, %s, %s, %s);
                """, (session_id, next_idx, role, content))
    except Exception as e:
        st.error(f"Failed to persist message to database: {e}")

def delete_session(session_id):
    """Remove all message history associated with a session ID."""
    try:
        with db.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM chat_sessions WHERE session_id = %s;", (session_id,))
    except Exception as e:
        st.error(f"Failed to delete session history: {e}")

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
                
                # Embeddings only come from LM Studio in the legacy setup (EMBEDDING_BACKEND=lmstudio)
                import embeddings
                embed_loaded = embeddings.BACKEND != "lmstudio" or any(config.EMBEDDING_MODEL in m_id for m_id in loaded_ids)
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

# --- Sidebar: Chat Sessions Manager ---
st.sidebar.header("💬 Chat Sessions")
sessions_list = get_all_sessions()

if "current_session" not in st.session_state:
    st.session_state.current_session = sessions_list[0]

# Adjust session selection if current_session is removed
if st.session_state.current_session not in sessions_list:
    st.session_state.current_session = sessions_list[0]

selected_session = st.sidebar.selectbox(
    "Active Session",
    sessions_list,
    index=sessions_list.index(st.session_state.current_session),
    disabled=diag_status["db"] != "OK"
)

if selected_session != st.session_state.current_session:
    st.session_state.current_session = selected_session
    st.rerun()

col1, col2 = st.sidebar.columns(2)
with col1:
    if st.button("➕ New Chat", disabled=len(sessions_list) >= config.MAX_CHATS or diag_status["db"] != "OK", use_container_width=True):
        for i in range(1, config.MAX_CHATS + 1):
            candidate = f"Chat {i}"
            if candidate not in sessions_list:
                save_message_to_db(candidate, "system", "Initialized")
                st.session_state.current_session = candidate
                st.rerun()
with col2:
    if st.button("🗑️ Delete", disabled=len(sessions_list) <= 1 or diag_status["db"] != "OK", use_container_width=True):
        delete_session(st.session_state.current_session)
        remaining = [s for s in sessions_list if s != st.session_state.current_session]
        st.session_state.current_session = remaining[0]
        st.rerun()

st.sidebar.divider()

# --- Sidebar: File Upload & Ingestion ---
st.sidebar.header("📁 Document Management")

# Multiple File Uploader
uploaded_files = st.sidebar.file_uploader(
    "Upload documents, images, audio, video or code",
    type=sorted(ext.lstrip(".") for exts in converter.TYPES.values() for ext in exts),
    accept_multiple_files=True,
    disabled=diag_status["db"] != "OK"
)

if "processed_uploads" not in st.session_state:
    st.session_state.processed_uploads = set()

if uploaded_files:
    new_files_to_process = []
    for uploaded_file in uploaded_files:
        file_id = f"{uploaded_file.name}_{uploaded_file.size}"
        if file_id not in st.session_state.processed_uploads:
            new_files_to_process.append((uploaded_file, file_id))
            
    if new_files_to_process:
        for uploaded_file, file_id in new_files_to_process:
            save_path = os.path.join(DATA_DIR, uploaded_file.name).replace(os.sep, "/")
            
            status_box = st.sidebar.empty()
            try:
                with status_box.container():
                    st.info(f"💾 Saving '{uploaded_file.name}' to data folder...")
                    file_bytes = uploaded_file.getbuffer()
                    with open(save_path, "wb") as f:
                        f.write(file_bytes)
                    
                    st.info(f"🔄 Converting '{uploaded_file.name}' to Markdown (skipped if unchanged)...")
                    md_path = converter.convert_and_save(save_path, root=DATA_DIR)

                    st.info(f"⚡ Ingesting and embedding '{uploaded_file.name}'...")
                    with db.get_connection() as conn:
                        import ingest
                        outcome = ingest.ingest_file(md_path, conn)
                        # Fill in tags/summaries a rate limit left out (here or in earlier uploads)
                        try:
                            ingest.catch_up(conn)
                        except Exception:
                            pass  # best effort; the next upload or ingest tries again

                    if outcome == "skipped":
                        st.success(f"✅ Already ingested (unchanged): {uploaded_file.name}")
                    else:
                        st.success(f"✅ Ingested: {uploaded_file.name}")
                    st.session_state.processed_uploads.add(file_id)
            except Exception as e:
                st.sidebar.error(f"❌ Failed to ingest {uploaded_file.name}: {e}")
                
        # Trigger Streamlit rerun to refresh search scope check boxes live
        st.rerun()

st.sidebar.divider()

# --- Sidebar: Ingested File Selection & Constraints ---
st.sidebar.subheader("🔍 Search Scope Settings")
search_all = st.sidebar.checkbox("Search all files", value=True, disabled=diag_status["db"] != "OK")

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
        for file_path in ingested_list:
            basename = os.path.basename(file_path)
            st.sidebar.checkbox(basename, value=True, disabled=True, key=f"disabled_{file_path}")
else:
    st.sidebar.info("No documents ingested yet. Upload some above.")

# --- Sidebar: Reset ingested data ---
with st.sidebar.expander("🗑️ Reset data"):
    st.caption("Removes stored chunks and the converted Markdown, so files are converted and "
               "ingested again next time. Your original files are kept.")
    if "reset_message" in st.session_state:
        st.success(st.session_state.pop("reset_message"))
    to_reset = st.multiselect("Files to reset", ingested_list,
                              format_func=lambda p: os.path.basename(p).removesuffix(".md"),
                              disabled=diag_status["db"] != "OK")
    if st.button("Reset selected", disabled=not to_reset):
        import ingest
        with db.get_connection() as conn:
            chunks = ingest.delete_rows(conn, to_reset)
        files = converter.remove_outputs(to_reset)
        st.session_state.reset_message = f"Reset {len(to_reset)} file(s): {chunks} chunks, {len(files)} Markdown file(s) removed."
        st.rerun()
    confirm_all = st.checkbox("I want to remove all ingested data", disabled=diag_status["db"] != "OK")
    if st.button("Reset all data", type="primary", disabled=not confirm_all):
        import ingest
        with db.get_connection() as conn:
            chunks = ingest.delete_rows(conn, None)
        files = converter.remove_outputs(None)
        st.session_state.reset_message = f"Reset everything: {chunks} chunks, {len(files)} Markdown file(s) removed."
        st.rerun()

st.sidebar.divider()

# --- Sidebar: System Configuration Panel ---
with st.sidebar.expander("⚙️ System Configuration"):
    current_settings = config.load_settings()
    
    with st.form("settings_form"):
        st.caption("⚡ Model configuration settings:")
        lm_url = st.text_input("LM Studio Base URL", value=current_settings["LM_STUDIO_BASE_URL"])
        chat_model = st.text_input("Chat Model", value=current_settings["CHAT_MODEL"])
        embed_model = st.text_input("Embedding Model", value=current_settings["EMBEDDING_MODEL"])
        embed_dim = st.number_input("Embedding Dimension", value=int(current_settings["EMBEDDING_DIM"]), min_value=1)
        
        st.caption("💾 Database configuration settings:")
        db_name = st.text_input("DB Name", value=current_settings["DB_NAME"])
        db_host = st.text_input("DB Host", value=current_settings["DB_HOST"])
        db_port = st.text_input("DB Port", value=current_settings["DB_PORT"])
        db_user = st.text_input("DB User", value=current_settings["DB_USER"])
        # Never pre-fill the password: the eye icon would reveal it. Blank = keep the current one.
        db_password = st.text_input("DB Password (leave blank to keep current)", value="", type="password")
        
        st.caption("📏 Chunking and Retrieval settings:")
        top_k = st.number_input("Top K Matches", value=int(current_settings["TOP_K"]), min_value=1)
        chunk_size = st.number_input("Chunk Size (characters)", value=int(current_settings["CHUNK_SIZE"]), min_value=1)
        chunk_overlap = st.number_input("Chunk Overlap (characters)", value=int(current_settings["CHUNK_OVERLAP"]), min_value=0)
        max_turns = st.number_input("Max Turns Per Chat", value=int(current_settings["MAX_TURNS_PER_CHAT"]), min_value=1)
        max_chats = st.number_input("Max Chat Sessions", value=int(current_settings["MAX_CHATS"]), min_value=1)
        
        save_clicked = st.form_submit_button("Save Settings")
        
        if save_clicked:
            updated_settings = {
                "LM_STUDIO_BASE_URL": lm_url.strip(),
                "CHAT_MODEL": chat_model.strip(),
                "EMBEDDING_MODEL": embed_model.strip(),
                "EMBEDDING_DIM": int(embed_dim),
                "DB_NAME": db_name.strip(),
                "DB_HOST": db_host.strip(),
                "DB_PORT": db_port.strip(),
                "DB_USER": db_user.strip(),
                "DB_PASSWORD": db_password or current_settings["DB_PASSWORD"],
                "TOP_K": int(top_k),
                "CHUNK_SIZE": int(chunk_size),
                "CHUNK_OVERLAP": int(chunk_overlap),
                "MAX_TURNS_PER_CHAT": int(max_turns),
                "MAX_CHATS": int(max_chats)
            }
            
            # Check if settings require a re-ingestion warning
            reingest = (
                updated_settings["EMBEDDING_MODEL"] != current_settings["EMBEDDING_MODEL"] or
                updated_settings["EMBEDDING_DIM"] != current_settings["EMBEDDING_DIM"] or
                updated_settings["CHUNK_SIZE"] != current_settings["CHUNK_SIZE"] or
                updated_settings["CHUNK_OVERLAP"] != current_settings["CHUNK_OVERLAP"]
            )
            
            config.save_settings(updated_settings)
            config.reload_config()
            
            st.success("Settings saved successfully!")
            if reingest:
                st.warning("⚠️ Ingestion parameters have changed. You must re-ingest files for these changes to take full effect.")
            st.rerun()

    if st.button("Reset to System Defaults", use_container_width=True):
        config.save_settings(config.DEFAULT_CONFIG)
        config.reload_config()
        st.success("Reset settings to system defaults.")
        st.rerun()

# --- Fetch Chat History ---
# Filter out structural initialization/system messages
raw_msgs = get_session_messages(st.session_state.current_session)
st.session_state.messages = [m for m in raw_msgs if m["role"] != "system"]

# --- Render Chat History ---
def format_friendly_error(e):
    """Format exceptions into user-friendly actionable diagnostic messages."""
    err_msg = str(e)
    # Check for Vulkan/GPU driver crashes inside LM Studio
    if "ErrorDeviceLost" in err_msg or "vk::Device" in err_msg or "fence" in err_msg.lower():
        return (
            "**LM Studio GPU engine crashed (Vulkan Device Lost / Out of VRAM).**\n\n"
            "This usually happens when your graphics card runs out of memory or driver times out under load.\n\n"
            "**Suggested Fixes:**\n"
            "- In LM Studio, go to the model configurations on the right pane.\n"
            "- **Decrease GPU Offload / GPU Layers** (load more layers into CPU RAM instead of VRAM).\n"
            "- Reload the active models, or restart LM Studio completely.\n"
            "- Ensure your system is not running other GPU-heavy tasks."
        )
    # Check for model not loaded/found errors
    elif "model_not_found" in err_msg or "400" in err_msg and "model" in err_msg.lower():
        return (
            "**Requested Model not found/loaded.**\n\n"
            "**Suggested Fixes:**\n"
            "- Confirm the model identifier inside **System Configuration** in the sidebar matches the loaded models.\n"
            "- Ensure both embedding and chat models are fully loaded in LM Studio."
        )
    # Connection/timeout checks
    elif "connection refused" in err_msg.lower() or "unreachable" in err_msg.lower():
        return (
            "**Could not connect to LM Studio.**\n\n"
            "**Suggested Fixes:**\n"
            "- Verify that LM Studio local server is running at http://localhost:1234.\n"
            "- Check your base URL in System Configuration settings."
        )
    return f"**Query execution failed:** {err_msg}"

# --- Render Chat History ---
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.write(msg["content"])

# --- User Input & Retrieval Execution ---
input_disabled = len(diag_status["errors"]) > 0 or (not search_all and not selected_files)
if question := st.chat_input("Ask a question...", disabled=input_disabled):
    # Append user question to view and save to DB
    with st.chat_message("user"):
        st.write(question)
    save_message_to_db(st.session_state.current_session, "user", question)
        
    # Generate RAG response
    with st.chat_message("assistant"):
        response_placeholder = st.empty()
        
        try:
            with st.spinner("Searching knowledge base..."):
                source_paths_filter = None if search_all else selected_files
                results = query.retrieve(question, source_paths=source_paths_filter)
                
            if not results:
                answer_text = "No matching document chunks found in the selected files. Please adjust search filters or ingest more text."
                response_placeholder.write(answer_text)
                save_message_to_db(st.session_state.current_session, "assistant", answer_text)
            else:
                # Streaming answer generation
                with st.spinner("Reasoning and generating answer..."):
                    stream = query.generate_answer(question, results, stream=True)
                    
                    answer_text = ""
                    for chunk in stream:
                        answer_text += chunk
                        response_placeholder.write(answer_text)
                
                # Format citations
                citations_str = "\n\n**Cited Sources:**\n"
                cited_set = set()
                for path, idx, _, dist in results:
                    cited_set.add((path, dist))
                
                for path, dist in sorted(cited_set, key=lambda x: x[1]):
                    citations_str += f"- {os.path.basename(path)} (Distance: {dist:.4f})\n"
                
                # Append citations directly to the displayed text and save it to DB
                full_response = answer_text + citations_str
                response_placeholder.write(full_response)
                
                save_message_to_db(st.session_state.current_session, "assistant", full_response)
                
            st.rerun()
                
        except Exception as e:
            st.error(format_friendly_error(e))
            
# Show error warning if Search All is disabled and no files are selected
if not search_all and not selected_files and ingested_list:
    st.warning("⚠️ Search scope is restricted but no files are selected. Please check at least one file in the sidebar to enable chat.")
