import asyncio
import logging
import os
import random
from contextlib import asynccontextmanager

import aiosqlite
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, Update

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("clothes_shop")

# ================= ТВОИ НАСТРОЙКИ =================
BOT_TOKEN = os.getenv("BOT_TOKEN", "9161254237:AAHtvOl_Z1wvkiDgIomrFtzXG9Kz8VJwxmc")
ADMIN_USERNAME = "mackenzie_junior"  # Без @
ADMIN_ID_ENV = int(os.getenv("ADMIN_ID", "0"))

BASE_WEBHOOK_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
DB_PATH = "clothes_shop.db"

DEFAULT_EUR_RATE = 19.96  # 1 EUR = 19.96 MDL
DEFAULT_USD_RATE = 18.60  # 1 USD = 18.60 MDL

DEFAULT_BRANDS = ["Nike", "Adidas", "Puma", "The North Face"]
DEFAULT_CATEGORIES = ["Кроссовки", "Худи / Свитшоты", "Футболки", "Штаны / Шорты", "Носки", "Трусы / Бельё"]

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


# ================= БАЗА ДАННЫХ =================
async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                brand TEXT NOT NULL,
                category TEXT NOT NULL,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                price_mdl REAL NOT NULL,
                sizes TEXT NOT NULL,
                photo_id TEXT NOT NULL,
                is_active INTEGER DEFAULT 1
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS preorders (
                order_id INTEGER PRIMARY KEY,
                user_id INTEGER,
                username TEXT,
                full_name TEXT,
                product_id INTEGER,
                brand TEXT,
                category TEXT,
                product_name TEXT,
                size TEXT,
                price_text TEXT,
                contact_info TEXT,
                status TEXT DEFAULT 'new'
            )
        """)
        await db.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('eur_rate', ?)",
            (str(DEFAULT_EUR_RATE),)
        )
        await db.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('usd_rate', ?)",
            (str(DEFAULT_USD_RATE),)
        )
        if ADMIN_ID_ENV:
            await db.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('admin_id', ?)",
                (str(ADMIN_ID_ENV),)
            )
        await db.commit()


async def get_setting(key: str, default: str = "") -> str:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT value FROM settings WHERE key = ?", (key,))
        row = await cur.fetchone()
        return row[0] if row else default


async def set_setting(key: str, value: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value)
        )
        await db.commit()


async def is_admin(user: types.User) -> bool:
    uname = (user.username or "").lower()
    if uname == ADMIN_USERNAME.lower():
        await set_setting("admin_id", str(user.id))
        return True
    saved_id = await get_setting("admin_id", "0")
    return saved_id.isdigit() and int(saved_id) == user.id and user.id != 0


async def format_prices(price_mdl: float) -> str:
    eur_rate = float(await get_setting("eur_rate", str(DEFAULT_EUR_RATE)))
    usd_rate = float(await get_setting("usd_rate", str(DEFAULT_USD_RATE)))
    eur = round(price_mdl / eur_rate, 1)
    usd = round(price_mdl / usd_rate, 1)
    mdl_str = f"{int(price_mdl)}" if price_mdl.is_integer() else f"{price_mdl:.2f}"
    eur_str = f"{int(eur)}" if eur.is_integer() else f"{eur:.1f}"
    usd_str = f"{int(usd)}" if usd.is_integer() else f"{usd:.1f}"
    return f"<b>{mdl_str} MDL</b> / ~{eur_str} EUR / ~{usd_str} USD"


# ================= FSM СОСТОЯНИЯ =================
class AddProductState(StatesGroup):
    brand = State()
    category = State()
    photo = State()
    name = State()
    price_mdl = State()
    sizes = State()


class PreorderState(StatesGroup):
    waiting_contact = State()


class RateEditState(StatesGroup):
    waiting_rates = State()


# ================= КЛАВИАТУРЫ =================
def main_menu_kb(admin: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="🛍 Каталог брендов", callback_data="catalog")],
        [InlineKeyboardButton(text="📦 Мои предзаказы", callback_data="my_orders")],
    ]
    if admin:
        rows.append([InlineKeyboardButton(text="⚙️ Админ-панель", callback_data="admin_panel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ================= КЛИЕНТСКАЯ ЧАСТЬ =================
@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    admin = await is_admin(message.from_user)
    text = (
        f"👋 Привет, <b>{message.from_user.first_name or 'друг'}</b>!\n\n"
        f"Добро пожаловать в наш магазин одежды и аксессуаров.\n"
        f"Выбирай бренд, смотри фото и цены, и оформляй предзаказ — владелец свяжется с тобой в ближайшее время для подтверждения."
    )
    await message.answer(text, parse_mode="HTML", reply_markup=main_menu_kb(admin))


@dp.callback_query(F.data == "home")
async def cb_home(call: types.CallbackQuery, state: FSMContext):
    await state.clear()
    admin = await is_admin(call.from_user)
    text = (
        f"👋 Главное меню магазина.\n"
        f"Выбирай бренд, смотри наличие и оформляй предзаказ:"
    )
    if call.message.photo:
        await call.message.delete()
        await call.message.answer(text, reply_markup=main_menu_kb(admin))
    else:
        await call.message.edit_text(text, reply_markup=main_menu_kb(admin))


@dp.callback_query(F.data == "catalog")
async def cb_catalog(call: types.CallbackQuery):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT DISTINCT brand FROM products WHERE is_active = 1 ORDER BY brand")
        db_brands = [r[0] for r in await cur.fetchall()]

    brands = list(dict.fromkeys(DEFAULT_BRANDS + db_brands))
    rows = []
    for i in range(0, len(brands), 2):
        pair = brands[i:i + 2]
        rows.append([InlineKeyboardButton(text=f"🏷 {b}", callback_data=f"brand:{b}") for b in pair])
    rows.append([InlineKeyboardButton(text="⬅️ В главное меню", callback_data="home")])

    text = "🏷 <b>Выберите бренд / фирму:</b>"
    if call.message.photo:
        await call.message.delete()
        await call.message.answer(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    else:
        await call.message.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("brand:"))
async def cb_brand(call: types.CallbackQuery):
    brand = call.data.split(":", 1)[1]
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT DISTINCT category FROM products WHERE brand = ? AND is_active = 1 ORDER BY category",
            (brand,)
        )
        cats = [r[0] for r in await cur.fetchall()]

    if not cats:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад к брендам", callback_data="catalog")]
        ])
        text = f"🏷 Бренд: <b>{brand}</b>\n\nПока в этом разделе нет добавленных вещей. Загляни чуть позже!"
        if call.message.photo:
            await call.message.delete()
            await call.message.answer(text, parse_mode="HTML", reply_markup=kb)
        else:
            await call.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
        return

    rows = []
    for i in range(0, len(cats), 2):
        pair = cats[i:i + 2]
        rows.append([InlineKeyboardButton(text=c, callback_data=f"cat:{brand}:{c}") for c in pair])
    rows.append([InlineKeyboardButton(text="⬅️ Назад к брендам", callback_data="catalog")])

    text = f"🏷 Бренд: <b>{brand}</b>\nВыберите категорию одежды:"
    if call.message.photo:
        await call.message.delete()
        await call.message.answer(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    else:
        await call.message.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("cat:"))
async def cb_category(call: types.CallbackQuery):
    _, brand, category = call.data.split(":", 2)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT id, name, price_mdl FROM products WHERE brand = ? AND category = ? AND is_active = 1 ORDER BY id DESC",
            (brand, category)
        )
        items = await cur.fetchall()

    if not items:
        return await call.answer("В этой категории пока пусто", show_alert=True)

    rows = []
    for item in items:
        mdl_val = int(item["price_mdl"]) if float(item["price_mdl"]).is_integer() else item["price_mdl"]
        rows.append([
            InlineKeyboardButton(
                text=f"{item['name']} — {mdl_val} MDL",
                callback_data=f"item:{item['id']}"
            )
        ])
    rows.append([InlineKeyboardButton(text=f"⬅️ Назад ({brand})", callback_data=f"brand:{brand}")])

    text = f"🏷 <b>{brand}</b> → <b>{category}</b>\nНажмите на вещь, чтобы посмотреть фото и размеры:"
    if call.message.photo:
        await call.message.delete()
        await call.message.answer(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    else:
        await call.message.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("item:"))
async def cb_show_item(call: types.CallbackQuery):
    prod_id = int(call.data.split(":")[1])
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM products WHERE id = ? AND is_active = 1", (prod_id,))
        item = await cur.fetchone()

    if not item:
        return await call.answer("Товар не найден или уже снят", show_alert=True)

    price_line = await format_prices(float(item["price_mdl"]))
    sizes_list = [s.strip() for s in item["sizes"].split(",") if s.strip()]

    rows = []
    # Кнопки размеров по 3 в ряд для быстрого предзаказа
    for i in range(0, len(sizes_list), 3):
        chunk = sizes_list[i:i + 3]
        rows.append([
            InlineKeyboardButton(text=f"🛒 Размер {sz}", callback_data=f"preorder:{prod_id}:{sz}")
            for sz in chunk
        ])
    rows.append([
        InlineKeyboardButton(text="⬅️ Назад к списку", callback_data=f"cat:{item['brand']}:{item['category']}")
    ])

    caption = (
        f"🏷 <b>{item['brand']}</b> | {item['category']}\n"
        f"👕 <b>{item['name']}</b>\n\n"
        f"💰 Цена: {price_line}\n"
        f"📏 Размеры в наличии: <code>{item['sizes']}</code>\n\n"
        f"👇 <i>Нажмите на нужный размер ниже, чтобы оставить предзаказ:</i>"
    )

    await call.message.delete()
    await call.message.answer_photo(
        photo=item["photo_id"],
        caption=caption,
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )


@dp.callback_query(F.data.startswith("preorder:"))
async def cb_start_preorder(call: types.CallbackQuery, state: FSMContext):
    _, prod_id_str, size = call.data.split(":", 2)
    prod_id = int(prod_id_str)

    await state.update_data(prod_id=prod_id, size=size)
    await state.set_state(PreorderState.waiting_contact)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Использовать мой Telegram (@ник)", callback_data="use_tg_contact")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="home")]
    ])

    await call.message.answer(
        f"📝 <b>Оформление предзаказа</b> (размер: <b>{size}</b>)\n\n"
        f"Напишите ваш номер телефона, Instagram или комментарий для связи (например: <i>069123456, вечером после 18:00</i>), "
        f"либо нажмите кнопку ниже, чтобы владелец написал вам прямо в Telegram:",
        parse_mode="HTML",
        reply_markup=kb
    )
    await call.answer()


async def finalize_preorder(user: types.User, bot_instance: Bot, state: FSMContext, contact_info: str, reply_target: types.Message):
    data = await state.get_data()
    prod_id = data.get("prod_id")
    size = data.get("size", "Не указан")
    await state.clear()

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM products WHERE id = ?", (prod_id,))
        item = await cur.fetchone()

        if not item:
            return await reply_target.answer("Ошибка: товар не найден. Попробуйте выбрать заново через /start.")

        price_text = await format_prices(float(item["price_mdl"]))
        order_id = random.randint(10000, 99999)

        await db.execute("""
            INSERT INTO preorders (order_id, user_id, username, full_name, product_id, brand, category, product_name, size, price_text, contact_info)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            order_id,
            user.id,
            user.username or "",
            user.full_name or "Покупатель",
            prod_id,
            item["brand"],
            item["category"],
            item["name"],
            size,
            price_text,
            contact_info
        ))
        await db.commit()

    await reply_target.answer(
        f"✅ <b>Предзаказ №{order_id} принят!</b>\n\n"
        f"👕 Вещь: <b>{item['brand']} — {item['name']}</b>\n"
        f"📏 Размер: <b>{size}</b>\n"
        f"💰 Цена: {price_text}\n"
        f"📞 Связь: <code>{contact_info}</code>\n\n"
        f"Владелец магазина получил вашу заявку и скоро свяжется с вами!",
        parse_mode="HTML",
        reply_markup=main_menu_kb(await is_admin(user))
    )

    # Уведомление владельцу
    admin_id_str = await get_setting("admin_id", "0")
    if admin_id_str.isdigit() and int(admin_id_str) != 0:
        user_link = f"@{user.username}" if user.username else f"<a href='tg://user?id={user.id}'>{user.full_name}</a>"
        admin_caption = (
            f"🔥 <b>НОВЫЙ ПРЕДЗАКАЗ №{order_id}</b>\n\n"
            f"🏷 Бренд: <b>{item['brand']}</b> ({item['category']})\n"
            f"👕 Товар: <b>{item['name']}</b>\n"
            f"📏 Размер: <b>{size}</b>\n"
            f"💰 Цена: {price_text}\n\n"
            f"👤 Клиент: {user_link} (ID: <code>{user.id}</code>)\n"
            f"📞 Контакт/коммент: <code>{contact_info}</code>"
        )
        try:
            await bot_instance.send_photo(
                chat_id=int(admin_id_str),
                photo=item["photo_id"],
                caption=admin_caption,
                parse_mode="HTML"
            )
        except Exception as e:
            logger.error(f"Не удалось отправить уведомление админу: {e}")


