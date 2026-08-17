"""
Γλαφυρά — Character Life Generator
Generates background stories and narrative scenes for AI characters.

This module creates realistic character arcs and story episodes:
- Character selection based on scene count
- Narrative scene generation
- Scene persistence with episode numbering
- Idea queue management
"""

import os
import time
import re
import random
import json
import asyncio
import logging
from datetime import datetime
from typing import List, Dict, Optional, Tuple

import aiosqlite
import httpx

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("bg_life")

# ============================================
# CONFIGURATION
# ============================================

AI_PROVIDER_KEY = os.getenv("AI_PROVIDER_KEY", "")
AI_PROVIDER_URL = os.getenv("AI_PROVIDER_URL", "")
AI_PROVIDER_MODEL = os.getenv("AI_PROVIDER_MODEL", "default")

DB_PATH = os.getenv("DB_PATH", "./data/database.db")
SCENES_DB = os.getenv("SCENES_DB_PATH", "./data/scenes.db")
SCENE_INTERVAL = int(os.getenv("SCENE_INTERVAL", "240"))  # seconds between scenes

# ============================================
# DATABASE INITIALIZATION
# ============================================

async def init_db():
    """Initialize scene database."""
    db = await aiosqlite.connect(SCENES_DB)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS scenes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            characters TEXT,
            content TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            episode INTEGER DEFAULT 1,
            title TEXT DEFAULT ''
        )""")
    await db.execute("""
        CREATE TABLE IF NOT EXISTS ideas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            idea TEXT,
            used INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")
    await db.commit()
    return db

# ============================================
# CHARACTER DATA
# ============================================

async def get_all_characters() -> List[Dict]:
    """Load all active characters from database."""
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row

    cur = await db.execute("SELECT * FROM characters WHERE is_active=1")
    rows = await cur.fetchall()
    chars = {}
    for row in rows:
        name = row['name']
        chars[name] = {
            "name": name,
            "age": row['age'],
            "personality": row['personality'] or "",
            "appearance": row['appearance'] or "",
            "relations": []
        }

    cur = await db.execute("SELECT * FROM character_relations")
    rows = await cur.fetchall()
    for row in rows:
        if row['character_name'] in chars:
            relation_map = {
                "husband": "Husband", "wife": "Wife",
                "daughter": "Daughter", "son": "Son",
                "brother": "Brother", "sister": "Sister",
                "mother": "Mother", "father": "Father",
                "lover": "Lover"}
            rel = f"{relation_map.get(row['relation_type'], row['relation_type'])}: {row['target_name']}"
            if row['target_age']:
                rel += f" ({row['target_age']} years old)"
            chars[row['character_name']]['relations'].append(rel)

    await db.close()
    return list(chars.values())

# ============================================
# SCENE GENERATION
# ============================================

async def get_next_episode(db) -> int:
    """Get next episode number."""
    cur = await db.execute("SELECT MAX(episode) FROM scenes")
    row = await cur.fetchone()
    return (row[0] or 0) + 1

async def get_character_scene_counts(db) -> Dict[str, int]:
    """Count scenes per character."""
    cur = await db.execute(
        "SELECT characters FROM scenes ORDER BY id DESC LIMIT 30")
    rows = await cur.fetchall()
    counts = {}
    for r in rows:
        for c in r[0].split(','):
            c = c.strip()
            counts[c] = counts.get(c, 0) + 1
    return counts

async def get_last_scene(db, hero_name: Optional[str] = None) -> Tuple[str, int]:
    """Get last scene for character."""
    if hero_name:
        cur = await db.execute(
            "SELECT content, episode FROM scenes "
            "WHERE characters LIKE ? ORDER BY id DESC LIMIT 1",
            (f"%{hero_name}%",))
    else:
        cur = await db.execute(
            "SELECT content, episode FROM scenes ORDER BY id DESC LIMIT 1")
    row = await cur.fetchone()
    if row:
        return row[0], row[1]
    return None, 0

async def get_unused_idea(db) -> Optional[str]:
    """Get and mark next unused idea."""
    cur = await db.execute(
        "SELECT id, idea FROM ideas WHERE used=0 ORDER BY id LIMIT 1")
    row = await cur.fetchone()
    if row:
        await db.execute("UPDATE ideas SET used=1 WHERE id=?", (row[0],))
        await db.commit()
        return row[1]
    return None

# ============================================
# SCENE WRITING
# ============================================

