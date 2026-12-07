"""SalykSana Telegram bot: regime comparison, deadlines, threshold alerts and AI answers.

Run:  python -m app.bot   (needs TELEGRAM_BOT_TOKEN in .env; uses the same database as the API)
"""

import asyncio
import html
import logging
import re
from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from sqlalchemy import select
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup, Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import Forbidden, TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

import app.models  # noqa: F401  (registers tables)
from app.bot.texts import BTN, ENTITY, REGIME, t
from app.core.config import settings
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.models.telegram import TelegramChat, TelegramLinkCode, TelegramNotice
from app.models.user import User, UserData
from app.services import ai, tax

log = logging.getLogger("salyksana.bot")
TZ = ZoneInfo("Asia/Almaty")
ANON = SimpleNamespace(entity="ip", regime="simp", simp_rate=4)  # context for AI answers without a linked account


def today() -> date:
    return datetime.now(TZ).date()


# ── storage helpers ─────────────────────────────────────────────────────────────

def get_chat(db, update: Update) -> TelegramChat:
    """The chat's row, created on first contact; language guessed from the Telegram client."""
    chat = db.get(TelegramChat, update.effective_chat.id)
    if chat is None:
        code = (update.effective_user.language_code or "") if update.effective_user else ""
        chat = TelegramChat(chat_id=update.effective_chat.id, lang="kk" if code.startswith("kk") else "ru",
                            first_name=(update.effective_user.first_name or "") if update.effective_user else "")
        db.add(chat)
        db.commit()
    return chat


def user_data(db, user_id: int) -> dict:
    row = db.get(UserData, user_id)
    return (row.data if row else None) or {}


def menu(lang: str) -> ReplyKeyboardMarkup:
    b = lambda k: KeyboardButton(BTN[k][lang])  # noqa: E731
    return ReplyKeyboardMarkup([[b("calc"), b("deadlines")], [b("limit"), b("ask")], [b("account"), b("lang")]], resize_keyboard=True)


def site_button(lang: str) -> InlineKeyboardMarkup | None:
    url = settings.WEB_APP_URL
    # Telegram rejects localhost links in buttons; show the button only for a public address.
    if not url.startswith("https://"):
        return None
    return InlineKeyboardMarkup([[InlineKeyboardButton(t("open_site", lang), url=url)]])


async def reply(update: Update, text: str, lang: str, **kw) -> None:
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, disable_web_page_preview=True,
                                              reply_markup=kw.pop("markup", menu(lang)), **kw)


# ── formatting ──────────────────────────────────────────────────────────────────

def days_label(n: int, lang: str) -> str:
    return t("today", lang) if n == 0 else t("tomorrow", lang) if n == 1 else t("in_days", lang, n=n)


def deadline_line(d: tax.Deadline, lang: str, now: date) -> str:
    n = (d.day - now).days
    amount = tax.fmt(d.amount) if d.amount is not None else (t("report", lang) if d.kind == "report" else t("by_decl", lang))
    icon = "📝" if d.kind == "report" else "💳"
    return f"{icon} <b>{tax.ddmm(d.day, lang)}</b> ({days_label(n, lang)}) — {html.escape(d.title[lang])}\n    {html.escape(d.sub[lang])} · {amount}"


def limit_text(user, data: dict, lang: str) -> str:
    li = tax.limit_info(user, data.get("entries", []), today())
    over = li["projection"] > li["limit"]
    advice = t("advice_over_simp" if li["simp"] else "advice_over_vat", lang) if over else t("advice_ok", lang)
    return t("limit", lang, title=t("limit_title_simp" if li["simp"] else "limit_title_vat", lang),
             income=tax.fmt(li["income"]), pct=f"{li['pct']:.1f}".replace(".", ","), limit=tax.fmt_m(li["limit"]),
             left=tax.fmt(max(li["limit"] - li["income"], 0)), proj=tax.fmt_m(li["projection"]), advice=advice)