@dp.callback_query(PreorderState.waiting_contact, F.data == "use_tg_contact")
async def cb_use_tg_contact(call: types.CallbackQuery, state: FSMContext):
    contact = f"@{call.from_user.username}" if call.from_user.username else f"Telegram ID: {call.from_user.id}"
    await finalize_preorder(call.from_user, call.bot, state, contact, call.message)
    await call.answer()


@dp.message(PreorderState.waiting_contact)
async def msg_preorder_contact(message: types.Message, state: FSMContext):
    contact = (message.text or "Без комментария").strip()
    await finalize_preorder(message.from_user, message.bot, state, contact, message)


@dp.callback_query(F.data == "my_orders")
async def cb_my_orders(call: types.CallbackQuery):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM preorders WHERE user_id = ? ORDER BY order_id DESC LIMIT 5",
            (call.from_user.id,)
        )
        orders = await cur.fetchall()

    if not orders:
        return await call.answer("У вас пока нет предзаказов", show_alert=True)

    lines = ["📦 <b>Ваши последние предзаказы:</b>\n"]
    for o in orders:
        lines.append(f"• <b>№{o['order_id']}</b>: {o['brand']} {o['product_name']} (р-р {o['size']}) — ⏳ Ожидает связи")

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ В главное меню", callback_data="home")]
    ])
    await call.message.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=kb)


