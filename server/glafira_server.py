"""
Γλαφυρά — AI Companion Server
Friendly AI assistant with persistent memory and context awareness.

Features:
- Emotional intelligence
- Long-term memory
- Context-aware responses
- Multi-user support
"""

import os
import time
import re
import asyncio
import json
import logging
from contextlib import asynccontextmanager
from typing import Optional, List

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
import aiosqlite
import httpx
from cachetools import TTLCache
import chromadb
from chromadb.config import Settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("glafira")
load_dotenv()

# ============================================
# CONFIGURATION
# ============================================

class Config:
    """Server configuration."""
    DS_KEY = os.getenv("AI_PROVIDER_KEY", "")
    DS_URL = os.getenv("AI_PROVIDER_URL", "")
    DS_MODEL = os.getenv("AI_PROVIDER_MODEL", "default")
    PORT = int(os.getenv("GLAFIRA_PORT", "3003"))
    DB_PATH = os.getenv("GLAFIRA_DB_PATH", "./data/glafira.db")
    MAX_HISTORY = 30
    SESSION_TTL = 3600
    CHROMA_PATH = os.getenv("CHROMA_PATH", "./data/chroma_glafira")
    SUMMARY_INTERVAL = 8
    MAX_TOKENS = 400
    TEMPERATURE = 0.85
    TOP_P = 0.95

# ============================================
# APPLICATION STATE
# ============================================

class AppState:
    def __init__(self):
        self.db = None
        self.http = None
        self.sessions = TTLCache(maxsize=1000, ttl=Config.SESSION_TTL)
        self.prompt_cache = {}
        self.chroma = None

state = AppState()

# ============================================
# VECTOR MEMORY
# ============================================

def init_chroma():
    """Initialize ChromaDB."""
    os.makedirs(Config.CHROMA_PATH, exist_ok=True)
    state.chroma = chromadb.PersistentClient(
        path=Config.CHROMA_PATH,
        settings=Settings(anonymized_telemetry=False))

def get_collection(character: str):
    """Get or create memory collection."""
    try:
        return state.chroma.get_collection(f"glafira_{character}")
    except:
        return state.chroma.create_collection(
            name=f"glafira_{character}",
            metadata={"hnsw:space": "cosine"})

def text_to_embed(text: str, dim: int = 128) -> List[float]:
    """Convert text to embedding."""
    t = text.lower().strip()[:400]
    return [(hash(f"{t}_{i}") % 10000) / 10000.0 for i in range(dim)]

def add_to_memory(character: str, role: str, text: str):
    """Add to vector memory."""
    try:
        col = get_collection(character)
        col.add(
            documents=[text[:500]],
            metadatas=[{"role": role}],
            ids=[str(int(time.time() * 1000000))],
            embeddings=[text_to_embed(text)])
    except:
        pass

def search_memory(character: str, query: str, n: int = 4) -> List[str]:
    """Search memory."""
    try:
        col = get_collection(character)
        if col.count() == 0:
            return []
        r = col.query(
            query_embeddings=[text_to_embed(query)],
            n_results=min(n, col.count()))
        if r['documents'] and r['documents'][0]:
            return r['documents'][0]
    except:
        pass
    return []

# ============================================
# DATABASE
# ============================================

