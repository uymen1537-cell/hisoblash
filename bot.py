import asyncio
import json
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import InputMediaPhoto, KeyboardButton, Message, ReplyKeyboardMarkup

# --- SOZLAMALAR ---
BOT_TOKEN = "9088592961:AAH20ZiKTm12i7_lhNloYcOyIR1wmTIfws8"
ADMIN_ID = 8351123366  # Sizning shaxsiy Telegram ID raqamingiz
GROUP_ID = -1004334088318  # O'yin o'tkaziladigan guruhning ID raqami
TIMEZONE = ZoneInfo("Asia/Tashkent")
DATA_FILE = "konkurs_data.json"

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())


# --- HOLATLAR (FSM) ---
class AdminStates(StatesGroup):
    waiting_prize_text = State()
    waiting_prize_photo = State()
    waiting_description = State()
    waiting_end_time = State()
    waiting_set_score = State()
    waiting_add_score = State()
    waiting_del_user = State()
    waiting_transfer_source = State()
    waiting_transfer_target = State()


# --- YORDAMCHI FUNKSIYALAR ---
def is_target_group(message: Message) -> bool:
    return message.chat.id == GROUP_ID


def is_admin(message: Message) -> bool:
    return message.from_user is not None and message.from_user.id == ADMIN_ID


def next_sunday_13_str() -> str:
    now = datetime.now(TIMEZONE)
    days_ahead = (6 - now.weekday()) % 7
    if days_ahead == 0 and now.hour >= 13:
        days_ahead = 7
    target = (now + timedelta(days=days_ahead)).replace(
        hour=13, minute=0, second=0, microsecond=0
    )
    return target.strftime("%Y-%m-%d %H:%M")


def default_prizes() -> dict:
    return {
        "1": {"title": "Maxsus sovrin (1-o'rin)", "photo": None},
        "2": {"title": "Belgilanmagan", "photo": None},
        "3": {"title": "Belgilanmagan", "photo": None},
    }


def load_data() -> dict:
    default_data = {
        "active": False,
        "users": {},
        "counted_members": [],
        "prizes": default_prizes(),
        "description": "Guruhga eng ko'p odam qo'shgan ishtirokchi g'olib bo'ladi. Iloji boricha erkaklarni qo'shmanglar!",
        "end_time": next_sunday_13_str(),
        "live_board_msg_id": None,
        "last_board_text": "",
    }
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            for k, v in default_data.items():
                if k not in data:
                    data[k] = v
            if not isinstance(data.get("prizes"), dict):
                data["prizes"] = default_prizes()
            for rank in ["1", "2", "3"]:
                if rank not in data["prizes"]:
                    data["prizes"][rank] = {"title": "Belgilanmagan", "photo": None}
            return data
    return default_data


def save_data(data: dict) -> None:
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)


def find_user_in_data(data: dict, target: str):
    clean = target.strip()
    clean_lower = clean.lower()
    if not clean_lower.startswith("@") and not clean_lower.isdigit():
        clean_lower = "@" + clean_lower

    for uid, info in data["users"].items():
        if uid == clean or info.get("username", "").lower() == clean_lower:
            return uid, info
    return None, None


def format_countdown(end_time_str: str) -> str:
    try:
        target_dt = datetime.strptime(end_time_str, "%Y-%m-%d %H:%M").replace(tzinfo=TIMEZONE)
    except ValueError:
        return "Vaqt belgilanmagan"

    now = datetime.now(TIMEZONE)
    diff = target_dt - now
    total_seconds = int(diff.total_seconds())
    if total_seconds <= 0:
        return "0 kun 0 soat 0 daqiqa (Yakunlanmoqda...)"

    days = total_seconds // 86400
    hours = (total_seconds % 86400) // 3600
    minutes = (total_seconds % 3600) // 60
    return f"{days} kun {hours} soat {minutes} daqiqa"