# ================= АДМИН-ПАНЕЛЬ (/admin) =================
@dp.message(Command("admin"))
async def cmd_admin(message: types.Message, state: FSMContext):
    if not await is_admin(message.from_user):
        return
    await state.clear()
    await show_admin_menu(message)


@dp.callback_query(F.data == "admin_panel")
async def cb_admin_panel(call: types.CallbackQuery, state: FSMContext):
    if not await is_admin(call.from_user):
        return
    await state.clear()
    await show_admin_menu(call.message, edit=True)


async def show_admin_menu(msg: types.Message, edit: bool = False):
    eur = await get_setting("eur_rate", str(DEFAULT_EUR_RATE))
    usd = await get_setting("usd_rate", str(DEFAULT_USD_RATE))
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM products WHERE is_active = 1")
        total_items = (await cur.fetchone())[0]
        cur2 = await db.execute("SELECT COUNT(*) FROM preorders")
        total_orders = (await cur2.fetchone())[0]

    text = (
        f"⚙️ <b>Админ-панель магазина</b>\n\n"
        f"👕 Товаров в каталоге: <b>{total_items}</b>\n"
        f"📦 Всего предзаказов: <b>{total_orders}</b>\n"
        f"💱 Курсы: 1 EUR = <b>{eur} MDL</b> | 1 USD = <b>{usd} MDL</b>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Добавить вещь в каталог", callback_data="adm:add_item")],
        [InlineKeyboardButton(text="🗑 Удалить вещь из каталога", callback_data="adm:del_list")],
        [InlineKeyboardButton(text="💱 Изменить курсы валют", callback_data="adm:rates")],
        [InlineKeyboardButton(text="⬅️ В главное меню", callback_data="home")]
    ])
    if edit:
        await msg.edit_text(text, parse_mode="HTML", reply_markup=kb)
    else:
        await msg.answer(text, parse_mode="HTML", reply_markup=kb)


