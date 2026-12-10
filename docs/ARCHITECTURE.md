# Hit&Quit: технічна архітектура

## 1. Призначення та межі MVP

Hit&Quit — внутрішня B2B SaaS-платформа для HR. Вона поєднує:

1. структурований профіль кандидата, отриманий з резюме;
2. векторний пошук подібних профілів у внутрішній історії;
3. exit feedback працівників;
4. пояснювану аналітику факторів, пов'язаних із ризиком звільнення.

Система має бути **інструментом підтримки рішення**, а не автоматичним фільтром кандидатів. Прогноз не повинен бути єдиною підставою для відмови в наймі. Для кожного прогнозу потрібно зберігати джерела сигналів, версію моделі та рівень впевненості.

Документ описує цільову архітектуру MVP. Що з неї вже збудовано після Epic 2 і
чим реалізація поки відрізняється від цілі — у [розділі 12](#12-стан-реалізації-після-epic-2).

## 2. Архітектурний стиль

Для MVP використовується модульний моноліт:

- один FastAPI-сервіс із чітко розділеними доменними модулями;
- окремий worker для довгих задач парсингу та векторизації;
- одна Azure PostgreSQL база з `pgvector`;
- JavaScript SPA/дашборд;
- Docker Compose для локального запуску та контейнерний деплой в Azure.

Це дозволяє швидко розробляти продукт без розподіленої транзакційності, але залишає межі модулів для подальшого виділення AI worker або analytics service.

## 3. Контекст системи

```mermaid
flowchart LR
    HR[HR-фахівець] --> UI[HR Dashboard<br/>JavaScript]
    UI --> API[FastAPI API]
    API --> DB[(Azure PostgreSQL<br/>+ pgvector)]
    API --> Q[Job Queue]
    Q --> W[AI Worker]
    W --> PARSER[Model 1<br/>Parse & Vectorize]
    W --> SEARCH[Model 2<br/>Correlation Search]
    W --> DB
    API --> ANALYTICS[Analytics queries]
    ANALYTICS --> DB
    DB --> UI
```

### Основні компоненти

| Компонент | Відповідальність |
|---|---|
| **Dashboard** | Завантаження резюме, перегляд профілів і прогнозів, внесення exit feedback, перегляд трендів |
| **FastAPI API** | Аутентифікація/авторизація, валідація запитів, CRUD, запуск задач, формування response DTO |
| **Job Queue** | Надійна передача довгих задач worker-у; повтори та статуси задач. Зараз це таблиця `jobs` у PostgreSQL, без окремого брокера |
| **AI Worker** | Витягування skills/history, створення embedding, пошук схожих профілів, розрахунок прогнозу |
| **PostgreSQL + pgvector** | Джерело істини для бізнес-даних, audit trail і similarity search |
| **Analytics module** | Агрегації за причинами виходу, tenure, періодами, ролями та підрозділами |
| **Object storage** | Зберігання оригіналів резюме окремо від структурованих ідентифікаційних даних; доступ за короткоживучими URL. Зараз це каталог на томі за інтерфейсом `FileStorage` |

## 4. Потоки даних

### 4.1. Завантаження резюме та прогноз

```mermaid
sequenceDiagram
    actor HR as HR-фахівець
    participant UI as Dashboard
    participant API as FastAPI
    participant DB as PostgreSQL/pgvector
    participant Q as Job Queue
    participant W as AI Worker

    HR->>UI: Обирає резюме та вводить контекст вакансії
    UI->>API: POST /api/v1/resumes/upload
    API->>API: Токен доступу, тип і розмір файлу, вакансія tenant
    API->>DB: Зберігає файл у сховищі; створює employee (candidate) і resume (pending)
    API->>Q: Створює parse_and_predict job у тій самій транзакції
    API-->>UI: 202 Accepted + job_id
    Q->>W: Передає job
    W->>W: Model 1: текст, маскування, профіль parsed-profile-v1
    W->>W: Текст профілю profile-text-v2 і його embedding
    W->>DB: Зберігає parsed_skills, profile_text та embedding
    W->>DB: Similarity search серед релевантної історії
    W->>W: Model 2: tenure/risk prediction
    W->>DB: Зберігає prediction та evidence
    UI->>API: GET /api/v1/jobs/{job_id}
    API-->>UI: completed + prediction
```

### 4.2. Exit feedback loop

1. HR відкриває профіль працівника та вносить стандартизовану причину звільнення.
2. API перевіряє доступ до tenant і статус працівника.
3. Feedback зберігається як окрема версія з автором, часом і джерелом.
4. Наступні прогнози можуть використовувати feedback лише після його валідації та потрапляння у дозволений training/evaluation dataset.
5. Перенавчання моделі не виконується синхронно в HTTP-запиті; воно запускається окремим керованим job.

## 5. Логічна модель даних

```mermaid
erDiagram
    TENANTS ||--o{ USERS : contains
    TENANTS ||--o{ EMPLOYEES : owns
    TENANTS ||--o{ VACANCIES : opens
    TENANTS ||--o{ JOBS : queues
    VACANCIES ||--o{ PREDICTIONS : context
    RESUMES ||--o{ JOBS : processed_by
    EMPLOYEES ||--o{ RESUMES : has
    EMPLOYEES ||--o{ EXIT_FEEDBACKS : receives
    EMPLOYEES ||--o{ PREDICTIONS : has
    RESUMES ||--o{ PREDICTIONS : source
    PREDICTIONS ||--o{ PREDICTION_MATCHES : explains

    TENANTS {
        uuid id PK
        text name
        timestamptz created_at
    }
    USERS {
        uuid id PK
        uuid tenant_id FK
        text role
        text email
    }
    VACANCIES {
        uuid id PK
        uuid tenant_id FK
        text title
        text department
        text description
    }
    EMPLOYEES {
        uuid id PK
        uuid tenant_id FK
        text status
        date hire_date
        date exit_date
        int tenure_months
    }
    RESUMES {
        uuid id PK
        uuid employee_id FK
        jsonb parsed_skills
        text profile_text
        vector embedding
        text parser_version
        text profile_text_version
        text embedding_model
        text processing_status
        text storage_key
        text file_sha256
    }
    JOBS {
        uuid id PK
        uuid tenant_id FK
        text type
        text status
        int attempts
        text error_code
        text idempotency_key
        uuid resume_id FK
        uuid vacancy_id FK
        uuid prediction_id FK
        timestamptz available_at
        timestamptz locked_until
    }
    EXIT_FEEDBACKS {
        uuid id PK
        uuid employee_id FK
        text exit_reason
        jsonb details
        timestamptz submitted_at
    }
    PREDICTIONS {
        uuid id PK
        uuid employee_id FK
        uuid resume_id FK
        uuid vacancy_id FK
        numeric predicted_tenure
        numeric risk_score
        text likely_reason
        jsonb evidence
        text model_version
        timestamptz created_at
    }
    PREDICTION_MATCHES {
        uuid id PK
        uuid prediction_id FK
        uuid matched_employee_id FK
        numeric similarity
        text matched_exit_reason
    }
```

### Правила зберігання

- Усі бізнес-таблиці мають `tenant_id` або походять через сутність із `tenant_id`.
- `embedding` індексується через `pgvector` після визначення розміру вектора конкретною Model 1.
- Пошук схожості обмежується tenant, роллю/контекстом вакансії та профілями з дозволеним використанням у dataset.
- Оригінальне резюме не повертається з API за замовчуванням; API повертає нормалізований профіль.
- `predictions` є immutable history: новий запуск створює новий запис, а не перезаписує старий.

## 6. API-контракт MVP

| Метод і шлях | Призначення | Відповідь |
|---|---|---|
| `POST /api/v1/resumes/upload` | Прийняти резюме та створити AI job | `202 {job_id, employee_id, status}` |
| `GET /api/v1/jobs/{job_id}` | Стан задачі; для `completed` — прогноз | `200 job DTO` або `404` |
| `GET /api/v1/employees/{id}` | Отримати профіль і статус | `200 employee DTO` або `404` |
| `POST /api/v1/employees/{id}/feedback` | Додати exit feedback | `201 feedback DTO` (заплановано, ще не реалізовано) |
| `POST /api/v1/predictions/test-model2` | Налагоджувальний: виконати Model 2 на переданому векторі й зберегти prediction. Існує лише з `ENABLE_MODEL2_DEBUG_ENDPOINT=true` | `200 prediction DTO` або задокументована помилка |
| `GET /api/v1/predictions/{prediction_id}` | Прочитати один незмінний prediction у межах tenant із токена доступу | `200 prediction DTO` або `404` |

Усі шляхи `/api/v1` вимагають токен доступу; організація береться лише з
нього. Точні контракти: [`ingestion/CONTRACT.md`](ingestion/CONTRACT.md),
[`model2/CONTRACT.md`](model2/CONTRACT.md), знімок OpenAPI —
[`model2/openapi.json`](model2/openapi.json).

Всі endpoint-и мають повертати узгоджений формат помилки:

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Human-readable explanation",
    "request_id": "uuid"
  }
}
```

API має бути версійованим (`/api/v1`), а довгі операції — асинхронними. Повторне надсилання upload із тим самим idempotency key не повинно створювати дублікати.

## 7. AI pipeline

### Model 1: Parse & Vectorize

Вхід: резюме та контекст вакансії. Вихід:

- нормалізовані hard skills;
- soft skills лише з посиланням на текстове evidence;
- історія ролей і тривалість;
- embedding;
- parser/model version.

Модель не повинна використовувати захищені характеристики або проксі для них. Перед векторизацією потрібна санітизація тексту та маскування зайвих персональних даних.

### Model 2: Correlation Search

1. Виконує tenant-scoped similarity search: до вибірки потрапляють лише
   працівники з тим самим `tenant_id`, що й профіль кандидата.
2. Бере до вибірки лише звільнених працівників (`status = 'exited'`) з відомим
   `tenure_months`, вектор яких побудовано з того самого шаблону тексту
   профілю і тією самою embedding-моделлю, що й вектор кандидата. Причина
   виходу не обов'язкова: `EXIT_FEEDBACK` з непорожньою причиною лише
   доповнює пояснення прогнозу.
   <!-- TODO: Додати явний flag/політику consent для аналітичного використання
   та відфільтровувати EXIT_FEEDBACK за ним до створення моделей або прогнозів. -->
3. Якщо для працівника є кілька валідних feedback-записів, використовує
   останній за `submitted_at`; при однаковому часі — запис із найбільшим `id`.
4. Не включає поточний профіль кандидата, якщо він уже існує в історичних
   даних.
5. Не включає профілі з `similarity <= 0`. Якщо придатних профілів менше за
   K, повертає фактичну кількість, не додаючи заповнювальних результатів.
6. Повертає результати у детермінованому порядку: `similarity DESC`, потім
   `matched_employee_id ASC`; результат обмежується K профілями.
7. Розраховує прогноз tenure та risk score.
8. Зберігає top matches, similarity, причини виходу та feature evidence.
9. Повертає `insufficient_data`, якщо вибірка замала, а не вигадує впевнений
   результат.

#### Специфікація розрахунку Model 2 (ticket 3.2)

- MVP-кандидат на пошук має позначення `K = 10`; мінімальна кількість придатних
  сусідів для розрахунку — `N = 3`.
- Для узгодженості розрахунки використовують лише сусідів із
  `similarity > 0`; `tenure_months` має бути заданим невід'ємним
  цілочисельним значенням.
- Тривалість роботи зберігається в **місяцях**. Горизонт раннього звільнення —
  **12 місяців**.
- Якщо після фільтрації за tenant, similarity і наявністю тривалості залишилось
  менше ніж `N` сусідів, результат має статус `insufficient_data`;
  `predicted_tenure` і `risk_score` дорівнюють `NULL`.
- Для кожного придатного сусіда вага дорівнює його значенню `similarity`.
  Всі ваги нормалізуються сумою
  `w_total = sum(similarity)`; результат не змінюється від масштабу ваг.
- `predicted_tenure_months` — зважене середнє тривалості сусідів:
  `sum(similarity * tenure_months) / w_total`, округлене до 2 знаків.
- `risk_score` — зважена частка сусідів із
  `tenure_months <= 12`:
  `sum(similarity для раннього звільнення) / w_total`, округлена до 4 знаків.
- Сусіди впорядковуються за `similarity DESC`, потім `matched_employee_id ASC`.
  Рівні similarity не отримують штучного різного вагового підсилення.
- Версія формули MVP — `weighted-neighbors-v2` (від `v1` відрізняється лише
  поясненням: `likely_reason` і `confidence`). Однакові вхідні дані, однакова
  конфігурація та однакові історичні записи завжди дають однакові результати.
- Пояснення зберігається за контрактом `prediction-evidence-v1`: `status`,
  `schema_version` і `neighbors`. `neighbors` містить перші п'ять результатів
  пошуку (або всі доступні, якщо їх менше), кожен із `rank`, `employee_id`,
  округленою до 4 знаків `similarity` та фактичним
  `matched_exit_reason`. Результати пошуку не доповнюються вигаданими записами.
- `likely_reason` — причина з найбільшою сумою similarity серед тих neighbors,
  що мають причину. За рівності спочатку обирається причина найближчого
  neighbor, потім лексикографічно менша причина. Отже, значення походить лише
  з exit feedback; якщо жоден neighbor причини не має, воно дорівнює `NULL`.
- `confidence` — детермінована оцінка
  `round(clamp(mean_similarity * agreement, 0, 1), 4)`. `agreement` — частка
  зважених за similarity голосів neighbors, що збігаються: кожен neighbor
  голосує за результат (звільнення протягом 12 місяців або пізніше), а
  neighbor з причиною — ще й за свою причину; збігаються голоси за більшу
  сторону результату і за `likely_reason`. Точна формула — у
  `docs/model2/CONTRACT.md`, розділ 3. Для однакових neighbors результат
  незмінний; для `insufficient_data` confidence і likely_reason не
  зберігаються. Це не відкалібрована ймовірність.

#### Acceptance criteria для вибірки сусідів

- Косинусний пошук повертає не більше K найближчих придатних профілів,
  відсортованих за similarity.
- Профілі іншого tenant ніколи не потрапляють до результату.
- Однакові значення similarity завжди мають однаковий порядок за
  `matched_employee_id`.
- Профілі з нульовою або від'ємною similarity, профілі працівників, які не
  мають статусу `exited`, і профілі, вектор яких побудовано з іншого шаблону
  тексту чи іншою моделлю, виключаються. Відсутність `EXIT_FEEDBACK` профіль
  не виключає.
- Поточний профіль кандидата виключається з історичної вибірки, якщо він
  присутній у базі.
- За кількох валідних feedback-записів для працівника використовується
  останній за `submitted_at`, а потім за `id`.

У відповіді UI потрібно розділяти:

- спостережувані факти;
- статистичні кореляції;
- прогноз;
- обмеження та рівень впевненості.

## 8. Безпека, приватність і якість

- SSO/OIDC для HR-користувачів; RBAC мінімум: `admin`, `hr_manager`, `analyst`, `viewer`.
- Tenant isolation перевіряється на рівні сервісу та PostgreSQL Row-Level Security.
- Шифрування даних під час передачі й у стані спокою; секрети зберігаються в Azure Key Vault.
- Audit log для перегляду резюме, створення feedback, запуску прогнозу та експорту даних.
- Retention policy для резюме, feedback і audit log; видалення/експорт даних має бути керованою операцією.
- Rate limiting, MIME/розмірна перевірка upload і антивірусна перевірка файлів.
- Моніторинг latency API, failed jobs, черги, model drift, coverage і fairness-метрик.
- Заборонити автоматичні кадрові дії на основі одного risk score; у UI показувати пояснення та ручне підтвердження HR.

## 9. Розгортання

```mermaid
flowchart TB
    subgraph Local["Local development"]
        D1[Dashboard container]
        D2[API container]
        D3[Worker container]
        D4[(PostgreSQL + pgvector)]
        D1 --> D2 --> D3 --> D4
    end

    subgraph Azure["Azure production"]
        FD[HTTPS ingress]
        APP[Container Apps/App Service]
        WORKER[Worker container]
        PG[(Azure Database for PostgreSQL)]
        BLOB[Blob Storage]
        KV[Key Vault]
        MON[Application Insights]
        FD --> APP
        APP --> WORKER
        APP --> PG
        WORKER --> PG
        APP --> BLOB
        WORKER --> BLOB
        APP --> KV
        WORKER --> KV
        APP --> MON
        WORKER --> MON
    end
