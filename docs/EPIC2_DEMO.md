# Epic 2: запис демонстрації

Згенеровано `python -m scripts.demo_epic2 --report ../docs/EPIC2_DEMO.md`. Резюме синтетичні
(`backend/tests/golden/resumes/dev`), історія — з HR-датасетів після `seed`.

| Параметр | Значення |
|---|---|
| Дата запуску (UTC) | 2026-12-10 15:03 |
| API | http://127.0.0.1:8000 |
| Alembic revision | d2b6f0a4c8e1 |
| Організація з історією | Example organisation: 1490 профілів, з них 247 звільнених |
| Вакансія | Sales Executive, Sales |
| Результат | **23/23 перевірок — PASS** |

## 1. Три резюме: задача, профіль, прогноз

### Резюме `r02_sales.pdf`

  [PASS] Завантаження прийнято: 202 — 202, 338 мс
  [PASS] Задача завершена: completed — completed, спроб 1, 1.8 с від завантаження
  [PASS] Профіль після розбору збережено

- Профіль: `parsed-profile-v1`, парсер `local-rules-v1`
- Заголовок: Senior Account Executive
- Hard skills (10): B2B Sales, Cold Calling, Contract Negotiation, CRM, HubSpot, Lead Generation, Microsoft Excel, Microsoft PowerPoint, Sales Forecasting, Salesforce
- Soft skills: Active Listening
- Ролі: Senior Account Executive (58 міс.); Account Executive (33 міс.); Business Development Representative (29 міс.); Sales Assistant (24 міс.)
- Досвід загалом: 144 міс.
- Шаблон тексту `profile-text-v2`, модель `sentence-transformers/all-MiniLM-L6-v2@1110a243fdf4706b3f48f1d95db1a4f5529b4d41`

  [PASS] Прогноз completed щонайменше з 3 сусідами — completed, сусідів у evidence: 5

- Прогноз: стаж 74.32 міс., ризик раннього звільнення 0.0, впевненість 0.8138, ймовірна причина: немає в історії
- Модель `weighted-neighbors-v2`, evidence `prediction-evidence-v1`
- Найближчі історичні профілі:

  | № | Працівник | Схожість | Причина виходу |
  |---:|---|---:|---|
  | 1 | `09e35568-1d78-5f8e-aec7-8c28e3a8c946` | 0.8176 | — |
  | 2 | `3fd52307-14c3-5596-99b2-6c462470a24e` | 0.8158 | — |
  | 3 | `dd31b9ad-0096-5548-a529-2964bbd379a5` | 0.8158 | — |
  | 4 | `88dd1e47-17c0-5f0d-b8c9-cb9118f6dbc9` | 0.8115 | — |
  | 5 | `c2d59fe2-9260-525b-9009-45f85f5bede6` | 0.8081 | — |

### Резюме `r04_finance.docx`

  [PASS] Завантаження прийнято: 202 — 202, 63 мс
  [PASS] Задача завершена: completed — completed, спроб 1, 1.8 с від завантаження
  [PASS] Профіль після розбору збережено

- Профіль: `parsed-profile-v1`, парсер `local-rules-v1`
- Заголовок: Finance Controller
- Hard skills (18): Account Reconciliation, Accounts Payable, Budgeting, Cash Management, Financial Analysis, Financial Reporting, Fixed Assets, Forecasting, General Ledger, IFRS, Microsoft Excel, Month-End Close, Pivot Tables, Power BI, Power Query, SAP, VAT, VLOOKUP
- Soft skills: —
- Ролі: Finance Controller (68 міс.); Senior Accountant (44 міс.); Accountant (66 міс.); Accounts Payable Clerk (29 міс.)
- Досвід загалом: 207 міс.
- Шаблон тексту `profile-text-v2`, модель `sentence-transformers/all-MiniLM-L6-v2@1110a243fdf4706b3f48f1d95db1a4f5529b4d41`

  [PASS] Прогноз completed щонайменше з 3 сусідами — completed, сусідів у evidence: 5

