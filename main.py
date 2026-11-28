"""
====================================================================
  ZORPLAY / GAMEHUB PRO — 3-Faylli Telegram Bot + 8-O'yinli Mini App
  Render.com da 100% xatosiz (Auto-Webhook + Chat Menu Button!)
====================================================================
"""
import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, contextmanager
from urllib.parse import parse_qsl

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    MenuButtonWebApp,
    Message,
    ReplyKeyboardMarkup,
    Update,
    WebAppInfo,
)
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("zorplay_pro")

# ==================================================================
# 1. SOZLAMALAR
# ==================================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("DB_PATH", os.path.join(BASE_DIR, "gamehub.db"))
INDEX_HTML = os.path.join(BASE_DIR, "index.html")

STARTER_COINS = 3
DAILY_BONUS_COINS = 2
DAILY_COOLDOWN_SEC = 86400

ALLOWED_GAMES = {
    "chess": "Shaxmat",
    "checkers": "Shashka",
    "billiards": "Bilyard",
    "mafia": "Mafiya",
    "mines": "Minalar 5×5",
    "blackjack": "21 Ochko",
    "snake": "Neon Iloncha",
    "shooter": "Kosmik Jang",
}

ACHIEVEMENTS = [
    {"id": "first_video", "title": "Birinchi video", "desc": "1 ta video tomosha qiling", "field": "videos_watched", "target": 1, "reward": 1, "icon": "🎬"},
    {"id": "watch_5", "title": "Kinoman", "desc": "5 ta video tomosha qiling", "field": "videos_watched", "target": 5, "reward": 2, "icon": "🍿"},
    {"id": "first_win", "title": "Birinchi g'alaba", "desc": "Istalgan o'yinda 1 marta yuting", "field": "games_won", "target": 1, "reward": 2, "icon": "🏆"},
    {"id": "win_3", "title": "Chempion", "desc": "Jami 3 ta o'yinda g'alaba qozoning", "field": "games_won", "target": 3, "reward": 3, "icon": "👑"},
]

BOT_RUNTIME = {"connected": False, "mode": "none", "username": None, "error": None}
_bot_instance: Bot | None = None
_dp_instance: Dispatcher | None = None
_webhook_secret = ""


def get_bot_token() -> str:
    return os.getenv("BOT_TOKEN", "").strip()


