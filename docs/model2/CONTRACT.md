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
| `POST /api/v1/predictions/test-model2` | **Debug-ендпоінт.** Запустити Модель 2 для переданого вектора та зберегти прогноз. Працює лише з `ENABLE_MODEL2_DEBUG_ENDPOINT=true` | `200` | `401`, `403`, `404`, `422`, `503` |
| `GET /api/v1/predictions/{prediction_id}` | Прочитати збережений прогноз своєї організації | `200` | `401`, `404`, `422` |
| `GET /health` | Перевірити API і з'єднання з PostgreSQL | `200` | `503` |

Основний шлях продукту — завантаження резюме: `POST /api/v1/resumes/upload`,
стан задачі `GET /api/v1/jobs/{job_id}` і профіль кандидата
`GET /api/v1/employees/{employee_id}`. Їх описано в окремому документі:
[`docs/ingestion/CONTRACT.md`](../ingestion/CONTRACT.md).

`POST /api/v1/predictions/test-model2` лишився як засіб налагодження Моделі 2:
він приймає готовий вектор замість резюме. Типово його вимкнено; без прапорця
`ENABLE_MODEL2_DEBUG_ENDPOINT=true` маршруту не існує і його немає в OpenAPI
запущеного сервісу. Знімок `openapi.json` у репозиторії завжди містить його.

### Автентифікація та організація

Кожен запит до `/api/v1/*` має містити токен доступу в заголовку
`Authorization: Bearer <JWT>`. `GET /health`, Swagger UI, ReDoc і
`/openapi.json` токена не потребують.

Токен — JWT з підписом HS256 і такими claims:

| Claim | Зміст |
|---|---|
| `sub` | Хто викликає (довільний непорожній рядок) |
| `tenant_id` | UUID організації. **Єдине джерело організації запиту.** |
| `role` | `admin`, `hr_manager`, `analyst` або `viewer` |
| `exp` | Час, після якого токен не приймається |

- Організація береться лише з токена. Жоден ендпоінт не приймає `tenant_id` у
  тілі, рядку запиту чи шляху: зайве поле в тілі дає `422`, параметр рядка
  запиту ігнорується.
- Запис іншої організації для того, хто викликає, не існує: відповідь `404`
  така сама, як для ідентифікатора, якого немає взагалі.
- Створювати дані можуть ролі `admin` і `hr_manager`; `analyst` і `viewer`
  лише читають (на POST отримують `403`).
- Без токена, з простроченим токеном, чужим підписом чи без потрібного claim —
  `401` і заголовок `WWW-Authenticate: Bearer`. Причину відмови сервер не
  уточнює.

В EP-02 це токени розробки: їх підписує спільний ключ `AUTH_JWT_SECRET`
(щонайменше 32 символи), а видає команда з каталогу `backend/`:

```bash
python -m scripts.dev_token --tenant-id <uuid організації> --role hr_manager
```

Без `AUTH_JWT_SECRET` API не запускається. Ті самі claims надасть SSO/OIDC у
продукті (ARCHITECTURE.md, розділ 8), тож решта застосунку від способу видачі
токена не залежить.

## 2. Запит `POST /api/v1/predictions/test-model2`

| Поле | Тип | Обов'язкове | Обмеження та зміст |
|---|---|---|---|
| `employee_id` | UUID | так | Кандидат організації з токена. Виключається з пошуку. Кандидат іншої організації дає `404`. |
| `resume_id` | UUID | так | Резюме кандидата `employee_id` зі збереженим embedding. На нього посилається збережений прогноз. |
| `vacancy_id` | UUID | так | Вакансія організації з токена, для якої оцінюються стаж і ризик. Зберігається в `predictions.vacancy_id` і повертається як `evidence.vacancy_id`. Вакансія іншої організації дає `404`. |
| `candidate_embedding` | масив з 384 чисел | так | Вектор профілю з Моделі 1 (`sentence-transformers/all-MiniLM-L6-v2`, L2-нормалізований). Кожне значення скінченне і лежить у [-1, 1], вектор не нульовий. Розмірність має збігатися зі збереженим embedding резюме. Не зберігається. |
| `candidate_profile` | object або null | ні | Метадані профілю. Приймаються для сумісності, але Модель 2 їх не використовує і не зберігає. |