# --- Добавление товара по шагам ---
@dp.callback_query(F.data == "adm:add_item")
async def adm_add_start(call: types.CallbackQuery, state: FSMContext):
    if not await is_admin(call.from_user):
        return
    await state.set_state(AddProductState.brand)
    rows = []
    for i in range(0, len(DEFAULT_BRANDS), 2):
        pair = DEFAULT_BRANDS[i:i + 2]
        rows.append([InlineKeyboardButton(text=b, callback_data=f"adm_brand:{b}") for b in pair])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="admin_panel")])

    await call.message.edit_text(
        "1️⃣ <b>Выберите бренд</b> кнопкой ниже или просто напишите название нового бренда в чат (например: <code>Jordan</code>):",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )


@dp.callback_query(AddProductState.brand, F.data.startswith("adm_brand:"))
async def adm_brand_btn(call: types.CallbackQuery, state: FSMContext):
    brand = call.data.split(":", 1)[1]
    await state.update_data(brand=brand)
    await ask_category(call.message, state, edit=True)


@dp.message(AddProductState.brand)
async def adm_brand_txt(message: types.Message, state: FSMContext):
    if not await is_admin(message.from_user):
        return
    await state.update_data(brand=message.text.strip())
    await ask_category(message, state, edit=False)


async def ask_category(msg: types.Message, state: FSMContext, edit: bool):
    await state.set_state(AddProductState.category)
    rows = []
    for i in range(0, len(DEFAULT_CATEGORIES), 2):
        pair = DEFAULT_CATEGORIES[i:i + 2]
        rows.append([InlineKeyboardButton(text=c, callback_data=f"adm_cat:{c}") for c in pair])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="admin_panel")])

    text = "2️⃣ <b>Выберите категорию</b> или напишите свою (например: <code>Кепки</code>, <code>Носки</code>, <code>Трусы</code>):"
    if edit:
        await msg.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    else:
        await msg.answer(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(AddProductState.category, F.data.startswith("adm_cat:"))
async def adm_cat_btn(call: types.CallbackQuery, state: FSMContext):
    cat = call.data.split(":", 1)[1]
    await state.update_data(category=cat)
    await state.set_state(AddProductState.photo)
    await call.message.edit_text("3️⃣ <b>Отправьте фотографию вещи</b> прямо из галереи:")


@dp.message(AddProductState.category)
async def adm_cat_txt(message: types.Message, state: FSMContext):
    if not await is_admin(message.from_user):
        return
    await state.update_data(category=message.text.strip())
    await state.set_state(AddProductState.photo)
    await message.answer("3️⃣ <b>Отправьте фотографию вещи</b> прямо из галереи:", parse_mode="HTML")


@dp.message(AddProductState.photo, F.photo)
async def adm_photo(message: types.Message, state: FSMContext):
    if not await is_admin(message.from_user):
        return
    photo_id = message.photo[-1].file_id
    await state.update_data(photo_id=photo_id)
    await state.set_state(AddProductState.name)
    await message.answer("4️⃣ <b>Введите название модели</b> (например: <code>Носки Nike Everyday 3 пары белые</code>):", parse_mode="HTML")


@dp.message(AddProductState.photo)
async def adm_photo_invalid(message: types.Message):
    await message.answer("⚠️ Нужно отправить именно фотографию (картинку). Попробуйте ещё раз:")


@dp.message(AddProductState.name)
async def adm_name(message: types.Message, state: FSMContext):
    if not await is_admin(message.from_user):
        return
    await state.update_data(name=message.text.strip())
    await state.set_state(AddProductState.price_mdl)
    await message.answer("5️⃣ <b>Введите цену в леях (MDL)</b> числом (например: <code>450</code>) — евро и доллары посчитаются автоматически:", parse_mode="HTML")


@dp.message(AddProductState.price_mdl)
async def adm_price(message: types.Message, state: FSMContext):
    if not await is_admin(message.from_user):
        return
    raw = message.text.strip().replace(",", ".")
    try:
        price = float(raw)
    except ValueError:
        return await message.answer("⚠️ Введите цену числом, например: <code>350</code>", parse_mode="HTML")

    await state.update_data(price_mdl=price)
    await state.set_state(AddProductState.sizes)
    await message.answer(
        "6️⃣ <b>Введите размеры через запятую</b> (например: <code>S, M, L, XL</code> или <code>39-42, 43-46</code> или <code>41, 42, 43</code>):",
        parse_mode="HTML"
    )


@dp.message(AddProductState.sizes)
async def adm_sizes(message: types.Message, state: FSMContext):
    if not await is_admin(message.from_user):
        return
    sizes = message.text.strip()
    data = await state.get_data()
    await state.clear()

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO products (brand, category, name, price_mdl, sizes, photo_id)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            data["brand"],
            data["category"],
            data["name"],
            data["price_mdl"],
            sizes,
            data["photo_id"]
        ))
        await db.commit()

    price_line = await format_prices(data["price_mdl"])
    await message.answer_photo(
        photo=data["photo_id"],
        caption=(
            f"✅ <b>Вещь добавлена в каталог!</b>\n\n"
            f"🏷 {data['brand']} | {data['category']}\n"
            f"👕 <b>{data['name']}</b>\n"
            f"💰 {price_line}\n"
            f"📏 Размеры: <code>{sizes}</code>"
        ),
        parse_mode="HTML",
        reply_markup=main_menu_kb(admin=True)
    )


