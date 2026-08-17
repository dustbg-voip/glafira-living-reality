-- Γλαφυρά / Living Reality — Database Schema
-- SQLite

-- Пользователи
CREATE TABLE lr_users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    email TEXT DEFAULT '',
    plan TEXT DEFAULT 'free' CHECK(plan IN ('free','premium','unlimited')),
    messages_today INTEGER DEFAULT 0,
    messages_limit INTEGER DEFAULT 15,
    premium_until TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_login TIMESTAMP,
    is_active BOOLEAN DEFAULT 1
);

-- Пользовательские персонажи
CREATE TABLE lr_user_characters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    display_name TEXT DEFAULT '',
    age INTEGER DEFAULT 30,
    gender TEXT DEFAULT 'female',
    height INTEGER DEFAULT 165,
    weight INTEGER DEFAULT 60,
    hair TEXT DEFAULT '',
    eyes TEXT DEFAULT '',
    bust TEXT DEFAULT '',
    appearance TEXT DEFAULT '',
    anatomy TEXT DEFAULT '',
    personality TEXT DEFAULT '',
    occupation TEXT DEFAULT '',
    hobby TEXT DEFAULT '',
    rules TEXT DEFAULT '',
    greeting TEXT DEFAULT 'Привет...',
    avatar_url TEXT DEFAULT '',
    is_active BOOLEAN DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, name)
);

-- Родственные связи персонажей
CREATE TABLE lr_user_character_relations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    character_name TEXT NOT NULL,
    relation_type TEXT NOT NULL,
    target_name TEXT NOT NULL,
    target_age INTEGER DEFAULT 0,
    target_gender TEXT DEFAULT '',
    target_appearance TEXT DEFAULT '',
    chronology_notes TEXT DEFAULT ''
);

-- История чата
CREATE TABLE chat_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    character_name TEXT,
    role TEXT,
    content TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Долговременная память
CREATE TABLE lr_long_memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_name TEXT NOT NULL,
    user_id TEXT NOT NULL,
    fact TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Саммари диалогов
CREATE TABLE lr_dialog_summaries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_name TEXT NOT NULL,
    user_id TEXT NOT NULL,
    summary TEXT NOT NULL,
    msg_count INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Промпты
CREATE TABLE lr_prompts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT UNIQUE NOT NULL,
    value TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Замены слов
CREATE TABLE lr_replacements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pattern TEXT NOT NULL,
    replacement TEXT NOT NULL,
    direction TEXT CHECK(direction IN ('soften','harden')),
    priority INTEGER DEFAULT 1,
    is_active BOOLEAN DEFAULT 1
);

-- Системные настройки
CREATE TABLE lr_system_config (
    key TEXT PRIMARY KEY,
    value TEXT,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