def prizes_summary_text(prizes: dict) -> str:
    p1 = prizes.get("1", {}).get("title", "Belgilanmagan")
    p2 = prizes.get("2", {}).get("title", "Belgilanmagan")
    p3 = prizes.get("3", {}).get("title", "Belgilanmagan")
    lines = [f"🥇 **1-o'ringa:** {p1}"]
    if p2 and p2 != "Belgilanmagan":
        lines.append(f"🥈 **2-o'ringa:** {p2}")
    if p3 and p3 != "Belgilanmagan":
        lines.append(f"🥉 **3-o'ringa:** {p3}")
    return "\n".join(lines)


def build_live_board_text(data: dict) -> str:
    countdown = format_countdown(data.get("end_time", ""))
    status_line = "🟢 **KONKURS FAOLLASHGAN**" if data.get("active") else "🔴 **KONKURS YAKUNLANGAN**"
    p1 = data.get("prizes", {}).get("1", {}).get("title", "Belgilanmagan")
    p2 = data.get("prizes", {}).get("2", {}).get("title", "Belgilanmagan")

    sovrin_qatori = f"🥇 1-o'rin: {p1}"
    if p2 and p2 != "Belgilanmagan":
        sovrin_qatori += f"\n🥈 2-o'rin: {p2}"

    header = (
        f"⏳ **QOLGAN VAQT:** `{countdown}`\n"
        f"🗓 **Tugash vaqti:** `{data.get('end_time', '-')}`\n"
        f"{status_line}\n"
        f"🎁 **Sovrinlar:**\n{sovrin_qatori}\n"
        f"⚠️ **Shart:** Iloji boricha **erkaklarni qo'shmanglar**!\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
    )

    if not data["users"]:
        body = "📊 **O'RINLAR RO'YXATI:**\nHozircha hech kim odam qo'shmagan."
    else:
        sorted_users = sorted(
            data["users"].items(), key=lambda x: x[1]["count"], reverse=True
        )
        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        lines = ["📊 **HOZIRGI O'RINLAR (TOP-15):**\n"]
        for idx, (uid, info) in enumerate(sorted_users[:15], start=1):
            badge = medals.get(idx, f"**{idx}.**")
            lines.append(f"{badge} {info['name']} ({info['username']}) — **{info['count']} ta**")
        body = "\n".join(lines)

    footer = "\n━━━━━━━━━━━━━━━━━━━━\n🔄 *Har daqiqada avtomatik yangilanadi*"
    return header + body + footer


async def sync_live_board(data: dict, force_new: bool = False) -> None:
    text = build_live_board_text(data)
    msg_id = data.get("live_board_msg_id")

    if not force_new and msg_id:
        if text == data.get("last_board_text"):
            return
        try:
            await bot.edit_message_text(
                chat_id=GROUP_ID,
                message_id=msg_id,
                text=text,
                parse_mode="Markdown",
            )
            data["last_board_text"] = text
            save_data(data)
            return
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            return
        except TelegramBadRequest as e:
            if "message is not modified" in str(e).lower():
                data["last_board_text"] = text
                save_data(data)
                return

    sent = await bot.send_message(GROUP_ID, text, parse_mode="Markdown")
    data["live_board_msg_id"] = sent.message_id
    data["last_board_text"] = text
    save_data(data)


def format_announcement(data: dict, is_restart: bool = False) -> str:
    header = (
        "🙏 **Barchadan uzr so'raymiz!**\n"
        "Botda texnik kamchilik bo'lgani sababli hisob-kitobni **qayta boshlaymiz**.\n"
        "🤝 Bungacha odam qo'shgan ishtirokchilar — **xavotir olmang**, qo'shgan odamlaringizni albatta hisobga qo'shib qo'yamiz!\n\n"
        "🎉 **KONKURS QAYTA BOSHLANDI!** 🎉\n\n"
    ) if is_restart else (
        "🎉 **DIQQAT! GURUHIMIZDA KONKURS BOSHLANDI!** 🎉\n\n"
    )

    return (
        f"{header}"
        f"📝 **Tavsif:** {data['description']}\n\n"
        f"🎁 **Sovrinlar:**\n{prizes_summary_text(data.get('prizes', {}))}\n\n"
        f"⚠️ **Muhim shart:** Iloji boricha **erkaklarni qo'shmanglar**!\n"
        f"⏰ **Yakunlanish vaqti:** `{data['end_time']}` (Yakshanba 13:00)\n\n"
        "Do'stlaringizni taklif qiling va g'olib bo'ling! 🚀"
    )


