# Модель 2: відтворюваний запуск і демонстрація

Покроковий сценарій від чистого репозиторію до прийняття EP-01. Команди
наведено для PowerShell (Windows), а там, де bash відрізняється, також для
bash. Усі шляхи відносні до кореня репозиторію `hitnquit/`.

| Крок | Що отримаємо | Очікуваний результат |
|---|---|---|
| 1 | PostgreSQL 16 + pgvector і FastAPI у Docker | `/health` → `healthy`, `connected` |
| 2 | Міграції | `alembic_version` = `d7b3f9a2c641` |
| 3 | Датасети HR | 3 файли з перевіреним SHA-256 |
| 4 | Наповнення БД історичними профілями | JSON-підсумок імпорту, повтор → `already_imported` |
| 5 | Python-середовище для тестів, демо і benchmark | `pip install` без помилок |
| 6 | Лінтер і автотести | `All checks passed!`; усі тести `passed`, 0 skipped |
| 7 | Вимірювання векторного пошуку на 10 000+ записах | Звіт зі `PASS`, p95 і recall@10 |
| 8 | Демонстрація | `33/33 checks passed — PASS` |
| 9 | Ручний виклик endpoint | `completed` / `insufficient_data` |
| 10 | Знімок OpenAPI | `docs/model2/openapi.json is up to date` |

У командах нижче пароль PostgreSQL — `postgres`. Якщо у `.env` він інший,
підставте свій у `DATABASE_URL` і `TEST_DATABASE_URL`.

## Передумови

- Docker Desktop (Compose v2), Git.
- Python 3.11 для команд поза Docker (образ API теж на 3.11).
- Вільні порти `5432` і `8000`. Локальний PostgreSQL на `5432` треба
  зупинити або змінити `POSTGRES_PORT` у `.env`.

## 1. Запуск PostgreSQL + pgvector і API

```powershell
cd infra/docker
Copy-Item .env.example .env        # bash: cp .env.example .env
```

У `infra/docker/.env` задайте пароль і той самий пароль у `DATABASE_URL`:

```text
POSTGRES_PASSWORD=postgres
DATABASE_URL=postgresql+asyncpg://postgres:postgres@db:5432/app_db
```

```powershell
docker compose up --build -d db web
docker compose ps
curl.exe http://localhost:8000/health
```

Очікувано: `{"status":"healthy","database":"connected"}`. Образ БД —
`pgvector/pgvector:pg16`; контейнер `web` чекає на healthy PostgreSQL,
застосовує міграції і запускає FastAPI. Swagger UI: <http://localhost:8000/docs>.

## 2. Міграції

Застосовуються автоматично під час старту `web`. Перевірка і ручний запуск
(команди з `infra/docker`):

```powershell
docker compose exec db psql -U postgres -d app_db -c "SELECT version_num FROM alembic_version;"
docker compose exec db psql -U postgres -d app_db -c "SELECT extversion FROM pg_extension WHERE extname = 'vector';"
docker compose exec web alembic -c backend/alembic.ini upgrade head
```

Очікувано: `d7b3f9a2c641` (єдиний head), pgvector `0.8.x` або новіший.

## 3. Підготовка датасетів

Під час `docker compose build` образ завантажує три файли з зафіксованих
комітів GitHub і перевіряє їхні SHA-256 (див. `infra/docker/Dockerfile`). Якщо
хеш не збігається, збірка падає.

| Файл | SHA-256 |
|---|---|
| `IBM HR Employee Attrition Data.csv` | `a5c31e38bd7fafc9bc333884eb181b06b41b8e5e488e8f7ccb27199fb3be7659` |
| `sample_hris_anonymized.csv` | `cf7b7b7f17e4ec163ba50181967f2faede90eb1b3d081b0c6c9fe0b971dd7079` |
| `HR Employee Survey Responses_Dataset.xlsx` | `438d22b19c27b2f888bc6bfe20038d480c6879c84593d96a524d952064c0b013` |

Щоб запускати seed поза Docker, завантажте ті самі файли в `backend/data/hr/`
(каталог у `.gitignore`):

```powershell
New-Item -ItemType Directory -Force backend/data/hr | Out-Null   # bash: mkdir -p backend/data/hr
curl.exe -fL "https://raw.githubusercontent.com/ohhparkash/IBM-HR-Analytics-Employee-Attrition-Prediction-Model/04b59ba6e0424ab238b3db7f8c135df3c3104d35/IBM%20HR%20Employee%20Attrition%20Data.csv" -o "backend/data/hr/IBM HR Employee Attrition Data.csv"
curl.exe -fL "https://raw.githubusercontent.com/tarockson/employee-retention-analytics/a290e31ed22784d7e77c0adad1e0a2cbffa0279e/data/sample_hris_anonymized.csv" -o "backend/data/hr/sample_hris_anonymized.csv"
curl.exe -fL "https://raw.githubusercontent.com/as16082023/Employee-Survey-Analysis/fb1b0ecdf0f4e48747c312446e3d42c004c5a0f7/HR%20Employee%20Survey%20Responses_Dataset.xlsx" -o "backend/data/hr/HR Employee Survey Responses_Dataset.xlsx"
Get-FileHash -Algorithm SHA256 backend/data/hr/*   # bash: sha256sum backend/data/hr/*
```

