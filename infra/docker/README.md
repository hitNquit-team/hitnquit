B2B SaaS-платформа, яка застосовує методологію Win-Loss аналізу до найму та
утримання працівників.

## Налаштування

Створіть локальний env-файл. Він не повинен комітитися в репозиторій:

```powershell
cd D:\Hit&Quit\hitnquit\infra\docker
Copy-Item .env.example .env
```

У `infra/docker/.env` змініть щонайменше `POSTGRES_PASSWORD`. Для підключення
з контейнерів значення `DATABASE_URL` повинно містити host `db`, а не
`localhost`:

```text
postgresql+asyncpg://postgres:<password>@db:5432/app_db
```

Задайте також `AUTH_JWT_SECRET` — ключ підпису токенів доступу, щонайменше 32
символи. Без нього контейнер `web` не стартує. Згенерувати ключ:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Усі запити до `/api/v1/*` потребують токена; як його видати, описано в
[`docs/ingestion/RUNBOOK.md`](../../docs/ingestion/RUNBOOK.md), крок 3.

## Сервіси

| Сервіс | Образ (target у `Dockerfile`) | Що робить |
|---|---|---|
| `db` | `pgvector/pgvector:pg16` | PostgreSQL з pgvector; дані в томі `postgres_data` |
| `web` | `web` | FastAPI: приймає запити, зокрема файли резюме, і ставить задачі в чергу. Без бібліотек ML |
| `worker` | `worker` | Виконує задачі з черги (`python -m app.workers.main`). Містить бібліотеки ML |
| `seed` | `seed` | Одноразовий імпорт datasets; запускається лише з profile `seed` |

`web` і `worker` мають спільний том `resume_files` з оригіналами завантажених
резюме: `web` записує файл, `worker` його читає. Обидва працюють від
непривілейованого користувача (uid 10001). Контракт завантаження і черги:
[`docs/ingestion/CONTRACT.md`](../../docs/ingestion/CONTRACT.md).

## Запуск API

Запустіть базу, FastAPI та worker:

```powershell
docker compose up --build -d
```

Контейнер `web` чекає, поки PostgreSQL стане healthy, автоматично виконує
`alembic upgrade head`, а потім запускає FastAPI без `--reload`. Контейнер
`worker` стартує після того, як `web` стане healthy, тобто вже на готовій
схемі бази. Seed не запускається під час звичайного старту, оскільки має
Compose profile `seed`.

Перша збірка образу `worker` завантажує PyTorch (CPU) і триває кілька хвилин;
образ `web` збирається швидко, бо бібліотек ML не містить.

Кілька worker-ів можна запустити одночасно — задачу отримає лише один з них:

```powershell
docker compose up -d --scale worker=2
docker compose logs -f worker
```

Перевірте статус і API:

```powershell
docker compose ps
curl.exe http://localhost:8000/health
```

`/health` не потребує токена і виконує `SELECT 1` у PostgreSQL. За робочого
з'єднання він повертає `200` і `{"status":"healthy","database":"connected"}`.
Без з'єднання — `503` у спільному форматі помилок, без тексту помилки
драйвера:

```json
{"error": {"code": "SERVICE_UNAVAILABLE", "message": "Database is unavailable.", "request_id": "…"}}
```

Цей самий запит використовує healthcheck контейнера `web`: він стає `healthy`
лише після застосування міграцій і з робочою базою, і тільки тоді стартує
`worker`.

Як провести резюме від завантаження до прогнозу:
[`docs/ingestion/RUNBOOK.md`](../../docs/ingestion/RUNBOOK.md). Контракт
Моделі 2 і сценарій її приймання:
[`docs/model2/`](../../docs/model2/RUNBOOK.md). Swagger UI:
<http://localhost:8000/docs>.

## Запуск seed

Seed запускається окремо і лише за потреби:

```powershell
docker compose --profile seed run --rm seed
```

Він чекає на healthy PostgreSQL, читає datasets, генерує embeddings та
завершується після імпорту. Повторний запуск є ідемпотентним і не повинен
створювати дублікати.

Команда `docker compose run --rm seed` показує логи імпорту безпосередньо
в поточному терміналі та не перезапускає FastAPI.

`SEED_TENANT_NAME` використовується тільки `seed`. Для генерації embeddings
`seed` отримує пару `EMBEDDING_MODEL_PATH` і `EMBEDDING_MODEL_REVISION`; якщо
модель змінюється, revision потрібно змінити на сумісний commit тієї самої
моделі.

## Міграції та pgvector

Перед online-запуском Alembic автоматично виконує
`CREATE EXTENSION IF NOT EXISTS vector`, а потім застосовує міграції.
Initial migration містить таку саму ідемпотентну гарантію для offline
SQL-генерації. `init.sql` створює extension під час першої ініціалізації
нового PostgreSQL volume.

Перевірити таблиці, extension і версію міграції:

```powershell
docker compose exec db psql -U postgres -d app_db -c "\dt"
docker compose exec db psql -U postgres -d app_db -c "\dx"
docker compose exec db psql -U postgres -d app_db -c "SELECT version_num FROM alembic_version;"
```

Застосувати міграції вручну:

```powershell
docker compose exec web alembic -c backend/alembic.ini upgrade head
```

## Перевірка persistence

Перевірте кількість записів, перезапустіть API та перевірте її ще раз:

```powershell
docker compose exec db psql -U postgres -d app_db -c "SELECT COUNT(*) FROM tenants;"
docker compose exec db psql -U postgres -d app_db -c "SELECT COUNT(*) FROM employees;"
docker compose restart web
docker compose exec db psql -U postgres -d app_db -c "SELECT COUNT(*) FROM tenants;"
docker compose exec db psql -U postgres -d app_db -c "SELECT COUNT(*) FROM employees;"
```

`docker compose down` зберігає named volumes `postgres_data` і `resume_files`.
Команда `docker compose down -v` видаляє їх разом із даними та завантаженими
резюме і призначена лише для повного очищення локального середовища.