async def send_announcement_to_group(data: dict, is_restart: bool = False) -> None:
    caption = format_announcement(data, is_restart=is_restart)
    photos = []
    for rank in ["1", "2", "3"]:
        photo_id = data.get("prizes", {}).get(rank, {}).get("photo")
        if photo_id:
            photos.append(photo_id)

    if len(photos) == 1:
        await bot.send_photo(GROUP_ID, photo=photos[0], caption=caption, parse_mode="Markdown")
    elif len(photos) > 1:
        media = [
            InputMediaPhoto(media=pid, caption=caption if idx == 0 else None, parse_mode="Markdown" if idx == 0 else None)
            for idx, pid in enumerate(photos)
        ]
        await bot.send_media_group(GROUP_ID, media=media)
    else:
        await bot.send_message(GROUP_ID, caption, parse_mode="Markdown")


async def finish_contest_logic(data: dict, notify_admin_chat_id: int | None = None) -> None:
    data["active"] = False
    save_data(data)
    await sync_live_board(data, force_new=False)

    if not data["users"]:
        msg = "🏁 **O'yin tugadi!** Afsuski, hech kim odam qo'shmadi."
        await bot.send_message(GROUP_ID, msg, parse_mode="Markdown")
        if notify_admin_chat_id:
            await bot.send_message(notify_admin_chat_id, msg, parse_mode="Markdown")
        return

    sorted_users = sorted(data["users"].items(), key=lambda x: x[1]["count"], reverse=True)
    winner_id, winner_info = sorted_users[0]
    p1 = data.get("prizes", {}).get("1", {}).get("title", "Belgilanmagan")

    lines = [
        "🏆 **O'YIN TUGADI! G'OLIBLAR ANIQLANDI!** 🏆\n",
        f"🥇 **1-o'rin:** {winner_info['name']} ({winner_info['username']}) — **{winner_info['count']} ta**\n🎁 Sovrin: {p1}",
    ]
    if len(sorted_users) > 1:
        s2_id, s2_info = sorted_users[1]
        p2 = data.get("prizes", {}).get("2", {}).get("title", "Belgilanmagan")
        lines.append(f"\n🥈 **2-o'rin:** {s2_info['name']} ({s2_info['username']}) — **{s2_info['count']} ta**")
        if p2 and p2 != "Belgilanmagan":
            lines.append(f"🎁 Sovrin: {p2}")

    lines.append("\nTabriklaymiz! 🎉")
    await bot.send_message(GROUP_ID, "\n".join(lines), parse_mode="Markdown")

    admin_msg = (
        "✅ **Konkurs yakunlandi! 1-o'rin g'olibi ma'lumotlari:**\n\n"
        f"👤 Ismi: {winner_info['name']}\n"
        f"🔗 Username: {winner_info['username']}\n"
        f"🆔 ID: `{winner_id}`\n"
        f"📊 Natija: {winner_info['count']} ta odam"
    )
    try:
        await bot.send_message(ADMIN_ID, admin_msg, parse_mode="Markdown")
    except Exception:
        pass


# --- RANGLI TUGMALAR MENYUSI ---
def colored_btn(text: str, style: str | None = None) -> KeyboardButton:
    try:
        if style:
            return KeyboardButton(text=text, style=style)
    except TypeError:
        pass
    return KeyboardButton(text=text)


def admin_main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                colored_btn("🟢 Boshlash", "success"),
                colored_btn("🔴 Tugatish", "danger"),
            ],
            [
                colored_btn("📌 Jonli tablo", "primary"),
                colored_btn("⏳ Tugash vaqti", "primary"),
            ],
            [
                colored_btn("🎁 Sovrin va Tavsif", "primary"),
                colored_btn("📢 E'lon yuborish", "primary"),
            ],
            [
                colored_btn("✏️ Ballarni tahrirlash", "primary"),
                colored_btn("🔄 Hisobni o'tkazish", "primary"),
            ],
            [colored_btn("❌ Bekor qilish", "danger")],
        ],
        resize_keyboard=True,
    )