У bash замініть `curl.exe` на `curl`.

## 4. Наповнення БД історичними профілями

З `infra/docker`:

```powershell
docker compose --profile seed run --rm seed
```

Seed генерує embeddings моделлю `sentence-transformers/all-MiniLM-L6-v2`
(revision з `.env`; потрібен доступ до Hugging Face під час першого запуску) і
друкує JSON з `imported`, `skipped`, `rejected` та причинами. Повторний запуск
ідемпотентний: нові рядки → 0, решта → `skip_reasons.already_imported`.
Деталі нормалізації: `backend/scripts/README.md`.

Демо (крок 8) створює власний маленький набір профілів і від цього кроку не
залежить.

## 5. Python-середовище для тестів, демо і benchmark

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # bash: source .venv/bin/activate
python -m pip install -r requirements-dev.txt
$env:DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/app_db"
$env:TEST_DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/app_db"
```

У bash замість `$env:` використовуйте `export DATABASE_URL=...` і
`export TEST_DATABASE_URL=...`. Далі всі команди виконуються з `backend/`.

## 6. Лінтер і автотести

```powershell
python -m ruff check .
python -m pytest -q -rs
```

Очікувано: `All checks passed!` від лінтера, а в pytest усі тести `passed`,
без рядків `SKIPPED`.

> Без `TEST_DATABASE_URL` або без доступної БД інтеграційні тести локально
> **пропускаються**. Для прийняття це не зараховується: пропущених тестів має
> бути 0. У CI пропуск неможливий: якщо задано `CI=true`, відсутній
> `TEST_DATABASE_URL`, недоступна БД чи будь-який `SKIPPED` завершують прогін
> помилкою. Так само можна перевірити себе локально: `$env:CI = "true"`.

Ті самі перевірки виконує GitHub Actions (`.github/workflows/ci.yml`) для
кожного pull request і для гілки `Main`: лінтер, `alembic upgrade head` на
чистій БД з образу `pgvector/pgvector:pg16`, тести й актуальність знімка
OpenAPI (крок 10).

| Файл | Що перевіряє |
|---|---|
| `test_prediction_calculations.py`, `test_prediction_service.py` | Формули tenure/risk, evidence, `likely_reason`, `confidence`, валідацію |
| `test_prediction_boundaries.py` | 0, N-1, N і K придатних збігів; `insufficient_data` без метрик |
| `test_similarity_search.py`, `test_prediction_pgvector.py` | Порядок за косинусною схожістю й ізоляцію організацій на pgvector |
| `test_prediction_api.py` | Валідацію схем, `completed`, `insufficient_data`, незмінність історії, відкат при помилці збереження |
| `test_openapi_contract.py` | Що OpenAPI описує запит, помилки, обидва результати, одиниці метрик і `evidence`; приклади валідні |
| `test_error_envelope.py` | Єдиний формат помилок для `404`, `405`, `422`, `500` і `503`; `request_id` у тілі, заголовку `X-Request-ID` і лозі |
| `test_config.py` | Читання налаштувань із середовища і `DATABASE_URL` з будь-яким драйвером |

## 7. Вимірювання векторного пошуку (10 000+ записів)

Benchmark міряє саму `find_similar_profiles`, тобто функцію, яку викликає API,
і порівнює її відповідь з точним пошуком (recall@10). Пошуку потрібен pgvector
≥ 0.5 (HNSW); з версії 0.8 він додатково вмикає `hnsw.iterative_scan`. В образі
`pgvector/pgvector:pg16` потрібна версія є.

```powershell
python -m benchmarks.run_pgvector_benchmark --database-url "postgresql+asyncpg://postgres:postgres@localhost:5432/app_db" --seed
```

З `--seed` команда ідемпотентно створює набір `pgvector-benchmark-v2`
(16 000 працівників, 16 800 резюме; 10 320 придатних профілів у
`benchmark-target` і по 1 720 у двох інших організаціях) і виконує
`VACUUM (ANALYZE)`. Перше наповнення триває кілька хвилин, бо кожен вектор
додається в HNSW-індекс; повторні запуски його пропускають.

Далі команда робить 50 прогрівів і 500 вимірюваних викликів на 200 векторах,
друкує звіт у Markdown (з `--json` — сирий JSON) і завершується з кодом 0, якщо
p95 < 50 мс і recall@10 ≥ 0,95, інакше з кодом 1. Конфігурація індексу,
процедура і зафіксовані результати описані в
[`docs/benchmarks/pgvector_10k_benchmark.md`](../benchmarks/pgvector_10k_benchmark.md).

Прогін 2026-12-10 (Celeron J4105, Docker, pgvector 1.0.0): p95 28,19 мс,
recall@10 0,9925. Повторний прогін на завантаженій машині дав p95 50,00 мс,
тобто на межі порогу, тому міряйте на вільній машині.

Для звіту зафіксуйте p50, p95 і recall@10, а також CPU, RAM, ОС і версії
PostgreSQL та pgvector.

## 8. Демонстрація

API має працювати (крок 1). З `backend/`:

```powershell
python -m scripts.demo_model2 --report ../docs/model2/demo_run.md
```

Скрипт:

1. перевіряє `/health` і OpenAPI;
2. ідемпотентно створює дві організації з підготовленими профілями та
   стабільними UUID `de000000-0000-4000-8000-…`;
3. проходить 5 сценаріїв: `completed`, `insufficient_data`, ізоляція
   організацій, історія прогнозів зі збігами, помилка валідації;
4. звіряє метрики з незалежним розрахунком за формулами з
   [`CONTRACT.md`](CONTRACT.md);
5. пише Markdown-звіт з усіма запитами, відповідями та таблицею історії.

Очікувано: `Result: 33/33 checks passed — PASS`, код виходу `0`. Будь-яка
`FAIL` дає код `1`. Повторний запуск безпечний: демо-дані оновлюються на
місці, а історія прогнозів лише зростає.

Якщо API працює на іншому хості чи порту, додайте `--api-url http://host:port`.