Поля `tenant_id` у запиті немає: схожі профілі шукаються лише в історії
організації з токена, дані інших організацій ніколи не використовуються і не
повертаються. Інші поля заборонені (`additionalProperties: false`), тож
будь-яке зайве поле, зокрема `tenant_id`, дає `422`.

Для сумісності зі старими клієнтами схема також приймає синоніми:
`embedding`, `profile_vector`, `input_vector` для `candidate_embedding` і
`job_id`, `job_reference` для `vacancy_id`. Синоніми не входять у погоджений
контракт, тож нові клієнти мають використовувати назви з таблиці.

Приклади запитів є в Swagger UI. Їхні ідентифікатори відповідають
демо-набору зі скрипта `scripts/demo_model2.py`, тож після одного запуску демо
кнопка «Try it out» працює на локальній базі. Перед цим натисніть
«Authorize» і вставте токен організації, яку називає приклад.

## 3. Як рахується прогноз

**Придатний історичний профіль** має відповідати всім умовам:

- належить тій самій організації (`employees.tenant_id`) і не є кандидатом;
- працівник звільнений: `employees.status = 'exited'`;
- має відомий `tenure_months >= 0`;
- має ненульовий embedding резюме з додатною косинусною схожістю до вектора
  кандидата;
- його вектор побудовано з того самого шаблону тексту профілю
  (`resumes.profile_text_version`) і тією самою embedding-моделлю
  (`resumes.embedding_model`), що й вектор кандидата. Вектори з різних
  шаблонів чи моделей не порівнюються: кандидат без сумісної історії отримує
  `insufficient_data`.

Причина звільнення **не обов'язкова**. Якщо в останньому exit feedback є
непорожня причина, вона впливає на `likely_reason` і `confidence`; на
`predicted_tenure` і `risk_score` причини не впливають. Реальні набори даних
причин не містять, тому вимога причини робила б усю реальну історію
непридатною.

Якщо працівник має кілька резюме, використовується найсхожіше. Профілі
впорядковуються за спаданням схожості, а за однакової схожості — за
`employee_id`.

| Параметр | Значення | Зміст |
|---|---:|---|
| N (мінімум профілів) | 3 | Менше ніж N придатних профілів → `insufficient_data` |
| K (максимум профілів) | 10 | Скільки найближчих профілів іде в метрики і в `prediction_matches` |
| Профілів у `evidence.neighbors` | 5 | Топ-5 підтверджувальних збігів |
| Горизонт раннього звільнення | 12 міс. | Поріг для `risk_score` |
| Версія моделі | `weighted-neighbors-v2` | `predictions.model_version`. Прогнози, збережені раніше, мають `weighted-neighbors-v1` і не перераховуються |

Позначення: `sᵢ` — косинусна схожість i-го профілю, `tᵢ` — його стаж у
місяцях, i = 1…k, де k ≤ 10. Топ-m — перші m ≤ 5 профілів.

| Метрика | Формула | Одиниці | Округлення |
|---|---|---|---|
| `predicted_tenure` | Σ sᵢ·tᵢ / Σ sᵢ | місяці | 2 знаки |
| `risk_score` | Σ sᵢ (для tᵢ ≤ 12) / Σ sᵢ | безрозмірна частка в [0, 1] | 4 знаки |
| `likely_reason` | причина з найбільшою сумою sᵢ серед тих топ-m профілів, що мають причину; за рівності — та, що трапилась вище в рейтингу, потім за алфавітом; `null`, якщо жоден з топ-m причини не має | текст з exit feedback або `null` | — |
| `confidence` | близькість × узгодженість, див. нижче | безрозмірна в [0, 1] | 4 знаки |
| `similarity` | 1 − косинусна відстань pgvector | безрозмірна в (0, 1] | 4 знаки |

`confidence` рахується лише з топ-m профілів:

- **близькість** = Σ sᵢ / m — наскільки схожа найближча історія;
- кожен профіль голосує вагою sᵢ за результат: «звільнився протягом 12
  місяців» або «пізніше». `O` — сума всіх таких голосів, `O_major` — більша
  з двох сторін;
- профіль з причиною звільнення додатково голосує вагою sᵢ за свою причину.
  `R` — сума цих голосів, `R_likely` — вага `likely_reason`. Якщо причин
  немає, `R = R_likely = 0`;
