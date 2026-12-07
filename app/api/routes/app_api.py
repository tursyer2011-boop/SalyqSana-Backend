"""Эндпоинты, которые использует фронтенд (Team-B-Frontend, src/store.js)."""

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.security import hash_password, new_token, verify_password
from app.db.session import get_db
from app.models.user import AuthToken, User, UserData
from app.schemas.user import AuthOut, ChatIn, DataIO, LoginIn, PasswordIn, ProfileIn, RegisterIn, UserOut
from app.services import ai

router = APIRouter()


def _user_out(u: User) -> UserOut:
    return UserOut(id=str(u.id), email=u.email, name=u.name, entity=u.entity, regime=u.regime,
                   biz=u.biz, iin=u.iin, phone=u.phone, simpRate=u.simp_rate)


def _issue(db: Session, u: User) -> AuthOut:
    tok = AuthToken(token=new_token(), user_id=u.id)
    db.add(tok)
    db.commit()
    return AuthOut(token=tok.token, user=_user_out(u))


@router.post("/auth/register", response_model=AuthOut, tags=["auth"])
def register(body: RegisterIn, db: Session = Depends(get_db)) -> AuthOut:
    email = body.email.strip().lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "Бұл пошта бұрын тіркелген. «Кіру» бетін пайдаланыңыз")
    u = User(email=email, password_hash=hash_password(body.password), name=body.name.strip(), entity=body.entity)
    db.add(u)
    db.flush()
    db.add(UserData(user_id=u.id, data={}))
    return _issue(db, u)


@router.post("/auth/login", response_model=AuthOut, tags=["auth"])
def login(body: LoginIn, db: Session = Depends(get_db)) -> AuthOut:
    u = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    if not u:
        raise HTTPException(404, "Мұндай аккаунт табылмады. Алдымен тіркеліңіз")
    if not verify_password(body.password, u.password_hash):
        raise HTTPException(400, "Құпиясөз қате")
    return _issue(db, u)


@router.post("/auth/logout", status_code=204, tags=["auth"])
def logout(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> None:
    if authorization and authorization.startswith("Bearer "):
        db.execute(delete(AuthToken).where(AuthToken.token == authorization.removeprefix("Bearer ").strip()))
        db.commit()


@router.get("/me", response_model=UserOut, tags=["profile"])
def me(user: User = Depends(get_current_user)) -> UserOut:
    return _user_out(user)


@router.put("/me", tags=["profile"])
def update_me(body: ProfileIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    u = db.get(User, user.id)
    fields = body.model_dump(exclude_none=True)
    if "simpRate" in fields:
        u.simp_rate = fields.pop("simpRate")
    for field, value in fields.items():
        setattr(u, field, value.strip() if isinstance(value, str) else value)
    db.commit()
    return {"user": _user_out(u)}


@router.put("/me/password", status_code=204, tags=["profile"])
def change_password(body: PasswordIn, user: User = Depends(get_current_user), db: Session = Depends(get_db),
                    authorization: str | None = Header(default=None)) -> None:
    u = db.get(User, user.id)
    if not verify_password(body.current, u.password_hash):
        raise HTTPException(400, "Ағымдағы құпиясөз қате")
    u.password_hash = hash_password(body.new)
    # Остальные сессии пользователя закрываются, текущая остаётся.
    current = (authorization or "").removeprefix("Bearer ").strip()
    db.execute(delete(AuthToken).where(AuthToken.user_id == u.id, AuthToken.token != current))
    db.commit()


@router.get("/data", response_model=DataIO, tags=["data"])
def get_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> DataIO:
    row = db.get(UserData, user.id)
    return DataIO(data=row.data if row else {})


@router.put("/data", status_code=204, tags=["data"])
def put_data(body: DataIO, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> None:
    row = db.get(UserData, user.id)
    if row:
        row.data = body.data
    else:
        db.add(UserData(user_id=user.id, data=body.data))
    db.commit()


@router.get("/ai/status", tags=["ai"])
def ai_status() -> dict:
    return {"available": ai.ai_available()}


@router.post("/ai/chat", tags=["ai"])
def ai_chat(body: ChatIn, user: User = Depends(get_current_user)) -> dict:
    try:
        text = ai.answer(user, [m.model_dump() for m in body.messages[-12:]])
    except ai.AIError as e:
        # Фронтенд при ошибке переключается на встроенные ответы.
        raise HTTPException(503, "Sana AI қазір қолжетімсіз") from e
    return {"text": text}
