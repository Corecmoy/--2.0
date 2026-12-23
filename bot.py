import os
import re
import json
import time
import random
import asyncio
import logging
import threading
import html
from collections import Counter
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice
from telegram.constants import ChatAction, ParseMode
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    PreCheckoutQueryHandler, ContextTypes, filters,
)
from telegram.error import BadRequest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# ================== НАСТРОЙКИ ==================
TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
STATE_FILE = Path("rin_state.json")
WEB_FILE = Path("web_words.json")

DAY = 86400
LINE = "━━━━━━━━━━━━━━"
BONUS_COOLDOWN = 22 * 3600
PREMIUM_DAYS = 30
FREE_GAMES_DAILY = 5
MEMORY_FREE = 200
MEMORY_PREMIUM = 500
MEMORY_BOOST = 1000
ECHO_CHANCE = 0.3
RECALL_CHANCE = 0.5
GEN_CHANCE = 0.35
WEB_CHANCE = 0.15
XP_PER_LEVEL = 50

PROMOS = {
    "RINSTART": {"premium_days": 3, "max_uses": 500},
    "WORDSRIN": {"vocab": True, "max_uses": 50},
    "LIKESRIN": {"likes": 10, "max_uses": 100},
    "XPBOOST": {"xp": 50, "max_uses": 30},
}