- **узгодженість** = (`O_major` + `R_likely`) / (`O` + `R`);
- `confidence` = близькість × узгодженість, обмежена відрізком [0, 1].

Оцінка висока, коли найближча історія і схожа на кандидата, і свідчить про
одне й те саме. Вона визначена й для історії без жодної причини звільнення.

`risk_score` і `confidence` — детерміновані оцінки, а **не відкалібровані
ймовірності**. `confidence` не можна показувати як «шанс, що прогноз
правильний»: результати перевірки на реальних даних — у
[`OFFLINE_EVALUATION.md`](OFFLINE_EVALUATION.md).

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
    "confidence": 0.4007,
    "vacancy_id": "de000000-0000-4000-8000-00000000c001",
    "model_version": "weighted-neighbors-v2"
  },
  "confidence": 0.4007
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
    "vacancy_id": "de000000-0000-4000-8000-00000000c101",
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
| `neighbors[].matched_exit_reason` | string або null | завжди | Остання непорожня причина з exit feedback; `null`, якщо причини немає |
| `likely_reason` | string або null | лише `completed` | Дублює верхнє поле |
| `confidence` | number | лише `completed` | Дублює верхнє поле |
| `prediction` | object | необов'язкове | Додаткові дані предиктора; `weighted-neighbors-v2` його не заповнює |
| `vacancy_id` | UUID | якщо прогноз має вакансію | Вакансія прогнозу з `predictions.vacancy_id`. Немає лише в записах, створених до EP-02. |
| `model_version` | string або null | завжди | `weighted-neighbors-v2` (у прогнозах, створених до тікета 5 EP-02, — `weighted-neighbors-v1`); `null` для `insufficient_data` |

`predicted_tenure` і `risk_score` ніколи не потрапляють в `evidence`.
`GET /api/v1/predictions/{id}` повертає те саме тіло, що й POST, який створив
прогноз: `vacancy_id` і `model_version` додаються з колонок запису.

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
| 401 | `UNAUTHORIZED` | Запит до `/api/v1/*` без токена або з токеном, який не пройшов перевірку (підпис, строк дії, claims). Перевіряється до читання тіла запиту, тож без токена відповідь не залежить від того, що надіслано. | Нічого |
| 403 | `FORBIDDEN` | Роль у токені не дозволяє операцію: `analyst` і `viewer` не можуть створювати прогнози | Нічого |
| 422 | `VALIDATION_ERROR` | Немає поля або є зайве (зокрема `tenant_id`); невалідний UUID; вектор не з 384 значень, нульовий, з нескінченними значеннями чи значеннями поза [-1, 1] | Нічого |
| 422 | `VALIDATION_ERROR` | Резюме без embedding; розмірність вектора не збігається з резюме | Нічого |
| 404 | `NOT_FOUND` | Кандидата, його резюме, вакансії чи прогнозу немає **або запис належить іншій організації**. Відповідь однакова в обох випадках, тож чужий запис не розкривається. Також будь-який неіснуючий маршрут. | Нічого |
| 405 | `METHOD_NOT_ALLOWED` | Шлях існує, але не підтримує цей метод. Дозволені методи — у заголовку `Allow`. | — |
| 409 | `CONFLICT` | Завантаження резюме: `Idempotency-Key` уже використано для іншого файлу чи вакансії | Нічого |
| 413 | `PAYLOAD_TOO_LARGE` | Тіло запиту перевищує ліміт (файл резюме — 5 MB). Діє для всіх шляхів | Нічого |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | Завантаження резюме: вміст файлу не є PDF або DOCX | Нічого |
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

- View має також колонку `vacancy_id`. Вакансія зберігається в
  `predictions.vacancy_id`; записи, створені до EP-02, мають там `NULL`.
- **Не зберігаються** `candidate_embedding` з запиту і `candidate_profile`.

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

- Токени доступу — це токени розробки зі спільним ключем HS256: немає входу
  користувача, відкликання токена та перевірки, що користувач із `sub` існує в
  таблиці `users`. У продукті токен має видавати SSO/OIDC (ARCHITECTURE.md,
  розділ 8).
- Вакансії та користувачі поки створюються лише в базі (скриптами): API для
  них у плані EP-02 немає.
