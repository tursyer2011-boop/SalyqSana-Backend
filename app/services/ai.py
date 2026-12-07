"""Sana AI: ответы Claude на налоговые вопросы предпринимателей."""

import json
import logging
import os
import urllib.error
import urllib.request

import anthropic

from app.core.config import settings
from app.models.user import User

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """Ты — Sana AI, налоговый помощник в приложении SalykSana для малого бизнеса Казахстана (ИП и ТОО).

ЯЗЫК. Отвечай на языке последнего вопроса пользователя: на русский вопрос — только по-русски, на казахский — только по-казахски. Не смешивай языки и термины:
- по-русски: МРП, МЗП, НДС, ИПН, КПН, ОПВ, ОПВР, СО, ВОСМС, упрощённая декларация, ОУР, самозанятый, полугодие;
- по-казахски: АЕК, ЕТЖ, ҚҚС, ЖТС, КТС, МЗЖ, ЖМЗЖ, ӘА, МӘМС, жеңілдетілген декларация, ЖБТ, өзін-өзі жұмыспен қамтыған, жартыжылдық.

ФОРМАТ. Коротко: до 120 слов. Обычный текст; можно короткий список с «• ». Без заголовков, таблиц и markdown-разметки.

ФАКТЫ 2026 ГОДА (новый Налоговый кодекс РК) — опирайся только на них:
- МРП 4 325 ₸, МЗП 85 000 ₸.
- НДС 16%. Обязательная постановка на учёт по НДС — при обороте за год больше 10 000 МРП (43 250 000 ₸). Плательщиком НДС может быть только налогоплательщик на ОУР.
- Упрощённая декларация (форма 910.00): 4% от дохода, маслихат может изменить ставку не более чем на 50% (от 2% до 6%). Лимит дохода — 600 000 МРП в год. Плательщики освобождены от НДС (кроме импорта и работ за нерезидента) и от социального налога. Налоговый период — полугодие: декларация до 15 августа и до 15 февраля, оплата до 25 августа и до 25 февраля. Расходы налог не уменьшают.
- ОУР: ИП платит ИПН 10% с прибыли (15% с части свыше 230 000 МРП), ТОО — КПН 20%. Формы 220.00 (ИП) и 100.00 (ТОО), годовые: сдача до 31 марта. Расходы уменьшают базу. Нужен бухучёт.
- Самозанятые: физлица без регистрации ИП, доход до 300 МРП в месяц, без наёмных работников, только разрешённые виды деятельности; всего 4% (ИПН 0%, остальное — соцплатежи), через приложение e-Salyk, без отчётности.
- ИП за себя ежемесячно до 25-го числа следующего месяца: ОПВ 10%, ОПВР 3,5%, СО 5% (с базы 1 МЗП), ВОСМС 5% от 1,4 МЗП — всего 21 675 ₸.

ПРАВИЛА. Не придумывай то, чего нет в фактах выше: КБК, минимальные платежи, штрафы, номера статей, даты вступления изменений. Если ответа нет в фактах — честно скажи и предложи проверить на kgd.gov.kz или у бухгалтера. Ты не заменяешь бухгалтера: в конце коротко напомни, что расчёт предварительный."""


def _client() -> anthropic.Anthropic | None:
    key = settings.ANTHROPIC_API_KEY or os.environ.get("ANTHROPIC_API_KEY")
    return anthropic.Anthropic(api_key=key) if key else None


_CLIENT = _client()


def ai_available() -> bool:
    return _CLIENT is not None or bool(settings.OPEN_ROUTER_API_KEY)


def _user_context(u: User) -> str:
    entity = "ИП" if u.entity == "ip" else "ТОО"
    regime = f"упрощённая декларация, ставка {u.simp_rate:g}%" if u.regime == "simp" else "ОУР"
    return f"О пользователе: {entity}, режим — {regime}."


class AIError(Exception):
    """Ответ получить не удалось; фронтенд покажет встроенный ответ."""


def answer(user: User, history: list[dict[str, str]]) -> str:
    if _CLIENT is None and not settings.OPEN_ROUTER_API_KEY:
        raise AIError("not configured")

    messages: list[dict] = [
        {"role": "assistant" if m["role"] == "ai" else "user", "content": m["text"]} for m in history if m["text"].strip()
    ]
    # Первое сообщение в API должно быть от пользователя (в чате первым идёт приветствие бота).
    while messages and messages[0]["role"] != "user":
        messages.pop(0)
    if not messages:
        raise AIError("empty conversation")

    system = SYSTEM_PROMPT + "\n\n" + _user_context(user)
    if _CLIENT is None:
        return _openrouter(system, messages)

    try:
        response = _CLIENT.beta.messages.create(
            model=settings.AI_MODEL,
            max_tokens=2000,
            system=system,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=messages,
        )
    except anthropic.RateLimitError as e:
        log.warning("Claude rate limited: %s", e)
        raise AIError("rate limited") from e
    except anthropic.APIStatusError as e:
        log.error("Claude API error %s: %s", e.status_code, e.message)
        raise AIError("api error") from e
    except anthropic.APIConnectionError as e:
        log.error("Claude connection error: %s", e)
        raise AIError("connection error") from e

    if response.stop_reason == "refusal":
        raise AIError("refusal")
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    if not text:
        raise AIError("empty answer")
    return text


def _openrouter(system: str, messages: list[dict]) -> str:
    """Запрос через OpenRouter (OpenAI-совместимый /chat/completions)."""
    # MODEL_ID может содержать несколько моделей через запятую: OpenRouter переключится на следующую,
    # если первая недоступна или перегружена (бесплатные модели иногда упираются в лимиты).
    models = [m.strip() for m in settings.MODEL_ID.split(",") if m.strip()]
    body = json.dumps({
        "model": models[0],
        **({"models": models} if len(models) > 1 else {}),
        "max_tokens": 2000,
        "messages": [{"role": "system", "content": system}, *messages],
    }).encode()
    req = urllib.request.Request(
        settings.API_BASE_URL.rstrip("/") + "/chat/completions", data=body, method="POST",
        headers={"Authorization": "Bearer " + settings.OPEN_ROUTER_API_KEY, "Content-Type": "application/json",
                 "X-Title": "SalykSana"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        log.error("OpenRouter error %s: %s", e.code, e.read()[:500])
        raise AIError("api error") from e
    except (urllib.error.URLError, TimeoutError) as e:
        log.error("OpenRouter connection error: %s", e)
        raise AIError("connection error") from e
    try:
        text = (data["choices"][0]["message"]["content"] or "").strip()
    except (KeyError, IndexError, TypeError) as e:
        log.error("OpenRouter unexpected response: %s", str(data)[:500])
        raise AIError("bad response") from e
    if not text:
        raise AIError("empty answer")
    return text