def prize_edit_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                colored_btn("🥇 1-o'ringa sovrin qo'yish", "success"),
                colored_btn("🥈 2-o'ringa sovrin qo'yish", "primary"),
            ],
            [
                colored_btn("🥉 3-o'ringa sovrin qo'yish", "primary"),
                colored_btn("📝 Tavsifni o'zgartirish", "primary"),
            ],
            [colored_btn("⬅️ Asosiy menyu", "danger")],
        ],
        resize_keyboard=True,
    )


def score_edit_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                colored_btn("🔢 Aniq ball qo'yish", "success"),
                colored_btn("➕/➖ Ball qo'shish/ayirish", "primary"),
            ],
            [
                colored_btn("🗑 Ro'yxatdan o'chirish", "danger"),
                colored_btn("⬅️ Asosiy menyu", "danger"),
            ],
        ],
        resize_keyboard=True,
    )


def cancel_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[colored_btn("❌ Bekor qilish", "danger")]],
        resize_keyboard=True,
    )


def save_exit_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                colored_btn("✅ Saqlash", "success"),
                colored_btn("🚪 Chiqish", "danger"),
            ]
        ],
        resize_keyboard=True,
    )


# --- /start ---
@dp.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    data = load_data()
    if is_admin(message):
        status = "🟢 Faol" if data["active"] else "🔴 To'xtagan"
        await message.answer(
            "👋 Salom, Admin! Boshqaruv paneli tayyor.\n\n"
            f"📌 Holat: **{status}**\n"
            f"⏳ Tugash vaqti: `{data['end_time']}`\n"
            f"{prizes_summary_text(data['prizes'])}\n"
            f"📝 Tavsif: {data['description']}",
            parse_mode="Markdown",
            reply_markup=admin_main_keyboard(),
        )
    else:
        await message.answer(
            "👋 Salom! Konkurs botiga xush kelibsiz.\n\n"
            f"{prizes_summary_text(data['prizes'])}\n"
            f"📝 **Tavsif:** {data['description']}\n"
            "⚠️ **Shart:** Iloji boricha erkaklarni qo'shmanglar!\n"
            f"⏰ **Yakunlanish:** `{data['end_time']}`",
            parse_mode="Markdown",
        )