```

CI/CD має виконувати lint, type checks, unit/integration tests, migration checks і сканування контейнерів до публікації образу. Міграції бази даних запускаються окремим контрольованим кроком перед rollout API.

## 10. Рекомендована структура бекенду

```text
backend/
  app/
    main.py                 # створення застосунку, обробники помилок
    api/
      deps.py               # токен доступу → організація і роль
      health.py
      v1/                   # resumes, jobs, employees, predictions
    core/                   # налаштування, помилки, request id, логи, токени
    domain/                 # статуси, довідник причин виходу
    services/
      resume_upload.py      # прийом файлу, ідемпотентність
      file_storage.py       # інтерфейс сховища і локальна реалізація
      job_queue.py          # черга на таблиці jobs
      resume_parser/        # Model 1: текст, маскування, профіль
      profile_text.py       # шаблон profile-text-v2
      embedding_service.py  # embedding-модель
      similarity_search.py  # пошук сусідів у pgvector
      prediction_service.py # Model 2
    workers/                # процес worker і задача parse_and_predict
    db/                     # ORM-моделі, сесія
    schemas/                # DTO і приклади для OpenAPI
  alembic/                  # міграції
  scripts/                  # seed, токени, демо, знімок OpenAPI
  benchmarks/               # вимірювання векторного пошуку
  tests/                    # автотести; tests/golden — еталонні резюме
  e2e/                      # наскрізний сценарій на запущеному стеку