def get_webapp_url() -> str:
    url = (os.getenv("WEBAPP_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
    return url


def get_admin_ids() -> set[int]:
    raw = os.getenv("ADMIN_IDS", "")
    return {int(x.strip()) for x in raw.split(",") if x.strip().isdigit()}


def calc_rank(score: int) -> dict:
    if score >= 1200:
        return {"title": "Afsona", "icon": "👑", "next": 2000, "min": 1200}
    if score >= 700:
        return {"title": "Grandmaster", "icon": "💎", "next": 1200, "min": 700}
    if score >= 350:
        return {"title": "Usta", "icon": "🔥", "next": 700, "min": 350}
    if score >= 100:
        return {"title": "Jangchi", "icon": "⚔️", "next": 350, "min": 100}
    return {"title": "Yangi o'yinchi", "icon": "🌱", "next": 100, "min": 0}


# ==================================================================
# 2. SQLITE MA'LUMOTLAR BAZASI
# ==================================================================
@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                tg_id INTEGER PRIMARY KEY,
                username TEXT DEFAULT '',
                first_name TEXT DEFAULT 'O''yinchi',
                coins INTEGER NOT NULL DEFAULT 3,
                videos_watched INTEGER NOT NULL DEFAULT 0,
                games_played INTEGER NOT NULL DEFAULT 0,
                games_won INTEGER NOT NULL DEFAULT 0,
                score INTEGER NOT NULL DEFAULT 0,
                referred_by INTEGER DEFAULT NULL,
                last_daily_claim INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS video_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                theme TEXT NOT NULL DEFAULT 'jupiter',
                duration_sec INTEGER NOT NULL DEFAULT 8,
                reward_coins INTEGER NOT NULL DEFAULT 1,
                tag TEXT NOT NULL DEFAULT 'Video',
                active INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS watch_sessions (
                token TEXT PRIMARY KEY,
                tg_id INTEGER NOT NULL,
                task_id INTEGER NOT NULL,
                started_at REAL NOT NULL,
                claimed INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS game_sessions (
                id TEXT PRIMARY KEY,
                tg_id INTEGER NOT NULL,
                game_id TEXT NOT NULL,
                cost_coins INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'active',
                result TEXT DEFAULT NULL,
                started_at INTEGER NOT NULL,
                finished_at INTEGER DEFAULT NULL
            );

            CREATE TABLE IF NOT EXISTS coin_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER NOT NULL,
                amount INTEGER NOT NULL,
                tx_type TEXT NOT NULL,
                description TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS user_achievements (
                tg_id INTEGER NOT NULL,
                ach_id TEXT NOT NULL,
                claimed_at INTEGER NOT NULL,
                PRIMARY KEY (tg_id, ach_id)
            );
            """
        )

        if conn.execute("SELECT COUNT(*) FROM video_tasks").fetchone()[0] == 0:
            conn.executemany(
                """
                INSERT INTO video_tasks (title, description, theme, duration_sec, reward_coins, tag, active)
                VALUES (?, ?, ?, ?, ?, ?, 1)
                """,
                [
                    ("Yupiter giganti — 8s rolik", "Qisqa kosmik videoni oxirigacha ko'ring va +1 🪙 tanga oling!", "jupiter", 8, 1, "Video #1"),
                    ("Olmos yomg'iri — Maxsus klip", "8 soniyalik rolikni to'liq ko'ring — balansga darhol +1 🪙!", "diamonds", 8, 1, "Video #2"),
                    ("Koinot galaktikasi — Bonus", "Har bir ko'rilgan video uchun kafolatlangan +1 🪙 mukofot!", "galaxy", 8, 1, "Video #3"),
                    ("ZorPlay PRO — Homiylik video", "Cheksiz video ko'rib tanga to'plang va 8 ta o'yinni o'ynang!", "neon", 8, 1, "Video #4"),
                ],
            )

        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            now = int(time.time())
            conn.executemany(
                """
                INSERT OR IGNORE INTO users
                (tg_id, username, first_name, coins, videos_watched, games_played, games_won, score, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (900001, "sardor_pro", "Sardorbek", 18, 29, 24, 15, 1480, now - 259200),
                    (900002, "madina_chess", "Madina", 12, 22, 17, 11, 1140, now - 172800),
                    (900003, "jasur_pool", "Jasur", 9, 17, 14, 8, 860, now - 86400),
                    (900004, "dilnoza_m", "Dilnoza", 6, 12, 9, 5, 580, now - 43200),
                ],
            )


def enrich_user(row_dict: dict) -> dict:
    u = dict(row_dict)
    u["rank"] = calc_rank(u.get("score", 0))
    now = int(time.time())
    last_daily = int(u.get("last_daily_claim", 0))
    u["daily_ready"] = (now - last_daily) >= DAILY_COOLDOWN_SEC
    u["daily_wait_sec"] = max(0, DAILY_COOLDOWN_SEC - (now - last_daily))
    return u


def get_or_create_user(tg_id: int, first_name: str = "O'yinchi", username: str = "", referred_by: int | None = None):
    now = int(time.time())
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
        if row:
            if first_name and first_name != row["first_name"]:
                conn.execute(
                    "UPDATE users SET first_name = ?, username = ? WHERE tg_id = ?",
                    (first_name, username or row["username"], tg_id),
                )
                row = conn.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
            return enrich_user(dict(row))

        ref = referred_by if (referred_by and referred_by != tg_id) else None
        conn.execute(
            "INSERT INTO users (tg_id, username, first_name, coins, referred_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (tg_id, username or "", first_name or "O'yinchi", STARTER_COINS, ref, now),
        )
        conn.execute(
            "INSERT INTO coin_transactions (tg_id, amount, tx_type, description, created_at) VALUES (?, ?, 'bonus', 'Boshlang''ich sovg''a tangalar', ?)",
            (tg_id, STARTER_COINS, now),
        )
        if ref and conn.execute("SELECT 1 FROM users WHERE tg_id = ?", (ref,)).fetchone():
            conn.execute("UPDATE users SET coins = coins + 2 WHERE tg_id = ?", (ref,))
            conn.execute(
                "INSERT INTO coin_transactions (tg_id, amount, tx_type, description, created_at) VALUES (?, 2, 'referral', 'Do''st taklif bonusi', ?)",
                (ref, now),
            )
        row = conn.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
        return enrich_user(dict(row))


def claim_daily_bonus(tg_id: int):
    now = int(time.time())
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
        if not row:
            return None, "Foydalanuvchi topilmadi"
        elapsed = now - int(row["last_daily_claim"])
        if elapsed < DAILY_COOLDOWN_SEC:
            rem_h = max(1, (DAILY_COOLDOWN_SEC - elapsed) // 3600)
            return None, f"Kunlik bonusni yana {rem_h} soatdan keyin olishingiz mumkin."
        conn.execute("UPDATE users SET coins = coins + ?, last_daily_claim = ? WHERE tg_id = ?", (DAILY_BONUS_COINS, now, tg_id))
        conn.execute(
            "INSERT INTO coin_transactions (tg_id, amount, tx_type, description, created_at) VALUES (?, ?, 'daily', 'Kunlik bepul bonus', ?)",
            (tg_id, DAILY_BONUS_COINS, now),
        )
        updated = enrich_user(dict(conn.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()))
        return {"reward": DAILY_BONUS_COINS, "user": updated}, None


def get_user_achievements(tg_id: int):
    with get_conn() as conn:
        user = dict(conn.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone())
        claimed = {r["ach_id"] for r in conn.execute("SELECT ach_id FROM user_achievements WHERE tg_id = ?", (tg_id,)).fetchall()}
    return [
        {
            **a,
            "progress": min(int(user.get(a["field"], 0)), a["target"]),
            "completed": int(user.get(a["field"], 0)) >= a["target"],
            "claimed": a["id"] in claimed,
        }
        for a in ACHIEVEMENTS
    ]


def claim_achievement(tg_id: int, ach_id: str):
    meta = next((a for a in ACHIEVEMENTS if a["id"] == ach_id), None)
    if not meta:
        return None, "Yutuq topilmadi"
    now = int(time.time())
    with get_conn() as conn:
        user = dict(conn.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone())
        if conn.execute("SELECT 1 FROM user_achievements WHERE tg_id = ? AND ach_id = ?", (tg_id, ach_id)).fetchone():
            return None, "Bu yutuq mukofoti allaqachon olingan"
        if int(user.get(meta["field"], 0)) < meta["target"]:
            return None, "Yutuq sharti hali bajarilmagan"
        conn.execute("INSERT INTO user_achievements (tg_id, ach_id, claimed_at) VALUES (?, ?, ?)", (tg_id, ach_id, now))
        conn.execute("UPDATE users SET coins = coins + ? WHERE tg_id = ?", (meta["reward"], tg_id))
        conn.execute(
            "INSERT INTO coin_transactions (tg_id, amount, tx_type, description, created_at) VALUES (?, ?, 'achievement', ?, ?)",
            (tg_id, meta["reward"], f"Yutuq: {meta['title']}", now),
        )
        updated = enrich_user(dict(conn.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()))
        return {"reward": meta["reward"], "user": updated}, None


def get_active_tasks():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM video_tasks WHERE active = 1 ORDER BY id ASC").fetchall()]


def start_watch_session(tg_id: int, task_id: int):
    with get_conn() as conn:
        task = conn.execute("SELECT * FROM video_tasks WHERE id = ? AND active = 1", (task_id,)).fetchone()
        if not task:
            return None, "Vazifa topilmadi"
        token = secrets.token_urlsafe(16)
        conn.execute(
            "INSERT INTO watch_sessions (token, tg_id, task_id, started_at, claimed) VALUES (?, ?, ?, ?, 0)",
            (token, tg_id, task_id, time.time()),
        )
        return {"token": token, "task": dict(task)}, None


def claim_watch_reward(tg_id: int, token: str):
    now_f = time.time()
    now_i = int(now_f)
    with get_conn() as conn:
        sess = conn.execute("SELECT * FROM watch_sessions WHERE token = ? AND tg_id = ?", (token, tg_id)).fetchone()
        if not sess:
            return None, "Sessiya topilmadi"
        if sess["claimed"]:
            return None, "Bu video uchun tanga allaqachon olingan"
        task = conn.execute("SELECT * FROM video_tasks WHERE id = ?", (sess["task_id"],)).fetchone()
        min_wait = max(3.0, task["duration_sec"] - 1.2)
        elapsed = now_f - sess["started_at"]
        if elapsed < min_wait:
            return None, f"Videoni to'liq ko'ring! Yana {int(min_wait - elapsed) + 1} soniya qoldi."
        reward = int(task["reward_coins"])
        conn.execute("UPDATE watch_sessions SET claimed = 1 WHERE token = ?", (token,))
        conn.execute("UPDATE users SET coins = coins + ?, videos_watched = videos_watched + 1 WHERE tg_id = ?", (reward, tg_id))
        conn.execute(
            "INSERT INTO coin_transactions (tg_id, amount, tx_type, description, created_at) VALUES (?, ?, 'video', ?, ?)",
            (tg_id, reward, f"Video ko'rildi: {task['title']}", now_i),
        )
        user = enrich_user(dict(conn.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()))
        return {"reward": reward, "user": user}, None


def start_game_session(tg_id: int, game_id: str, cost: int = 1):
    if game_id not in ALLOWED_GAMES:
        return None, "Noto'g'ri o'yin turi"
    now = int(time.time())
    with get_conn() as conn:
        user = conn.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
        if not user or user["coins"] < cost:
            return None, "Tangangiz yetarli emas! Vazifalar bo'limidan video ko'rib +1 tanga oling."
        sid = secrets.token_hex(12)
        conn.execute("UPDATE users SET coins = coins - ?, games_played = games_played + 1 WHERE tg_id = ?", (cost, tg_id))
        conn.execute(
            "INSERT INTO game_sessions (id, tg_id, game_id, cost_coins, status, started_at) VALUES (?, ?, ?, ?, 'active', ?)",
            (sid, tg_id, game_id, cost, now),
        )
        conn.execute(
            "INSERT INTO coin_transactions (tg_id, amount, tx_type, description, created_at) VALUES (?, ?, 'game', ?, ?)",
            (tg_id, -cost, f"{ALLOWED_GAMES[game_id]} o'yini boshlandi", now),
        )
        updated = enrich_user(dict(conn.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()))
        return {"session_id": sid, "user": updated}, None


def finish_game_session(tg_id: int, session_id: str, result: str):
    if result not in ("win", "loss", "draw"):
        result = "draw"
    now = int(time.time())
    with get_conn() as conn:
        sess = conn.execute("SELECT * FROM game_sessions WHERE id = ? AND tg_id = ?", (session_id, tg_id)).fetchone()
        if not sess:
            return None, "O'yin sessiyasi topilmadi"
        if sess["status"] != "active":
            return {"user": enrich_user(dict(conn.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone())), "points": 0}, None
        points = 100 if result == "win" else (35 if result == "draw" else 10)
        won_inc = 1 if result == "win" else 0
        conn.execute("UPDATE game_sessions SET status = 'finished', result = ?, finished_at = ? WHERE id = ?", (result, now, session_id))
        conn.execute("UPDATE users SET games_won = games_won + ?, score = score + ? WHERE tg_id = ?", (won_inc, points, tg_id))
        user = enrich_user(dict(conn.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,)).fetchone()))
        return {"user": user, "points": points, "result": result}, None


def get_user_transactions(tg_id: int, limit: int = 15):
    with get_conn() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT amount, tx_type, description, created_at FROM coin_transactions WHERE tg_id = ? ORDER BY id DESC LIMIT ?",
                (tg_id, limit),
            ).fetchall()
        ]


