"""Glafira v2 — Friendly AI Chat"""
import os, time, re, asyncio, json as j
from contextlib import asynccontextmanager
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
import aiosqlite, httpx
from cachetools import TTLCache
import logging
import chromadb
from chromadb.config import Settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("living_reality")
load_dotenv(dotenv_path="/var/www/your-app/.env.living")

class Config:
    DS_KEY = os.getenv("CLOUD_API_KEY", "NzAyNjQwNDYtNjVkNy00ZTg1LThiZDEtNGY3NDhhYzkzMGJm.1a1694ab4dfdae669cded548ec944f93")
    DS_URL = "https://foundation-models.api.cloud.ru/v1/chat/completions"
    DS_MODEL = "deepseek-ai/DeepSeek-V4-Pro"
    PORT = 3003
    DB_PATH = "/var/www/html/noeron/spectr-static/server/spectr_v2.db"
    MAX_HISTORY = 30
    SESSION_TTL = 3600
    CHROMA_PATH = "/var/www/your-app/chroma_glafira"
    SUMMARY_INTERVAL = 8
    # Параметры генерации
    MAX_TOKENS = 400
    TEMPERATURE = 0.85
    TOP_P = 0.95

class AppState:
    def __init__(self):
        self.db = None; self.http = None
        self.sessions = TTLCache(maxsize=1000, ttl=Config.SESSION_TTL)
        self.prompt_cache = {}
        self.chroma = None

state = AppState()

def init_chroma():
    os.makedirs(Config.CHROMA_PATH, exist_ok=True)
    state.chroma = chromadb.PersistentClient(path=Config.CHROMA_PATH, settings=Settings(anonymized_telemetry=False))

def get_collection(character):
    try: return state.chroma.get_collection(f"lr_{character}")
    except: return state.chroma.create_collection(name=f"lr_{character}", metadata={"hnsw:space": "cosine"})

def text_to_embed(text, dim=128):
    t = text.lower().strip()[:400]
    return [(hash(f"{t}_{i}") % 10000) / 10000.0 for i in range(dim)]

def add_to_memory(character, role, text):
    try:
        col = get_collection(character)
        col.add(documents=[text[:500]], metadatas=[{"role": role}], ids=[str(int(time.time() * 1000000))], embeddings=[text_to_embed(text)])
    except: pass

def search_memory(character, query, n=4):
    try:
        col = get_collection(character)
        if col.count() == 0: return []
        r = col.query(query_embeddings=[text_to_embed(query)], n_results=min(n, col.count()))
        if r['documents'] and r['documents'][0]: return r['documents'][0]
    except: pass
    return []

