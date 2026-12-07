from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    name: str
    entity: str
    regime: str
    biz: str
    iin: str
    phone: str
    simpRate: float = 4.0


class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=6, max_length=200)
    entity: Literal["ip", "too"] | str = "ip"


class LoginIn(BaseModel):
    email: str
    password: str


class AuthOut(BaseModel):
    token: str
    user: UserOut


class ProfileIn(BaseModel):
    name: str | None = None
    entity: str | None = None
    regime: str | None = None
    biz: str | None = None
    iin: str | None = None
    phone: str | None = None
    simpRate: float | None = Field(default=None, ge=2, le=6)


class PasswordIn(BaseModel):
    current: str
    new: str = Field(min_length=6, max_length=200)


class DataIO(BaseModel):
    data: dict[str, Any]


class ChatMessage(BaseModel):
    role: Literal["user", "ai"]
    text: str = Field(max_length=4000)


class ChatIn(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)
