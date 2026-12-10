# Модель 2: контракт API прототипу (EP-01)

Документ описує погоджений контракт прогнозування Моделі 2. Машинне
джерело правди — OpenAPI, який генерує FastAPI:

- Swagger UI: <http://localhost:8000/docs>
- ReDoc: <http://localhost:8000/redoc>
- JSON: <http://localhost:8000/openapi.json>
- знімок у репозиторії: [`openapi.json`](openapi.json), оновлюється командою
  `python -m scripts.export_openapi` з каталогу `backend/`.

Прогноз є **інструментом підтримки рішення** і не може бути єдиною підставою
для відмови в наймі (див. `docs/ARCHITECTURE.md`, розділ 1).

## 1. Ендпоінти

| Метод і шлях | Призначення | Успіх | Помилки |
|---|---|---|---|
| `POST /api/v1/predictions/test-model2` | Запустити Модель 2 для кандидата та зберегти прогноз | `200` | `422`, `503` |
| `GET /api/v1/predictions/{prediction_id}?tenant_id=…` | Прочитати збережений прогноз своєї організації | `200` | `404`, `422` |
| `GET /health` | Перевірити API і з'єднання з PostgreSQL | `200` | `503` |

## 2. Запит `POST /api/v1/predictions/test-model2`

| Поле | Тип | Обов'язкове | Обмеження та зміст |
|---|---|---|---|
| `tenant_id` | UUID | так | Організація, в історії якої шукаються схожі профілі. Дані інших організацій ніколи не використовуються і не повертаються. |
| `employee_id` | UUID | так | Кандидат, який належить `tenant_id`. Виключається з пошуку. Кандидат іншої організації дає `422`. |
| `resume_id` | UUID | так | Резюме кандидата `employee_id` зі збереженим embedding. На нього посилається збережений прогноз. |
| `vacancy_id` | UUID | так | Вакансія, для якої оцінюються стаж і ризик. Повертається як `evidence.vacancy_id`; у прототипі не зберігається. |
| `candidate_embedding` | масив з 384 чисел | так | Вектор профілю з Моделі 1 (`sentence-transformers/all-MiniLM-L6-v2`, L2-нормалізований). Кожне значення скінченне і лежить у [-1, 1], вектор не нульовий. Розмірність має збігатися зі збереженим embedding резюме. Не зберігається. |
| `candidate_profile` | object або null | ні | Метадані профілю. Приймаються для сумісності, але Модель 2 їх не використовує і не зберігає. |

Інші поля заборонені (`additionalProperties: false`), тож будь-яке зайве поле
дає `422`.

Для сумісності зі старими клієнтами схема також приймає синоніми:
`embedding`, `profile_vector`, `input_vector` для `candidate_embedding` і
`job_id`, `job_reference` для `vacancy_id`. Синоніми не входять у погоджений
контракт, тож нові клієнти мають використовувати назви з таблиці.

Приклади запитів є в Swagger UI. Їхні ідентифікатори відповідають
демо-набору зі скрипта `scripts/demo_model2.py`, тож після одного запуску демо
кнопка «Try it out» працює на локальній базі.

## 3. Як рахується прогноз

**Придатний історичний профіль** має відповідати всім умовам:

- належить тій самій організації (`employees.tenant_id`) і не є кандидатом;
- має ненульовий embedding резюме з додатною косинусною схожістю до
  `candidate_embedding`;
- має відомий `tenure_months >= 0`;
- має непорожню причину в останньому exit feedback.

Якщо працівник має кілька резюме, використовується найсхожіше. Профілі
впорядковуються за спаданням схожості, а за однакової схожості — за
`employee_id`.

| Параметр | Значення | Зміст |
|---|---:|---|
| N (мінімум профілів) | 3 | Менше ніж N придатних профілів → `insufficient_data` |
| K (максимум профілів) | 10 | Скільки найближчих профілів іде в метрики і в `prediction_matches` |
| Профілів у `evidence.neighbors` | 5 | Топ-5 підтверджувальних збігів |
| Горизонт раннього звільнення | 12 міс. | Поріг для `risk_score` |
| Версія моделі | `weighted-neighbors-v1` | `predictions.model_version` |