frontend/
  src/                      # лише заготовка каталогів: api, components, pages, state
infra/
  docker/
docs/
```

`frontend/` поки містить лише порожню структуру каталогів, а `infra/azure/`
ще немає: дашборд і розгортання в Azure — наступні етапи.

Модулі взаємодіють через сервіси та DTO, а не напряму через ORM-моделі. Це спрощує тестування і майбутнє виділення worker/analytics у окремі сервіси.

## 11. Етапи реалізації

1. **Foundation:** Docker, FastAPI, конфігурація, міграції, tenant/RBAC, health checks.
2. **Profile ingestion:** upload, object storage, parsing job, `employees`/`resumes`.
3. **Vector search:** embeddings, pgvector index, tenant-scoped similarity queries.
4. **Feedback loop:** exit feedback, audit, dataset eligibility.
5. **Predictions:** Model 2 adapter, evidence, confidence, immutable prediction history.
6. **Dashboard/analytics:** статуси jobs, profile view, prediction explanation, correlations.
7. **Production hardening:** observability, retention, fairness evaluation, backup/restore та disaster recovery drill.

## 12. Стан реалізації після Epic 2

Працює наскрізний шлях: завантаження резюме → задача у черзі → профіль →
вектор → прогноз. Виміряні результати — у
[`EPIC2_RESULTS.md`](EPIC2_RESULTS.md).

### Автентифікація і доступ

- Кожен запит до `/api/v1` несе `Authorization: Bearer <JWT>`. Токен —
  HS256 JWT з полями `sub`, `tenant_id`, `role`, `exp`, підписаний секретом
  `AUTH_JWT_SECRET` (щонайменше 32 символи; без нього API не стартує).
- Організація береться лише з токена: ні тіло, ні параметри запиту її не
  задають. Чужий запис і неіснуючий запис дають однакову відповідь `404`.
- Ролі: `admin` і `hr_manager` можуть завантажувати резюме і створювати
  прогнози; `analyst` і `viewer` лише читають (`403` на запис).
- Це dev-токени: їх видає `scripts/dev_token.py`. Ті самі поля надасть
  SSO/OIDC, тож перехід на нього не змінить решту коду. Користувачів і
  вакансії поки створюють скриптами, API для них немає.

### Черга задач

- Черга — таблиця `jobs` у PostgreSQL. Worker забирає задачу запитом
  `SELECT … FOR UPDATE SKIP LOCKED`, тому кілька worker-ів не беруть одну
  задачу і не блокують один одного. Окремого брокера немає: одна база — одна
  транзакція на «зберегти результат і завершити задачу».
- Задача має статус (`queued`, `processing`, `completed`, `failed`), лічильник
  спроб, час наступної спроби й час, до якого її тримає worker. Збій, який
  може минути, повторюється із затримкою, що подвоюється (типово 3 спроби);
  документ, з якого не можна зробити профіль, завершує задачу одразу.
- Якщо worker зник, його задачу після спливу блокування забирає інший. Кожна
  зміна стану перевіряє, що задачу досі тримає та сама спроба.
- Повтор завантаження з тим самим `Idempotency-Key` повертає ту саму задачу.

### Сховище файлів

- Оригінал резюме лежить окремо від бази, за інтерфейсом `FileStorage`.
  Зараз це каталог (у Docker — том `resume_files`, спільний для `web` і
  `worker`); об'єктне сховище підключається як ще одна реалізація.
- Ключ файлу — `<tenant_id>/<resume_id>`. Назва файлу не зберігається і не
  логується. API оригінал не повертає.
- Приймаються PDF і DOCX до 5 МіБ; тип перевіряється за вмістом, а не за
  назвою чи заголовком.

### Профіль і вектор

- Model 1 зараз — локальний парсер на правилах і словниках
  (`local-rules-v1`), за інтерфейсом `ResumeParser`. Результат —
  `parsed-profile-v1`: hard skills, soft skills з цитатою, ролі з тривалістю,
  освіта. Імен, контактів, роботодавців і дат у профілі немає.
- Текст для векторизації складається за шаблоном `profile-text-v2`, одним
  для кандидата й історичного працівника: посада й департамент, досвід до
  найму, освіта, а для резюме ще й попередні ролі та навички. Стаж, дані про
  вихід, дохід і overtime у текст не входять.
- Вектор будує `sentence-transformers/all-MiniLM-L6-v2` зафіксованої ревізії
  (384 виміри, нормалізований). Модель вбудована в образ worker і читається
  без доступу до мережі.
- З кожним вектором зберігаються версія шаблону й модель. Model 2 порівнює
  кандидата лише з історією, зробленою тим самим шаблоном і моделлю.

### Спостережуваність

- Кожен рядок логу API і worker має `request_id` і `job_id`; з
  `LOG_FORMAT=json` рядок є JSON-об'єктом. Кроки задачі логують тривалість.
- `GET /health` перевіряє з'єднання з базою.

### Чого ще немає

| Заплановано в цільовій архітектурі | Стан |
|---|---|
| SSO/OIDC | dev-JWT; поля токена ті самі |
| Row-Level Security у PostgreSQL | ізоляція лише на рівні сервісу, покрита тестами |
| Об'єктне сховище, антивірусна перевірка, rate limiting | локальний том; перевірка типу й розміру |
| API для вакансій, користувачів і exit feedback | дані створюються скриптами |
| Дашборд і аналітика | не розпочато |
| Audit log, retention policy | не розпочато |
| Розгортання в Azure, сканування образів у CI | лише Docker Compose; CI: lint, міграції, тести |
| Калібрування `risk_score`, fairness-метрики | baseline у [`model2/OFFLINE_EVALUATION.md`](model2/OFFLINE_EVALUATION.md) |