async def write_scene(chars: List[Dict], hero: Dict,
                      last_scene_text: str, last_episode: int,
                      idea: Optional[str]) -> Tuple[str, List[str]]:
    """Generate a narrative scene for the hero character."""
    hero_info = f"""
MAIN CHARACTER: {hero['name']} ({hero['age']} years old)
PERSONALITY: {hero['personality'][:300]}
APPEARANCE: {hero['appearance'][:200]}
RELATIONS: {'; '.join(hero['relations'])}
"""

    # Find related characters
    related = []
    for rel in hero['relations']:
        target = rel.split(': ')[1].split(' (')[0] if ': ' in rel else ''
        if target:
            for c in chars:
                if c['name'] == target and c['name'] != hero['name']:
                    related.append(c)

    related_text = ""
    for r in related[:3]:
        related_text += (f"RELATED: {r['name']} ({r['age']}) — "
                         f"{r['personality'][:120]}\n")

    prev_text = (f"PREVIOUS SCENE (continue from here):\n{last_scene_text[-1200:]}"
                 if last_scene_text else "FIRST SCENE. Start the story.")

    idea_text = f"\n\nVIEWER IDEA (must use): {idea}" if idea else ""

    prompt = f"""Write ONE narrative scene.

{hero_info}
{related_text}

{prev_text}
{idea_text}

RULES:
1. ONLY characters from the list above.
2. Stay in character — personality must match.
3. ONE scene only. One location, one time, one action.
4. Dialogues in quotes, actions in *asterisks*.
5. Drama, humor, emotion — all together.

Write the scene (15-25 lines). End with: [CHARACTERS: Name1, Name2]"""

    try:
        async with httpx.AsyncClient(timeout=120) as http:
            r = await http.post(
                AI_PROVIDER_URL,
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {AI_PROVIDER_KEY}"},
                json={"model": AI_PROVIDER_MODEL,
                      "messages": [{"role": "user", "content": prompt}],
                      "max_tokens": 2000, "temperature": 0.95})
            if r.status_code == 200:
                text = r.json()["choices"][0]["message"]["content"].strip()
                chars_in = []
                match = re.search(r'\[CHARACTERS:\s*(.+?)\]', text)
                if match:
                    chars_in = [c.strip() for c in match.group(1).split(',')]
                    text = re.sub(r'\s*\[CHARACTERS:.*?\]\s*', '', text)
                else:
                    chars_in = [hero['name']]
                    for r in related:
                        if r['name'].lower() in text.lower():
                            chars_in.append(r['name'])
                return text, chars_in[:3]
    except Exception as e:
        logger.error(f"Scene generation error: {e}")
    return None, []

# ============================================
# MAIN LOOP
# ============================================

async def main():
    """Main scene generation loop."""
    db = await init_db()
    logger.info(f"[{datetime.now()}] Character Life Generator started")

    hero_queue = []

    while True:
        try:
            chars = await get_all_characters()
            if len(chars) < 2:
                await asyncio.sleep(SCENE_INTERVAL)
                continue

            # Build hero queue based on scene count
            if not hero_queue:
                counts = await get_character_scene_counts(db)
                hero_queue = sorted(chars, key=lambda c: counts.get(c['name'], 0))

            hero = hero_queue[0]
            idea = await get_unused_idea(db)
            episode = await get_next_episode(db)
            last_text, last_ep = await get_last_scene(db, hero['name'])

            logger.info(f"[{datetime.now()}] {hero['name']} — Episode {episode}")

            text, chars_in = await write_scene(
                chars, hero, last_text, last_ep, idea)

            if text and chars_in:
                title = text.strip().split('\n')[0][:80]
                await db.execute(
                    "INSERT INTO scenes (characters, content, episode, title) "
                    "VALUES (?,?,?,?)",
                    (",".join(chars_in), text, episode, title))
                await db.commit()
                logger.info(f"[{datetime.now()}] Episode {episode} | "
                            f"{', '.join(chars_in)}")

                # Rotate hero after several scenes
                hero_scenes = counts.get(hero['name'], 0) + 1
                if hero_scenes >= 4:
                    hero_queue.pop(0)
            else:
                hero_queue.pop(0)

            await asyncio.sleep(SCENE_INTERVAL)

        except Exception as e:
            logger.error(f"Main loop error: {e}")
            import traceback
            traceback.print_exc()
            await asyncio.sleep(60)

if __name__ == "__main__":
    asyncio.run(main())