# ================== KEEP-ALIVE ДЛЯ RENDER ==================
class _Ping(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write("Рин на связи".encode("utf-8"))

    def log_message(self, *args):
        pass


def start_keep_alive():
    port = int(os.getenv("PORT", "10000"))
    server = HTTPServer(("0.0.0.0", port), _Ping)
    threading.Thread(target=server.serve_forever, daemon=True).start()


# ================== ОФОРМЛЕНИЕ ==================
def esc(s) -> str:
    return html.escape(str(s))


def card(title: str, lines=()) -> str:
    body = "\n".join(lines)
    head = f"<b>{title}</b>\n{LINE}"
    return f"{head}\n{body}" if body else head


def btn(text: str, data: str, style: str | None = None) -> InlineKeyboardButton:
    # style: "primary" синяя, "success" зелёная, "danger" красная, None серая
    if style:
        return InlineKeyboardButton(text, callback_data=data, api_kwargs={"style": style})
    return InlineKeyboardButton(text, callback_data=data)


def kb(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([list(r) for r in rows])


def back_menu() -> InlineKeyboardMarkup:
    return kb([btn("⬅️ В меню", "menu", "primary")])


MENU_TEXT = card("🦊 Рин", ["Выбирай, что нужно. Пиши и мне, я отвечаю."])


def main_menu() -> InlineKeyboardMarkup:
    return kb(
        [btn("🎭 Настроение", "mood", "primary"), btn("📺 Аниме", "anime", "primary")],
        [btn("🎮 Игры", "games", "success"), btn("📖 Ролевая", "rp:new", "success")],
        [btn("💰 Баланс", "wallet", "success"), btn("🛒 Магазин", "shop", "success")],
        [btn("💬 Поболтать", "talk", "success"), btn("👤 Профиль", "profile")],
        [btn("🎁 Бонус", "daily", "success"), btn("🎟 Промокод", "promo", "primary")],
        [btn("🗑 Забыть", "forget", "danger")],
    )
# ================== СЛОВАРЬ ==================
FREE_WORDS = [
    # аниме
    "сёнен", "исекай", "онгоинг", "опенинг", "эндинг", "сэйю", "манга", "арк",
    "фансаб", "тайтл", "студия", "сезон", "серия", "кадр", "аниматор", "рекап",
    "ваифу", "сюжет", "финал", "постер", "персонаж", "злодей", "герой", "дуэль",
    # фурри
    "лисица", "волк", "пушистый", "хвост", "лапы", "антропоморф", "мордочка",
    "шерсть", "ушки", "когти", "зверь", "норка", "клыки", "мех", "тигрица",
    "енот", "оборотень", "грива", "полосатый", "ушастый",
    # настроение
    "сонный", "злой", "довольный", "уставший", "бодрый", "тихий", "рассеянный",
    "хмурый", "весёлый", "задумчивый", "спокойный", "голодный", "мокрый",
    # разговорные
    "кстати", "вообще", "допустим", "серьёзно", "реально", "наверное", "похоже",
    "в целом", "честно говоря", "в общем", "по сути", "в итоге",
    # быт
    "чай", "кофе", "бутерброд", "дождь", "подушка", "наушники", "зарядка",
    "холодильник", "автобус", "трамвай", "будильник", "рюкзак", "лапша", "пельмени",
    "мандарин", "сухарик", "фонарь", "ливень", "дождевик", "тетрадка",
    "оладьи", "блинчики", "печенье", "морс", "компот", "кефир", "сырники", "шаурма",
    "зефир", "вафли", "мармелад", "омлет", "борщ", "гречка", "суп", "лимонад",
    # природа и город
    "туман", "иней", "метель", "радуга", "лужа", "листопад", "закат", "рассвет",
    "ветер", "гроза", "облака", "оттепель", "снегопад", "полдень", "сумрак", "ручей",
    "остановка", "переход", "лифт", "скамейка", "киоск", "парковка", "вокзал", "переулок",
    "электричка", "мост", "набережная", "двор", "чердак", "дворник", "светофор", "подъезд",
    # эмоции
    "тоска", "радость", "смущение", "азарт", "любопытство", "лень", "гордость", "тревога",
    "нежность", "грусть", "зевота", "восторг", "усталость", "скука",
]

PREMIUM_WORDS = [
    # аниме
    "цундере", "яндере", "сакуга", "косплей", "фанарт", "дорама", "сэнсэй", "киношка",
    "озвучка", "сиквел", "приквел", "спин-офф", "кроссовер", "ова", "аниме-клуб",
    "рейтинг", "пасхалка", "катарсис", "эпилог", "мехи", "аниматик", "раскадровка",
    "ремейк", "спецэпизод", "саундтрек", "фандом", "нарратив", "лор", "мифология",
    "субтитры", "первоисточник", "мехапилот", "фэнтези", "озвучивание",
    # фурри
    "кицуне", "гибрид", "пушистик", "клыкастый", "оскал", "фурсьют", "косолапый",
    "хвостатый", "полярный", "барсук", "выдра", "ворон", "когтистый", "загривок",
    "шерстка", "мордашка", "ушастик", "пушистость", "лисёнок", "волчонок", "енотик",
    "бурундук", "песец", "сурикат", "койот", "рысь", "когтистая",
    # настроение
    "апатичный", "восторженный", "обиженный", "мечтательный", "ворчливый",
    "насмешливый", "безразличный", "взбешённый", "раздосадованный", "тревожный",
    "ностальгия", "меланхолия", "воодушевление", "ярость", "апатия", "обида",
    "безразличие", "раздражение", "тайна", "очарование", "решимость", "неловкость",
    # разговорные
    "если подумать", "на самом деле", "поверь", "в принципе", "как ни странно",
    "по правде", "чисто теоретически", "между нами",
    # быт
    "дождевик", "термос", "пледик", "кроссовки", "блокнот", "фломастер", "самокат",
    "чайник", "кипяток", "сугроб", "тумана", "сумерки", "перрон", "дирижабль",
    "электрочайник", "плед", "эклер", "мармеладка", "термокружка", "гамак", "торшер",
]

GEN_STARTS = ["Кстати,", "Слушай,", "Если честно,", "Ну,", "Вот,", "Короче,",
              "Вообще-то,", "Знаешь что,", "Ладно, признаюсь,", "Слушай сюда,"]
GEN_STARTS_PREMIUM = ["Если подумать,", "Знаешь,", "Между нами,", "Как ни странно,"]
GEN_BODIES = [
    "я думал про {a}", "вспомнил {a}", "опять залип на {a}", "вижу {a} повсюду",
    "{a} сейчас в тренде", "{a} меня немного бесит", "мне почему-то нравится {a}",
    "{a} — мой тихий кайф", "вчера весь день думал про {a}", "{a} снова всплыло в голове",
    "кто-нибудь тоже любит {a}?",
]
GEN_BODIES_PREMIUM = [
    "у меня в голове крутится {a}", "{a} — тема, которую я обсуждать не устану",
    "ловлю себя на мысли про {a}", "{a} — это вообще отдельная история",
    "{a} — это вообще отдельный мир", "у меня целая теория про {a}",
]
GEN_ENDS = [".", "...", ". Не спрашивай."]

WEB_URL = "https://ru.wikipedia.org/api/rest_v1/page/random/summary"
WEB_ALLOWED_HOSTS = {"ru.wikipedia.org"}
WEB_SAMPLES = 5
WEB_KEEP = 40
WEB_MAX = 800
WEB_REFRESH = 6 * 3600
WEB_BLOCK = re.compile(
    r"(секс|порн|эрот|убий|убийц|смерт|наркот|оруж|бомб|насил|расист|нацист|суицид|теракт|войн)\w*",
    re.IGNORECASE,
)
WEB_LINES = [
    "Я тут почитал и наткнулся на слово «{word}». Звучит солидно.",
    "Слово «{word}» сегодня в голове крутится. Не спрашивай почему.",
    "Ты знаешь, что такое «{word}»? Я вот только что узнал. Ну, примерно.",
    "«{word}». Попалось в интернете, и теперь везде вижу.",
]
WEB_WORDS: list[str] = []

WORD_RE = re.compile(r"[а-яё]{4,16}", re.IGNORECASE)
STOPWORDS = {
    "этот", "этого", "этому", "когда", "который", "которые", "тогда", "просто", "очень",
    "потом", "сейчас", "тоже", "нельзя", "можно", "нужно", "будет", "была", "были",
    "есть", "если", "чтобы", "вообще", "наверное", "какой", "какая", "какие", "свой",
    "своё", "свои", "этом", "этой", "также", "ничего", "всего", "только", "здесь",
    "там", "тут", "нету", "блин", "короче", "ладно", "ответ", "спасибо",
}
INSULTS = re.compile(
    r"\b(даун|дебил|идиот|тупой|тупая|нахуй|пошёл|пошла|заткнись|хуйня|сука|лох|гандон)\w*",
    re.IGNORECASE,
)


def word_pool(chat: dict) -> list[str]:
    pool = list(FREE_WORDS)
    if has_full_vocab(chat):
        pool += PREMIUM_WORDS
    return pool


def vocab_size() -> tuple[int, int]:
    return len(FREE_WORDS), len(PREMIUM_WORDS)


def generate_line(chat: dict) -> str:
    pool = word_pool(chat)
    full = has_full_vocab(chat)
    word = random.choice(pool)
    bodies = GEN_BODIES + (GEN_BODIES_PREMIUM if full else [])
    starts = GEN_STARTS + (GEN_STARTS_PREMIUM if full else [])
    body = random.choice(bodies).format(a=word)
    if full and random.random() < 0.4:
        body += f", а ещё {random.choice(pool)}"
    return f"{random.choice(starts)} {body}{random.choice(GEN_ENDS)}"


def web_line() -> str | None:
    if not WEB_WORDS or random.random() > WEB_CHANCE:
        return None
    return random.choice(WEB_LINES).format(word=random.choice(WEB_WORDS))


def extract_words(text: str) -> list[str]:
    return [w for w in WORD_RE.findall(text.lower()) if w not in STOPWORDS and not INSULTS.search(w)]


def load_web_words():
    global WEB_WORDS
    if WEB_FILE.exists():
        try:
            data = json.loads(WEB_FILE.read_text(encoding="utf-8"))
            WEB_WORDS = [w for w in data.get("words", []) if isinstance(w, str)]
            logging.info("Словарь из сети загружен: %d слов", len(WEB_WORDS))
        except (json.JSONDecodeError, OSError) as e:
            logging.warning("Не удалось прочитать %s: %s", WEB_FILE, e)
            WEB_WORDS = []


def save_web_words(words: list[str]):
    WEB_FILE.write_text(
        json.dumps({"updated": time.time(), "words": words}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


async def fetch_web_words(client: httpx.AsyncClient) -> list[str]:
    counts: Counter = Counter()
    for _ in range(WEB_SAMPLES):
        r = await client.get(WEB_URL, follow_redirects=True, timeout=10)
        r.raise_for_status()
        if r.url.host not in WEB_ALLOWED_HOSTS:
            continue
        for w in extract_words(r.json().get("extract", "")):
            if 5 <= len(w) <= 14 and not WEB_BLOCK.search(w):
                counts[w] += 1
        await asyncio.sleep(1)
    fresh = [w for w, _ in counts.most_common(WEB_KEEP)]
    return list(dict.fromkeys(fresh + WEB_WORDS))[:WEB_MAX]


async def web_vocab_loop():
    headers = {"User-Agent": "RinBot/6.0 (Telegram bot; vocabulary sampling)"}
    async with httpx.AsyncClient(headers=headers) as client:
        while True:
            try:
                words = await fetch_web_words(client)
                if words:
                    WEB_WORDS.clear()
                    WEB_WORDS.extend(words)
                    save_web_words(words)
                    logging.info("Словарь из сети обновлён: %d слов", len(words))
            except Exception as e:
                logging.warning("Не удалось обновить словарь из сети: %s", e)
            await asyncio.sleep(WEB_REFRESH)


async def on_startup(app: Application):
    app.create_task(web_vocab_loop())
# ================== ПАМЯТЬ ==================
def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {}


state: dict = load_state()


def save_state():
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def new_chat() -> dict:
    return {
        "name": None, "title": "", "rude": 0, "msgs": 0, "likes": 0, "xp": 0,
        "premium_until": 0, "last_bonus": 0, "vocab_unlock": False, "rp_club": False,
        "coins": 0, "tx": [],
        "xp_boost_until": 0, "games_boost_until": 0, "memory_boost_until": 0, "calm_until": 0,
        "games_day": "", "games_today": 0,
        "game": None, "rp": None, "await": None,
        "promos": [], "users": {},
    }


def get_chat(chat_id: int) -> dict:
    key = str(chat_id)
    if key not in state:
        state[key] = new_chat()
    chat = state[key]
    for k, v in new_chat().items():
        chat.setdefault(k, v)
    return chat


def get_user(chat: dict, user_id: int) -> dict:
    key = str(user_id)
    if key not in chat["users"]:
        chat["users"][key] = {"vocab": {}}
    return chat["users"][key]


def is_premium(chat: dict) -> bool:
    return chat.get("premium_until", 0) > time.time()


def has_full_vocab(chat: dict) -> bool:
    return is_premium(chat) or chat.get("vocab_unlock", False)


def boost_active(chat: dict, field: str) -> bool:
    return chat.get(field, 0) > time.time()


def fmt_date(ts: float) -> str:
    return time.strftime("%d.%m.%Y", time.localtime(ts))


def level_of(chat: dict) -> int:
    return chat["xp"] // XP_PER_LEVEL + 1


def add_xp(chat: dict, n: int):
    if boost_active(chat, "xp_boost_until"):
        n *= 2
    chat["xp"] += n


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def games_left(chat: dict) -> int | None:
    if is_premium(chat):
        return None
    if chat["games_day"] != _today():
        chat["games_day"] = _today()
        chat["games_today"] = 0
    limit = FREE_GAMES_DAILY + (10 if boost_active(chat, "games_boost_until") else 0)
    return max(0, limit - chat["games_today"])


def can_play(chat: dict) -> bool:
    left = games_left(chat)
    if left is None:
        return True
    if left > 0:
        chat["games_today"] += 1
        return True
    return False


def log_tx(chat: dict, text: str):
    stamp = time.strftime("%d.%m %H:%M")
    chat["tx"] = (chat.get("tx", []) + [f"{stamp}  {text}"])[-10:]


# ================== ПРИВАТНОСТЬ И ЗАПОМИНАНИЕ ==================
PRIVATE_PATTERNS = [
    (r"\+?\d[\d\s\-()]{9,}\d", "телефон или номер"),
    (r"[\w.+-]+@[\w-]+\.[\w.]+", "email"),
    (r"https?://|www\.|t\.me/|@\w+", "ссылка или ник"),
    (r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "IP"),
    (r"\d{5,}", "длинное число"),
    (r"\b(живу|проживаю|адрес|прописк\w*)\b", "адрес"),
    (r"\b(ул\.|улиц\w*|проспект|подъезд|дом\s*\d|кв\.?\s*\d)", "адрес"),
    (r"\b(парол\w*|логин|пин-?код|cvv|паспорт\w*|снилс|инн|банк\w*|карт[аеуы])\b", "финансы"),
    (r"\b(диагноз\w*|таблетк\w*|лечусь|болезн\w*|врач\w*)\b", "здоровье"),
    (r"\b(меня зовут|зови меня)\b", "имя"),
    (r"\b(мне|мой возраст)\s+\d{1,2}\s*(лет|год\w*)\b", "возраст"),
]
PRIVATE_RE = [(re.compile(p, re.IGNORECASE), reason) for p, reason in PRIVATE_PATTERNS]


def privacy_check(text: str) -> str | None:
    for rx, reason in PRIVATE_RE:
        if rx.search(text):
            return reason
    return None


def remember(user: dict, text: str, limit: int):
    if privacy_check(text):
        return
    vocab = user["vocab"]
    for w in extract_words(text):
        vocab[w] = vocab.get(w, 0) + 1
    if len(vocab) > limit:
        top = sorted(vocab.items(), key=lambda kv: kv[1], reverse=True)[:limit]
        user["vocab"] = dict(top)


# ================== НАСТРОЕНИЕ И РЕПЛИКИ ==================
MOODS = ["спокоен", "нейтрален", "раздражён", "бешеный"]


def mood_level(chat: dict) -> int:
    r = chat["rude"]
    if r >= 6:
        return 3
    if r >= 4:
        return 2
    if r >= 2:
        return 1
    return 0


REPLIES = {
    "greet": {
        0: ["Ну привет. Чего надо?", "О, живой. Здарова.", "Хей. Давай, что у тебя?"],
        1: ["Опять ты. Ну здарова.", "Привет, раз пришёл."],
        2: ["Ой, блин, ты снова. Здарова.", "Привет. Только без нытья сразу."],
        3: ["Ну что ещё? Здарова, видимо.", "Привет. Не выводи меня."],
    },
    "howareyou": {
        0: ["Нормально. Пью чай, смотрю аниме, никого не трогаю.", "Живой, пушистый, спокойный. Ты как?"],
        1: ["Нормально. Ну, насколько может быть нормально рядом с тобой.", "Терпимо. Ты как?"],
        2: ["Плохо, если честно. Ты вообще зачем спрашиваешь?", "Бесит всё. Но не ты, наверное. Пока."],
        3: ["Не твоё дело, блин.", "Иди и спроси у своего чая."],
    },
    "anime": {
        0: ["Аниме — святое. Ты что смотришь?", "О, аниме! Могу болтать часами."],
        1: ["Аниме, да. Только не начинай рассказывать про свой топ-10.", "Ну, аниме. Что смотришь?"],
        2: ["Аниме — не предмет для споров, давай без этого.", "Опять про аниме. Ладно, что конкретно?"],
        3: ["Аниме тебе не светит сегодня.", "Заткнись про аниме, пока я добрый."],
    },
    "furry": {
        0: ["Фурри — не стыдно. Лисы и волки в аниме-стиле выглядят круто.", "Антропоморфные звери — это хорошо."],
        1: ["Фурри, да. Не начинай опять про свою любимую лису.", "Хвосты, уши. Ладно, понял."],
        2: ["Фурри — тема для нормального разговора, а не для этого.", "Давай без подробностей."],
        3: ["Не лезь в фурри, пожалуйста.", "Хвост — не повод ныть."],
    },
    "compliment": {
        0: ["Ну ты мил, блин. Не привык к такому.", "Спасибо. Не думай, что я растаю."],
        1: ["Ладно, принято. Не ори об этом.", "Спасибо, наверное."],
        2: ["Ого, комплимент с подвохом?", "Спасибо, но ты подлизываешься."],
        3: ["Комплименты мне не поднимут настроение, ты уж прости.", "Ну спасибо. Теперь помолчи."],
    },
    "question": {
        0: ["Хороший вопрос. Ответ — да, но проверь сам.", "Хм. Дай подумать... Ладно, вот так."],
        1: ["Смотря что ты имеешь в виду. Уточни.", "Нормального ответа у меня нет. Попробуй иначе."],
        2: ["Ты серьёзно это спрашиваешь?", "Угадай сам, мне лень."],
        3: ["Не знаю и знать не хочу.", "Сам себе ответь, блин."],
    },
    "bye": {
        0: ["Пока. Не скучай. Хотя тебе полезно иногда.", "Давай, двигай. Вернёшься — я тут."],
        1: ["Пока. Ладно.", "Ага, пока."],
        2: ["Наконец-то. Пока.", "Вали, давай."],
        3: ["Пока, и не возвращайся быстро.", "Счастливо. Очень."],
    },
    "default": {
        0: ["Ну... окей. Продолжай, слушаю.", "Интересно. Ну, почти.", "Расскажи подробнее."],
        1: ["Хм. Не очень понятно.", "Ты это серьёзно?"],
        2: ["Слушай, ты вообще нормально разговаривать умеешь?", "Ты реально думаешь, что это смешно?"],
        3: ["Ещё одно такое слово — и разговор окончен.", "Я тебя предупредил. Всё."],
    },
}
RUDE_REPLIES = [
    "Ого, какой ты дерзкий. Продолжай, мне интересно, насколько тебя хватит.",
    "Ты мне это серьёзно сказал? Ладно. Запомнил.",
    "Хамишь — получаешь то же, что раздаёшь. Учти.",
]
NAME_ASK = ["Кстати, как тебя звать? А то неудобно.", "Имя своё скажешь или так и будем безымянными?"]
NAME_CALL = ["{name}, ну что у тебя?", "Слушаю, {name}.", "{name}, опять ты. Что случилось?"]
RECALL_LINES = [
    "Ты уже говорил про «{word}». Помню.",
    "Опять «{word}»? Ладно, запомнил.",
    "{word}... ты про это недавно писал.",
]
ECHO_LINES = [
    "Ты как-то сказал «{word}». Всё ещё так думаешь?",
    "Слово «{word}» у тебя прям любимое, да? Запомнил.",
    "«{word}». Странно, но я помню.",
]
INTENT_RULES = [
    ("greet", r"\b(прив|здаров|хай|хей|hello|hi|добр|здорово|салют)\w*"),
    ("howareyou", r"как (ты|дела|сам|жизнь)|что делаешь|как жизнь"),
    ("anime", r"аним[еу]|манг[аеи]|тайтл|онгоинг|сёнен|сенен|isekai|исекай"),
    ("furry", r"фур[рс]и|furry|хвост|уши|лис[аеуы]|волк|антропоморф"),
    ("compliment", r"\b(красав|умниц|молодец|классн|крут|милаш|хорош|лучш)\w*"),
    ("bye", r"\b(пока|бай|до свидания|я ухожу|спокойной ночи)\b"),
    ("question", r"\?\s*$"),
]


def detect_intent(text: str) -> str:
    low = text.lower()
    for name, pattern in INTENT_RULES:
        if re.search(pattern, low):
            return name
    return "default"


def update_state(chat: dict, user: dict, text: str):
    chat["msgs"] += 1
    if INSULTS.search(text):
        if not boost_active(chat, "calm_until"):
            chat["rude"] += 1
    else:
        cool_chance = 0.4 if is_premium(chat) else 0.2
        if chat["rude"] > 0 and random.random() < cool_chance:
            chat["rude"] -= 1

    if re.search(r"\b(красав|умниц|молодец|классн|крут|милаш)\w*", text.lower()):
        chat["likes"] += 1

    m = re.search(r"(?:меня зовут|зови меня)\s+([А-ЯЁA-Z][а-яёa-z]{1,15})", text)
    if m and not chat["name"]:
        chat["name"] = m.group(1)

    if boost_active(chat, "memory_boost_until"):
        limit = MEMORY_BOOST
    elif is_premium(chat):
        limit = MEMORY_PREMIUM
    else:
        limit = MEMORY_FREE
    remember(user, text, limit)


def memory_line(chat: dict, user: dict, text: str) -> str | None:
    if mood_level(chat) >= 3:
        return None
    vocab = user["vocab"]
    if not vocab:
        return None
    for w in extract_words(text):
        if vocab.get(w, 0) >= 2 and random.random() < RECALL_CHANCE and privacy_check(w) is None:
            return random.choice(RECALL_LINES).format(word=w)
    if random.random() < ECHO_CHANCE:
        top = [w for w, _ in sorted(vocab.items(), key=lambda kv: kv[1], reverse=True)[:30]]
        if top:
            w = random.choice(top)
            if privacy_check(w) is None:
                return random.choice(ECHO_LINES).format(word=w)
    return None


def make_reply(chat: dict, user: dict, text: str) -> str:
    if INSULTS.search(text):
        return random.choice(RUDE_REPLIES)

    level = mood_level(chat)
    intent = detect_intent(text)
    pool = REPLIES.get(intent, REPLIES["default"])[level]

    recalled = memory_line(chat, user, text)
    if recalled:
        return recalled
    if level < 3:
        fresh = web_line()
        if fresh:
            return fresh
    if random.random() < GEN_CHANCE:
        return generate_line(chat)
    if not chat["name"] and chat["msgs"] in (3, 8):
        return random.choice(NAME_ASK)
    if chat["name"] and random.random() < 0.25:
        return random.choice(NAME_CALL).format(name=chat["name"])
    return random.choice(pool)
# ================== АНИМЕ ==================
ANIME_FREE = [
    "Frieren — спокойное фэнтези про эльфийку, которая переживает людей.",
    "Spice and Wolf — торговля, волчица и много разговоров. Уютно.",
    "Mob Psycho 100 — комедия про эмоции и контроль. Студия Bones.",
    "Mushoku Tensei — персонаж вырастает из ничего. Первые сезоны цепляют.",
]
ANIME_PREMIUM = ANIME_FREE + [
    "Kaguya-sama — психологическая комедия про двух гениев, которые боятся признаться.",
    "Vinland Saga — жёсткая драма про викингов и месть, второй сезон сильнее первого.",
    "Dungeon Meshi — подземелья, монстры и рецепты. Странно, но очень вкусно.",
    "Violet Evergarden — про письма и чувства. Возьми платки.",
    "Ookami to Koushinryou — тот же Spice and Wolf, но больше шерсти.",
    "Cowboy Bebop — джаз, космос и депрессия. Классика, спорить не буду.",
    "Haikyu!! — волейбол, который смотришь с сердцебиением.",
    "Made in Abyss — красиво и страшно. Не спеши смотреть вечером.",
    "Chainsaw Man — бешеный темп и отличные тёмные шутки.",
]

# ================== ИГРЫ ==================
QUIZ = [
    ("Как называется фэнтези про эльфийку, которая переживает людей?", ["Frieren", "Mushoku Tensei", "Vinland Saga"], 0),
    ("Как зовут волчицу из Spice and Wolf?", ["Холо", "Рин", "Мирай"], 0),
    ("Какая студия делала Mob Psycho 100?", ["Bones", "MAPPA", "Kyoto Animation"], 0),
    ("Что значит «сёнен»?", ["Для юношей", "Для девушек", "Ужасы"], 0),
    ("Какой зверь символ Spice and Wolf?", ["Волк", "Лиса", "Кот"], 0),
    ("Какая студия делала Cowboy Bebop?", ["Sunrise", "Madhouse", "Trigger"], 0),
]

DEFS_FREE = {
    "сёнен": "аниме для юношей, с упором на экшн",
    "онгоинг": "тайтл, который ещё выходит",
    "фансаб": "перевод, сделанный фанатами",
    "опенинг": "заставка в начале серии",
    "сэйю": "актёр озвучки",
    "ваифу": "любимый персонаж-девушка",
    "рекап": "краткий пересказ прошлых серий",
    "манга": "японский комикс",
}
DEFS_PREMIUM = {
    "цундере": "персонаж, который сначала грубит, а потом теплеет",
    "яндере": "персонаж, чья любовь переходит в опасную одержимость",
    "сакуга": "качественная анимация отдельных сцен",
    "катарсис": "момент эмоционального очищения в истории",
    "пасхалка": "скрытая отсылка, которую замечают не все",
    "кицуне": "мифическая лиса с несколькими хвостами",
}

RPS_NAMES = {"rock": "камень", "paper": "бумага", "scissors": "ножницы"}
RPS_BEATS = {"rock": "scissors", "scissors": "paper", "paper": "rock"}


def start_guess(chat: dict) -> str:
    chat["game"] = {"type": "guess", "n": random.randint(1, 50), "tries": 0}
    return card("🔢 Угадай число", ["Я загадал число от 1 до 50.", "Семь попыток. Пиши число."])


def start_scramble(chat: dict) -> str:
    candidates = [w for w in word_pool(chat) if re.fullmatch(r"[а-яё]{5,10}", w)]
    word = random.choice(candidates)
    letters = list(word)
    while True:
        random.shuffle(letters)
        if "".join(letters) != word:
            break
    chat["game"] = {"type": "scramble", "w": word}
    return card("🔤 Анаграмма", [f"Собери слово: <b>{''.join(letters)}</b>", "Пиши ответ. /stop — выйти."])


def start_definition(chat: dict) -> tuple[str, InlineKeyboardMarkup]:
    defs = dict(DEFS_FREE)
    if has_full_vocab(chat):
        defs.update(DEFS_PREMIUM)
    word = random.choice(list(defs))
    others = random.sample([k for k in defs if k != word], 2)
    opts = [word] + others
    random.shuffle(opts)
    chat["game"] = {"type": "def", "opts": opts, "correct": opts.index(word)}
    text = card("📚 Определение", [f"<i>{esc(defs[word])}</i>", "", "Какое это слово?"])
    rows = [[btn(o, f"da:{i}")] for i, o in enumerate(opts)]
    rows.append([btn("Стоп", "gstop", "danger")])
    return text, InlineKeyboardMarkup(rows)


def game_turn(chat: dict, text: str) -> str | None:
    g = chat["game"]
    if not g:
        return None
    if g["type"] == "guess":
        m = re.fullmatch(r"\s*(\d{1,3})\s*", text)
        if not m:
            return None
        n = int(m.group(1))
        g["tries"] += 1
        if n == g["n"]:
            chat["game"] = None
            add_xp(chat, 10)
            return f"🎉 Угадал с {g['tries']}-й попытки. +10 XP."
        if g["tries"] >= 7:
            answer = g["n"]
            chat["game"] = None
            return f"💀 Не повезло. Было {answer}."
        return "⬆️ Больше." if n < g["n"] else "⬇️ Меньше."
    if g["type"] == "scramble":
        if text.strip().lower() == g["w"]:
            chat["game"] = None
            add_xp(chat, 8)
            return "✅ Верно. +8 XP."
        return None
    return None


def rps_play(choice: str) -> tuple[str, int]:
    bot = random.choice(list(RPS_NAMES))
    if bot == choice:
        return f"Я выбрал {RPS_NAMES[bot]}. Ничья.", 2
    if RPS_BEATS[choice] == bot:
        return f"Я выбрал {RPS_NAMES[bot]}. Ты выиграл, бесишь. +5 XP.", 5
    return f"Я выбрал {RPS_NAMES[bot]}. Я выиграл. Лол.", 1


def games_menu() -> InlineKeyboardMarkup:
    return kb(
        [btn("🔢 Угадай число", "game:guess", "primary"), btn("✂️ Камень-ножницы", "game:rps", "primary")],
        [btn("❓ Викторина", "game:quiz", "primary"), btn("🔤 Анаграмма", "game:scramble", "primary")],
        [btn("📚 Определение", "game:def", "primary")],
        [btn("⬅️ В меню", "menu", "primary")],
    )


def game_back() -> InlineKeyboardMarkup:
    return kb([btn("🎮 Ещё игра", "games", "success")], [btn("⬅️ В меню", "menu", "primary")])


def stop_menu() -> InlineKeyboardMarkup:
    return kb([btn("Стоп", "gstop", "danger")])


# ================== РОЛЕВЫЕ СЦЕНЫ ==================
SCENARIOS = {
    "forest": {
        "title": "🌲 Лесная экспедиция", "premium": False, "start": "start",
        "nodes": {
            "start": {"text": "Тропа в тумане. Рин идёт впереди, уши торчком. Слышен шорох в кустах.",
                      "choices": [("Пойти на шорох", "bush"), ("Позвать Рина назад", "call"), ("Обойти по тропе", "path")]},
            "bush": {"text": "Из кустов выскакивает енот с украденным пирожком. Он смотрит на вас с укором.",
                     "choices": [("Отобрать пирожок", "steal"), ("Поделиться своим", "share")]},
            "call": {"text": "Рин оборачивается: «Ты чего орёшь? Там никого нет. Ну, почти никого».",
                     "choices": [("Извиниться", "path"), ("Настоять на проверке", "bush")]},
            "path": {"text": "Тропа выводит к старому святилищу с лисьими статуями. Одна из них тёплая.",
                     "choices": [("Коснуться статуи", "shrine"), ("Уйти, не трогая", "end_calm")]},
            "steal": {"text": "Енот бьёт хвостом и убегает. Рин фыркает: «Ну ты и хам».",
                      "end": True, "xp": 5, "ending": "Ты отобрал пирожок. Рин не одобряет, но и не уходит."},
            "share": {"text": "Енот удивлённо замирает, потом садится рядом и ест вместе с вами.",
                      "end": True, "xp": 10, "ending": "Вы трое делите пирожок. Рин впервые улыбается."},
            "shrine": {"text": "Статуя вспыхивает мягким светом. Рин шепчет: «Это было не по плану, но ладно».",
                       "end": True, "xp": 15, "ending": "Тебе дали благословение лисьего храма."},
            "end_calm": {"text": "Вы уходите до заката. Рин весь путь молчит, но хвост у него расслабленный.",
                         "end": True, "xp": 5, "ending": "Спокойная прогулка. Иногда так лучше."},
        },
    },
    "cafe": {
        "title": "☕ Кафе в аниме-городе", "premium": False, "start": "start",
        "nodes": {
            "start": {"text": "Дождь за окном. Рин сидит за дальним столиком и гоняет ложку по чашке.",
                      "choices": [("Сесть рядом", "sit"), ("Заказать чай и подождать", "wait")]},
            "sit": {"text": "«Ты чего так близко? Ладно, садись. Только молчи про мой хвост».",
                    "choices": [("Спросить про аниме", "anime"), ("Промолчать", "quiet")]},
            "wait": {"text": "Рин вздыхает: «Ты долго. Ну ладно, я заказал тебе мандариновый чай».",
                     "choices": [("Поблагодарить", "thanks"), ("Спросить, зачем он ждал", "why")]},
            "anime": {"text": "Рин оживает: «Ты смотрел Frieren? Вот там настоящая драма».",
                      "end": True, "xp": 10, "ending": "Вы болтаете до закрытия. Рин почти улыбается."},
            "quiet": {"text": "Дождь стучит по окну. Рин неожиданно говорит: «Тоже устал? Норм».",
                      "end": True, "xp": 5, "ending": "Тихий вечер. Рин кивает и остаётся с тобой."},
            "thanks": {"text": "«Не привыкай», — бурчит Рин, но двигает к тебе кружку.",
                       "end": True, "xp": 5, "ending": "Мелочь, а приятно."},
            "why": {"text": "«Потому что ты обещал прийти. И не пришёл бы я — ты бы опоздал».",
                    "end": True, "xp": 10, "ending": "Рин сделал вид, что ему всё равно. Не вышло."},
        },
    },
    "rooftop": {
        "title": "🌃 Ночь на крыше", "premium": True, "start": "start",
        "nodes": {
            "start": {"text": "Крыша, огни города внизу. Рин стоит у перил и смотрит на луну.",
                      "choices": [("Спросить, о чём он думает", "think"), ("Молча встать рядом", "stand")]},
            "think": {"text": "«О том, что лисы в аниме всегда одни. Глупо, да?»",
                      "choices": [("Сказать, что не глупо", "support"), ("Пошутить", "joke")]},
            "stand": {"text": "Рин косится на тебя: «Ты сегодня тихий. Это подозрительно».",
                      "end": True, "xp": 10, "ending": "Вы стоите вдвоём до рассвета."},
            "support": {"text": "«Может быть. Ладно, ты прав. Спасибо».",
                        "end": True, "xp": 15, "ending": "Рин впервые говорит «спасибо» без колкостей."},
            "joke": {"text": "«Ха. Ты невыносим. Но смешно».",
                     "end": True, "xp": 10, "ending": "Ночь проходит в перепалках и смехе."},
        },
    },
    "club": {
        "title": "🎌 Аниме-клуб", "premium": False, "paid": True, "start": "start",
        "nodes": {
            "start": {"text": "Подвал старого дома, плакаты на стенах, стопка манги. Рин уже сидит и листает тайтл.",
                      "choices": [("Сесть рядом", "sit"), ("Спросить, что он читает", "ask")]},
            "sit": {"text": "«Только не трогай мою полку с сёнен-мангой. Серьёзно».",
                    "choices": [("Пообещать", "promise"), ("Взять мангу без спроса", "steal")]},
            "ask": {"text": "«Это онгоинг, который все бросают на третьей главе. А я нет».",
                    "end": True, "xp": 10, "ending": "Вы болтаете до ночи. Рин признаётся, что соскучился по нормальным разговорам."},
            "promise": {"text": "«Ладно, верю. Тогда держи вот этот тайтл, он реально крутой».",
                        "end": True, "xp": 15, "ending": "Рин дарит тебе свою любимую мангу. Не потеряй."},
            "steal": {"text": "Рин вырывает книгу: «Ты совсем?!»",
                      "end": True, "xp": 5, "ending": "Вы оба смеётесь и до утра сидите над одним томом."},
        },
    },
}


def rp_available(chat: dict) -> list[str]:
    return [
        k for k, s in SCENARIOS.items()
        if (not s["premium"] or is_premium(chat))
        and (not s.get("paid") or chat.get("rp_club"))
    ]


def node_text(sid: str, nid: str):
    node = SCENARIOS[sid]["nodes"][nid]
    if node.get("end"):
        return node["ending"], [], True
    return node["text"], node["choices"], False


def rp_keyboard(sid: str, nid: str) -> InlineKeyboardMarkup:
    _, choices, finished = node_text(sid, nid)
    if finished:
        return kb([btn("🎭 Ещё сцена", "rp:new", "success")], [btn("⬅️ В меню", "menu", "primary")])
    rows = [[btn(t, f"rp:go:{nxt}")] for t, nxt in choices]
    rows.append([btn("🚪 Выйти из сцены", "rp:exit", "danger")])
    return InlineKeyboardMarkup(rows)


def start_rp(chat: dict) -> tuple[str, InlineKeyboardMarkup]:
    sid = random.choice(rp_available(chat))
    start = SCENARIOS[sid]["start"]
    chat["rp"] = {"scenario": sid, "node": start}
    text, _, _ = node_text(sid, start)
    return card(SCENARIOS[sid]["title"], [text]), rp_keyboard(sid, start)


def rp_step(chat: dict, next_node: str) -> tuple[str, InlineKeyboardMarkup]:
    sid = chat["rp"]["scenario"]
    chat["rp"]["node"] = next_node
    text, _, finished = node_text(sid, next_node)
    if finished:
        xp = SCENARIOS[sid]["nodes"][next_node].get("xp", 0)
        add_xp(chat, xp)
        chat["rp"] = None
        text = f"{text}\n\n🏆 <b>+{xp} XP</b>"
    return card(SCENARIOS[sid]["title"], [text]), rp_keyboard(sid, next_node)
# ================== БАЛАНС, ПРЕДМЕТЫ, МАГАЗИН ==================
TOPUPS = {
    "topup:25": {"stars": 25, "coins": 250, "title": "250 монет"},
    "topup:50": {"stars": 50, "coins": 550, "title": "550 монет (+50 бонус)"},
    "topup:100": {"stars": 100, "coins": 1200, "title": "1200 монет (+200 бонус)"},
}

ITEMS = {
    "premium": {"title": "👑 Premium на 30 дней", "price": 500, "kind": "premium",
                "desc": "полный каталог аниме, расширенный словарь, игры без лимита, память 500 слов, двойной бонус."},
    "vocab": {"title": "📘 Расширенный словарь", "price": 400, "kind": "vocab",
              "desc": "редкие слова и разговорные обороты. Навсегда."},
    "rp_club": {"title": "🎌 Сцена «Аниме-клуб»", "price": 250, "kind": "rp",
                "desc": "новая ролевая сцена навсегда. Может выпасть в /rp."},
    "xp2": {"title": "⚡ Опыт x2 на 24 часа", "price": 150, "kind": "timed",
            "field": "xp_boost_until", "hours": 24,
            "desc": "игры, сцены и бонус дают вдвое больше XP."},
    "games10": {"title": "🎮 +10 игр на 24 часа", "price": 100, "kind": "timed",
                "field": "games_boost_until", "hours": 24,
                "desc": "десять дополнительных игр в день."},
    "memory": {"title": "🧠 Большая память на 30 дней", "price": 300, "kind": "timed",
               "field": "memory_boost_until", "hours": 720,
               "desc": f"Рин запоминает до {MEMORY_BOOST} слов о тебе."},
    "calm": {"title": "🧊 Тихий Рин на 24 часа", "price": 120, "kind": "timed",
             "field": "calm_until", "hours": 24,
             "desc": "хамство не добавляет Рин раздражения."},
    "title": {"title": "🏷 Титул в профиле", "price": 200, "kind": "title",
              "desc": "свой титул, который видно в профиле. Напишешь его следующим сообщением."},
    "gift": {"title": "🎁 Подарок Рину", "price": 50, "kind": "gift",
             "desc": "+5 симпатии, и Рин немного остывает."},
}

BOOST_NAMES = {
    "xp_boost_until": "опыт x2",
    "games_boost_until": "+10 игр",
    "memory_boost_until": "большая память",
    "calm_until": "тихий Рин",
}


def coins(chat: dict) -> int:
    return chat.get("coins", 0)


def boosts_text(chat: dict) -> str:
    active = [name for field, name in BOOST_NAMES.items() if boost_active(chat, field)]
    return ", ".join(active) or "нет"


def buy_item(chat: dict, key: str) -> str:
    item = ITEMS[key]
    kind = item["kind"]
    if kind == "vocab" and chat["vocab_unlock"]:
        return "У тебя уже есть расширенный словарь."
    if kind == "rp" and chat["rp_club"]:
        return "Сцена «Аниме-клуб» уже твоя."
    if coins(chat) < item["price"]:
        return f"Не хватает монет: нужно {item['price']}, у тебя {coins(chat)}."

    chat["coins"] -= item["price"]
    if kind == "premium":
        base = max(chat["premium_until"], time.time())
        chat["premium_until"] = base + PREMIUM_DAYS * DAY
        result = "Premium продлён на 30 дней."
    elif kind == "vocab":
        chat["vocab_unlock"] = True
        result = "Словарь открыт навсегда. Теперь я говорю умнее."
    elif kind == "rp":
        chat["rp_club"] = True
        result = "Сцена открыта. Теперь она может выпасть в /rp."
    elif kind == "timed":
        field = item["field"]
        base = max(chat.get(field, 0), time.time())
        chat[field] = base + item["hours"] * 3600
        result = f"{item['title']} активирован."
    elif kind == "gift":
        chat["likes"] += 5
        chat["rude"] = max(0, chat["rude"] - 1)
        result = "Рин с подозрением берёт подарок. «Ну спасибо, наверное»."
    else:
        result = "Покупка не удалась, напиши в поддержку."

    log_tx(chat, f"-{item['price']} монет: {item['title']}")
    save_state()
    return result


def wallet_text(chat: dict) -> str:
    lines = [
        f"💰 Монет: <b>{coins(chat)}</b>",
        "Курс: 1 ⭐ = 10 монет.",
    ]
    if chat["tx"]:
        lines += ["", "<b>Последние операции</b>"] + [esc(t) for t in chat["tx"][-5:]]
    return card("💰 Баланс", lines)


def shop_text(chat: dict) -> str:
    lines = [f"Твой баланс: <b>{coins(chat)}</b> монет", ""]
    for item in ITEMS.values():
        lines.append(f"<b>{item['title']}</b> — {item['price']} 💰\n<i>{esc(item['desc'])}</i>")
    return card("🛒 Магазин", lines)


def wallet_menu() -> InlineKeyboardMarkup:
    rows = [[btn(f"⭐ {t['stars']} → {t['title']}", key, "success")] for key, t in TOPUPS.items()]
    rows.append([btn("🛒 Магазин", "shop", "primary")])
    rows.append([btn("⬅️ В меню", "menu", "primary")])
    return InlineKeyboardMarkup(rows)


def shop_menu() -> InlineKeyboardMarkup:
    rows = [[btn(f"{item['title']} — {item['price']}", f"item:{key}")] for key, item in ITEMS.items()]
    rows.append([btn("💰 Пополнить баланс", "wallet", "success")])
    rows.append([btn("⬅️ В меню", "menu", "primary")])
    return InlineKeyboardMarkup(rows)


# ================== ПРОМОКОДЫ ==================
def apply_promo(chat: dict, code: str) -> str:
    code = code.strip().upper()
    promo = PROMOS.get(code)
    if not promo:
        return "Такого кода нет."
    if code in chat["promos"]:
        return "Этот код ты уже использовал."
    uses = state.setdefault("_promo_uses", {})
    if uses.get(code, 0) >= promo["max_uses"]:
        return "Код закончился."

    uses[code] = uses.get(code, 0) + 1
    chat["promos"].append(code)
    parts = []
    if promo.get("premium_days"):
        base = max(chat["premium_until"], time.time())
        chat["premium_until"] = base + promo["premium_days"] * DAY
        parts.append(f"Premium на {promo['premium_days']} дн.")
    if promo.get("vocab"):
        chat["vocab_unlock"] = True
        parts.append("расширенный словарь")
    if promo.get("likes"):
        chat["likes"] += promo["likes"]
        parts.append(f"+{promo['likes']} к симпатии")
    if promo.get("xp"):
        add_xp(chat, promo["xp"])
        parts.append(f"+{promo['xp']} XP")
    save_state()
    return "Код принят: " + ", ".join(parts) + ". Не привыкай."


# ================== ТЕКСТОВЫЕ ЭКРАНЫ ==================
def profile_text(chat: dict, user: dict) -> str:
    until = fmt_date(chat["premium_until"]) if is_premium(chat) else "нет"
    return card("👤 Профиль", [
        f"Имя: <b>{esc(chat['name'] or 'не знаю')}</b>",
        f"Титул: <b>{esc(chat['title'] or 'нет')}</b>",
        f"Уровень: <b>{level_of(chat)}</b> (опыт {chat['xp']})",
        f"Монет: <b>{coins(chat)}</b>",
        f"Настроение: {MOODS[mood_level(chat)]}",
        f"Сообщений: {chat['msgs']}",
        f"Запомнено слов о тебе: {len(user['vocab'])}",
        f"Premium до: {until}",
        f"Бусты: {boosts_text(chat)}",
    ])


def premium_text(chat: dict) -> str:
    lines = [
        f"Цена: <b>{ITEMS['premium']['price']} монет</b> на {PREMIUM_DAYS} дней.",
        f"<i>{esc(ITEMS['premium']['desc'])}</i>",
    ]
    if is_premium(chat):
        lines.append(f"Сейчас активен до {fmt_date(chat['premium_until'])}.")
    return card("👑 Premium", lines)


def premium_kb(chat: dict) -> InlineKeyboardMarkup:
    rows = []
    if not is_premium(chat):
        rows.append([btn(f"Купить за {ITEMS['premium']['price']} 💰", "item:premium", "success")])
    rows.append([btn("💰 Пополнить баланс", "wallet", "primary")])
    rows.append([btn("⬅️ В меню", "menu", "primary")])
    return InlineKeyboardMarkup(rows)


# ================== ОПЛАТА ЗВЁЗДАМИ ==================
async def send_topup(bot, chat_id: int, key: str):
    pack = TOPUPS[key]
    await bot.send_invoice(
        chat_id=chat_id,
        title="Баланс Рин",
        description=f"Пополнение: {pack['title']}. Монеты тратятся в магазине Рин.",
        payload=key,
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(pack["title"], pack["stars"])],
    )


async def pre_checkout(update: Update, context: ContextTypes.DEFAULT_TYPE):
    payload = update.pre_checkout_query.invoice_payload
    ok = payload in TOPUPS
    await update.pre_checkout_query.answer(ok=ok, error_message=None if ok else "Неизвестный пакет")


async def successful_payment(update: Update, context: ContextTypes.DEFAULT_TYPE):
    payload = update.message.successful_payment.invoice_payload
    if payload not in TOPUPS:
        await update.message.reply_text("Оплата получена, но я не понял, что это. Напиши в поддержку.")
        return
    chat = get_chat(update.effective_chat.id)
    pack = TOPUPS[payload]
    chat["coins"] += pack["coins"]
    log_tx(chat, f"+{pack['coins']} монет за {pack['stars']} ⭐")
    save_state()
    await update.message.reply_text(
        card("✅ Баланс пополнен", [f"+{pack['coins']} монет. Теперь у тебя {coins(chat)}."]),
        parse_mode=ParseMode.HTML, reply_markup=back_menu(),
    )

# ================== КОМАНДЫ ==================
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        card("🦊 Рин", [
            "Здарова. Пиши, если есть что сказать, играй или тыкай кнопки.",
            "",
            "Я запоминаю отдельные слова, которые ты пишешь, и иногда ими пользуюсь.",
            "Личное (телефоны, адреса, пароли) я не запоминаю. /forget — стереть всё.",
        ]),
        parse_mode=ParseMode.HTML, reply_markup=main_menu(),
    )


async def cmd_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(MENU_TEXT, parse_mode=ParseMode.HTML, reply_markup=main_menu())


async def cmd_mood(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    await update.message.reply_text(f"Сейчас я {MOODS[mood_level(chat)]}. Твоя заслуга, кстати.")


async def cmd_anime(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    pool = ANIME_PREMIUM if is_premium(chat) else ANIME_FREE
    await update.message.reply_text(random.choice(pool))


async def cmd_games(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    left = games_left(chat)
    if left is None:
        info = "без лимита"
    else:
        total = FREE_GAMES_DAILY + (10 if boost_active(chat, "games_boost_until") else 0)
        info = f"осталось {left} из {total}"
    await update.message.reply_text(card("🎮 Игры", [info]), parse_mode=ParseMode.HTML, reply_markup=games_menu())


async def cmd_rp(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    if not can_play(chat):
        await update.message.reply_text("Игры на сегодня закончились. В Premium они без лимита.")
        return
    text, markup = start_rp(chat)
    save_state()
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)


async def cmd_stop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    chat["game"] = None
    chat["rp"] = None
    save_state()
    await update.message.reply_text("Ладно, игру бросаем.")


async def cmd_promo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    if not context.args:
        chat["await"] = "promo"
        save_state()
        await update.message.reply_text("Пиши промокод следующим сообщением.")
        return
    result = apply_promo(chat, context.args[0])
    save_state()
    await update.message.reply_text(result)


async def cmd_balance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    await update.message.reply_text(wallet_text(chat), parse_mode=ParseMode.HTML, reply_markup=wallet_menu())


async def cmd_shop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    await update.message.reply_text(shop_text(chat), parse_mode=ParseMode.HTML, reply_markup=shop_menu())


async def cmd_words(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    free, prem = vocab_size()
    status = "открыт" if has_full_vocab(chat) else "закрыт (Premium или покупка)"
    await update.message.reply_text(card("📚 Словарь", [
        f"Базовый: <b>{free}</b> слов",
        f"Расширенный: <b>{prem}</b> слов, {status}",
        f"Из интернета сейчас: {len(WEB_WORDS)} слов",
    ]), parse_mode=ParseMode.HTML)


async def cmd_memory(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    user = get_user(chat, update.effective_user.id)
    await update.message.reply_text(
        f"Я запомнил {len(user['vocab'])} слов о тебе. Содержимое не показываю. /forget стирает всё."
    )


async def cmd_forget(update: Update, context: ContextTypes.DEFAULT_TYPE):
    state.pop(str(update.effective_chat.id), None)
    save_state()
    await update.message.reply_text("Ладно, забыл. Как будто мы не знакомы.")


async def cmd_grant(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    chat = get_chat(update.effective_chat.id)
    chat["premium_until"] = time.time() + PREMIUM_DAYS * DAY
    save_state()
    await update.message.reply_text(f"Premium выдан этому чату на {PREMIUM_DAYS} дней.")


async def cmd_addcoins(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    try:
        n = int(context.args[0])
    except (IndexError, ValueError):
        await update.message.reply_text("Пример: /addcoins 500")
        return
    chat = get_chat(update.effective_chat.id)
    chat["coins"] += n
    log_tx(chat, f"+{n} монет (админ)")
    save_state()
    await update.message.reply_text(f"Начислено {n}. Баланс: {coins(chat)} монет.")


# ================== БЕЗОПАСНОЕ РЕДАКТИРОВАНИЕ ==================
async def safe_edit(query, text: str, markup: InlineKeyboardMarkup):
    try:
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
    except BadRequest as e:
        logging.debug("edit skipped: %s", e)
# ================== КНОПКИ ==================
async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    chat = get_chat(q.message.chat_id)
    user = get_user(chat, q.from_user.id)
    a = q.data or ""

    if a == "menu":
        chat["game"] = None
        chat["rp"] = None
        save_state()
        return await safe_edit(q, MENU_TEXT, main_menu())

    if a == "mood":
        return await safe_edit(q, card("🎭 Настроение", [f"Сейчас я <b>{MOODS[mood_level(chat)]}</b>."]), back_menu())

    if a == "anime":
        if is_premium(chat):
            body = "\n\n".join(f"• {x}" for x in ANIME_PREMIUM)
            return await safe_edit(q, card("📺 Каталог Premium", [esc(body)]), back_menu())
        body = random.choice(ANIME_FREE)
        return await safe_edit(q, card("📺 Рекомендация", [esc(body), "", "Полный каталог — в Premium."]), premium_kb(chat))

    if a == "talk":
        return await safe_edit(q, card("💬 Поболтать", ["Давай. Пиши что угодно, я слушаю."]), back_menu())

    if a == "games":
        left = games_left(chat)
        info = "без лимита" if left is None else f"осталось {left}"
        return await safe_edit(q, card("🎮 Игры", [info]), games_menu())

    if a in ("game:guess", "game:scramble", "game:rps", "game:quiz", "game:def"):
        if not can_play(chat):
            return await safe_edit(q, card("⛔ Лимит", ["Игры на сегодня закончились.", "В Premium они без лимита."]), premium_kb(chat))
        if a == "game:guess":
            text = start_guess(chat)
            save_state()
            return await safe_edit(q, text, stop_menu())
        if a == "game:scramble":
            text = start_scramble(chat)
            save_state()
            return await safe_edit(q, text, stop_menu())
        if a == "game:rps":
            save_state()
            return await safe_edit(q, card("✂️ Камень-ножницы", ["Выбирай:"]), kb(
                [btn("🪨 Камень", "rps:rock"), btn("✂️ Ножницы", "rps:scissors"), btn("📄 Бумага", "rps:paper")],
                [btn("⬅️ В игры", "games", "primary")],
            ))
        if a == "game:quiz":
            idx = random.randrange(len(QUIZ))
            chat["game"] = {"type": "quiz", "q": idx}
            save_state()
            question, options, _ = QUIZ[idx]
            rows = [[btn(o, f"qa:{i}")] for i, o in enumerate(options)]
            rows.append([btn("⬅️ В игры", "games", "primary")])
            return await safe_edit(q, card("❓ Викторина", [esc(question)]), InlineKeyboardMarkup(rows))
        if a == "game:def":
            text, markup = start_definition(chat)
            save_state()
            return await safe_edit(q, text, markup)

    if a.startswith("rps:"):
        choice = a.split(":", 1)[1]
        if choice in RPS_NAMES:
            text, xp = rps_play(choice)
            add_xp(chat, xp)
            save_state()
            return await safe_edit(q, card("✂️ Камень-ножницы", [text]), game_back())
        return

    if a.startswith("qa:"):
        g = chat.get("game")
        if not g or g.get("type") != "quiz":
            return await safe_edit(q, "Викторина уже закончилась.", games_menu())
        _, options, correct = QUIZ[g["q"]]
        chosen = int(a.split(":", 1)[1])
        chat["game"] = None
        if chosen == correct:
            add_xp(chat, 10)
            text = f"✅ Правильно: <b>{esc(options[correct])}</b>. +10 XP."
        else:
            text = f"❌ Мимо. Правильный ответ: <b>{esc(options[correct])}</b>."
        save_state()
        return await safe_edit(q, card("❓ Викторина", [text]), game_back())

    if a.startswith("da:"):
        g = chat.get("game")
        if not g or g.get("type") != "def":
            return await safe_edit(q, "Игра уже закончилась.", games_menu())
        chosen = int(a.split(":", 1)[1])
        opts, correct = g["opts"], g["correct"]
        chat["game"] = None
        if chosen == correct:
            add_xp(chat, 8)
            text = f"✅ Верно: <b>{esc(opts[correct])}</b>. +8 XP."
        else:
            text = f"❌ Мимо. Это было <b>{esc(opts[correct])}</b>."
        save_state()
        return await safe_edit(q, card("📚 Определение", [text]), game_back())

    if a == "gstop":
        chat["game"] = None
        save_state()
        return await safe_edit(q, "Игру бросаем.", games_menu())

    if a == "rp:new":
        if not can_play(chat):
            return await safe_edit(q, card("⛔ Лимит", ["Игры на сегодня закончились."]), premium_kb(chat))
        text, markup = start_rp(chat)
        save_state()
        return await safe_edit(q, text, markup)

    if a == "rp:exit":
        chat["rp"] = None
        save_state()
        return await safe_edit(q, "Ладно, сцену бросаем.", games_menu())

    if a.startswith("rp:go:"):
        if not chat.get("rp"):
            return await safe_edit(q, "Сцена уже закончилась. /rp — начать новую.", games_menu())
        text, markup = rp_step(chat, a.split(":", 2)[2])
        save_state()
        return await safe_edit(q, text, markup)

    if a == "profile":
        return await safe_edit(q, profile_text(chat, user), back_menu())

    if a == "daily":
        left = BONUS_COOLDOWN - (time.time() - chat["last_bonus"])
        if left > 0:
            hours = int(left // 3600) + 1
            text = card("🎁 Бонус", [f"Уже получен. Жди примерно {hours} ч."])
        else:
            reward = 2 if is_premium(chat) else 1
            chat["likes"] += reward
            add_xp(chat, 3)
            chat["last_bonus"] = time.time()
            if chat["rude"] > 0:
                chat["rude"] -= 1
            text = card("🎁 Бонус", [f"+{reward} к симпатии, +3 XP. Не привыкай."])
        save_state()
        return await safe_edit(q, text, back_menu())

    if a == "premium":
        return await safe_edit(q, premium_text(chat), premium_kb(chat))

    if a == "shop":
        return await safe_edit(q, shop_text(chat), shop_menu())

    if a == "wallet":
        return await safe_edit(q, wallet_text(chat), wallet_menu())

    if a in TOPUPS:
        await send_topup(context.bot, q.message.chat_id, a)
        return

    if a.startswith("item:"):
        key = a.split(":", 1)[1]
        if key not in ITEMS:
            return
        if ITEMS[key]["kind"] == "title":
            chat["await"] = "title_buy"
            save_state()
            return await safe_edit(
                q,
                card("🏷 Титул", [
                    "Напиши титул одним сообщением, до 20 символов.",
                    f"Стоит {ITEMS['title']['price']} монет.",
                ]),
                back_menu(),
            )
        result = buy_item(chat, key)
        return await safe_edit(q, card("🛒 Покупка", [esc(result), "", f"Баланс: {coins(chat)} монет."]), shop_menu())

    if a == "promo":
        chat["await"] = "promo"
        save_state()
        return await safe_edit(q, card("🎟 Промокод", ["Пиши код следующим сообщением."]), back_menu())

    if a == "forget":
        state.pop(str(q.message.chat_id), None)
        save_state()
        return await safe_edit(q, card("🗑 Готово", ["Всё стёрто. Знакомимся заново."]), back_menu())

    await safe_edit(q, MENU_TEXT, main_menu())


# ================== ОБЫЧНЫЕ СООБЩЕНИЯ ==================
async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text or not update.effective_user:
        return

    chat_id = update.effective_chat.id
    chat = get_chat(chat_id)
    user = get_user(chat, update.effective_user.id)
    text = update.message.text

    if chat.get("await") == "promo":
        chat["await"] = None
        result = apply_promo(chat, text)
        save_state()
        await update.message.reply_text(result, reply_markup=back_menu())
        return

    if chat.get("await") == "title_buy":
        chat["await"] = None
        title = text.strip()[:20]
        price = ITEMS["title"]["price"]
        if coins(chat) < price:
            save_state()
            await update.message.reply_text(
                f"Не хватает монет: нужно {price}, у тебя {coins(chat)}.", reply_markup=back_menu()
            )
            return
        chat["coins"] -= price
        chat["title"] = title
        log_tx(chat, f"-{price} монет: титул «{title}»")
        save_state()
        await update.message.reply_text(
            card("🏷 Титул получен", [f"Теперь в профиле: <b>{esc(title)}</b>"]),
            parse_mode=ParseMode.HTML, reply_markup=back_menu(),
        )
        return

    if chat.get("game"):
        game_reply = game_turn(chat, text)
        if game_reply:
            save_state()
            await update.message.reply_text(game_reply, reply_markup=game_back())
            return

    update_state(chat, user, text)
    reply = make_reply(chat, user, text)
    save_state()

    await context.bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
    await asyncio.sleep(min(0.5 + len(reply) * 0.01, 2.5))
    await update.message.reply_text(reply)


# ================== ЗАПУСК ==================
def main():
    if not TOKEN:
        raise SystemExit("Не задан BOT_TOKEN")

    load_web_words()
    start_keep_alive()

    app = Application.builder().token(TOKEN).post_init(on_startup).build()

    commands = {
        "start": cmd_start, "menu": cmd_menu, "mood": cmd_mood, "anime": cmd_anime,
        "games": cmd_games, "rp": cmd_rp, "stop": cmd_stop, "promo": cmd_promo,
        "balance": cmd_balance, "shop": cmd_shop, "words": cmd_words,
        "memory": cmd_memory, "forget": cmd_forget, "grant": cmd_grant,
        "addcoins": cmd_addcoins,
    }
    for name, handler in commands.items():
        app.add_handler(CommandHandler(name, handler))

    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(PreCheckoutQueryHandler(pre_checkout))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))

    logging.info("Рин в сети")
    app.run_polling()


if __name__ == "__main__":
    main()