def get_leaderboard(limit: int = 15):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT tg_id, first_name, username, games_won, games_played, videos_watched, score, coins FROM users ORDER BY score DESC, games_won DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [{**dict(r), "rank": calc_rank(r["score"])} for r in rows]


def get_admin_stats():
    with get_conn() as conn:
        return {
            "total_users": conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
            "total_videos": conn.execute("SELECT COALESCE(SUM(videos_watched), 0) FROM users").fetchone()[0],
            "total_games": conn.execute("SELECT COALESCE(SUM(games_played), 0) FROM users").fetchone()[0],
            "total_coins": conn.execute("SELECT COALESCE(SUM(coins), 0) FROM users").fetchone()[0],
        }


def get_all_user_ids():
    with get_conn() as conn:
        return [r[0] for r in conn.execute("SELECT tg_id FROM users WHERE tg_id < 900000 OR tg_id > 900010").fetchall()]


# ==================================================================
# 3. TELEGRAM BOT (AIOGRAM 3 — WEBHOOK & POLLING)
# ==================================================================
router = Router()


class AdminStates(StatesGroup):
    waiting_broadcast = State()


def main_inline_kb() -> InlineKeyboardMarkup:
    url = get_webapp_url() or "https://example.com"
    rows = []
    if url.startswith("https://"):
        rows.append([InlineKeyboardButton(text="🎮 O'YINLARNI OCHISH (MINI APP)", web_app=WebAppInfo(url=url))])
    rows.append([
        InlineKeyboardButton(text="🪙 Balansim", callback_data="my_balance"),
        InlineKeyboardButton(text="🏆 Top Reyting", callback_data="leaderboard"),
    ])
    rows.append([InlineKeyboardButton(text="👥 Do'st taklif qilish (+2 🪙)", callback_data="invite")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def main_reply_kb() -> ReplyKeyboardMarkup:
    url = get_webapp_url()
    top_row = [KeyboardButton(text="🎮 O'yinlarni boshlash", web_app=WebAppInfo(url=url))] if url.startswith("https://") else [KeyboardButton(text="🎮 O'yinlarni boshlash")]
    return ReplyKeyboardMarkup(
        keyboard=[top_row, [KeyboardButton(text="🪙 Balansim"), KeyboardButton(text="🏆 Reyting")]],
        resize_keyboard=True,
    )


@router.message(CommandStart())
async def cmd_start(message: Message):
    ref_id = None
    args = (message.text or "").split(maxsplit=1)
    if len(args) > 1 and args[1].startswith("ref_") and args[1][4:].isdigit():
        ref_id = int(args[1][4:])

    user = get_or_create_user(
        tg_id=message.from_user.id,
        first_name=message.from_user.first_name or "O'yinchi",
        username=message.from_user.username or "",
        referred_by=ref_id,
    )
    text = (
        f"👋 <b>Salom, {user['first_name']}!</b>\n\n"
        f"🔥 <b>ZorPlay PRO — Telegram Mini App</b> ga xush kelibsiz!\n\n"
        f"🎮 <b>8 ta super o'yin bitta ilovada:</b>\n"
        f"♟ Shaxmat  •  ⚫ Shashka\n"
        f"🎱 Bilyard  •  🕵️ Mafiya\n"
        f"💣 Minalar 5×5  •  🃏 21 Ochko\n"
        f"🐍 Neon Iloncha  •  🚀 Kosmik Jang\n\n"
        f"🪙 <b>Tanga qoidasi:</b>\n"
        f"• Har bir o'yin — <b>1 🪙</b>\n"
        f"• <b>Vazifalar</b> bo'limidan har bir video uchun <b>+1 🪙</b>!\n"
        f"• Har 24 soatda bepul <b>+2 🪙</b> kunlik bonus!\n\n"
        f"💰 Balansingiz: <b>{user['coins']} 🪙</b>  |  {user['rank']['icon']} <b>{user['rank']['title']}</b>"
    )
    await message.answer(text, reply_markup=main_reply_kb())
    await message.answer("👇 <b>Mini Appni ochish uchun tugmani bosing:</b>", reply_markup=main_inline_kb())


@router.message(F.text == "🪙 Balansim")
@router.callback_query(F.data == "my_balance")
async def show_balance(event: Message | CallbackQuery):
    u = event.from_user
    user = get_or_create_user(u.id, u.first_name or "O'yinchi", u.username or "")
    text = (
        f"👤 <b>{user['first_name']}</b> ({user['rank']['icon']} {user['rank']['title']})\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🪙 Balans: <b>{user['coins']} tanga</b>\n"
        f"🎬 Ko'rilgan videolar: <b>{user['videos_watched']} ta</b>\n"
        f"🎮 O'ynalgan o'yinlar: <b>{user['games_played']} ta</b>\n"
        f"🏆 G'alabalar: <b>{user['games_won']} ta</b>\n"
        f"⭐ Reyting: <b>{user['score']} ball</b>"
    )
    if isinstance(event, CallbackQuery):
        await event.message.answer(text, reply_markup=main_inline_kb())
        await event.answer()
    else:
        await event.answer(text, reply_markup=main_inline_kb())


@router.message(F.text == "🏆 Reyting")
@router.callback_query(F.data == "leaderboard")
async def show_leaderboard(event: Message | CallbackQuery):
    top = get_leaderboard(limit=10)
    medals = ["🥇", "🥈", "🥉"]
    lines = ["🏆 <b>ENG KUCHLI O'YINCHILAR TOP-10:</b>\n"]
    for i, p in enumerate(top):
        badge = medals[i] if i < 3 else f"<b>{i + 1}.</b>"
        lines.append(f"{badge} {p['first_name']} {p['rank']['icon']} — <b>{p['score']} ball</b> ({p['games_won']} g'alaba)")
    text = "\n".join(lines)
    if isinstance(event, CallbackQuery):
        await event.message.answer(text)
        await event.answer()
    else:
        await event.answer(text)


@router.callback_query(F.data == "invite")
async def show_invite(callback: CallbackQuery, bot: Bot):
    me = await bot.get_me()
    link = f"https://t.me/{me.username}?start=ref_{callback.from_user.id}"
    await callback.message.answer(
        f"👥 <b>Do'stlaringizni taklif qiling!</b>\n"
        f"Har bir do'stingiz uchun <b>+2 🪙 tanga</b> olasiz!\n\n"
        f"🔗 Sizning havolangiz:\n<code>{link}</code>"
    )
    await callback.answer()


@router.message(Command("admin"))
async def cmd_admin(message: Message):
    admins = get_admin_ids()
    if admins and message.from_user.id not in admins:
        await message.answer("⛔ Sizda admin huquqi yo'q.")
        return
    s = get_admin_stats()
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📢 Barchaga xabar yuborish", callback_data="admin_bc")]])
    await message.answer(
        f"🛡 <b>ADMIN PANELI</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"👥 Foydalanuvchilar: <b>{s['total_users']}</b>\n"
        f"🎬 Ko'rilgan videolar: <b>{s['total_videos']}</b>\n"
        f"🎮 O'ynalgan o'yinlar: <b>{s['total_games']}</b>\n"
        f"🪙 Jami tangalar: <b>{s['total_coins']}</b>",
        reply_markup=kb,
    )


@router.callback_query(F.data == "admin_bc")
async def start_bc(callback: CallbackQuery, state: FSMContext):
    admins = get_admin_ids()
    if admins and callback.from_user.id not in admins:
        await callback.answer("Ruxsat yo'q", show_alert=True)
        return
    await state.set_state(AdminStates.waiting_broadcast)
    await callback.message.answer("✍️ Barchaga yuboriladigan xabarni yozing (bekor qilish: /cancel):")
    await callback.answer()


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("✅ Bekor qilindi.")


@router.message(AdminStates.waiting_broadcast)
async def do_bc(message: Message, state: FSMContext, bot: Bot):
    await state.clear()
    sent = 0
    for uid in get_all_user_ids():
        try:
            await bot.copy_message(chat_id=uid, from_chat_id=message.chat.id, message_id=message.message_id)
            sent += 1
            await asyncio.sleep(0.05)
        except Exception:
            pass
    await message.answer(f"✅ Xabar <b>{sent}</b> ta foydalanuvchiga yuborildi!")


# ==================================================================
# 4. FASTAPI SERVERI + AVTOMATIK RENDER WEBHOOK
# ==================================================================
@asynccontextmanager
async def lifespan(fastapi_app: FastAPI):
    global _bot_instance, _dp_instance, _webhook_secret
    init_db()
    polling_task = None

    token = get_bot_token()
    webapp_url = get_webapp_url()

    if token and token != "YOUR_BOT_TOKEN_HERE":
        try:
            _bot_instance = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
            _dp_instance = Dispatcher()
            _dp_instance.include_router(router)
            me = await _bot_instance.get_me()
            BOT_RUNTIME["username"] = f"@{me.username}"

            # Telegram chat pastidagi ko'k "O'ynash" Mini App tugmasini avtomatik o'rnatish!
            if webapp_url.startswith("https://"):
                try:
                    await _bot_instance.set_chat_menu_button(
                        menu_button=MenuButtonWebApp(text="🎮 O'ynash", web_app=WebAppInfo(url=webapp_url))
                    )
                except Exception as e:
                    logger.warning("Menu button o'rnatishda ogohlantirish: %s", e)

            # Render.com da WEBHOOK ishlatamiz (hech qachon conflict bermaydi va juda tez!)
            if webapp_url.startswith("https://"):
                _webhook_secret = hashlib.sha256(token.encode()).hexdigest()[:24]
                wh_url = f"{webapp_url}/webhook/{_webhook_secret}"
                await _bot_instance.set_webhook(wh_url, drop_pending_updates=True)
                BOT_RUNTIME.update({"connected": True, "mode": "webhook", "error": None})
                logger.info("Bot WEBHOOK ulandi: %s (%s)", BOT_RUNTIME["username"], wh_url)
            else:
                await _bot_instance.delete_webhook(drop_pending_updates=True)
                polling_task = asyncio.create_task(_dp_instance.start_polling(_bot_instance))
                BOT_RUNTIME.update({"connected": True, "mode": "polling", "error": None})
                logger.info("Bot POLLING ishga tushdi: %s", BOT_RUNTIME["username"])
        except Exception as exc:
            BOT_RUNTIME.update({"connected": False, "error": str(exc)})
            logger.exception("Botni ulashda xatolik: %s", exc)
    else:
        BOT_RUNTIME.update({"connected": False, "mode": "demo", "error": "BOT_TOKEN o'rnatilmagan"})
        logger.warning("BOT_TOKEN yo'q — faqat Mini App ishlayapti.")

    yield

    if polling_task:
        polling_task.cancel()
        try:
            await polling_task
        except asyncio.CancelledError:
            pass
    if _bot_instance:
        await _bot_instance.session.close()


app = FastAPI(title="ZorPlay PRO", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.post("/webhook/{secret}")
async def telegram_webhook(secret: str, request: Request):
    if not _bot_instance or not _dp_instance or secret != _webhook_secret:
        raise HTTPException(status_code=403, detail="Forbidden")
    data = await request.json()
    update = Update.model_validate(data, context={"bot": _bot_instance})
    await _dp_instance.feed_update(_bot_instance, update)
    return {"ok": True}


@app.get("/api/bot-status")
def api_bot_status():
    return {**BOT_RUNTIME, "webapp_url": get_webapp_url()}


def verify_tg(init_data: str) -> dict | None:
    if not init_data:
        return None
    parsed = dict(parse_qsl(init_data, keep_blank_values=True))
    if not parsed:
        return None
    token = get_bot_token()
    if token and token != "YOUR_BOT_TOKEN_HERE":
        rhash = parsed.pop("hash", "")
        check = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), rhash):
            return None
    if parsed.get("user"):
        try:
            return json.loads(parsed["user"])
        except Exception:
            return None
    return None


def resolve_user(x_tg_init_data: str | None, x_demo_user_id: str | None, x_demo_name: str | None):
    tg_u = verify_tg(x_tg_init_data or "")
    if tg_u and "id" in tg_u:
        return get_or_create_user(int(tg_u["id"]), tg_u.get("first_name", "O'yinchi"), tg_u.get("username", ""))
    uid = int(x_demo_user_id) if (x_demo_user_id and x_demo_user_id.isdigit()) else 1001001
    return get_or_create_user(uid, (x_demo_name or "Siz (O'yinchi)").strip()[:32], "demo_player")


class StartTaskReq(BaseModel):
    task_id: int

class ClaimTaskReq(BaseModel):
    token: str

class StartGameReq(BaseModel):
    game_id: str

class FinishGameReq(BaseModel):
    session_id: str
    result: str

class ClaimAchReq(BaseModel):
    ach_id: str


@app.get("/")
def serve_home():
    return FileResponse(INDEX_HTML)


@app.get("/api/health")
def api_health():
    return {"status": "ok", "games": len(ALLOWED_GAMES), "bot": BOT_RUNTIME["connected"]}


@app.get("/api/me")
def api_me(x_tg_init_data: str | None = Header(default=None), x_demo_user_id: str | None = Header(default=None), x_demo_name: str | None = Header(default=None)):
    u = resolve_user(x_tg_init_data, x_demo_user_id, x_demo_name)
    return {"user": u, "transactions": get_user_transactions(u["tg_id"]), "achievements": get_user_achievements(u["tg_id"])}


@app.get("/api/tasks")
def api_tasks():
    return {"tasks": get_active_tasks()}


@app.post("/api/tasks/start")
def api_task_start(req: StartTaskReq, x_tg_init_data: str | None = Header(default=None), x_demo_user_id: str | None = Header(default=None), x_demo_name: str | None = Header(default=None)):
    u = resolve_user(x_tg_init_data, x_demo_user_id, x_demo_name)
    res, err = start_watch_session(u["tg_id"], req.task_id)
    if err:
        raise HTTPException(status_code=400, detail=err)
    return res


@app.post("/api/tasks/claim")
def api_task_claim(req: ClaimTaskReq, x_tg_init_data: str | None = Header(default=None), x_demo_user_id: str | None = Header(default=None), x_demo_name: str | None = Header(default=None)):
    u = resolve_user(x_tg_init_data, x_demo_user_id, x_demo_name)
    res, err = claim_watch_reward(u["tg_id"], req.token)
    if err:
        raise HTTPException(status_code=400, detail=err)
    return res


@app.post("/api/daily-bonus")
def api_daily(x_tg_init_data: str | None = Header(default=None), x_demo_user_id: str | None = Header(default=None), x_demo_name: str | None = Header(default=None)):
    u = resolve_user(x_tg_init_data, x_demo_user_id, x_demo_name)
    res, err = claim_daily_bonus(u["tg_id"])
    if err:
        raise HTTPException(status_code=400, detail=err)
    return res


@app.post("/api/achievements/claim")
def api_ach(req: ClaimAchReq, x_tg_init_data: str | None = Header(default=None), x_demo_user_id: str | None = Header(default=None), x_demo_name: str | None = Header(default=None)):
    u = resolve_user(x_tg_init_data, x_demo_user_id, x_demo_name)
    res, err = claim_achievement(u["tg_id"], req.ach_id)
    if err:
        raise HTTPException(status_code=400, detail=err)
    return res


@app.post("/api/games/start")
def api_game_start(req: StartGameReq, x_tg_init_data: str | None = Header(default=None), x_demo_user_id: str | None = Header(default=None), x_demo_name: str | None = Header(default=None)):
    u = resolve_user(x_tg_init_data, x_demo_user_id, x_demo_name)
    res, err = start_game_session(u["tg_id"], req.game_id, cost=1)
    if err:
        raise HTTPException(status_code=402, detail=err)
    return res


@app.post("/api/games/finish")
def api_game_finish(req: FinishGameReq, x_tg_init_data: str | None = Header(default=None), x_demo_user_id: str | None = Header(default=None), x_demo_name: str | None = Header(default=None)):
    u = resolve_user(x_tg_init_data, x_demo_user_id, x_demo_name)
    res, err = finish_game_session(u["tg_id"], req.session_id, req.result)
    if err:
        raise HTTPException(status_code=400, detail=err)
    return res


@app.get("/api/leaderboard")
def api_lb():
    return {"leaderboard": get_leaderboard(limit=15)}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