## 9. Ручний виклик endpoint

Найпростіше відкрити <http://localhost:8000/docs> → `POST
/api/v1/predictions/test-model2` → **Try it out**, обрати приклад `completed`
або `insufficient_data` і натиснути **Execute**. Приклади використовують
демо-дані, тож крок 8 має бути виконаний хоча б раз.

PowerShell:

```powershell
$body = @{
  tenant_id           = "de000000-0000-4000-8000-00000000a000"
  employee_id         = "de000000-0000-4000-8000-00000000a100"
  resume_id           = "de000000-0000-4000-8000-00000000a200"
  vacancy_id          = "de000000-0000-4000-8000-00000000c001"
  candidate_embedding = @(1.0) + @(0.0) * 383
} | ConvertTo-Json -Compress
$result = Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/v1/predictions/test-model2 -ContentType "application/json" -Body $body
$result | ConvertTo-Json -Depth 6
Invoke-RestMethod "http://localhost:8000/api/v1/predictions/$($result.prediction_id)?tenant_id=de000000-0000-4000-8000-00000000a000" | ConvertTo-Json -Depth 6
```

bash:

```bash
python -c 'import json; print(json.dumps({"tenant_id": "de000000-0000-4000-8000-00000000a000", "employee_id": "de000000-0000-4000-8000-00000000a100", "resume_id": "de000000-0000-4000-8000-00000000a200", "vacancy_id": "de000000-0000-4000-8000-00000000c001", "candidate_embedding": [1.0] + [0.0] * 383}))' > request.json
curl -s -X POST http://localhost:8000/api/v1/predictions/test-model2 -H "Content-Type: application/json" -d @request.json
```

Для `insufficient_data` замініть суфікси `a000`, `a100`, `a200` на `b000`,
`b100`, `b200` (організація B). Історію прогнозів кандидата показує запит до
view `prediction_results` (з `infra/docker`):

```powershell
docker compose exec db psql -U postgres -d app_db -c "SELECT prediction_id, created_at, predicted_tenure, risk_score, likely_reason, matched_employee_id, similarity FROM prediction_results WHERE candidate_employee_id = 'de000000-0000-4000-8000-00000000a100' ORDER BY created_at DESC, similarity DESC LIMIT 12;"
```

## 10. Знімок OpenAPI

З `backend/`:

```powershell
python -m scripts.export_openapi           # оновити docs/model2/openapi.json
python -m scripts.export_openapi --check   # перевірити, що знімок актуальний
```

Знімок можна відкрити без запущеного API, наприклад вставити в
<https://editor.swagger.io>.

## Очищення

З `infra/docker`: `docker compose down` зупиняє контейнери і зберігає дані.
`docker compose down -v` видаляє volume з усіма даними, тож після нього
потрібно повторити кроки 1–4.
