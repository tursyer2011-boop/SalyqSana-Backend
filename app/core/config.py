from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    APP_NAME: str = "Salyq Sana API"
    DEBUG: bool = False
    API_PREFIX: str = "/api/v1"
    CORS_ORIGINS: list[str] = ["http://localhost:3000", "http://localhost:5173"]
    DATABASE_URL: str = "sqlite:///./salyq_sana.db"

    # Sana AI (Claude). Без ключа чат отвечает 503, и фронтенд использует встроенные ответы.
    ANTHROPIC_API_KEY: str = ""
    AI_MODEL: str = "claude-opus-5-5"

    # Альтернатива: OpenRouter (OpenAI-совместимый API). Используется, если ключ Anthropic не задан.
    OPEN_ROUTER_API_KEY: str = ""
    MODEL_ID: str = "google/gemma-4-31b-it:free,nvidia/nemotron-3-ultra-550b-a55b:free"
    API_BASE_URL: str = "https://openrouter.ai/api/v1"

    # Telegram-бот (python -m app.bot). Токен — от @BotFather.
    TELEGRAM_BOT_TOKEN: str = ""
    # Адрес сайта для кнопки «Открыть SalykSana» в боте.
    WEB_APP_URL: str = "http://localhost:5173"
    # Время ежедневной рассылки напоминаний (часовой пояс Алматы).
    REMINDER_HOUR: int = 10


settings = Settings()
