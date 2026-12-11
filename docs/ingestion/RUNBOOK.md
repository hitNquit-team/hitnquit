# Потік резюме: запуск і перевірка (EP-02)

Як підняти стек, провести резюме від завантаження до прогнозу і знайти
причину, якщо щось не працює. Контракт API —
[`CONTRACT.md`](CONTRACT.md); парсер — [`PARSER.md`](PARSER.md); кроки
приймання Моделі 2 — [`../model2/RUNBOOK.md`](../model2/RUNBOOK.md).

Команди наведено для PowerShell. Стек — з `infra/docker`, скрипти — з
`backend`.

| Крок | Що отримаємо |
|---|---|
| 1 | API, worker і база в Docker |
| 2 | Історія з HR-датасетів |
| 3 | Вакансія і токен доступу |
| 4 | Резюме пройшло шлях до прогнозу |
| 5 | Профіль кандидата і прогноз |
| 6 | Демо і наскрізна перевірка однією командою |

## 1. Стек

Налаштуйте `infra/docker/.env` за [`infra/docker/README.md`](../../infra/docker/README.md)
і запустіть:

```powershell
docker compose up -d --build
docker compose ps
```

Очікувано: `db` і `web` — `healthy`, `worker` — `running`. Перша збірка
образу `worker` довга: у нього вбудовується embedding-модель. У логу worker
має з'явитися рядок `worker started; job types: parse_and_predict`:

```powershell
docker compose logs worker --tail 20
```

## 2. Історія

```powershell
docker compose --profile seed run --rm seed
```

Останній рядок — JSON з `"imported": 1490` (повторний запуск: `0`). Без
історії прогноз завжди буде `insufficient_data`.

## 3. Вакансія і токен

API для організацій і вакансій ще немає, тому вакансію створюємо в базі:

```powershell
docker compose exec db psql -U postgres -d app_db -c "SELECT id FROM tenants WHERE name = 'Example organisation';"
docker compose exec db psql -U postgres -d app_db -c "INSERT INTO vacancies (id, tenant_id, title, department) VALUES (gen_random_uuid(), '<id організації>', 'Sales Executive', 'Sales') RETURNING id;"
```

Назва організації — значення `SEED_TENANT_NAME`. Посада й департамент
вакансії входять у текст профілю кандидата, тому від них залежить, з ким
його порівняють.

Токен (з `backend`; `AUTH_JWT_SECRET` той самий, що в `infra/docker/.env`):

```powershell
$env:AUTH_JWT_SECRET = "<значення з infra/docker/.env>"
$token = python -m scripts.dev_token --tenant-id <id організації>
```

Типова роль — `hr_manager`; для читання досить `--role viewer`.

## 4. Завантаження

З `backend` (там лежать синтетичні резюме еталонного набору):

```powershell
curl.exe -i -X POST http://localhost:8000/api/v1/resumes/upload `
  -H "Authorization: Bearer $token" `
  -H "Idempotency-Key: $([guid]::NewGuid())" `
  -F "vacancy_id=<id вакансії>" `
  -F "file=@tests/golden/resumes/dev/r02_sales.pdf"
```

Очікувано `202` з `job_id`, `employee_id` і `status: queued`. Стан задачі:

```powershell
curl.exe -H "Authorization: Bearer $token" http://localhost:8000/api/v1/jobs/<job_id>
```

За секунду-дві `status` стає `completed`, а в `prediction` з'являється
прогноз: `predicted_tenure` (місяці), `risk_score`, `confidence`,
`likely_reason` і `evidence.neighbors` — історичні профілі, на яких він
ґрунтується. `failed` супроводжується `error_code` (таблиця нижче).

## 5. Профіль і прогноз

```powershell
curl.exe -H "Authorization: Bearer $token" http://localhost:8000/api/v1/employees/<employee_id>
curl.exe -H "Authorization: Bearer $token" http://localhost:8000/api/v1/predictions/<prediction_id>
```

Профіль містить навички, ролі з тривалістю й освіту — без імені, контактів,
роботодавців і дат. Токен іншої організації отримає на обидва запити `404`.

## 6. Демо і наскрізна перевірка

З `backend`, у середовищі з `requirements-dev.txt`:

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://postgres:<пароль>@localhost:5432/app_db"
python -m scripts.demo_epic2 --report ../docs/EPIC2_DEMO.md
```

Скрипт проводить три резюме через API і показує профіль, прогноз із
поясненням, повтор з тим самим ключем, організацію без історії та відмову
чужій організації. Очікувано: `Result: 23/23 checks passed — PASS`. Останній
запис — [`../EPIC2_DEMO.md`](../EPIC2_DEMO.md).

Повна перевірка з вимірюванням часу — [`backend/e2e`](../../backend/e2e/README.md);
виміряні результати — [`../EPIC2_RESULTS.md`](../EPIC2_RESULTS.md).

### Демо в браузері

З `backend`, на запущеному стеку з історією:

```powershell
python -m scripts.demo_ui
```

Відкрийте <http://localhost:8080>: вакансія і резюме (приклад або свій файл) →
профіль, прогноз і люди, на яких він спирається. Налаштування скрипт бере з
`infra/docker/.env`. Сторінка не має входу й діє від імені HR-менеджера
демо-організації, тому доступна лише з цього комп'ютера. Вакансії для неї
скрипт створює в базі; кожна оцінка додає кандидата і прогноз.

## Логи

```powershell
docker compose logs -f web worker
```

Кожен рядок має `request_id` і `job_id`; за `job_id` видно кроки `parse`,
`embed`, `predict` з тривалістю. `LOG_FORMAT=json` у `.env` робить рядки
JSON-об'єктами. Назви файлів і вміст документів у логи не потрапляють.

## Якщо щось не так

| Симптом | Причина | Що робити |
|---|---|---|
| `web` не стає `healthy` | Немає `AUTH_JWT_SECRET` (менше 32 символів) або помилка міграції | `docker compose logs web` |
| `401 UNAUTHORIZED` | Немає токена, він прострочений (типово 60 хв) або підписаний іншим секретом | Видати новий токен тим самим `AUTH_JWT_SECRET` |
| `403 FORBIDDEN` на завантаженні | Роль `viewer` або `analyst` | Токен з роллю `hr_manager` чи `admin` |
| `404 NOT_FOUND` на завантаженні | Вакансія не існує або належить іншій організації | Перевірити `vacancy_id` і організацію токена |
| `409 CONFLICT` | Той самий `Idempotency-Key` з іншим файлом чи вакансією | Новий ключ для нового файлу |
| `413`, `415` | Файл понад 5 МіБ; вміст не PDF і не DOCX | — |
| Задача довго `queued` | Worker не запущений або ще завантажує модель | `docker compose ps`, `docker compose logs worker` |
| `failed`, `UNREADABLE_DOCUMENT` | Порожній чи пошкоджений файл, скан без текстового шару | Потрібен файл з текстом; OCR немає |
| `failed`, `PARSING_FAILED` | Документ не схожий на резюме | — |
| `failed`, `EMBEDDING_FAILED` | Модель не завантажилась | `docker compose logs worker`; перезібрати образ `worker` |
| `failed`, `WORKER_TIMEOUT` | Worker зникав під час кожної спроби | Логи worker за `job_id` |
| `completed`, але `insufficient_data` | В організації менше 3 придатних історичних профілів з тим самим шаблоном і моделлю | Запустити `seed`; після зміни шаблону чи моделі — запустити його знову |

Кілька worker-ів: `docker compose up -d --scale worker=2`. Задачу отримає
лише один з них.
