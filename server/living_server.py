"""
Γλαφυρά / Living Reality — Main Chat Server
AI companion platform with character management and persistent memory.

Architecture:
- FastAPI backend
- SQLite for user data and history
- ChromaDB for vector memory
- WebSocket for real-time
- Multi-provider AI with automatic fallback

Features:
- User authentication (guest/free/premium)
- Custom character creation with family relations
- AI avatar generation
- Persistent memory and summaries
- Message rate limiting
- NSFW content mode (premium only)
"""

import os
import time
import re
import json
import hashlib
import logging
from contextlib import asynccontextmanager
from typing import Optional, List, Dict

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
import aiosqlite
import httpx
from cachetools import TTLCache
import chromadb
from chromadb.config import Settings

# ============================================
# LOGGING
# ============================================
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("living_reality")
load_dotenv()

# ============================================
# CONFIGURATION
# ============================================

class Config:
    """Server configuration from environment variables."""
    # AI Provider 1 (primary)
    AI1_AUTH = os.getenv("AI_1_AUTH", "")
    AI1_RQUID = os.getenv("AI_1_RQUID", "")
    AI1_URL = os.getenv("AI_1_URL", "")
    AI1_TOKEN_URL = os.getenv("AI_1_TOKEN_URL", "")
    AI1_MODEL = os.getenv("AI_1_MODEL", "default")
    AI1_SCOPE = os.getenv("AI_1_SCOPE", "")
    
    # AI Provider 2 (backup)
    AI2_KEYS = [k.strip() for k in os.getenv("AI_2_KEYS", "").split(",") if k.strip()]
    AI2_URL = os.getenv("AI_2_URL", "")
    AI2_MODEL = os.getenv("AI_2_MODEL", "default")
    
    # Server
    PORT = int(os.getenv("SERVER_PORT", "8001"))
    DB_PATH = os.getenv("DB_PATH", "./data/database.db")
    CHROMA_PATH = os.getenv("CHROMA_PATH", "./data/chroma")
    CORS_ORIGINS = os.getenv("CORS_ORIGINS", "*").split(",")
    
    # Model parameters
    DEFAULT_MAX_TOKENS = int(os.getenv("DEFAULT_MAX_TOKENS", "800"))
    DEFAULT_TEMPERATURE = float(os.getenv("DEFAULT_TEMPERATURE", "1.0"))
    MAX_HISTORY = int(os.getenv("MAX_HISTORY", "30"))
    SUMMARY_INTERVAL = int(os.getenv("SUMMARY_INTERVAL", "8"))

# ============================================
# APPLICATION STATE
# ============================================

class AppState:
    def __init__(self):
        self.db = None
        self.http = None
        self.sessions = TTLCache(maxsize=1000, ttl=3600)
        self.ai1_token = None
        self.ai1_token_time = 0
        self.ai2_key_index = 0
        self.prompt_cache = {}
        self.chroma = None
        self.config_cache = {}
        self.replacements_cache = {}

state = AppState()

# ============================================
# DATABASE HELPERS
# ============================================

async def get_config(key: str, default=None):
    """Get config value from database."""
    try:
        if key in state.config_cache:
            return state.config_cache[key]
        cur = await state.db.execute(
            "SELECT value FROM system_config WHERE key=?", (key,))
        row = await cur.fetchone()
        value = row[0] if row else default
        state.config_cache[key] = value
        return value
    except:
        return default

async def get_prompt(key: str, default=None):
    """Get prompt template from database."""
    try:
        cur = await state.db.execute(
            "SELECT value FROM prompts WHERE key=?", (key,))
        row = await cur.fetchone()
        return row[0] if row else default
    except:
        return default

async def get_replacements(direction: str) -> List[tuple]:
    """Get text replacements for content filtering."""
    try:
        cache_key = f"repl_{direction}"
        if cache_key in state.replacements_cache:
            return state.replacements_cache[cache_key]
        cur = await state.db.execute(
            "SELECT pattern, replacement FROM replacements "
            "WHERE direction=? AND is_active=1 ORDER BY priority",
            (direction,))
        replacements = [(row[0], row[1]) for row in await cur.fetchall()]
        state.replacements_cache[cache_key] = replacements
        return replacements
    except:
        return []

def apply_replacements(text: str, replacements: List[tuple]) -> str:
    """Apply regex replacements to text."""
    result = text
    for pattern, replacement in replacements:
        try:
            result = re.sub(pattern, replacement, result, flags=re.IGNORECASE)
        except:
            pass
    return result