NUM = re.compile(r"(\d+(?:[.,]\d+)?)\s*(млн|mln|m|тыс|мың|k|к)?", re.IGNORECASE)


def parse_calc(text: str) -> tuple[float, float] | None:
    """'1,5 млн 40' -> (1_500_000, 0.4); '1 500 000' -> (1_500_000, 0.3)."""
    s = re.sub(r"(?<=\d)[  ](?=\d{3}\b)", "", text.lower())
    nums = []
    for m in NUM.finditer(s):
        v = float(m.group(1).replace(",", "."))
        unit = (m.group(2) or "").lower()
        v *= 1e6 if unit in ("млн", "mln", "m") else 1e3 if unit in ("тыс", "мың", "k", "к") else 1
        nums.append(v)
    if not nums or nums[0] < 1000:
        return None
    share = nums[1] / 100 if len(nums) > 1 and nums[1] <= 95 else 0.3
    return nums[0], share


def calc_text(month: float, share: float, lang: str) -> str:
    rows = tax.compare(month * 12, share)
    ok = [r for r in rows if not r["why"]]
    best = next((r for r in rows if r["best"]), None)
    worst = max((r["total"] for r in ok), default=0)
    lines = [t("calc_head", lang, month=tax.fmt_m(month), year=tax.fmt_m(month * 12), exp=round(share * 100))]
    for r in sorted(rows, key=lambda r: (bool(r["why"]), r["total"])):
        mark = "✅" if r["best"] else "▫️" if not r["why"] else "🚫"
        line = f"{mark} {r['name'][lang]}: <b>{tax.fmt(r['total'])}</b>"
        if r["why"]:
            line += f" — {r['why'][lang]}"
        elif r.get("vat"):
            line += f" ({t('calc_vat', lang)})"
        lines.append(line)
    if best:
        saving = t("calc_saving", lang, sum=tax.fmt(worst - best["total"])) if worst - best["total"] > 0 else ""
        lines += ["", t("calc_best", lang, name=best["name"][lang], saving=saving)]
    lines += ["", t("calc_foot", lang)]
    return "\n".join(lines)


# ── handlers ────────────────────────────────────────────────────────────────────

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as db:
        chat = get_chat(db, update)
        lang = chat.lang
        name = html.escape(update.effective_user.first_name or "") if update.effective_user else ""
        await reply(update, t("welcome", lang, name=name), lang)
        code = context.args[0] if context.args else None
        if not code:
            return
        link = db.get(TelegramLinkCode, code)
        expires = link.expires_at if link else None
        if expires is not None and expires.tzinfo is None:  # SQLite returns naive UTC datetimes
            expires = expires.replace(tzinfo=timezone.utc)
        if not link or expires < datetime.now(timezone.utc):
            await reply(update, t("link_bad", lang), lang)
            return
        user = db.get(User, link.user_id)
        # One account ↔ one chat: free the account from any previous chat.
        for other in db.scalars(select(TelegramChat).where(TelegramChat.user_id == user.id, TelegramChat.chat_id != chat.chat_id)):
            other.user_id = None
        chat.user_id = user.id
        db.delete(link)
        db.commit()
        await reply(update, t("linked", lang, name=html.escape(user.name), hour=settings.REMINDER_HOUR), lang)
    await deadlines(update, context)


