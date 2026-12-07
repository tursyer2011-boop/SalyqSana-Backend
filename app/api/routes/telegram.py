"""Linking a SalykSana account to the Telegram bot from the web profile."""

import json
import logging
import secrets
import urllib.request
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import settings
from app.db.session import get_db
from app.models.telegram import TelegramChat, TelegramLinkCode
from app.models.user import User

router = APIRouter(prefix="/telegram", tags=["telegram"])
log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def bot_username() -> str | None:
    """The bot's @username from Telegram (cached); None when no token is set or Telegram is unreachable."""
    if not settings.TELEGRAM_BOT_TOKEN:
        return None
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/getMe", timeout=10) as r:
            return json.load(r)["result"]["username"]
    except Exception as e:  # noqa: BLE001 — any failure just means "not available"
        log.warning("Telegram getMe failed: %s", type(e).__name__)
        bot_username.cache_clear()
        return None


@router.get("/status")
def status(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    name = bot_username()
    chat = db.scalar(select(TelegramChat).where(TelegramChat.user_id == user.id))
    return {"available": bool(name), "bot": name, "connected": chat is not None,
            "name": chat.first_name if chat else None}


@router.post("/link")
def link(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    name = bot_username()
    if not name:
        raise HTTPException(503, "Telegram-бот әлі қосылмаған")
    db.execute(delete(TelegramLinkCode).where(TelegramLinkCode.user_id == user.id))
    code = secrets.token_urlsafe(18)
    db.add(TelegramLinkCode(code=code, user_id=user.id, expires_at=datetime.now(timezone.utc) + timedelta(minutes=15)))
    db.commit()
    return {"url": f"https://t.me/{name}?start={code}", "bot": name}


@router.delete("", status_code=204)
def unlink(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> None:
    chat = db.scalar(select(TelegramChat).where(TelegramChat.user_id == user.id))
    if chat:
        chat.user_id = None
        db.commit()