# --- Удаление товара ---
@dp.callback_query(F.data == "adm:del_list")
async def adm_del_list(call: types.CallbackQuery):
    if not await is_admin(call.from_user):
        return
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT id, brand, name, price_mdl FROM products WHERE is_active = 1 ORDER BY id DESC LIMIT 25")
        items = await cur.fetchall()

    if not items:
        return await call.answer("Каталог пока пуст", show_alert=True)

    rows = []
    for it in items:
        rows.append([
            InlineKeyboardButton(
                text=f"❌ {it['brand']} — {it['name']} ({int(it['price_mdl'])} MDL)",
                callback_data=f"adm_del:{it['id']}"
            )
        ])
    rows.append([InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="admin_panel")])
    await call.message.edit_text("🗑 <b>Нажмите на товар, чтобы удалить его из каталога:</b>", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("adm_del:"))
async def adm_del_item(call: types.CallbackQuery):
    if not await is_admin(call.from_user):
        return
    prod_id = int(call.data.split(":")[1])
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE products SET is_active = 0 WHERE id = ?", (prod_id,))
        await db.commit()
    await call.answer("Товар удалён из каталога!", show_alert=True)
    await adm_del_list(call)


# --- Изменение курсов ---
@dp.callback_query(F.data == "adm:rates")
async def adm_rates(call: types.CallbackQuery, state: FSMContext):
    if not await is_admin(call.from_user):
        return
    await state.set_state(RateEditState.waiting_rates)
    await call.message.edit_text(
        "💱 Отправьте два числа через пробел: <b>курс EUR</b> и <b>курс USD</b> к лею.\n"
        "Пример: <code>19.96 18.60</code>",
        parse_mode="HTML"
    )