- `risk_score` і `confidence` не відкалібровані на реальних даних. Offline-оцінка
  на реальній історії ([`OFFLINE_EVALUATION.md`](OFFLINE_EVALUATION.md))
  показує слабкий сигнал: перевага над прогнозом «медіана стажу» статистично
  не підтверджена.
- Рівна схожість на межі K трапляється часто, бо реальні профілі мають
  однакові тексти; порядок таких профілів визначає `employee_id`.
- Векторний пошук наближений (HNSW-індекс pgvector). На 10 560 профілях однієї
  організації функція `find_similar_profiles`, яку викликає API, дає p95
  21 мс при recall@10 0,99, тобто зрідка замість одного з десяти найближчих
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
| 2 | Автентифікація | Немає: будь-хто міг викликати API | Усі `/api/v1/*` вимагають `Authorization: Bearer <JWT>`; без токена — `401 UNAUTHORIZED` |
| 2 | Організація запиту | `tenant_id` у тілі POST і в рядку запиту GET | Лише з claim `tenant_id` токена. `tenant_id` у тілі — `422`; параметр GET прибрано |
| 2 | Ролі | Немає | POST дозволено ролям `admin` і `hr_manager`; інші отримують `403 FORBIDDEN` |
| 2 | Кандидат або резюме іншої організації в POST | `422 VALIDATION_ERROR` з текстом `employee does not belong to authorized tenant` | `404 NOT_FOUND`, як для запису, якого не існує |
| 2 | `vacancy_id` | Довільний UUID, не перевірявся і не зберігався | Має бути вакансією організації з токена (інакше `404`); зберігається в `predictions.vacancy_id` |
| 2 | `evidence` у відповіді GET | Без `vacancy_id` і `model_version` | Те саме тіло, що й у відповіді POST |
| 2 | Коди помилок | — | Додано `UNAUTHORIZED`, `FORBIDDEN` |
| 3 | Завантаження резюме | Немає: кандидата і резюме можна було створити лише скриптом | `POST /api/v1/resumes/upload` приймає PDF або DOCX і повертає `202` з `job_id` ([контракт](../ingestion/CONTRACT.md)) |
| 3 | Фонові задачі | Немає | `GET /api/v1/jobs/{job_id}`: стан `queued`, `processing`, `completed` або `failed` |
| 3 | Розмір тіла запиту | Не обмежувався | Запит, більший за ліміт, отримує `413 PAYLOAD_TOO_LARGE` на будь-якому шляху |
| 3 | Коди помилок | — | Додано `CONFLICT`, `PAYLOAD_TOO_LARGE`, `UNSUPPORTED_MEDIA_TYPE` |
| 5 | Придатний історичний профіль | Потрібна непорожня причина в exit feedback; статус працівника не перевірявся | Потрібен статус `exited`; причина необов'язкова; шаблон тексту профілю й embedding-модель мають збігатися з кандидатом |
| 5 | `likely_reason` і `evidence.neighbors[].matched_exit_reason` | Для `completed` завжди рядок | Можуть бути `null`, якщо історія не містить причин звільнення |
| 5 | `confidence` | Сума схожості топ-профілів з причиною `likely_reason`, поділена на m | Близькість × узгодженість результатів і причин (розділ 3); визначена без причин |
| 5 | Версія моделі | `weighted-neighbors-v1` | `weighted-neighbors-v2`. Формули `predicted_tenure` і `risk_score` не змінилися; збережені прогнози не перераховуються |
| 6 | `POST /api/v1/predictions/test-model2` | Завжди доступний | Debug-ендпоінт: лише з `ENABLE_MODEL2_DEBUG_ENDPOINT=true`, типово вимкнено |
| 6 | Результат задачі | Задачі лишалися `queued`: обробника не було | Worker виконує `parse_and_predict`; `GET /api/v1/jobs/{job_id}` повертає прогноз для `completed` |
| 6 | Коди помилок задачі | `INTERNAL_ERROR`, `WORKER_TIMEOUT` | Додано `UNREADABLE_DOCUMENT`, `PARSING_FAILED`, `EMBEDDING_FAILED`, `PREDICTION_FAILED` |
| 6 | Профіль кандидата | Немає | `GET /api/v1/employees/{employee_id}`: профіль `parsed-profile-v1` і стан обробки, без оригіналу резюме |