Позначення: `sᵢ` — косинусна схожість i-го профілю, `tᵢ` — його стаж у
місяцях, i = 1…k, де k ≤ 10. Топ-m — перші m ≤ 5 профілів.

| Метрика | Формула | Одиниці | Округлення |
|---|---|---|---|
| `predicted_tenure` | Σ sᵢ·tᵢ / Σ sᵢ | місяці | 2 знаки |
| `risk_score` | Σ sᵢ (для tᵢ ≤ 12) / Σ sᵢ | безрозмірна частка в [0, 1] | 4 знаки |
| `likely_reason` | причина з найбільшою сумою sᵢ серед топ-m; за рівності — та, що трапилась вище в рейтингу, потім за алфавітом | текст з exit feedback | — |
| `confidence` | (Σ sᵢ топ-m профілів з причиною `likely_reason`) / m | безрозмірна в [0, 1] | 4 знаки |
| `similarity` | 1 − косинусна відстань pgvector | безрозмірна в (0, 1] | 4 знаки |

`risk_score` і `confidence` — детерміновані оцінки, а **не відкалібровані
ймовірності**.

## 4. Відповідь `200`

Обидва результати повертають HTTP `200` і зберігаються в базі.

| Поле | `completed` | `insufficient_data` |
|---|---|---|
| `prediction_id` | UUID збереженого запису | UUID збереженого запису |
| `status` | `completed` | `insufficient_data` |
| `predicted_tenure`, `risk_score`, `likely_reason`, `confidence` | значення за формулами з розділу 3 | завжди `null`: метрики ніколи не вигадуються |
| `evidence` | див. розділ 5 | див. розділ 5, без метрик |

Приклад `completed` (реальна відповідь демо, організація A):

```json
{
  "prediction_id": "<uuid>",
  "status": "completed",
  "predicted_tenure": 17.6,
  "risk_score": 0.5256,
  "likely_reason": "relocation",
  "evidence": {
    "schema_version": "prediction-evidence-v1",
    "status": "completed",
    "neighbors": [
      {"rank": 1, "employee_id": "de000000-0000-4000-8000-00000000a101", "similarity": 0.96, "matched_exit_reason": "relocation"},
      {"rank": 2, "employee_id": "de000000-0000-4000-8000-00000000a102", "similarity": 0.9231, "matched_exit_reason": "relocation"},
      {"rank": 3, "employee_id": "de000000-0000-4000-8000-00000000a103", "similarity": 0.8, "matched_exit_reason": "management"},
      {"rank": 4, "employee_id": "de000000-0000-4000-8000-00000000a104", "similarity": 0.7241, "matched_exit_reason": "career_growth"},
      {"rank": 5, "employee_id": "de000000-0000-4000-8000-00000000a105", "similarity": 0.6, "matched_exit_reason": "compensation"}
    ],
    "likely_reason": "relocation",
    "confidence": 0.3766,
    "vacancy_id": "de000000-0000-4000-8000-00000000c001",
    "model_version": "weighted-neighbors-v1"
  },
  "confidence": 0.3766
}
```

Приклад `insufficient_data` (організація B має лише 2 придатні профілі):

```json
{
  "prediction_id": "<uuid>",
  "status": "insufficient_data",
  "predicted_tenure": null,
  "risk_score": null,
  "likely_reason": null,
  "evidence": {
    "schema_version": "prediction-evidence-v1",
    "status": "insufficient_data",
    "neighbors": [
      {"rank": 1, "employee_id": "de000000-0000-4000-8000-00000000b101", "similarity": 1.0, "matched_exit_reason": "team_conflict"},
      {"rank": 2, "employee_id": "de000000-0000-4000-8000-00000000b102", "similarity": 0.96, "matched_exit_reason": "team_conflict"}
    ],
    "vacancy_id": "de000000-0000-4000-8000-00000000c001",
    "model_version": null
  },
  "confidence": null
}
```

## 5. Структура `evidence` (`prediction-evidence-v1`)