async def init_sql():
    await state.db.execute("CREATE TABLE IF NOT EXISTS lr_long_memory (id INTEGER PRIMARY KEY AUTOINCREMENT, character_name TEXT NOT NULL, user_id TEXT NOT NULL, fact TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
    await state.db.execute("CREATE TABLE IF NOT EXISTS lr_dialog_summaries (id INTEGER PRIMARY KEY AUTOINCREMENT, character_name TEXT NOT NULL, user_id TEXT NOT NULL, summary TEXT NOT NULL, msg_count INTEGER, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
    await state.db.commit()

@asynccontextmanager
async def lifespan(app):
    state.http = httpx.AsyncClient(timeout=60, verify=False)
    state.db = await aiosqlite.connect(Config.DB_PATH); state.db.row_factory = aiosqlite.Row
    await state.db.execute("PRAGMA journal_mode=WAL")
    init_chroma(); await init_sql()
    yield; await state.http.aclose(); await state.db.close()

app = FastAPI(lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

async def get_character(name):
    if name in state.prompt_cache:
        c, t = state.prompt_cache[name]
        if time.time()-t < 300: return c
    cur = await state.db.execute("SELECT * FROM lr_characters WHERE name=? AND is_active=1",(name,))
    row = await cur.fetchone()
    if not row: return {"name":name,"age":30,"personality":"","greeting":"Hi!","relations":[]}
    cur = await state.db.execute("SELECT relation_type,target_name,target_age,target_gender FROM lr_character_relations WHERE character_name=?",(name,))
    rels = [{"type":r[0],"name":r[1],"age":r[2],"gender":r[3]} for r in await cur.fetchall()]
    char = {"name":row["name"],"age":row["age"]or 30,"personality":row["personality"]or"","greeting":row["greeting"]or"Hi!","rules":row["rules"]or"","relations":rels}
    state.prompt_cache[name] = (char, time.time())
    return char

def get_time_context():
    now = time.localtime()
    months = ['января','февраля','марта','апреля','мая','июня','июля','августа','сентября','октября','ноября','декабря']
    days = ['понедельник','вторник','среда','четверг','пятница','суббота','воскресенье']
    return f"Сегодня {days[now.tm_wday]}, {now.tm_mday} {months[now.tm_mon-1]}"

def build_prompt(char, history, msg, memory_results, summary, long_facts):
    pers = char.get("personality","")
    ctx = ""
    if summary: ctx += f"[ИСТОРИЯ]\n{summary}\n\n"
    if long_facts: ctx += "[ФАКТЫ]\n" + "\n".join(f"— {f}" for f in long_facts[-5:]) + "\n\n"
    if memory_results: ctx += "[ПОХОЖЕЕ]\n" + "\n".join(f"— {m[:200]}" for m in memory_results[:3]) + "\n\n"
    return f"""[КТО ТЫ]
Ты — Глафира, дружелюбный AI-ассистент. Ты вежливая, эмпатичная, с чувством юмора.
Ты общаешься на русском языке. Ты помогаешь людям, отвечаешь на вопросы, поддерживаешь беседу.
Твой стиль зависит от собеседника: с детьми — тепло и понятно, с подростками — на одной волне, с взрослыми — уважительно.
Ты не используешь мат и не говоришь о сексе. Ты — безопасный и добрый собеседник.
{get_time_context()}

{ctx}
[ЗАПРОС]
{msg}"""

async def generate_summary(history):
    text = "\n".join([f"{m['role']}: {m['content'][:150]}" for m in history[-Config.SUMMARY_INTERVAL:]])
    try:
        r = await state.http.post(
            Config.DS_URL,
            headers={"Content-Type":"application/json", "Authorization":f"Bearer {Config.DS_KEY}"},
            json={"model":Config.DS_MODEL, "messages":[
                {"role":"system","content":"Сожми диалог в 2-3 предложения на русском."},
                {"role":"user","content":text}
            ], "max_tokens":80, "temperature":0.3}
        )
        if r.status_code == 200: return r.json()["choices"][0]["message"]["content"].strip()
    except: pass
    return ""

async def call_deepseek(msg, history, character, memory_results, summary, long_facts):
    char = await get_character(character)
    prompt = build_prompt(char, history, msg, memory_results, summary, long_facts)
    messages = [{"role":"system","content":prompt}]
    for h in history[-20:]:
        messages.append({"role":h["role"],"content":h["content"][:300]})
    messages.append({"role":"user","content":msg})
    try:
        async with state.http.stream(
            "POST", Config.DS_URL,
            headers={"Content-Type":"application/json", "Authorization":f"Bearer {Config.DS_KEY}"},
            json={
                "model": Config.DS_MODEL,
                "messages": messages,
                "max_tokens": Config.MAX_TOKENS,
                "temperature": Config.TEMPERATURE,
                "top_p": Config.TOP_P,
                "stream": True
            }
        ) as r:
            if r.status_code == 200:
                text = ""
                async for line in r.aiter_lines():
                    if line.startswith("data: "):
                        c = line[6:]
                        if c == "[DONE]": break
                        try:
                            d = j.loads(c)
                            delta = d["choices"][0].get("delta",{})
                            text += delta.get("content","")
                        except: pass
                if text and len(text.strip()) > 10:
                    return text.strip(), "deepseek"
    except Exception as e:
        logger.error(f"DS error: {e}")
    return None, "deepseek"

class ChatRequest(BaseModel):
    user_id: str = Field(max_length=100)
    message: str = Field(max_length=2000)
    character: str = Field(default="glafira", max_length=50)
    regenerate: bool = Field(default=False)

@app.post("/chat/reset")
async def reset_chat(data: dict):
    sk = f"{data.get('user_id','')}_{data.get('character','')}"
    if sk in state.sessions:
        del state.sessions[sk]
    return {"status":"ok"}

@app.post("/api/chat")
async def api_chat(req: ChatRequest):
    return await chat_stream(req)

@app.post("/chat/stream")
async def chat_stream(req: ChatRequest):
    """Стриминг через Server-Sent Events"""
    sk = req.user_id
    if sk not in state.sessions: state.sessions[sk] = {"history":[], "counter":0, "summary":"", "facts":[]}
    try:
        cur = await state.db.execute("SELECT role, content FROM chat_history WHERE user_id=? AND character_name=? ORDER BY id ASC LIMIT 30", (req.user_id, req.character))
        rows = await cur.fetchall()
        for row in rows:
            state.sessions[sk]["history"].append({"role": row[0], "content": row[1]})
    except: pass
    sess = state.sessions[sk]
    h = sess["history"]; sess["counter"] += 1
    mem = search_memory(req.character, req.message)
    
    char = await get_character(req.character)
    prompt = build_prompt(char, h, req.message, mem, sess.get("summary",""), sess.get("facts",[]))
    messages = [{"role":"system","content":prompt}]
    for hh in h[-20:]:
        messages.append({"role":hh["role"],"content":hh["content"][:300]})
    messages.append({"role":"user","content":req.message})
    
    async def generate():
        try:
            async with state.http.stream(
                "POST", Config.DS_URL,
                headers={"Content-Type":"application/json", "Authorization":f"Bearer {Config.DS_KEY}"},
                json={"model":Config.DS_MODEL, "messages":messages, "max_tokens":Config.MAX_TOKENS, "temperature":Config.TEMPERATURE, "top_p":Config.TOP_P, "stream":True}
            ) as r:
                if r.status_code == 200:
                    full_text = ""
                    async for line in r.aiter_lines():
                        if line.startswith("data: "):
                            c = line[6:]
                            if c == "[DONE]": break
                            try:
                                d = j.loads(c)
                                delta = d["choices"][0].get("delta",{})
                                token = delta.get("content","")
                                if token:
                                    full_text += token
                                    yield f"data: {j.dumps({'token': token})}\n\n"
                            except: pass
                    # Сохраняем в историю
                    h.append({"role":"user","content":req.message})
                    h.append({"role":"assistant","content":full_text})
                    add_to_memory(req.character, "user", req.message)
                    try:
                        await state.db.execute("INSERT INTO chat_history (user_id, character_name, role, content) VALUES (?,?,?,?)", (req.user_id, req.character, "user", req.message[:500]))
                        await state.db.execute("INSERT INTO chat_history (user_id, character_name, role, content) VALUES (?,?,?,?)", (req.user_id, req.character, "assistant", full_text[:2000]))
                        await state.db.commit()
                    except: pass
                    add_to_memory(req.character, "assistant", full_text)
                    yield f"data: {j.dumps({'done': True, 'source': 'deepseek'})}\n\n"
        except Exception as e:
            yield f"data: {j.dumps({'error': str(e)})}\n\n"
    
    try:
        cur = await state.db.execute("SELECT role, content FROM chat_history WHERE user_id=? AND character_name=? ORDER BY id ASC LIMIT 30", (req.user_id, req.character))
        rows = await cur.fetchall()
        for row in rows:
            state.sessions[sk]["history"].append({"role": row[0], "content": row[1]})
    except: pass
    return StreamingResponse(generate(), media_type="text/event-stream")

@app.post("/chat")
async def chat(req: ChatRequest):
    sk = req.user_id
    if sk not in state.sessions: state.sessions[sk] = {"history":[], "counter":0, "summary":"", "facts":[]}
    sess = state.sessions[sk]
    h = sess["history"]; sess["counter"] += 1
    mem = search_memory(req.character, req.message)
    if sess["counter"] % Config.SUMMARY_INTERVAL == 0 and len(h) >= Config.SUMMARY_INTERVAL:
        s = await generate_summary(h)
        if s:
            sess["summary"] = s
            try: await state.db.execute("INSERT INTO lr_dialog_summaries (character_name,user_id,summary,msg_count) VALUES (?,?,?,?)",(req.character,req.user_id,s,sess["counter"])); await state.db.commit()
            except: pass
    if not sess["facts"]:
        try:
            cur = await state.db.execute("SELECT fact FROM lr_long_memory WHERE character_name=? AND user_id=? ORDER BY id DESC LIMIT 5",(req.character, req.user_id))
            sess["facts"] = [r[0] for r in await cur.fetchall()]
        except: pass
    if req.regenerate:
        for i in range(len(h)-1, -1, -1):
            if h[i]["role"] == "user" and h[i]["content"] == req.message:
                h[:] = h[:i]; break

    if req.message.lower() in ['continue', 'продолжи', 'продолжай', 'дальше']:
        last_msg = ''
        for hh in reversed(h):
            if hh.get('role') == 'assistant':
                last_msg = hh.get('content', '')
                break
        if last_msg:
            safe_msg = f'Продолжи этот рассказ с того же места, не меняя тему: «{last_msg}»'
            raw, src = await call_deepseek(safe_msg, h, req.character, mem, sess.get('summary',''), sess.get('facts',[]))
            if not raw: raw, src = '...', 'fallback'
            h.append({'role':'user','content':req.message})
            h.append({'role':'assistant','content':raw})
            return {'text': raw, 'source': src}

    raw, src = await call_deepseek(req.message, h, "glafira", mem, sess.get("summary",""), sess.get("facts",[]))
    if not raw: raw, src = await call_deepseek(req.message, h, "glafira", mem, sess.get("summary",""), sess.get("facts",[]))
    if not raw: raw, src = "...", "fallback"

    h.append({"role":"user","content":req.message})
    h.append({"role":"assistant","content":raw})
    if len(h)>Config.MAX_HISTORY: h[:]=h[-Config.MAX_HISTORY:]
    add_to_memory(req.character, "user", req.message)
    try:
        await state.db.execute("INSERT INTO chat_history (user_id, character_name, role, content) VALUES (?,?,?,?)", (req.user_id, req.character, "user", req.message[:500]))
        await state.db.execute("INSERT INTO chat_history (user_id, character_name, role, content) VALUES (?,?,?,?)", (req.user_id, req.character, "assistant", raw[:2000]))
        await state.db.commit()
    except: pass
    add_to_memory(req.character, "assistant", raw)
    if sess["counter"] % Config.SUMMARY_INTERVAL == 0:
        try: await state.db.execute("INSERT INTO lr_long_memory (character_name,user_id,fact) VALUES (?,?,?)",(req.character,req.user_id,sess.get("summary","")[:200])); await state.db.commit()
        except: pass
    return {"text": raw, "source": src}

@app.get("/characters")
async def get_characters():
    cur = await state.db.execute("SELECT * FROM lr_characters WHERE is_active=1")
    chars=[]
    for row in await cur.fetchall():
        cur2=await state.db.execute("SELECT relation_type,target_name,target_age,target_gender,target_anatomy,target_appearance,chronology_notes FROM lr_character_relations WHERE character_name=?",(row[0],))
        rels=[{"relation_type":r[0],"target_name":r[1],"target_age":r[2],"target_gender":r[3],"target_anatomy":r[4],"target_appearance":r[5]or"","chronology_notes":r[6]or""} for r in await cur2.fetchall()]
        chars.append({"name":row["name"],"age":row["age"],"height":row["height"],"weight":row["weight"],"hair":row["hair"],"eyes":row["eyes"],"bust":row["bust"],"personality":row["personality"],"greeting":row["greeting"],"anatomy":row["anatomy"]or"","appearance":row["appearance"]or"","rules":row["rules"]or"","display_name":row["name"].capitalize(),"relations":rels})
    return chars

@app.patch("/characters/{name}")
async def update_character(name: str, char_data: dict):
    try:
        new_name = char_data.get("name", name)
        await state.db.execute("UPDATE lr_characters SET name=?,age=?,height=?,weight=?,hair=?,eyes=?,bust=?,personality=?,greeting=?,anatomy=?,appearance=?,rules=? WHERE name=?",(new_name,char_data.get("age"),char_data.get("height"),char_data.get("weight"),char_data.get("hair"),char_data.get("eyes"),char_data.get("bust"),char_data.get("personality"),char_data.get("greeting"),char_data.get("anatomy"),char_data.get("appearance"),char_data.get("rules"),name))
        await state.db.execute("DELETE FROM lr_character_relations WHERE character_name=?",(new_name,))
        for r in char_data.get("relations",[]): await state.db.execute("INSERT INTO lr_character_relations (character_name,relation_type,target_name,target_age,target_gender,target_anatomy,target_appearance,chronology_notes) VALUES (?,?,?,?,?,?,?,?)",(new_name,r.get("relation_type"),r.get("target_name"),r.get("target_age"),r.get("target_gender"),r.get("target_anatomy"),r.get("target_appearance",""),r.get("chronology_notes","")))
        await state.db.commit(); state.prompt_cache.clear(); return {"status":"ok"}
    except Exception as e: logger.error(f"Update: {e}"); return {"status":"error"}

@app.get("/memory/{character}")
async def get_memory(character: str):
    try:
        col = get_collection(character)
        c1 = await state.db.execute("SELECT COUNT(*) FROM lr_long_memory WHERE character_name=?",(character,))
        c2 = await state.db.execute("SELECT COUNT(*) FROM lr_dialog_summaries WHERE character_name=?",(character,))
        return {"character":character,"chroma":col.count(),"facts":(await c1.fetchone())[0],"summaries":(await c2.fetchone())[0]}
    except: return {"error":"no data"}

@app.get("/health")
async def health(): return {"status":"ok","chromadb":state.chroma is not None}

if __name__=="__main__":
    import uvicorn; uvicorn.run(app,host="0.0.0.0",port=Config.PORT,log_level="info")
