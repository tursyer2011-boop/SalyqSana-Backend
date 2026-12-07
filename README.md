# Salyq Sana — Backend (FastAPI)

Бэкенд **SalykSana** — налогового помощника для ИП и ТОО Казахстана: сравнение налоговых режимов 2026 года, контроль порога НДС и лимитов, налоговый календарь, учёт доходов и расходов, AI-помощник на русском и казахском.

Описание проекта, проблемы и решения — в README фронтенда: [Team-B-Frontend](https://github.com/tursyer2011-boop/Team-B-Frontend).

Что делает этот сервис: регистрация и вход (токены), профиль предпринимателя (ИП/ТОО, режим, ставка маслихата), хранение данных пользователя, смена пароля и ответы Sana AI через языковую модель.

## Запуск

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --reload-dir app
```

- API: http://127.0.0.1:8000
- Swagger: http://127.0.0.1:8000/docs
- Health: http://127.0.0.1:8000/api/v1/health

## Подключение фронтенда

Фронтенд (Team-B-Frontend) работает с этим API в серверном режиме: в его `.env.local` укажите
`VITE_API_URL=http://localhost:8000`. CORS по умолчанию разрешает `localhost:5173` и `localhost:3000`.

Эндпоинты фронтенда (под `/api`, ошибки — в поле `error`):

| Метод | Путь | Что делает |
|---|---|---|
| POST | `/api/auth/register` | регистрация → `{token, user}` |
| POST | `/api/auth/login` | вход → `{token, user}` |
| POST | `/api/auth/logout` | закрывает текущую сессию |
| GET/PUT | `/api/me` | профиль (имя, ИП/ТОО, режим, ставка упрощёнки `simpRate` 2–6%) |
| PUT | `/api/me/password` | смена пароля, остальные сессии закрываются |
| GET/PUT | `/api/data` | операции, документы, настройки пользователя (JSON) |
| GET | `/api/ai/status` | подключён ли Sana AI |
| POST | `/api/ai/chat` | ответ Sana AI (Claude) |

Авторизация — заголовок `Authorization: Bearer <token>`.

## Sana AI

Чат работает через OpenRouter на **бесплатных** моделях. По умолчанию основная — NVIDIA Nemotron 3 Ultra, запасная — Google Gemma 4 31B: если первая недоступна, OpenRouter переключается на вторую. В `.env`:

```
OPEN_ROUTER_API_KEY=sk-or-...        # ключ с https://openrouter.ai/keys, оплата не нужна
MODEL_ID=nvidia/nemotron-3-ultra-550b-a55b:free,google/gemma-4-31b-it:free
API_BASE_URL=https://openrouter.ai/api/v1
```

Бесплатные модели отвечают за 15–30 секунд и имеют дневной лимит запросов. Можно указать любую модель OpenRouter или ключ Claude (`ANTHROPIC_API_KEY`): если он задан, используется Claude напрямую.

Системный промпт с налоговыми показателями 2026 года — в `app/services/ai.py`. Модель отвечает на языке вопроса и не должна выдумывать то, чего нет в промпте.

Без ключа `/api/ai/chat` отвечает 503, и фронтенд показывает встроенные ответы на частые вопросы.

## Telegram-бот

Бот работает отдельным процессом рядом с API и использует ту же базу:

```powershell
python -m app.bot
```

Нужен `TELEGRAM_BOT_TOKEN` в `.env` (токен выдаёт @BotFather).

Что умеет:
- `/calc 1500000 30` — сравнение режимов по обороту в месяц и доле расходов. Работает без аккаунта, удобно раздавать в чатах предпринимателей.
- `/deadlines` — ближайшие сроки деклараций и платежей по режиму пользователя; отметки «выполнено» с сайта учитываются.
- `/limit` — сколько использовано от порога НДС или лимита упрощёнки и прогноз на год.
- Вопрос AI: `/ask` или просто текст.
- `/lang` — русский или казахский, `/unlink` — отключить аккаунт.

Напоминания приходят каждый день в `REMINDER_HOUR` по Алматы, а также через несколько секунд после запуска бота, если что-то пропущено:
- о сроках — за 3 дня и за 1 день (по настройкам профиля на сайте) и в день срока;
- о пороге — при 70, 80, 90 и 100%.

Каждое напоминание отправляется один раз (таблица `telegram_notices`).

Привязка к аккаунту: на сайте Личный кабинет → «Подключить Telegram». Сайт получает одноразовую ссылку `t.me/<бот>?start=<код>` (действует 15 минут, `POST /api/telegram/link`), пользователь нажимает «Start», и бот связывает чат с аккаунтом. Статус — `GET /api/telegram/status`, отключение — `DELETE /api/telegram`.

## База данных

SQLite, файл `salyq_sana.db` в корне (путь задаётся в `DATABASE_URL` в `.env`).
Таблицы создаются автоматически при старте из моделей в `app/models/`.
В эндпоинтах сессию получают через `db: Session = Depends(get_db)`.

## Структура

```
app/
  main.py               # точка входа, CORS, обработчики ошибок (поле "error")
  core/config.py        # настройки из .env
  core/security.py      # хеширование паролей (PBKDF2), токены
  api/router.py         # общий роутер: /api/v1 (health) и /api (фронтенд)
  api/deps.py           # текущий пользователь по Bearer-токену
  api/routes/health.py  # проверка сервиса и БД
  api/routes/app_api.py # auth, профиль, данные, пароль, AI-чат
  services/ai.py        # Sana AI: промпт 2026 года, OpenRouter или Claude
  services/tax.py       # правила 2026 для бота: сроки, пороги, сравнение режимов
  bot/                  # Telegram-бот: команды, тексты RU/KZ, напоминания
  api/routes/telegram.py # привязка аккаунта к боту
  schemas/              # Pydantic-модели
  models/user.py        # таблицы users, auth_tokens, user_data
  db/                   # подключение к SQLite, сессия, Base
```
