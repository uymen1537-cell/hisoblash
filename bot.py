import asyncio
import json
import os
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

# --- SOZLAMALAR ---
BOT_TOKEN = "9088592961:AAH20ZiKTm12i7_lhNloYcOyIR1wmTIfws8"
ADMIN_ID =  8351123366  # Sizning shaxsiy Telegram ID raqamingiz
GROUP_ID = -1004334088318  # O'yin o'tkaziladigan guruhning ID raqami (manfiy son bilan boshlanadi)
DATA_FILE = "konkurs_data.json"

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


def is_target_group(message: Message) -> bool:
    return message.chat.id == GROUP_ID


def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if "counted_members" not in data:
                data["counted_members"] = []
            return data
    return {"active": False, "users": {}, "counted_members": []}


def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)


def find_user_in_data(data: dict, target: str):
    """@username yoki user_id bo'yicha bazadan foydalanuvchini topish"""
    clean_target = target.strip().lower()
    if not clean_target.startswith("@") and not clean_target.isdigit():
        clean_target = "@" + clean_target

    for uid, info in data["users"].items():
        if uid == target.strip() or info.get("username", "").lower() == clean_target:
            return uid, info
    return None, None


# 0. /start buyrug'i
@dp.message(Command("start"))
async def cmd_start(message: Message):
    is_admin = message.from_user.id == ADMIN_ID
    text = (
        "👋 Salom! Konkurs hisobchi bot faol ishlayapti.\n\n"
        f"🆔 Sizning ID: `{message.from_user.id}`\n"
        f"💬 Chat ID: `{message.chat.id}`\n\n"
        "📊 `/reyting` — Top-10 yetakchilarni ko'rish"
    )
    if is_admin:
        text += (
            "\n\n🛠 **Admin buyruqlari:**\n"
            "• `/boshlash` — konkursni boshlash\n"
            "• `/tugatish` — konkursni tugatish va g'olibni e'lon qilish\n"
            "• `/set @username 10` — aniq son belgilash\n"
            "• `/add @username 5` — ball qo'shish (yoki `-5` ayirish)\n"
            "• `/del @username` — ro'yxatdan o'chirish"
        )
    await message.answer(text, parse_mode="Markdown")


