# Импортируйте здесь все модели, чтобы Base.metadata их видел:
from app.models.telegram import TelegramChat, TelegramLinkCode, TelegramNotice  # noqa: F401
from app.models.user import AuthToken, User, UserData  # noqa: F401
