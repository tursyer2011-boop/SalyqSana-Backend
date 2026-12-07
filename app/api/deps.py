from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.user import AuthToken, User


def get_current_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Кіру қажет")
    tok = db.get(AuthToken, authorization.removeprefix("Bearer ").strip())
    user = db.get(User, tok.user_id) if tok else None
    if not user:
        raise HTTPException(401, "Сессия аяқталды, қайта кіріңіз")
    return user