async def deadlines(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as db:
        chat = get_chat(db, update)
        lang = chat.lang
        user = db.get(User, chat.user_id) if chat.user_id else None
        if not user:
            await reply(update, t("need_link", lang), lang, markup=site_button(lang) or menu(lang))
            return
        data = user_data(db, user.id)
        done = data.get("done", {})
        items = [d for d in tax.deadlines(user, data.get("entries", []), today(), ahead_days=120) if not done.get(d.id)][:6]
    text = t("deadlines_head", lang) + "\n\n" + ("\n\n".join(deadline_line(d, lang, today()) for d in items) if items else t("no_deadlines", lang))
    await reply(update, text, lang)


async def limit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as db:
        chat = get_chat(db, update)
        lang = chat.lang
        user = db.get(User, chat.user_id) if chat.user_id else None
        if not user:
            await reply(update, t("need_link", lang), lang, markup=site_button(lang) or menu(lang))
            return
        text = limit_text(user, user_data(db, user.id), lang)
    await reply(update, text, lang)


async def calc(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as db:
        lang = get_chat(db, update).lang
    parsed = parse_calc(" ".join(context.args)) if context.args else None
    if not parsed:
        context.user_data["await"] = "calc"
        await reply(update, t("calc_prompt", lang), lang)
        return
    await reply(update, calc_text(*parsed, lang), lang)


async def ask_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as db:
        lang = get_chat(db, update).lang
    if context.args:
        await answer_ai(update, context, " ".join(context.args), lang)
        return
    context.user_data["await"] = "ask"
    await reply(update, t("ask_prompt", lang), lang)


async def account(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as db:
        chat = get_chat(db, update)
        lang = chat.lang
        user = db.get(User, chat.user_id) if chat.user_id else None
        if not user:
            await reply(update, t("need_link", lang), lang, markup=site_button(lang) or menu(lang))
            return
        text = t("account_on", lang, name=html.escape(user.name), entity=ENTITY[user.entity][lang],
                 regime=REGIME[user.regime][lang].format(rate=f"{tax.simp_rate(user):g}"), hour=settings.REMINDER_HOUR)
    await reply(update, text, lang)


async def unlink(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as db:
        chat = get_chat(db, update)
        chat.user_id = None
        db.commit()
        lang = chat.lang
    await reply(update, t("unlinked", lang), lang)


async def lang_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as db:
        chat = get_chat(db, update)
        chat.lang = "kk" if chat.lang == "ru" else "ru"
        db.commit()
        lang = chat.lang
    await reply(update, t("lang_set", lang), lang)


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as db:
        lang = get_chat(db, update).lang
    await reply(update, t("help", lang), lang)


async def answer_ai(update: Update, context: ContextTypes.DEFAULT_TYPE, question: str, lang: str) -> None:
    with SessionLocal() as db:
        chat = get_chat(db, update)
        user = db.get(User, chat.user_id) if chat.user_id else None
        ctx_user = SimpleNamespace(entity=user.entity, regime=user.regime, simp_rate=user.simp_rate) if user else ANON
    await update.effective_chat.send_action(ChatAction.TYPING)
    try:
        text = await asyncio.to_thread(ai.answer, ctx_user, [{"role": "user", "text": question[:2000]}])
    except ai.AIError:
        await reply(update, t("ai_down", lang), lang)
        return
    # AI text is plain/markdown: send without HTML parsing so stray symbols can't break the message.
    await update.effective_message.reply_text(text.replace("**", ""), reply_markup=menu(lang), disable_web_page_preview=True)


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (update.effective_message.text or "").strip()
    with SessionLocal() as db:
        lang = get_chat(db, update).lang
    # menu buttons (either language)
    for key, fn in (("deadlines", deadlines), ("limit", limit), ("calc", calc), ("account", account), ("lang", lang_cmd)):
        if text in BTN[key].values():
            context.args = []
            await fn(update, context)
            return
    if text in BTN["ask"].values():
        context.user_data["await"] = "ask"
        await reply(update, t("ask_prompt", lang), lang)
        return
    waiting = context.user_data.pop("await", None)
    parsed = parse_calc(text)
    if waiting == "calc" or (waiting is None and parsed and re.fullmatch(r"[\d\s.,]+(млн|тыс|мың|k|к|m)?[\s\d%]*", text.lower())):
        if parsed:
            await reply(update, calc_text(*parsed, lang), lang)
        else:
            context.user_data["await"] = "calc"
            await reply(update, t("calc_bad", lang), lang)
        return
    await answer_ai(update, context, text, lang)


# ── reminders ───────────────────────────────────────────────────────────────────

def _bucket(n: int, prefs: dict) -> str | None:
    """Which reminder a deadline n days away gets today, following the profile settings."""
    if n == 0:
        return "0"
    if n == 1 and prefs.get("d1", False):
        return "1"
    if 2 <= n <= 3 and prefs.get("d3", True):
        return "3"
    return None


def collect_notices(db, chat: TelegramChat, now: date) -> list[tuple[str, str]]:
    """(key, html) pairs due for this linked chat that were not sent yet."""
    user = db.get(User, chat.user_id)
    if not user:
        return []
    data = user_data(db, user.id)
    entries, done, prefs = data.get("entries", []), data.get("done", {}), data.get("prefs", {}) or {}
    lang, out = chat.lang, []
    for d in tax.deadlines(user, entries, now, ahead_days=3):
        b = _bucket((d.day - now).days, prefs)
        if b and not done.get(d.id):
            out.append((f"dl:{d.id}:{b}", t("remind_head", lang) + "\n\n" + deadline_line(d, lang, now)))
    li = tax.limit_info(user, entries, now)
    reached = [s for s in tax.THRESHOLD_STEPS if li["pct"] >= s]
    if reached:
        step = reached[-1]
        title = t("limit_title_simp" if li["simp"] else "limit_title_vat", lang)
        out.append((f"limit:{now.year}:{user.regime}:{step}", t("threshold", lang, title=title, step=step, income=tax.fmt(li["income"]),
                    limit=tax.fmt_m(li["limit"]), advice=t("threshold_simp" if li["simp"] else "threshold_vat", lang))))
    sent = set(db.scalars(select(TelegramNotice.key).where(TelegramNotice.chat_id == chat.chat_id)))
    return [(k, h) for k, h in out if k not in sent]


async def send_reminders(context: ContextTypes.DEFAULT_TYPE) -> None:
    now = today()
    with SessionLocal() as db:
        chats = list(db.scalars(select(TelegramChat).where(TelegramChat.user_id.is_not(None))))
        total = 0
        for chat in chats:
            for key, text in collect_notices(db, chat, now):
                try:
                    await context.bot.send_message(chat.chat_id, text, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
                except Forbidden:  # user blocked the bot
                    chat.user_id = None
                    break
                except TelegramError as e:
                    log.warning("send to %s failed: %s", chat.chat_id, e)
                    continue
                db.add(TelegramNotice(chat_id=chat.chat_id, key=key))
                total += 1
            db.commit()
    log.info("reminders sent: %s", total)


# ── app ─────────────────────────────────────────────────────────────────────────

async def post_init(application: Application) -> None:
    from telegram import BotCommand
    await application.bot.set_my_commands([
        BotCommand("calc", "Сравнить налоговые режимы / Режимдерді салыстыру"),
        BotCommand("deadlines", "Ближайшие сроки / Жақын мерзімдер"),
        BotCommand("limit", "Порог НДС, лимит упрощёнки / Шектер"),
        BotCommand("ask", "Вопрос AI / AI-ға сұрақ"),
        BotCommand("lang", "Русский ↔ Қазақша"),
        BotCommand("help", "Помощь / Көмек"),
    ])


def build() -> Application:
    if not settings.TELEGRAM_BOT_TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set in .env")
    Base.metadata.create_all(bind=engine)
    application = Application.builder().token(settings.TELEGRAM_BOT_TOKEN).post_init(post_init).build()
    for name, fn in (("start", start), ("deadlines", deadlines), ("limit", limit), ("calc", calc), ("ask", ask_cmd),
                     ("account", account), ("unlink", unlink), ("stop", unlink), ("lang", lang_cmd), ("help", help_cmd)):
        application.add_handler(CommandHandler(name, fn))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    jq = application.job_queue
    jq.run_daily(send_reminders, time=time(hour=settings.REMINDER_HOUR, tzinfo=TZ), name="daily-reminders")
    # Catch up after a restart: anything due today and not yet sent goes out a few seconds after start.
    jq.run_once(send_reminders, when=timedelta(seconds=5), name="startup-reminders")
    return application


def main() -> None:
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # don't log request URLs: they contain the token
    build().run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
