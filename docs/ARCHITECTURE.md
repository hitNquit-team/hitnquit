# Hit&Quit: технічна архітектура

## 1. Призначення та межі MVP

Hit&Quit — внутрішня B2B SaaS-платформа для HR. Вона поєднує:

1. структурований профіль кандидата, отриманий з резюме;
2. векторний пошук подібних профілів у внутрішній історії;
3. exit feedback працівників;
4. пояснювану аналітику факторів, пов'язаних із ризиком звільнення.

Система має бути **інструментом підтримки рішення**, а не автоматичним фільтром кандидатів. Прогноз не повинен бути єдиною підставою для відмови в наймі. Для кожного прогнозу потрібно зберігати джерела сигналів, версію моделі та рівень впевненості.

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
| **Job Queue** | Надійна передача довгих задач worker-у; повтори та статуси задач |
| **AI Worker** | Витягування skills/history, створення embedding, пошук схожих профілів, розрахунок прогнозу |
| **PostgreSQL + pgvector** | Джерело істини для бізнес-даних, audit trail і similarity search |
| **Analytics module** | Агрегації за причинами виходу, tenure, періодами, ролями та підрозділами |
| **Object storage** | Зберігання оригіналів резюме окремо від структурованих ідентифікаційних даних; доступ за короткоживучими URL |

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
    API->>API: Валідація типу, розміру та tenant
    API->>DB: Створює employee/resume зі статусом processing
    API->>Q: Створює parse_and_predict job
    API-->>UI: 202 Accepted + job_id
    Q->>W: Передає job
    W->>W: Model 1: parse skills/history
    W->>W: Створює embedding профілю
    W->>DB: Зберігає parsed_skills та embedding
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
    EMPLOYEES {
        uuid id PK
        uuid tenant_id FK
        text status
        date hire_date
        date exit_date
    }
    RESUMES {
        uuid id PK
        uuid employee_id FK
        jsonb parsed_skills
        vector embedding
        text source_uri
        text parser_version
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
| `GET /api/v1/employees/{id}` | Отримати профіль і статус | `200 employee DTO` |
| `POST /api/v1/employees/{id}/feedback` | Додати exit feedback | `201 feedback DTO` |
| `POST /api/v1/predictions/test-model2` | Виконати Model 2 і атомарно зберегти prediction + prediction matches | `200 prediction DTO` або задокументована помилка |
| `GET /api/v1/predictions/{prediction_id}` | Прочитати один незмінний prediction у межах tenant із токена доступу | `200 prediction DTO` або `404` |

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
    main.py
    api/v1/
      resumes.py
      employees.py
      analytics.py
      jobs.py
    domain/
      employees/
      feedback/
      predictions/
    services/
      resume_parser.py
      embedding_service.py
      prediction_service.py
      analytics_service.py
    workers/
      tasks.py
    db/
      models.py
      repositories/
      migrations/
    schemas/
    core/
  tests/
frontend/
  src/
    pages/
    components/
    api/
    state/
infra/
  docker/
  azure/
```

Модулі взаємодіють через сервіси та DTO, а не напряму через ORM-моделі. Це спрощує тестування і майбутнє виділення worker/analytics у окремі сервіси.

## 11. Етапи реалізації

1. **Foundation:** Docker, FastAPI, конфігурація, міграції, tenant/RBAC, health checks.
2. **Profile ingestion:** upload, object storage, parsing job, `employees`/`resumes`.
3. **Vector search:** embeddings, pgvector index, tenant-scoped similarity queries.
4. **Feedback loop:** exit feedback, audit, dataset eligibility.
5. **Predictions:** Model 2 adapter, evidence, confidence, immutable prediction history.
6. **Dashboard/analytics:** статуси jobs, profile view, prediction explanation, correlations.
7. **Production hardening:** observability, retention, fairness evaluation, backup/restore та disaster recovery drill.
