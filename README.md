# hitNquit

B2B SaaS-платформа, яка застосовує методологію Win-Loss аналізу до найму та
утримання працівників: за резюме кандидата й історією звільнень організації
оцінює, скільки людина ймовірно пропрацює і чому може піти.

## Стан

Бекенд проводить резюме від файлу до прогнозу (Epic 1 і Epic 2):

1. `POST /api/v1/resumes/upload` приймає PDF або DOCX до 5 МБ, зберігає файл і
   ставить задачу в чергу. Відповідь — `202` з `job_id`.
2. Worker розбирає резюме в профіль без контактних даних, будує вектор і
   шукає схожі профілі людей, які вже пішли з цієї організації.
3. `GET /api/v1/jobs/{job_id}` показує стан задачі, а для завершеної —
   прогноз: очікуваний строк роботи, ризик, імовірну причину звільнення і
   профілі, на які він спирається.

Кожен запит до `/api/v1/*` потребує токена. Організацію визначає токен, і
дані однієї організації іншій не видно.

Ще немає: продуктового інтерфейсу (є лише локальна сторінка для демо), API для
вакансій, користувачів і exit feedback, SSO, розгортання в Azure. Повний
перелік — у [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), розділ 12.

## Швидкий старт

Потрібен Docker; для скриптів і тестів — Python 3.11 або новіший.

```powershell
cd infra\docker
Copy-Item .env.example .env                    # задайте POSTGRES_PASSWORD і AUTH_JWT_SECRET
docker compose up -d --build                   # db, web, worker
docker compose --profile seed run --rm seed    # історія з HR-датасетів
curl.exe http://localhost:8000/health
```

Перша збірка довга: образ `worker` містить PyTorch і embedding-модель.
Далі — [`docs/ingestion/RUNBOOK.md`](docs/ingestion/RUNBOOK.md): вакансія,
токен, завантаження резюме і прогноз. Swagger UI:
<http://localhost:8000/docs>.

## Що де лежить

| Каталог | Вміст |
|---|---|
| [`backend/app`](backend/app) | FastAPI-застосунок: API, сервіси, моделі бази, worker |
| [`backend/alembic`](backend/alembic) | Міграції бази |
| [`backend/scripts`](backend/scripts/README.md) | Імпорт датасетів, видача токена, демо |
| [`backend/tests`](backend/tests) | Автотести; `tests/golden` — еталонний набір резюме |
| [`backend/e2e`](backend/e2e/README.md) | Наскрізна перевірка на запущеному стеку |
| [`backend/benchmarks`](backend/benchmarks) | Вимірювання векторного пошуку |
| [`infra/docker`](infra/docker/README.md) | Dockerfile і Docker Compose |
| [`docs`](docs) | Архітектура, контракти, інструкції, результати |
| [`frontend`](frontend/README.md) | HR-інтерфейс на React + TypeScript + Vite: кандидат, порівняння, аналітика, звільнення. `npm install && npm run build`, далі `python -m scripts.demo_ui` віддає його на http://localhost:8080 |
| [`frontend/demo`](frontend/demo/index.html) | Попередня сторінка в одному файлі; без збірки React відкривається замість нього, а також завжди на `/classic` |

## Документація

| Документ | Про що |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Цільова архітектура і стан реалізації (розділ 12) |
| [`docs/ingestion/CONTRACT.md`](docs/ingestion/CONTRACT.md) | Завантаження резюме, черга задач, коди помилок |
| [`docs/ingestion/PARSER.md`](docs/ingestion/PARSER.md) | Розбір резюме: профіль, знеособлення, обмеження |
| [`docs/ingestion/RUNBOOK.md`](docs/ingestion/RUNBOOK.md) | Як провести резюме до прогнозу і знайти причину збою |
| [`docs/model2/CONTRACT.md`](docs/model2/CONTRACT.md) | Модель 2: формули, відповідь API, зміни контракту |
| [`docs/model2/RUNBOOK.md`](docs/model2/RUNBOOK.md) | Приймання Моделі 2: міграції, seed, тести, benchmark |
| [`docs/model2/OFFLINE_EVALUATION.md`](docs/model2/OFFLINE_EVALUATION.md) | Baseline якості прогнозу на історичних даних |
| [`docs/benchmarks/pgvector_10k_benchmark.md`](docs/benchmarks/pgvector_10k_benchmark.md) | Швидкість і точність векторного пошуку |
| [`docs/EPIC2_RESULTS.md`](docs/EPIC2_RESULTS.md) | Виміряні критерії Epic 2 і що не перевірялося |
| [`docs/EPIC2_DEMO.md`](docs/EPIC2_DEMO.md) | Запис демонстрації: три резюме від файлу до прогнозу |
| [`docs/model2/openapi.json`](docs/model2/openapi.json) | Знімок OpenAPI; CI перевіряє, що він актуальний |

## Тести і CI

Тестам потрібна PostgreSQL з pgvector; підготовку середовища описано в
[`docs/model2/RUNBOOK.md`](docs/model2/RUNBOOK.md), кроки 5 і 6.

```powershell
cd backend
python -m ruff check .
python -m pytest -q -rs
python -m scripts.export_openapi --check
```

GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml))
виконує те саме для кожного pull request і для гілки `Main`: лінтер, усі
міграції на чистій базі, тести і перевірку знімка OpenAPI. Пропущений тест у
CI вважається помилкою.

## Обмеження

- Точність прогнозу поки низька: на історичних даних сигнал слабкий
  ([`OFFLINE_EVALUATION.md`](docs/model2/OFFLINE_EVALUATION.md)). Прогноз —
  підказка для рекрутера, а не підстава для рішення.
- Маскування контактних даних у тексті резюме неповне, тому цей текст не
  зберігається; зберігається лише структурований профіль
  ([`PARSER.md`](docs/ingestion/PARSER.md)).
- Токени підписуються локальним ключем: хто знає ключ, може видати токен для
  будь-якої організації. Це заміна SSO на час розробки.