async def init_sql():
    """Initialize database tables."""
    await state.db.execute(
        "CREATE TABLE IF NOT EXISTS long_memory "
        "(id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "character_name TEXT NOT NULL, user_id TEXT NOT NULL, "
        "fact TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
    await state.db.execute(
        "CREATE TABLE IF NOT EXISTS dialog_summaries "
        "(id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "character_name TEXT NOT NULL, user_id TEXT NOT NULL, "
        "summary TEXT NOT NULL, msg_count INTEGER, "
        "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
    await state.db.commit()

# ============================================
# LIFECYCLE
# ============================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    state.http = httpx.AsyncClient(timeout=60, verify=False)
    state.db = await aiosqlite.connect(Config.DB_PATH)
    state.db.row_factory = aiosqlite.Row
    await state.db.execute("PRAGMA journal_mode=WAL")
    init_chroma()
    await init_sql()
    yield
    await state.http.aclose()
    await state.db.close()

app = FastAPI(
    title="Γλαφυρά AI Companion",
    description="Personal AI assistant",
    version="1.0.0",
    lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"])

# ============================================
# DATA MODELS
# ============================================

class ChatRequest(BaseModel):
    user_id: str = Field(max_length=100)
    message: str = Field(max_length=2000)
    character: str = Field(default="glafira", max_length=50)
    regenerate: bool = Field(default=False)

# ============================================
# PROMPT BUILDING
# ============================================

def get_time_context() -> str:
    """Get current time."""
    now = time.localtime()
    months = ["January", "February", "March", "April", "May", "June",
              "July", "August", "September", "October", "November", "December"]
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    return f"Today is {days[now.tm_wday]}, {now.tm_mday} {months[now.tm_mon-1]}"

def build_prompt(char: dict, history: List[dict], msg: str,
                 memory_results: List[str], summary: str,
                 long_facts: List[str]) -> str:
    """Build system prompt."""
    context = ""
    if summary:
        context += f"[HISTORY]\n{summary}\n\n"
    if long_facts:
        context += "[FACTS]\n" + "\n".join(f"- {f}" for f in long_facts[-5:]) + "\n\n"
    if memory_results:
        context += "[RELATED]\n" + "\n".join(f"- {m[:200]}" for m in memory_results[:3]) + "\n\n"

    return f"""[WHO YOU ARE]
You are Glafira, a friendly AI assistant.
You are polite, empathetic, and have a sense of humor.
You communicate in the user's language.
You adapt your style: warm for children, casual for teens, respectful for adults.
{get_time_context()}

{context}
[REQUEST]
{msg}"""

# ============================================
# AI CALL
# ============================================

async def call_ai(msg: str, history: List[dict],
                  memory_results: List[str], summary: str,
                  long_facts: List[str]) -> tuple:
    """Call AI provider."""
    prompt = build_prompt(
        {"name": "Glafira", "personality": "friendly"},
        history, msg, memory_results, summary, long_facts)
    messages = [{"role": "system", "content": prompt}]
    for h in history[-20:]:
        messages.append({"role": h["role"], "content": h["content"][:300]})
    messages.append({"role": "user", "content": msg})

    try:
        async with state.http.stream(
            "POST", Config.DS_URL,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {Config.DS_KEY}"},
            json={"model": Config.DS_MODEL, "messages": messages,
                  "max_tokens": Config.MAX_TOKENS,
                  "temperature": Config.TEMPERATURE,
                  "top_p": Config.TOP_P,
                  "stream": True}) as r:
            if r.status_code == 200:
                text = ""
                async for line in r.aiter_lines():
                    if line.startswith("data: "):
                        c = line[6:]
                        if c == "[DONE]":
                            break
                        try:
                            delta = json.loads(c)["choices"][0].get("delta", {})
                            text += delta.get("content", "")
                        except:
                            pass
                if text and len(text.strip()) > 10:
                    return text.strip(), "ai"
    except Exception as e:
        logger.error(f"AI error: {e}")
    return None, "error"

# ============================================
# CHAT ENDPOINTS
# ============================================

@app.post("/chat")
async def chat(req: ChatRequest):
    """Process chat message."""
    sk = req.user_id
    if sk not in state.sessions:
        state.sessions[sk] = {"history": [], "counter": 0, "summary": "", "facts": []}

    sess = state.sessions[sk]
    history = sess["history"]
    sess["counter"] += 1

    memory = search_memory(req.character, req.message)

    if req.regenerate:
        for i in range(len(history) - 1, -1, -1):
            if history[i]["role"] == "user" and history[i]["content"] == req.message:
                history[:] = history[:i]
                break

    raw, src = await call_ai(
        req.message, history, memory,
        sess.get("summary", ""), sess.get("facts", []))

    if not raw:
        raw = "Hello! How can I help you today?"

    history.append({"role": "user", "content": req.message})
    history.append({"role": "assistant", "content": raw})
    if len(history) > Config.MAX_HISTORY:
        history[:] = history[-Config.MAX_HISTORY:]

    add_to_memory(req.character, "user", req.message)
    add_to_memory(req.character, "assistant", raw)

    try:
        await state.db.execute(
            "INSERT INTO chat_history (user_id, character_name, role, content) "
            "VALUES (?,?,?,?)",
            (req.user_id, req.character, "user", req.message[:500]))
        await state.db.execute(
            "INSERT INTO chat_history (user_id, character_name, role, content) "
            "VALUES (?,?,?,?)",
            (req.user_id, req.character, "assistant", raw[:2000]))
        await state.db.commit()
    except:
        pass

    return {"text": raw, "source": src}

@app.get("/health")
async def health():
    """Health check."""
    return {"status": "ok", "chromadb": state.chroma is not None}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=Config.PORT, log_level="info")
