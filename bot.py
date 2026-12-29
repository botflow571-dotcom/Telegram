import asyncio
import os
import re
import sqlite3
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

load_dotenv()

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHANNEL_ID = int(os.environ["CHANNEL_ID"])
GROUP_ID = int(os.environ["GROUP_ID"])
ADMIN_IDS = {int(x.strip()) for x in os.environ["ADMIN_IDS"].split(",") if x.strip()}

# --- Baza ---
conn = sqlite3.connect("catalog.db")
cur = conn.cursor()
cur.execute("""
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT,
    price TEXT,
    sizes TEXT,
    raw_text TEXT,
    msg_id INTEGER
)
""")
conn.commit()

class AdminStates(StatesGroup):
    waiting_group_msg = State()
    waiting_ban_word = State()

BAN_WORDS = set()
LINK_PATTERN = re.compile(r"(https?://|t\.me/|telegram\.me/|@\w+)", re.IGNORECASE)

def parse_product(text: str) -> dict:
    price_match = re.search(r"(narx[i]?|price)[:\s\-]*([^\n]+)", text, re.IGNORECASE)
    size_match = re.search(r"(razmer|o'lcham|size)[:\s\-]*([^\n]+)", text, re.IGNORECASE)
    first_line = text.strip().splitlines()[0] if text.strip() else "Nomsiz mahsulot"
    return {
        "title": first_line[:120],
        "price": price_match.group(2).strip() if price_match else "Ko'rsatilmagan",
        "sizes": size_match.group(2).strip() if size_match else "Ko'rsatilmagan",
    }

def search_products(query: str):
    words = [w.lower() for w in re.findall(r"\w+", query) if len(w) > 2]
    if not words:
        return []
    cur.execute("SELECT title, price, sizes FROM products ORDER BY id DESC LIMIT 100")
    rows = cur.fetchall()
    results = []
    for title, price, sizes in rows:
        blob = f"{title} {price} {sizes}".lower()
        if any(w in blob for w in words):
            results.append((title, price, sizes))
    return results[:5]

def admin_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 Guruhga xabar yozish", callback_data="adm_send_group")],
        [InlineKeyboardButton(text="🚫 Taqiqlangan so'z qo'shish", callback_data="adm_add_word")],
        [InlineKeyboardButton(text="📦 Baza statistikasi", callback_data="adm_stats")],
    ])

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

@dp.channel_post(F.chat.id == CHANNEL_ID)
async def on_channel_post(message: Message):
    text = message.text or message.caption or ""
    if not text.strip():
        return
    parsed = parse_product(text)
    cur.execute(
        "INSERT INTO products (title, price, sizes, raw_text, msg_id) VALUES (?, ?, ?, ?, ?)",
        (parsed["title"], parsed["price"], parsed["sizes"], text, message.message_id),
    )
    conn.commit()

@dp.message(F.chat.id == GROUP_ID)
async def group_handler(message: Message):
    user = message.from_user
    if not user or user.id in ADMIN_IDS:
        return

    text = message.text or message.caption or ""
    is_forward_spam = message.forward_origin is not None
    has_link = bool(LINK_PATTERN.search(text))
    has_ban_word = any(word in text.lower() for word in BAN_WORDS)

    if is_forward_spam or has_link or has_ban_word:
        try:
            await message.delete()
            await bot.ban_chat_member(chat_id=GROUP_ID, user_id=user.id)
        except Exception as e:
            for admin_id in ADMIN_IDS:
                await bot.send_message(admin_id, f"Bloklashda xato: {e}")
        return

    ask_triggers = ("narx", "qancha", "razmer", "o'lcham", "bormi", "bor", "nomi", "sum", "so'm")
    if any(k in text.lower() for k in ask_triggers):
        matches = search_products(text)
        if matches:
            lines = [f"• <b>{t}</b>\n  Narxi: {p} | Razmer: {s}" for t, p, s in matches]
            await message.reply("Topilgan ma'lumotlar:\n\n" + "\n\n".join(lines), parse_mode="HTML")

@dp.message(Command("admin"))
async def cmd_admin(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    await message.answer("Admin panel:", reply_markup=admin_menu())

@dp.callback_query(F.data == "adm_send_group")
async def cb_send_group(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id not in ADMIN_IDS:
        return
    await state.set_state(AdminStates.waiting_group_msg)
    await callback.message.answer("Guruhga yuboriladigan xabarni kiriting:")
    await callback.answer()

@dp.message(AdminStates.waiting_group_msg)
async def process_group_msg(message: Message, state: FSMContext):
    await bot.send_message(GROUP_ID, message.text)
    await state.clear()
    await message.answer("Xabar guruhga yuborildi.", reply_markup=admin_menu())

@dp.callback_query(F.data == "adm_add_word")
async def cb_add_word(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id not in ADMIN_IDS:
        return
    await state.set_state(AdminStates.waiting_ban_word)
    await callback.message.answer("Taqiqlangan so'zni yozing:")
    await callback.answer()

@dp.message(AdminStates.waiting_ban_word)
async def process_ban_word(message: Message, state: FSMContext):
    BAN_WORDS.add(message.text.strip().lower())
    await state.clear()
    await message.answer("So'z qo'shildi.", reply_markup=admin_menu())

@dp.callback_query(F.data == "adm_stats")
async def cb_stats(callback: CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        return
    cur.execute("SELECT COUNT(*) FROM products")
    count = cur.fetchone()[0]
    await callback.message.answer(f"Bazadagi mahsulotlar soni: {count}")
    await callback.answer()

async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