@dp.message(RateEditState.waiting_rates)
async def adm_rates_save(message: types.Message, state: FSMContext):
    if not await is_admin(message.from_user):
        return
    parts = message.text.strip().replace(",", ".").split()
    if len(parts) != 2:
        return await message.answer("⚠️ Нужно два числа через пробел, например: <code>19.96 18.60</code>", parse_mode="HTML")
    try:
        eur_r = float(parts[0])
        usd_r = float(parts[1])
    except ValueError:
        return await message.answer("⚠️ Неверный формат чисел. Пример: <code>19.96 18.60</code>", parse_mode="HTML")

    await set_setting("eur_rate", str(eur_r))
    await set_setting("usd_rate", str(usd_r))
    await state.clear()
    await message.answer(f"✅ Курсы обновлены: 1 EUR = {eur_r} MDL, 1 USD = {usd_r} MDL")


# ================= FASTAPI / RENDER =================
@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    if BASE_WEBHOOK_URL:
        await bot.set_webhook(f"{BASE_WEBHOOK_URL}/webhook", drop_pending_updates=True)
    yield
    await bot.session.close()


app = FastAPI(lifespan=lifespan)


@app.post("/webhook")
async def telegram_webhook(request: Request):
    data = await request.json()
    update = Update.model_validate(data, context={"bot": bot})
    await dp.feed_update(bot, update)
    return JSONResponse({"ok": True})


@app.get("/", response_class=HTMLResponse)
async def health_check():
    return "<h3>Clothes Preorder Bot is running OK</h3>"


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    uvicorn.run("main:app", host="0.0.0.0", port=port)