# ============================================
# VECTOR MEMORY (ChromaDB)
# ============================================

def init_chroma():
    """Initialize ChromaDB persistent client."""
    os.makedirs(Config.CHROMA_PATH, exist_ok=True)
    state.chroma = chromadb.PersistentClient(
        path=Config.CHROMA_PATH,
        settings=Settings(anonymized_telemetry=False))

def get_collection(character: str):
    """Get or create collection for character."""
    try:
        return state.chroma.get_collection(f"memory_{character}")
    except:
        return state.chroma.create_collection(
            name=f"memory_{character}",
            metadata={"hnsw:space": "cosine"})

def text_to_embed(text: str, dim: int = 128) -> List[float]:
    """Convert text to vector embedding (simple hash-based)."""
    t = text.lower().strip()[:400]
    return [(hash(f"{t}_{i}") % 10000) / 10000.0 for i in range(dim)]

def add_to_memory(character: str, role: str, text: str):
    """Add message to vector memory."""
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
    """Search similar memories."""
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
# DATABASE INITIALIZATION
# ============================================

async def init_sql():
    """Initialize database tables."""
    tables = [
        """CREATE TABLE IF NOT EXISTS long_memory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            character_name TEXT NOT NULL,
            user_id TEXT NOT NULL,
            fact TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""",
        """CREATE TABLE IF NOT EXISTS dialog_summaries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            character_name TEXT NOT NULL,
            user_id TEXT NOT NULL,
            summary TEXT NOT NULL,
            msg_count INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""",
        """CREATE TABLE IF NOT EXISTS chat_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            character_name TEXT,
            role TEXT,
            content TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""",
    ]
    for table in tables:
        try:
            await state.db.execute(table)
        except Exception as e:
            logger.error(f"Table init error: {e}")
    await state.db.commit()

# ============================================
# APPLICATION LIFECYCLE
# ============================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize connections on startup."""
    state.http = httpx.AsyncClient(timeout=30, verify=False)
    state.db = await aiosqlite.connect(Config.DB_PATH)
    state.db.row_factory = aiosqlite.Row
    await state.db.execute("PRAGMA journal_mode=WAL")
    init_chroma()
    await init_sql()
    yield
    await state.http.aclose()
    await state.db.close()

