# Salyq Sana — Backend (FastAPI)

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

## База данных

SQLite, файл `salyq_sana.db` в корне (путь задаётся в `DATABASE_URL` в `.env`).
Таблицы создаются автоматически при старте из моделей в `app/models/`.
В эндпоинтах сессию получают через `db: Session = Depends(get_db)`.

## Структура

```
app/
  main.py          # точка входа, создание FastAPI
  core/config.py   # настройки из .env
  api/router.py    # общий роутер
  api/routes/      # эндпоинты
  schemas/         # Pydantic-модели
  models/          # SQLAlchemy-модели (таблицы)
  db/              # подключение к SQLite, сессия, Base
```