| Поле | Тип | Коли є | Зміст |
|---|---|---|---|
| `schema_version` | string | завжди | `prediction-evidence-v1` |
| `status` | string | завжди | Дублює верхній `status` |
| `neighbors` | масив, до 5 елементів | завжди | Топ-5 збігів за рангом. Для `insufficient_data` містить знайдені профілі, від 0 до 2. |
| `neighbors[].rank` | integer ≥ 1 | завжди | Позиція за спаданням схожості |
| `neighbors[].employee_id` | UUID | завжди | Історичний працівник тієї самої організації |
| `neighbors[].similarity` | number у (0, 1] | завжди | Косинусна схожість, 4 знаки |
| `neighbors[].matched_exit_reason` | string | завжди | Остання непорожня причина з exit feedback |
| `likely_reason` | string | лише `completed` | Дублює верхнє поле |
| `confidence` | number | лише `completed` | Дублює верхнє поле |
| `prediction` | object | необов'язкове | Додаткові дані предиктора; `weighted-neighbors-v1` його не заповнює |
| `vacancy_id` | UUID | лише у відповіді POST | Відлуння запиту, не зберігається |
| `model_version` | string або null | лише у відповіді POST | `weighted-neighbors-v1`; `null` для `insufficient_data` |

`predicted_tenure` і `risk_score` ніколи не потрапляють в `evidence`.
`GET /api/v1/predictions/{id}` повертає `evidence` у тому вигляді, в якому
його збережено, тобто без `vacancy_id` і `model_version`.

## 6. Помилки