app = FastAPI(
    title="Γλαφυρά / Living Reality",
    description="AI companion platform",
    version="1.0.0",
    lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=Config.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"])

# ============================================
# DATA MODELS
# ============================================

class ChatRequest(BaseModel):
    user_id: str = Field(max_length=100)
    message: str = Field(max_length=2000)
    character: str = Field(default="default", max_length=50)
    regenerate: bool = Field(default=False)

class CharacterCreate(BaseModel):
    user_id: str = Field(max_length=100)
    name: str = Field(max_length=50)
    display_name: str = Field(default="", max_length=100)
    age: int = Field(default=30)
    gender: str = Field(default="female", max_length=20)
    height: int = Field(default=165)
    weight: int = Field(default=60)
    hair: str = Field(default="", max_length=100)
    eyes: str = Field(default="", max_length=100)
    appearance: str = Field(default="", max_length=1000)
    personality: str = Field(default="", max_length=1000)
    occupation: str = Field(default="", max_length=200)
    hobby: str = Field(default="", max_length=200)
    greeting: str = Field(default="Hello!", max_length=500)
    relations: list = Field(default=[])
    avatar_url: str = Field(default="", max_length=500)

class RegisterRequest(BaseModel):
    username: str = Field(max_length=50)
    password: str = Field(max_length=100)
    email: str = Field(default="", max_length=100)

class LoginRequest(BaseModel):
    username: str
    password: str

# ============================================
# CHARACTER MANAGEMENT
# ============================================

async def get_character(name: str, user_id: Optional[str] = None) -> Dict:
    """Get character from cache or database."""
    cache_key = f"{user_id}_{name}" if user_id else name
    if cache_key in state.prompt_cache:
        c, t = state.prompt_cache[cache_key]
        if time.time() - t < 300:
            return c
    try:
        # User characters first
        if user_id:
            cur = await state.db.execute(
                "SELECT * FROM user_characters "
                "WHERE user_id=? AND name=? AND is_active=1",
                (user_id, name))
            row = await cur.fetchone()
            if row:
                cur = await state.db.execute(
                    "SELECT relation_type, target_name, target_age, target_gender "
                    "FROM character_relations WHERE user_id=? AND character_name=?",
                    (user_id, name))
                rels = [{"type": r[0], "name": r[1], "age": r[2], "gender": r[3]}
                        for r in await cur.fetchall()]
                char = {
                    "name": row["name"],
                    "age": row["age"] or 30,
                    "appearance": row["appearance"] or "",
                    "personality": row["personality"] or "",
                    "greeting": row["greeting"] or "Hello!",
                    "occupation": row["occupation"] or "",
                    "relations": rels,
                    "avatar_url": row["avatar_url"] or ""
                }
                state.prompt_cache[cache_key] = (char, time.time())
                return char
        # System characters
        cur = await state.db.execute(
            "SELECT * FROM characters WHERE name=? AND is_active=1", (name,))
        row = await cur.fetchone()
        if not row:
            return {"name": name, "age": 30, "personality": "", "greeting": "Hello!", "relations": []}
        char = {
            "name": row["name"],
            "age": row["age"] or 30,
            "personality": row["personality"] or "",
            "greeting": row["greeting"] or "Hello!",
            "relations": []
        }
        state.prompt_cache[cache_key] = (char, time.time())
        return char
    except:
        return {"name": name, "age": 30, "personality": "", "greeting": "Hello!", "relations": []}

# ============================================
# PROMPT BUILDING
# ============================================

def get_time_context() -> str:
    """Get current time context in English."""
    now = time.localtime()
    months = ["January", "February", "March", "April", "May", "June",
              "July", "August", "September", "October", "November", "December"]
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    return f"Today is {days[now.tm_wday]}, {now.tm_mday} {months[now.tm_mon-1]}"

def format_relations(relations: List[Dict]) -> str:
    """Format character relations for prompt."""
    parts = []
    mapping = {
        "husband": "Husband", "wife": "Wife", "daughter": "Daughter",
        "son": "Son", "brother": "Brother", "sister": "Sister",
        "mother": "Mother", "father": "Father", "lover": "Lover"
    }
    for r in relations:
        label = mapping.get(r.get("type", ""), r.get("type", ""))
        age = r.get("age", 0) or 0
        parts.append(f"{label}: {r['name']} ({age} years old)")
    return ", ".join(parts)

async def build_prompt(char: Dict, history: List[Dict], msg: str,
                       memory_results: List[str], summary: str,
                       long_facts: List[str]) -> str:
    """Build system prompt for AI model."""
    template = await get_prompt('system_prompt_template',
        '{time_context}\n\nYou are {name}, {age} years old. '
        'Personality: {personality}. Relations: {relations}\n\n'
        '=== COMMUNICATION RULES ===\n'
        '1. Respond naturally to greetings.\n'
        '2. Describe actions and setting when appropriate.\n'
        '3. Remember context and use it in future messages.\n'
        '4. Stay in character at all times.\n\n'
        'Message: {message}')

    context_parts = []
    if history:
        recent = history[-20:]
        dialog_lines = []
        for h in recent:
            role_label = "You" if h.get("role") == "assistant" else "User"
            dialog_lines.append(f"{role_label}: {h['content'][:300]}")
        context_parts.append("[DIALOG]\n" + "\n".join(dialog_lines))

    if memory_results:
        context_parts.append("[MEMORY]\n" + "\n".join(f"- {m[:200]}" for m in memory_results[:3]))
    if summary:
        context_parts.append(f"[SUMMARY]\n{summary}")
    if long_facts:
        context_parts.append("[FACTS]\n" + "\n".join(f"- {f}" for f in long_facts[-5:]))

    context = "\n\n".join(context_parts)
    relations_text = format_relations(char.get("relations", []))

    return template.format(
        name=char.get('name', ''),
        age=char.get('age', 30),
        personality=char.get('personality', ''),
        relations=relations_text,
        context=context,
        message=msg,
        time_context=get_time_context())

# ============================================
# AI PROVIDERS
# ============================================

async def get_ai1_token() -> Optional[str]:
    """Get access token for AI provider 1."""
    if state.ai1_token and time.time() - state.ai1_token_time < 1700:
        return state.ai1_token
    try:
        r = await state.http.post(
            Config.AI1_TOKEN_URL,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Authorization": f"Basic {Config.AI1_AUTH}",
                "RqUID": Config.AI1_RQUID},
            data={"scope": Config.AI1_SCOPE})
        if r.status_code == 200:
            state.ai1_token = r.json().get("access_token")
            state.ai1_token_time = time.time()
            return state.ai1_token
    except:
        pass
    return None