- Прогноз: стаж 36.23 міс., ризик раннього звільнення 0.1987, впевненість 0.7444, ймовірна причина: немає в історії
- Модель `weighted-neighbors-v2`, evidence `prediction-evidence-v1`
- Найближчі історичні профілі:

  | № | Працівник | Схожість | Причина виходу |
  |---:|---|---:|---|
  | 1 | `aaff5cb3-dc28-550e-9e10-dcefe70c3334` | 0.7560 | — |
  | 2 | `c2d59fe2-9260-525b-9009-45f85f5bede6` | 0.7553 | — |
  | 3 | `610b66ef-2a17-5a9d-a409-d23fa33bdeea` | 0.7372 | — |
  | 4 | `7561d2be-7bbd-5ca7-8a32-15354fa9bd8b` | 0.7369 | — |
  | 5 | `866066a2-07ef-5b85-ab64-90790ce01004` | 0.7369 | — |

### Резюме `r01_software.pdf`

  [PASS] Завантаження прийнято: 202 — 202, 39 мс
  [PASS] Задача завершена: completed — completed, спроб 1, 1.4 с від завантаження
  [PASS] Профіль після розбору збережено

- Профіль: `parsed-profile-v1`, парсер `local-rules-v1`
- Заголовок: Senior Backend Engineer
- Hard skills (26): Amazon Web Services, Apache Kafka, Django, Docker, Elasticsearch, FastAPI, Git, GitHub Actions, Go, Grafana, gRPC, JavaScript, Jenkins, jQuery, Kubernetes, Linux, MySQL, PHP, PostgreSQL, pytest, Python, React, Redis, REST API, SQL, Terraform
- Soft skills: Mentoring
- Ролі: Senior Backend Engineer (57 міс.); Backend Engineer (38 міс.); Software Engineer (28 міс.); Junior Web Developer (22 міс.); Software Engineering Intern (3 міс.)
- Досвід загалом: 148 міс.
- Шаблон тексту `profile-text-v2`, модель `sentence-transformers/all-MiniLM-L6-v2@1110a243fdf4706b3f48f1d95db1a4f5529b4d41`

  [PASS] Прогноз completed щонайменше з 3 сусідами — completed, сусідів у evidence: 5

- Прогноз: стаж 61.24 міс., ризик раннього звільнення 0.0994, впевненість 0.6243, ймовірна причина: немає в історії
- Модель `weighted-neighbors-v2`, evidence `prediction-evidence-v1`
- Найближчі історичні профілі:

  | № | Працівник | Схожість | Причина виходу |
  |---:|---|---:|---|
  | 1 | `98ebf512-f666-503b-bbf2-c7299ee79120` | 0.6361 | — |
  | 2 | `c8b64a54-7864-5a70-81c8-7312e4802f16` | 0.6292 | — |
  | 3 | `a92628fc-438a-5a40-a698-89bdd34d894d` | 0.6212 | — |
  | 4 | `17a0f5c3-319d-562f-9f72-2947772c12fc` | 0.6183 | — |
  | 5 | `200934ee-76f1-5475-b6f3-7394fc3c7626` | 0.6165 | — |

## 2. Ідемпотентність, брак історії, ізоляція

### Повтор завантаження з тим самим Idempotency-Key

  [PASS] Повтор повертає ту саму задачу — 33871a03-fe48-484a-be77-f920dd616f57
  [PASS] Задачу не виконано вдруге — спроб 1

### Організація без історії

  [PASS] Завантаження прийнято: 202 — 202
  [PASS] Задача завершена без помилки — completed
  [PASS] Прогноз insufficient_data, метрики не вигадано — insufficient_data

### Чужа організація і запит без токена

  [PASS] задача: власник 200, чужа організація 404 — 200 / 404 NOT_FOUND
  [PASS] профіль: власник 200, чужа організація 404 — 200 / 404 NOT_FOUND
  [PASS] прогноз: власник 200, чужа організація 404 — 200 / 404 NOT_FOUND
  [PASS] Без токена: 401 — 401
  [PASS] Роль viewer не може завантажувати: 403 — 403
  [PASS] Чужа вакансія: 404 — 404