Усі помилки API мають один формат — на будь-якому шляху і з будь-якої
причини: невалідний запит, неіснуючий маршрут, недозволений метод,
недоступна база даних чи непередбачений збій. Формат той самий, що в
`docs/ARCHITECTURE.md` (розділ 6):

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Human-readable explanation",
    "request_id": "uuid",
    "details": [{"loc": ["body", "employee_id"], "msg": "Field required", "type": "missing"}]
  }
}
```

`details` присутнє лише тоді, коли запит не пройшов валідацію схеми. Кожен
елемент має рівно три поля: `type`, `loc` і `msg`. Надіслані клієнтом дані у
відповідь не копіюються.

`request_id` — ідентифікатор запиту. Він повертається в заголовку
`X-Request-ID` кожної відповіді, зокрема успішної, і записується в лог
сервера разом з помилкою, тож за ним можна знайти запит. Клієнт може
передати власний UUID у заголовку `X-Request-ID` запиту. Значення, яке не є
UUID, сервер відкидає і генерує нове.

| HTTP | `code` | Коли | Що збережено |
|---|---|---|---|
| 422 | `VALIDATION_ERROR` | Немає поля або є зайве; невалідний UUID; вектор не з 384 значень, нульовий, з нескінченними значеннями чи значеннями поза [-1, 1] | Нічого |
| 422 | `VALIDATION_ERROR` | `employee_id` не належить `tenant_id`; `resume_id` не належить кандидату; резюме без embedding; розмірність вектора не збігається з резюме | Нічого |
| 404 | `NOT_FOUND` | Прогнозу немає або він належить іншій організації. Відповідь однакова в обох випадках, тож чужий запис не розкривається. Також будь-який неіснуючий маршрут. | — |
| 405 | `METHOD_NOT_ALLOWED` | Шлях існує, але не підтримує цей метод. Дозволені методи — у заголовку `Allow`. | — |
| 500 | `INTERNAL_ERROR` | Непередбачений збій. Текст помилки клієнту не повертається: його видно лише в лозі сервера за `request_id`. | Якщо збій стався до фіксації транзакції — нічого |
| 503 | `PERSISTENCE_ERROR` | Прогноз і збіги не вдалося зберегти атомарно | Нічого: транзакцію відкочено |
| 503 | `SERVICE_UNAVAILABLE` | `GET /health`: база даних не відповідає | — |

Інші статуси помилок, які може повернути фреймворк, мають `code`
`HTTP_ERROR` (4xx) або `INTERNAL_ERROR` (5xx). Приклади помилок прогнозу є в
Swagger UI.

## 7. Збереження та історія

- Кожен прийнятий POST створює **новий** рядок у `predictions` і по рядку на
  кожен збіг (до K = 10) у `prediction_matches` в одній транзакції.
  Повторний запит не змінює попередніх записів: історія лише доповнюється.
- `insufficient_data` теж зберігається: метрики `NULL`, `model_version` —
  `NULL`, знайдені збіги — у `prediction_matches`.
- View `prediction_results` об'єднує прогноз, організацію і збіги для
  перегляду історії:

  ```sql
  SELECT prediction_id, created_at, predicted_tenure, risk_score, confidence,
         likely_reason, matched_employee_id, similarity, matched_exit_reason
  FROM prediction_results
  WHERE tenant_id = :tenant_id AND candidate_employee_id = :employee_id
  ORDER BY created_at DESC, similarity DESC;
  ```

- У прототипі **не зберігаються** `vacancy_id`, `candidate_embedding` з
  запиту і `candidate_profile`.

## 8. Зміни контракту в тікеті 06

| Зміна | Було | Стало |
|---|---|---|
| Ідентифікатор прогнозу у відповіді | відсутній, тож GET не мав звідки взяти id | `prediction_id` у відповідях POST і GET |
| `employee_id`, `resume_id` у POST | в OpenAPI позначені як необов'язкові, хоча без них був `422` | обов'язкові в OpenAPI; без них — `422` з `details` |
| Формат помилок `404`, `503` і `422` з перевірки організації | `{"detail": {"code", "message"}}` | `{"error": {"code", "message", "request_id"}}`, як в ARCHITECTURE.md |
| Опис `evidence` | довільний object | схема `prediction-evidence-v1` з полями й обмеженнями |
| Одиниці й діапазони метрик | частково | у кожному полі OpenAPI та в цьому документі |

Відповідність контракту коду перевіряє `backend/tests/test_openapi_contract.py`.

## 9. Обмеження прототипу

- Автентифікації ще немає: `tenant_id` у запиті вважається вже авторизованим.
  У продукті організація має братися з SSO або токена (ARCHITECTURE.md,
  розділ 8).
- `risk_score` і `confidence` не відкалібровані на реальних даних.
- Векторний пошук наближений (HNSW-індекс pgvector). На 10 320 профілях однієї
  організації функція `find_similar_profiles`, яку викликає API, дає p95
  28 мс при recall@10 0,99, тобто зрідка замість одного з десяти найближчих
  профілів повертає наступний за схожістю. На завантаженій машині p95 доходив
  до межі 50 мс. Див.
  [`pgvector_10k_benchmark.md`](../benchmarks/pgvector_10k_benchmark.md).

## 10. Зміни контракту в EP-02

| Тікет | Що змінилося | Було | Стало |
|---|---|---|---|
| 1 | Формат помилок поза ендпоінтами прогнозу | Неіснуючий маршрут (`404`), недозволений метод (`405`) і `503` від `/health` поверталися як `{"detail": …}`. `503` від `/health` містив текст помилки драйвера БД. | Той самий конверт `{"error": {"code", "message", "request_id"}}`. Текст внутрішньої помилки клієнту не повертається. |
| 1 | `request_id` | Випадковий UUID, який був лише в тілі помилки | Ідентифікатор запиту: однаковий у тілі помилки, заголовку `X-Request-ID` і лозі сервера. Клієнт може передати свій UUID. |
| 1 | Повідомлення помилки валідації схеми | `The prediction request contains missing or invalid fields.` | `The request contains missing or invalid fields.` |
| 1 | `details` у помилці валідації | Крім `type`, `loc` і `msg`, містив `input` (копію надісланих даних) і `ctx` | Лише `type`, `loc`, `msg` |
| 1 | Коди помилок | `VALIDATION_ERROR`, `NOT_FOUND`, `PERSISTENCE_ERROR` | Додано `METHOD_NOT_ALLOWED`, `SERVICE_UNAVAILABLE`, `INTERNAL_ERROR`, `HTTP_ERROR` |
| 1 | Відповідь `GET /health` в OpenAPI | Довільний об'єкт | Схема `HealthResponse`; `503` описано як `ErrorResponse` |