@dp.message(F.text.in_(["❌ Bekor qilish", "⬅️ Asosiy menyu", "🚪 Chiqish"]))
async def cancel_action(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.clear()
    await message.answer("👌 Chiqildi. Asosiy menyu:", reply_markup=admin_main_keyboard())


# --- 1. BOSHLASH ---
@dp.message(F.text == "🟢 Boshlash")
async def btn_start_contest(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.clear()
    old_data = load_data()
    is_restart = len(old_data.get("users", {})) > 0

    try:
        target_dt = datetime.strptime(old_data.get("end_time", ""), "%Y-%m-%d %H:%M").replace(tzinfo=TIMEZONE)
        end_str = old_data["end_time"] if target_dt > datetime.now(TIMEZONE) else next_sunday_13_str()
    except ValueError:
        end_str = next_sunday_13_str()

    data = {
        "active": True,
        "users": {},
        "counted_members": [],
        "prizes": old_data.get("prizes", default_prizes()),
        "description": old_data.get(
            "description",
            "Guruhga eng ko'p odam qo'shgan ishtirokchi g'olib bo'ladi. Iloji boricha erkaklarni qo'shmanglar!",
        ),
        "end_time": end_str,
        "live_board_msg_id": None,
        "last_board_text": "",
    }
    save_data(data)

    await send_announcement_to_group(data, is_restart=is_restart)
    await sync_live_board(data, force_new=True)
    await message.answer(
        "✅ Konkurs boshlandi, e'lon va jonli tablo guruhga yuborildi!",
        reply_markup=admin_main_keyboard(),
    )


# --- 2. JONLI TABLONI GURUHDA QAYTA YARATISH ---
@dp.message(F.text == "📌 Jonli tablo")
async def btn_refresh_live_board(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.clear()
    data = load_data()
    await sync_live_board(data, force_new=True)
    await message.answer("📌 Guruhda yangi jonli tablo yaratildi.", reply_markup=admin_main_keyboard())


# --- 3. TUGASH VAQTINI BELGILASH ---
@dp.message(F.text == "⏳ Tugash vaqti")
async def btn_ask_end_time(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    data = load_data()
    await state.set_state(AdminStates.waiting_end_time)
    await message.answer(
        f"Hozirgi tugash vaqti: `{data['end_time']}`\n\n"
        "Yangi sana va soatni `YYYY-MM-DD HH:MM` formatida yozing.\n"
        f"Masalan: `{next_sunday_13_str()}`",
        parse_mode="Markdown",
        reply_markup=cancel_keyboard(),
    )


@dp.message(AdminStates.waiting_end_time)
async def process_end_time(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    raw = message.text.strip()
    try:
        dt = datetime.strptime(raw, "%Y-%m-%d %H:%M").replace(tzinfo=TIMEZONE)
    except ValueError:
        await message.answer("⚠️ Format xato! Masalan: `2026-11-29 13:00` ko'rinishida yozing.", parse_mode="Markdown")
        return

    if dt <= datetime.now(TIMEZONE):
        await message.answer("⚠️ Bu vaqt allaqachon o'tib ketgan. Kelajakdagi vaqtni kiriting.")
        return

    data = load_data()
    data["end_time"] = dt.strftime("%Y-%m-%d %H:%M")
    data["last_board_text"] = ""
    save_data(data)
    await sync_live_board(data, force_new=False)
    await state.clear()
    await message.answer(f"✅ Tugash vaqti `{data['end_time']}` qilib belgilandi!", parse_mode="Markdown", reply_markup=admin_main_keyboard())


# --- 4. E'LON YUBORISH ---
@dp.message(F.text == "📢 E'lon yuborish")
async def btn_send_announcement(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.clear()
    data = load_data()
    await send_announcement_to_group(data, is_restart=False)
    await message.answer("✅ E'lon guruhga yuborildi!", reply_markup=admin_main_keyboard())


# --- 5. SOVRINLAR (1-O'RIN, 2-O'RIN, 3-O'RIN + RASM + SAQLASH/CHIQISH) VA TAVSIF ---
@dp.message(F.text == "🎁 Sovrin va Tavsif")
async def btn_prize_menu(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.clear()
    data = load_data()
    p = data.get("prizes", {})
    await message.answer(
        "🎁 **Hozirgi sovrinlar va tavsif:**\n\n"
        f"🥇 **1-o'ringa:** {p.get('1', {}).get('title', 'Belgilanmagan')} {'🖼' if p.get('1', {}).get('photo') else ''}\n"
        f"🥈 **2-o'ringa:** {p.get('2', {}).get('title', 'Belgilanmagan')} {'🖼' if p.get('2', {}).get('photo') else ''}\n"
        f"🥉 **3-o'ringa:** {p.get('3', {}).get('title', 'Belgilanmagan')} {'🖼' if p.get('3', {}).get('photo') else ''}\n\n"
        f"📝 **Tavsif:** {data['description']}",
        parse_mode="Markdown",
        reply_markup=prize_edit_keyboard(),
    )


@dp.message(F.text.in_([
    "🥇 1-o'ringa sovrin qo'yish",
    "🥈 2-o'ringa sovrin qo'yish",
    "🥉 3-o'ringa sovrin qo'yish",
]))
async def ask_prize_title(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    if "1-o'ringa" in message.text:
        rank = "1"
    elif "2-o'ringa" in message.text:
        rank = "2"
    else:
        rank = "3"

    await state.update_data(target_rank=rank, draft_photo=None)
    await state.set_state(AdminStates.waiting_prize_text)
    await message.answer(
        f"🏆 **{rank}-o'ringa** sovrin tavsifini yozing:",
        parse_mode="Markdown",
        reply_markup=cancel_keyboard(),
    )


@dp.message(AdminStates.waiting_prize_text)
async def save_prize_title_and_ask_photo(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    st = await state.get_data()
    rank = st.get("target_rank", "1")
    title = message.text.strip()
    await state.update_data(prize_title=title, draft_photo=None)
    await state.set_state(AdminStates.waiting_prize_photo)
    await message.answer(
        f"🖼 Endi **{rank}-o'ringa** sovrin rasmini tashlang.\n"
        "Rasm tashlagach **«✅ Saqlash»** tugmasini bosing (yoki rasmsiz saqlash uchun ham **«✅ Saqlash»** ni bosing).",
        parse_mode="Markdown",
        reply_markup=save_exit_keyboard(),
    )


@dp.message(AdminStates.waiting_prize_photo)
async def handle_prize_photo_and_save(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    st = await state.get_data()
    rank = st.get("target_rank", "1")
    title = st.get("prize_title", "Belgilanmagan")
    draft_photo = st.get("draft_photo")

    if message.photo:
        photo_id = message.photo[-1].file_id
        await state.update_data(draft_photo=photo_id)
        await message.answer(
            "🖼 Rasm qabul qilindi! Saqlash uchun **«✅ Saqlash»** tugmasini bosing.",
            parse_mode="Markdown",
            reply_markup=save_exit_keyboard(),
        )
        return

    if message.text and message.text.strip() == "✅ Saqlash":
        final_photo = draft_photo
        data = load_data()
        data["prizes"][rank] = {"title": title, "photo": final_photo}
        data["last_board_text"] = ""
        save_data(data)
        await sync_live_board(data, force_new=False)
        await state.clear()

        if final_photo:
            done_msg = f"✅ {rank}-o'ringa tavsif va rasm qo'shildi!"
        else:
            done_msg = f"✅ {rank}-o'ringa tavsif qo'shildi!"

        await message.answer(done_msg, reply_markup=admin_main_keyboard())
        return

    await message.answer(
        "⚠️ Rasm tashlang yoki **«✅ Saqlash»** / **«🚪 Chiqish»** tugmalaridan birini bosing.",
        parse_mode="Markdown",
        reply_markup=save_exit_keyboard(),
    )


@dp.message(F.text == "📝 Tavsifni o'zgartirish")
async def ask_description(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.set_state(AdminStates.waiting_description)
    await message.answer("📝 Konkurs tavsifini yozib yuboring:", reply_markup=cancel_keyboard())


@dp.message(AdminStates.waiting_description)
async def save_description(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    data = load_data()
    data["description"] = message.text.strip()
    save_data(data)
    await state.clear()
    await message.answer(f"✅ Tavsif yangilandi:\n📝 **{data['description']}**", parse_mode="Markdown", reply_markup=admin_main_keyboard())


# --- 6. BALLARNI TAHRIRLASH ---
@dp.message(F.text == "✏️ Ballarni tahrirlash")
async def btn_score_menu(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.clear()
    await message.answer("✏️ Qanday o'zgartirish kiritmoqchisiz?", reply_markup=score_edit_keyboard())


@dp.message(F.text == "🔢 Aniq ball qo'yish")
async def ask_set_score(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.set_state(AdminStates.waiting_set_score)
    await message.answer("Ishtirokchining `@username` (yoki ID) va aniq sonini yozing.\nMasalan: `@ali_valiyev 12`", parse_mode="Markdown", reply_markup=cancel_keyboard())


@dp.message(AdminStates.waiting_set_score)
async def process_set_score(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    parts = message.text.strip().split()
    if len(parts) < 2 or not parts[1].lstrip("-").isdigit():
        await message.answer("⚠️ Noto'g'ri format. Masalan: `@ali_valiyev 12`", parse_mode="Markdown")
        return

    target, val = parts[0], int(parts[1])
    data = load_data()
    uid, info = find_user_in_data(data, target)

    if uid:
        data["users"][uid]["count"] = val
        display_name = f"{info['name']} ({info['username']})"
    else:
        uname = target if target.startswith("@") else (f"@{target}" if not target.isdigit() else "Nik yo'q")
        new_uid = target if target.isdigit() else f"manual_{target.lstrip('@').lower()}"
        data["users"][new_uid] = {"name": target, "username": uname, "count": val}
        display_name = f"{target} ({uname})"

    save_data(data)
    await sync_live_board(data, force_new=False)
    await state.clear()
    await message.answer(f"✅ **{display_name}** balli **{val} ta** qilib belgilandi.", parse_mode="Markdown", reply_markup=admin_main_keyboard())


@dp.message(F.text == "➕/➖ Ball qo'shish/ayirish")
async def ask_add_score(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.set_state(AdminStates.waiting_add_score)
    await message.answer("`@username` (yoki ID) va qo'shiladigan/ayiriladigan sonni yozing.\nMasalan: `@ali_valiyev 5` yoki `@ali_valiyev -2`", parse_mode="Markdown", reply_markup=cancel_keyboard())


@dp.message(AdminStates.waiting_add_score)
async def process_add_score(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    parts = message.text.strip().split()
    if len(parts) < 2 or not parts[1].lstrip("-").isdigit():
        await message.answer("⚠️ Noto'g'ri format. Masalan: `@ali_valiyev 5`", parse_mode="Markdown")
        return

    target, delta = parts[0], int(parts[1])
    data = load_data()
    uid, info = find_user_in_data(data, target)
    if not uid:
        await message.answer("❌ Bunday ishtirokchi topilmadi. Avval «🔢 Aniq ball qo'yish» orqali qo'shing.")
        return

    data["users"][uid]["count"] = max(0, data["users"][uid]["count"] + delta)
    new_val = data["users"][uid]["count"]
    save_data(data)
    await sync_live_board(data, force_new=False)
    await state.clear()
    await message.answer(f"✅ **{info['name']}** ({info['username']}) natijasi yangilandi: **{new_val} ta**.", parse_mode="Markdown", reply_markup=admin_main_keyboard())


@dp.message(F.text == "🗑 Ro'yxatdan o'chirish")
async def ask_del_user(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.set_state(AdminStates.waiting_del_user)
    await message.answer("O'chirmoqchi bo'lgan ishtirokchining `@username` yoki ID sini yozing:", parse_mode="Markdown", reply_markup=cancel_keyboard())


@dp.message(AdminStates.waiting_del_user)
async def process_del_user(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    target = message.text.strip()
    data = load_data()
    uid, info = find_user_in_data(data, target)
    if not uid:
        await message.answer("❌ Bunday ishtirokchi topilmadi.")
        return

    del data["users"][uid]
    save_data(data)
    await sync_live_board(data, force_new=False)
    await state.clear()
    await message.answer(f"🗑 **{info['name']}** ({info['username']}) ro'yxatdan o'chirildi.", parse_mode="Markdown", reply_markup=admin_main_keyboard())


# --- 7. HISOBNI BOSHQA AKKAUNTGA O'TKAZISH ---
@dp.message(F.text == "🔄 Hisobni o'tkazish")
async def ask_transfer_source(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.set_state(AdminStates.waiting_transfer_source)
    await message.answer(
        "1️⃣ Qaysi ishtirokchining qo'shgan odamlarini ko'chirmoqchisiz?\n"
        "Uning hozirgi `@username` yoki ID sini yozing:",
        parse_mode="Markdown",
        reply_markup=cancel_keyboard(),
    )


@dp.message(AdminStates.waiting_transfer_source)
async def process_transfer_source(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    source_target = message.text.strip()
    data = load_data()
    uid, info = find_user_in_data(data, source_target)
    if not uid:
        await message.answer("❌ Bunday ishtirokchi bazadan topilmadi. Qayta urinib ko'ring:")
        return

    await state.update_data(source_uid=uid)
    await state.set_state(AdminStates.waiting_transfer_target)
    await message.answer(
        f"Topildi: **{info['name']}** ({info['username']}) — **{info['count']} ta** odam.\n\n"
        "2️⃣ Endi uning barcha qo'shgan odamlari o'tib ketishi kerak bo'lgan **yangi akkaunt** (`@username` yoki ID) ni tashlang:",
        parse_mode="Markdown",
        reply_markup=cancel_keyboard(),
    )


@dp.message(AdminStates.waiting_transfer_target)
async def process_transfer_target(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    new_target = message.text.strip()
    st_data = await state.get_data()
    source_uid = st_data["source_uid"]

    data = load_data()
    if source_uid not in data["users"]:
        await state.clear()
        await message.answer("⚠️ Manba ishtirokchi topilmadi.", reply_markup=admin_main_keyboard())
        return

    source_info = data["users"].pop(source_uid)
    moved_count = source_info["count"]

    target_uid, target_info = find_user_in_data(data, new_target)
    if target_uid:
        data["users"][target_uid]["count"] += moved_count
        final_name = data["users"][target_uid]["name"]
        final_username = data["users"][target_uid]["username"]
        final_total = data["users"][target_uid]["count"]
    else:
        new_uname = new_target if new_target.startswith("@") else (f"@{new_target}" if not new_target.isdigit() else "Nik yo'q")
        new_uid = new_target if new_target.isdigit() else f"acc_{new_target.lstrip('@').lower()}"
        data["users"][new_uid] = {
            "name": new_target,
            "username": new_uname,
            "count": moved_count,
        }
        final_name = new_target
        final_username = new_uname
        final_total = moved_count

    save_data(data)
    await sync_live_board(data, force_new=False)
    await state.clear()
    await message.answer(
        "🔄 **Hisob muvaffaqiyatli o'tkazildi!**\n\n"
        f"• Kimdan: {source_info['name']} ({source_info['username']}) — {moved_count} ta\n"
        f"• Kimga o'tdi: **{final_name}** ({final_username})\n"
        f"• Yangi akkauntdagi jami natija: **{final_total} ta**",
        parse_mode="Markdown",
        reply_markup=admin_main_keyboard(),
    )


# --- 8. QO'LDA TUGATISH ---
@dp.message(F.text == "🔴 Tugatish")
async def btn_stop_contest(message: Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.clear()
    data = load_data()
    if not data["active"]:
        await message.answer("Hozirda faol konkurs mavjud emas.", reply_markup=admin_main_keyboard())
        return

    await finish_contest_logic(data, notify_admin_chat_id=message.chat.id)
    await message.answer("🏁 O'yin tugatildi.", reply_markup=admin_main_keyboard())


# --- 9. GURUHGA ODAM QO'SHILGANDA SANASH ---
@dp.message(F.new_chat_members)
async def count_added_members(message: Message):
    if not is_target_group(message):
        return

    data = load_data()
    if not data["active"]:
        return

    adder = message.from_user
    if adder is None:
        return

    added_count = 0
    for member in message.new_chat_members:
        if member.id != adder.id and not member.is_bot:
            if member.id not in data["counted_members"]:
                data["counted_members"].append(member.id)
                added_count += 1

    if added_count > 0:
        user_id = str(adder.id)
        full_name = adder.full_name
        username = f"@{adder.username}" if adder.username else "Nik yo'q"

        if user_id not in data["users"]:
            data["users"][user_id] = {
                "name": full_name,
                "username": username,
                "count": 0,
            }

        data["users"][user_id]["count"] += added_count
        data["users"][user_id]["name"] = full_name
        data["users"][user_id]["username"] = username
        save_data(data)


# --- FONDA TESKARI SOAT VA JONLI TABLONI YANGILOVCHI VAZIFA ---
async def live_ticker_loop():
    while True:
        await asyncio.sleep(60)
        try:
            data = load_data()
            if not data.get("active"):
                continue

            try:
                target_dt = datetime.strptime(data.get("end_time", ""), "%Y-%m-%d %H:%M").replace(tzinfo=TIMEZONE)
                if datetime.now(TIMEZONE) >= target_dt:
                    await finish_contest_logic(data)
                    continue
            except ValueError:
                pass

            await sync_live_board(data, force_new=False)
        except Exception as e:
            print(f"Ticker xatosi: {e}")


# --- RENDER / UPTIMEROBOT VEB-SERVER ---
async def handle_ping(request):
    return web.Response(text="Bot faol ishlayapti!")


async def start_web_server():
    app = web.Application()
    app.router.add_get("/", handle_ping)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()


async def main():
    print("Veb-server, Jonli Tablo va Bot ishga tushdi...")
    await start_web_server()
    asyncio.create_task(live_ticker_loop())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())