# 1. Konkursni boshlash (/boshlash)
@dp.message(Command("boshlash"))
async def start_contest(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    data = {"active": True, "users": {}, "counted_members": []}
    save_data(data)

    await bot.send_message(
        GROUP_ID,
        "🎉 **DIQQAT! KONKURS BOSHLANDI!** 🎉\n\n"
        "Shu daqiqadan boshlab guruhga eng ko'p odam qo'shgan ishtirokchi g'olib bo'ladi!\n"
        "🏆 **1-o'rin uchun maxsus SOVRIN bor!**\n"
        "⏰ Yakunlanish vaqti: **Yakshanba kuni soat 13:00**\n\n"
        "Hisob-kitob boshlandi. Hammaga omad! 🚀",
        parse_mode="Markdown",
    )


# 2. Guruhga yangi odam qo'shilganda sanash
@dp.message(F.new_chat_members)
async def count_added_members(message: Message):
    if not is_target_group(message):
        return

    data = load_data()
    if not data["active"]:
        return

    adder = message.from_user
    added_count = 0

    for member in message.new_chat_members:
        # O'zini o'zi qo'shsa, bot bo'lsa yoki oldin sanalgan bo'lsa hisoblamaymiz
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


# 3. Admin tahrirlash: Aniq son belgilash (/set @username 15)
@dp.message(Command("set"))
async def admin_set_score(message: Message, command: CommandObject):
    if message.from_user.id != ADMIN_ID:
        return

    if not command.args:
        await message.answer("⚠️ Namuna: `/set @username 15` yoki `/set 123456789 15`", parse_mode="Markdown")
        return

    parts = command.args.split()
    if len(parts) < 2 or not parts[1].lstrip("-").isdigit():
        await message.answer("⚠️ Xato format. Namuna: `/set @username 15`", parse_mode="Markdown")
        return

    target = parts[0]
    new_count = int(parts[1])
    data = load_data()
    uid, info = find_user_in_data(data, target)

    if uid:
        data["users"][uid]["count"] = new_count
        save_data(data)
        await message.answer(
            f"✅ Yangilandi: **{info['name']}** ({info['username']}) — endi **{new_count} ta**.",
            parse_mode="Markdown",
        )
    else:
        # Agar bazada hali yo'q bo'lsa, yangi yozuv sifatida qo'shamiz
        clean_username = target if target.startswith("@") else (f"@{target}" if not target.isdigit() else "Nik yo'q")
        new_id = target if target.isdigit() else f"manual_{target.lstrip('@')}"
        data["users"][new_id] = {
            "name": target,
            "username": clean_username,
            "count": new_count,
        }
        save_data(data)
        await message.answer(
            f"✅ Ro'yxatga qo'shildi: **{target}** — **{new_count} ta**.",
            parse_mode="Markdown",
        )


# 4. Admin tahrirlash: Ball qo'shish yoki ayirish (/add @username 5)
@dp.message(Command("add"))
async def admin_add_score(message: Message, command: CommandObject):
    if message.from_user.id != ADMIN_ID:
        return

    if not command.args:
        await message.answer("⚠️ Namuna: `/add @username 5` yoki `/add @username -2`", parse_mode="Markdown")
        return

    parts = command.args.split()
    if len(parts) < 2 or not parts[1].lstrip("-").isdigit():
        await message.answer("⚠️ Xato format. Namuna: `/add @username 5`", parse_mode="Markdown")
        return

    target = parts[0]
    delta = int(parts[1])
    data = load_data()
    uid, info = find_user_in_data(data, target)

    if not uid:
        await message.answer("❌ Bunday ishtirokchi topilmadi. Avval `/set` bilan qo'shing.", parse_mode="Markdown")
        return

    data["users"][uid]["count"] = max(0, data["users"][uid]["count"] + delta)
    save_data(data)
    await message.answer(
        f"✅ O'zgartirildi: **{info['name']}** ({info['username']}) — jami **{data['users'][uid]['count']} ta**.",
        parse_mode="Markdown",
    )


# 5. Admin tahrirlash: Ro'yxatdan o'chirish (/del @username)
@dp.message(Command("del"))
async def admin_delete_user(message: Message, command: CommandObject):
    if message.from_user.id != ADMIN_ID:
        return

    if not command.args:
        await message.answer("⚠️ Namuna: `/del @username`", parse_mode="Markdown")
        return

    target = command.args.strip()
    data = load_data()
    uid, info = find_user_in_data(data, target)

    if not uid:
        await message.answer("❌ Bunday ishtirokchi topilmadi.")
        return

    del data["users"][uid]
    save_data(data)
    await message.answer(f"🗑 **{info['name']}** ({info['username']}) ro'yxatdan o'chirildi.", parse_mode="Markdown")


# 6. Reytingni ko'rish (/reyting)
@dp.message(Command("reyting"))
async def show_rating(message: Message):
    if not is_target_group(message) and message.from_user.id != ADMIN_ID:
        return

    data = load_data()
    if not data["users"]:
        await message.answer("Hozircha hech kim odam qo'shmagan.")
        return

    sorted_users = sorted(
        data["users"].items(), key=lambda x: x[1]["count"], reverse=True
    )
    text = "📊 **Hozirgi yetakchilar (Top-10):**\n\n"
    for idx, (uid, info) in enumerate(sorted_users[:10], start=1):
        text += f"{idx}. {info['name']} ({info['username']}) — **{info['count']} ta**\n"

    await message.answer(text, parse_mode="Markdown")


# 7. Konkursni tugatish (/tugatish)
@dp.message(Command("tugatish"))
async def stop_contest(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    data = load_data()
    if not data["active"]:
        await message.answer("Hozirda faol konkurs mavjud emas.")
        return

    data["active"] = False
    save_data(data)

    if not data["users"]:
        await bot.send_message(
            GROUP_ID,
            "🏁 **O'yin tugadi!** Afsuski, hech kim odam qo'shmadi.",
            parse_mode="Markdown",
        )
        return

    winner_id, winner_info = max(
        data["users"].items(), key=lambda x: x[1]["count"]
    )

    group_msg = (
        "🏆 **O'YIN TUGADI! G'OLIB ANIQLANDI!** 🏆\n\n"
        f"🥇 G'olib: **{winner_info['name']}**\n"
        f"🔗 Akkaunt: {winner_info['username']}\n"
        f"👥 Qo'shgan odamlari soni: **{winner_info['count']} ta**\n\n"
        "Tabriklaymiz! 🎉"
    )
    await bot.send_message(GROUP_ID, group_msg, parse_mode="Markdown")

    try:
        admin_msg = (
            "✅ **Konkurs yakunlandi! G'olib ma'lumotlari:**\n\n"
            f"👤 Ismi: {winner_info['name']}\n"
            f"🔗 Username: {winner_info['username']}\n"
            f"🆔 ID: `{winner_id}`\n"
            f"📊 Natija: {winner_info['count']} ta odam"
        )
        await bot.send_message(ADMIN_ID, admin_msg, parse_mode="Markdown")
    except Exception:
        pass


# --- RENDER / UPTIMEROBOT UCHUN VEB-SERVER ---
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
    print("Veb-server va Bot ishga tushdi...")
    await start_web_server()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())