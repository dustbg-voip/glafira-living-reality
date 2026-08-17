"""Living Reality TV — One Hero, One Arc, Pure Drama + Erotica"""
import os, time, re, random, json, asyncio, aiosqlite, httpx
from datetime import datetime

DS_KEY = "MmRmOGE3MDItMjQ1ZC00OGE0LThiZDQtYjk0YjFkOGY2ODY2.0f43723832846740be8ddaa0a332d716"
DS_URL = "https://foundation-models.api.cloud.ru/v1/chat/completions"
DS_MODEL = "deepseek-ai/DeepSeek-V4-Pro"
DB_PATH = "/var/www/html/noeron/spectr-static/server/spectr_v2.db"
BG_DB = "/var/www/your-app/bg/bg_scenes.db"
INTERVAL = 240  # 4 минуты между сценами

async def init_db():
    db = await aiosqlite.connect(BG_DB)
    await db.execute("""CREATE TABLE IF NOT EXISTS bg_scenes (
        id INTEGER PRIMARY KEY AUTOINCREMENT, characters TEXT, content TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, episode INTEGER DEFAULT 1,
        title TEXT DEFAULT '', arc_title TEXT DEFAULT ''
    )""")
    await db.execute("""CREATE TABLE IF NOT EXISTS bg_ideas (
        id INTEGER PRIMARY KEY AUTOINCREMENT, idea TEXT, used INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )""")
    await db.commit()
    return db

async def get_all_data():
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row
    cur = await db.execute("SELECT * FROM lr_characters WHERE is_active=1")
    rows = await cur.fetchall()
    chars = {}
    for row in rows:
        name = row['name']
        chars[name] = {
            "name": name, "age": row['age'], "personality": row['personality'] or "",
            "appearance": row['appearance'] or "", "relations": []
        }
    cur = await db.execute("SELECT * FROM lr_character_relations")
    rows = await cur.fetchall()
    for row in rows:
        if row['character_name'] in chars:
            m = {"husband":"Муж","wife":"Жена","daughter":"Дочь","son":"Сын","brother":"Брат",
                 "sister":"Сестра","granddaughter":"Внучка","grandson":"Внук","mother":"Мать",
                 "father":"Отец","lover":"Любовник","mistress":"Любовница"}
            rel = f"{m.get(row['relation_type'],row['relation_type'])}: {row['target_name']}"
            if row['target_age']: rel += f" ({row['target_age']} лет)"
            chars[row['character_name']]['relations'].append(rel)
    await db.close()
    return list(chars.values())

async def get_unused_idea(db):
    cur = await db.execute("SELECT id, idea FROM bg_ideas WHERE used=0 ORDER BY id LIMIT 1")
    row = await cur.fetchone()
    if row:
        await db.execute("UPDATE bg_ideas SET used=1 WHERE id=?", (row[0],))
        await db.commit()
        return row[1]
    return None

async def get_next_episode(db):
    cur = await db.execute("SELECT MAX(episode) FROM bg_scenes")
    row = await cur.fetchone()
    return (row[0] or 0) + 1

async def get_hero_arc(db):
    """Выбираем героя для новой арки — того у кого меньше всего сцен"""
    cur = await db.execute("""
        SELECT characters FROM bg_scenes ORDER BY id DESC LIMIT 30
    """)
    rows = await cur.fetchall()
    char_counts = {}
    for r in rows:
        for c in r[0].split(','):
            c = c.strip()
            char_counts[c] = char_counts.get(c, 0) + 1
    return char_counts

async def get_last_scene(db, hero_name=None):
    """Последняя сцена этого героя или вообще последняя"""
    if hero_name:
        cur = await db.execute(
            "SELECT content, episode FROM bg_scenes WHERE characters LIKE ? ORDER BY id DESC LIMIT 1",
            (f"%{hero_name}%",))
    else:
        cur = await db.execute("SELECT content, episode FROM bg_scenes ORDER BY id DESC LIMIT 1")
    row = await cur.fetchone()
    if row:
        return row[0], row[1]
    return None, 0

async def get_recent_summary(db, n=3):
    cur = await db.execute("SELECT content FROM bg_scenes ORDER BY id DESC LIMIT ?", (n,))
    rows = await cur.fetchall()
    if not rows: return ""
    return "\n---\n".join([r[0][-800:] for r in reversed(rows)])