async def call_ai_provider1(msg: str, history: List[Dict], character: str,
                            memory_results: List[str], summary: str,
                            long_facts: List[str], user_id: str) -> tuple:
    """Call primary AI provider."""
    token = await get_ai1_token()
    if not token:
        return None, "error"
    char = await get_character(character)
    prompt = await build_prompt(char, history, msg, memory_results, summary, long_facts)
    messages = [{"role": "system", "content": prompt}]
    messages.extend([{"role": h["role"], "content": h["content"]} for h in history[-20:]])
    messages.append({"role": "user", "content": msg})
    try:
        async with state.http.stream(
            "POST", Config.AI1_URL,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {token}"},
            json={"model": Config.AI1_MODEL, "messages": messages,
                  "max_tokens": Config.DEFAULT_MAX_TOKENS,
                  "temperature": Config.DEFAULT_TEMPERATURE,
                  "stream": True}) as r:
            if r.status_code == 200:
                text = ""
                async for line in r.aiter_lines():
                    if line.startswith("data: "):
                        c = line[6:]
                        if c == "[DONE]":
                            break
                        try:
                            text += json.loads(c)["choices"][0].get("delta", {}).get("content", "")
                        except:
                            pass
                if text and len(text) > 10:
                    return text, "provider1"
    except:
        pass
    return None, "error"

async def call_ai_provider2(msg: str, history: List[Dict], character: str,
                            memory_results: List[str], summary: str,
                            long_facts: List[str], user_id: str) -> tuple:
    """Call backup AI provider."""
    if not Config.AI2_KEYS:
        return None, "error"
    char = await get_character(character)
    prompt = await build_prompt(char, history, msg, memory_results, summary, long_facts)
    messages = [{"role": "system", "content": prompt}]
    messages.extend([{"role": h["role"], "content": h["content"]} for h in history[-20:]])
    messages.append({"role": "user", "content": msg})
    for _ in range(len(Config.AI2_KEYS)):
        key = Config.AI2_KEYS[state.ai2_key_index]
        state.ai2_key_index = (state.ai2_key_index + 1) % len(Config.AI2_KEYS)
        try:
            async with state.http.stream(
                "POST", Config.AI2_URL,
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {key}"},
                json={"model": Config.AI2_MODEL, "messages": messages,
                      "max_tokens": Config.DEFAULT_MAX_TOKENS,
                      "temperature": Config.DEFAULT_TEMPERATURE,
                      "stream": True}) as r:
                if r.status_code == 429:
                    continue
                if r.status_code == 200:
                    text = ""
                    async for line in r.aiter_lines():
                        if line.startswith("data: "):
                            c = line[6:]
                            if c == "[DONE]":
                                break
                            try:
                                text += json.loads(c)["choices"][0].get("delta", {}).get("content", "")
                            except:
                                pass
                    if text and len(text) > 10:
                        return text, "provider2"
        except:
            pass
    return None, "error"

# ============================================
# CHAT ENDPOINT
# ============================================

@app.post("/chat")
async def chat(req: ChatRequest):
    """Process chat message."""
    sk = f"{req.user_id}_{req.character}"
    if sk not in state.sessions:
        state.sessions[sk] = {"history": [], "counter": 0, "summary": "", "facts": []}

    sess = state.sessions[sk]
    history = sess["history"]
    sess["counter"] += 1

    memory = search_memory(req.character, req.message)

    # Try backup provider first, then primary
    raw, src = await call_ai_provider2(
        req.message, history, req.character, memory,
        sess.get("summary", ""), sess.get("facts", []), req.user_id)
    if not raw:
        raw, src = await call_ai_provider1(
            req.message, history, req.character, memory,
            sess.get("summary", ""), sess.get("facts", []), req.user_id)
    if not raw:
        raw, src = "Hello! How can I help?", "fallback"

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

# ============================================
# CHARACTER API
# ============================================

@app.get("/characters")
async def get_characters():
    """Get all active characters."""
    try:
        cur = await state.db.execute("SELECT * FROM characters WHERE is_active=1")
        chars = []
        for row in await cur.fetchall():
            cur2 = await state.db.execute(
                "SELECT relation_type, target_name, target_age, target_gender "
                "FROM character_relations WHERE character_name=?",
                (row["name"],))
            rels = [{"type": r[0], "name": r[1], "age": r[2], "gender": r[3]}
                    for r in await cur2.fetchall()]
            chars.append({
                "name": row["name"],
                "age": row["age"],
                "personality": row["personality"] or "",
                "greeting": row["greeting"] or "Hello!",
                "relations": rels})
        return chars
    except:
        return []