async def write_scene(chars, hero, last_scene_text, last_ep, idea):
    """Пишет ОДНУ сцену для конкретного героя"""
    
    # Инфа о герое
    hero_info = f"""
ГЛАВНЫЙ ГЕРОЙ: {hero['name']} ({hero['age']} лет)
ХАРАКТЕР: {hero['personality'][:300]}
ВНЕШНОСТЬ: {hero['appearance'][:200]}
РЕАЛЬНЫЕ СВЯЗИ (строго из БД): {'; '.join(hero['relations'])}
"""
    # Добавляем связанных персонажей
    related = []
    for rel in hero['relations']:
        target = rel.split(': ')[1].split(' (')[0] if ': ' in rel else ''
        if target:
            for c in chars:
                if c['name'] == target and c['name'] != hero['name']:
                    related.append(c)
    
    related_text = ""
    for r in related[:3]:
        related_text += f"СВЯЗАН: {r['name']} ({r['age']}) — {r['personality'][:120]}. Связи: {'; '.join(r['relations'][:3])}\n"
    
    # Предыдущая сцена
    prev_text = f"ПРЕДЫДУЩАЯ СЦЕНА (продолжи с того же места, не повторяй):\n{last_scene_text[-1200:]}" if last_scene_text else "ПЕРВАЯ СЦЕНА. Начни историю."
    
    idea_text = f"\n\nИДЕЯ ЗРИТЕЛЯ (обязательно используй): {idea}" if idea else ""
    
    prompt = f"""Ты пишешь ОДНУ сцену эротической драмы.

{hero_info}
{related_text}

{prev_text}
{idea_text}

ПРАВИЛА (строго):
1. ТОЛЬКО персонажи из списка выше. Не выдумывай имена.
2. Интим ОБЯЗАТЕЛЕН в каждой сцене. Персонажи хотят друг друга. Отказов нет.
3. Речь соответствует ХАРАКТЕРУ. Интеллигентная учительница не орёт матом. Подростки — могут.
4. Вульгарно в постели: хуй, пизда, трахать, сосать, кончать, сперма, жопа, сиськи.
5. Сцена ОДНА. Не делай монтаж. Одно место, одно время, одно действие.
6. Диалоги с кавычками, действия *звёздочки*, мысли *курсивом*.
7. Юмор, страсть, драма — всё вместе.

Напиши сцену (15-25 строк). В конце: [ПЕРСОНАЖИ: Имя1, Имя2]"""

    async with httpx.AsyncClient(timeout=120) as http:
        try:
            r = await http.post(DS_URL,
                headers={"Content-Type":"application/json","Authorization":f"Bearer {DS_KEY}"},
                json={"model":DS_MODEL,"messages":[{"role":"user","content":prompt}],"max_tokens":2000,"temperature":0.95})
            if r.status_code == 200:
                text = r.json()["choices"][0]["message"]["content"].strip()
                chars_in = []
                match = re.search(r'\[ПЕРСОНАЖИ:\s*(.+?)\]', text)
                if match:
                    chars_in = [c.strip() for c in match.group(1).split(',')]
                    text = re.sub(r'\s*\[ПЕРСОНАЖИ:.*?\]\s*', '', text)
                else:
                    chars_in = [hero['name']]
                    for r in related:
                        if r['name'].lower() in text.lower(): chars_in.append(r['name'])
                return text, chars_in[:3]
        except Exception as e: print(f"Write error: {e}")
    return None, []

async def main():
    db = await init_db()
    print(f"[{datetime.now()}] Living Reality TV — Hero Arc Mode")
    
    # Очередь героев
    hero_queue = []
    
    while True:
        try:
            chars = await get_all_data()
            if len(chars) < 2: await asyncio.sleep(INTERVAL); continue
            
            # Если очередь пуста — заполняем по приоритету (меньше сцен = первый)
            if not hero_queue:
                counts = await get_hero_arc(db)
                hero_queue = sorted(chars, key=lambda c: counts.get(c['name'], 0))
            
            hero = hero_queue[0]
            idea = await get_unused_idea(db)
            ep = await get_next_episode(db)
            last_text, last_ep = await get_last_scene(db, hero['name'])
            recent = await get_recent_summary(db)
            
            arc_title = f"История {hero['name']}"
            print(f"[{datetime.now()}] {hero['name']} — Эпизод {ep}")
            
            text, chars_in = await write_scene(chars, hero, last_text or recent, last_ep, idea)
            
            if text and chars_in:
                title = text.strip().split('\n')[0][:80]
                await db.execute(
                    "INSERT INTO bg_scenes (characters, content, episode, title, arc_title) VALUES (?,?,?,?,?)",
                    (",".join(chars_in), text, ep, title, arc_title))
                await db.commit()
                print(f"[{datetime.now()}] S01E{ep:02d} | {', '.join(chars_in)} | {arc_title}")
                
                # Ротируем героя: делаем 3-5 сцен подряд, потом следующий
                hero_scenes = counts.get(hero['name'], 0) + 1
                if hero_scenes >= 4:
                    hero_queue.pop(0)
            else:
                hero_queue.pop(0)  # Пропускаем если не сгенерилось
            
            await asyncio.sleep(INTERVAL)
        except Exception as e:
            print(f"Error: {e}")
            import traceback; traceback.print_exc()
            await asyncio.sleep(60)

if __name__ == "__main__":
    asyncio.run(main())