@app.post("/user-characters")
async def create_user_character(char: CharacterCreate):
    """Create custom user character."""
    try:
        await state.db.execute(
            """INSERT OR REPLACE INTO user_characters
            (user_id, name, display_name, age, gender, height, weight,
             hair, eyes, appearance, personality, occupation, hobby,
             greeting, avatar_url, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, CURRENT_TIMESTAMP)""",
            (char.user_id, char.name, char.display_name or char.name,
             char.age, char.gender, char.height, char.weight,
             char.hair, char.eyes, char.appearance, char.personality,
             char.occupation, char.hobby, char.greeting, char.avatar_url))

        await state.db.execute(
            "DELETE FROM character_relations WHERE user_id=? AND character_name=?",
            (char.user_id, char.name))
        for r in char.relations:
            await state.db.execute(
                """INSERT INTO character_relations
                (user_id, character_name, relation_type, target_name,
                 target_age, target_gender)
                VALUES (?,?,?,?,?,?)""",
                (char.user_id, char.name, r.get("type", ""),
                 r.get("name", ""), r.get("age", 0), r.get("gender", "")))

        await state.db.commit()

        # Generate avatar
        try:
            logger.info(f"Generating avatar for {char.name}")
            prompt = (f"Portrait of a {char.age} year old "
                      f"{char.gender}, {char.hair}, {char.eyes} eyes")
            if char.occupation:
                prompt += f", {char.occupation}"
            prompt += ", professional photo"

            token = await get_ai1_token()
            if token:
                import httpx as _httpx
                async with _httpx.AsyncClient(timeout=120, verify=False) as client:
                    r = await client.post(
                        Config.AI1_URL,
                        headers={"Authorization": f"Bearer {token}",
                                 "Content-Type": "application/json"},
                        json={"model": Config.AI1_MODEL,
                              "messages": [{"role": "user", "content": prompt}],
                              "function_call": "auto"})
                    if r.status_code == 200:
                        data = r.json()
                        msg = data.get("choices", [{}])[0].get("message", {}).get("content", "")
                        img_ids = re.findall(r'<img src="([0-9a-f-]+)"', msg)
                        if img_ids:
                            img_r = await client.get(
                                f"{Config.AI1_URL.replace('/chat/completions','')}/files/{img_ids[0]}/content",
                                headers={"Authorization": f"Bearer {token}"})
                            if img_r.status_code == 200 and len(img_r.content) > 1000:
                                img_path = f"./avatars/{char.user_id}_{char.name}.jpg"
                                os.makedirs("./avatars", exist_ok=True)
                                with open(img_path, "wb") as f:
                                    f.write(img_r.content)
                                avatar_url = f"/avatars/{char.user_id}_{char.name}.jpg"
                                await state.db.execute(
                                    "UPDATE user_characters SET avatar_url=? "
                                    "WHERE user_id=? AND name=?",
                                    (avatar_url, char.user_id, char.name))
                                await state.db.commit()
                                logger.info(f"Avatar generated for {char.name}")
        except Exception as e:
            logger.error(f"Avatar generation failed: {e}")

        return {"status": "ok", "name": char.name}
    except Exception as e:
        return {"error": str(e)}

# ============================================
# AUTHENTICATION API
# ============================================

@app.post("/register")
async def register(req: RegisterRequest):
    """Register new user."""
    try:
        password_hash = hashlib.sha256(req.password.encode()).hexdigest()
        await state.db.execute(
            "INSERT INTO users (username, password_hash, email) VALUES (?,?,?)",
            (req.username, password_hash, req.email))
        await state.db.commit()
        return {"status": "ok", "username": req.username}
    except Exception as e:
        return {"error": str(e)}

@app.post("/login")
async def login(req: LoginRequest):
    """Authenticate user."""
    try:
        password_hash = hashlib.sha256(req.password.encode()).hexdigest()
        cur = await state.db.execute(
            "SELECT * FROM users WHERE username=? AND password_hash=? AND is_active=1",
            (req.username, password_hash))
        row = await cur.fetchone()
        if not row:
            return {"status": "error", "error": "Invalid credentials"}
        return {
            "status": "ok",
            "user": {
                "username": row["username"],
                "plan": row["plan"],
                "messages_limit": row["messages_limit"]}}
    except Exception as e:
        return {"error": str(e)}

# ============================================
# HEALTH CHECK
# ============================================

@app.get("/health")
async def health():
    """Health check endpoint."""
    return {
        "status": "ok",
        "version": "1.0.0",
        "chromadb": state.chroma is not None}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=Config.PORT, log_level="info")
