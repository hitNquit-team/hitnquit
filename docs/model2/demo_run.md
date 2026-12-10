# Демо Моделі 2: результат запуску

Згенеровано `python -m scripts.demo_model2`. Не редагуйте вручну.

| Параметр | Значення |
|---|---|
| Час запуску (UTC) | 2026-12-10 15:03:51 |
| API | http://127.0.0.1:8000 (Hit&Quit API 0.1.0) |
| PostgreSQL | PostgreSQL 16.16 (Debian 16.16-1.pgdg13+1) |
| pgvector | 1.0.0 |
| Alembic revision | d2b6f0a4c8e1 |
| Python / платформа | 3.12.10 / Windows-10-10.0.19045-SP0 |

**Підсумок: 43/43 перевірок пройдено — PASS.**

## Підготовлені профілі

| Профіль | Організація | Схожість до кандидата своєї організації | Стаж, міс. | Причина звільнення | Роль у демо |
|---|---|---:|---:|---|---|
| A-00 (`de000000-0000-4000-8000-00000000a100`) | A | — | — | — | candidate of organisation A |
| A-01 (`de000000-0000-4000-8000-00000000a101`) | A | 0.9600 | 6 | relocation | left early |
| A-02 (`de000000-0000-4000-8000-00000000a102`) | A | 0.9231 | 8 | relocation | left early |
| A-03 (`de000000-0000-4000-8000-00000000a103`) | A | 0.8000 | 30 | management | long tenure |
| A-04 (`de000000-0000-4000-8000-00000000a104`) | A | 0.7241 | 40 | career_growth | long tenure |
| A-05 (`de000000-0000-4000-8000-00000000a105`) | A | 0.6000 | 18 | compensation | medium tenure |
| A-06 (`de000000-0000-4000-8000-00000000a106`) | A | 0.4706 | 4 | relocation | 6th match: metrics only, not in top 5 |
| A-07 (`de000000-0000-4000-8000-00000000a107`) | A | 0.9900 | 12 | — | very similar but still employed: not eligible |
| B-00 (`de000000-0000-4000-8000-00000000b100`) | B | — | — | — | candidate of organisation B |
| B-01 (`de000000-0000-4000-8000-00000000b101`) | B | 1.0000 | 3 | team_conflict | identical to A's candidate (similarity 1.0): must never reach A |
| B-02 (`de000000-0000-4000-8000-00000000b102`) | B | 0.9600 | 5 | team_conflict | left early |

Профіль B-01 має схожість 1.0000 до кандидата A: він схожіший за будь-який профіль організації A.

## Перевірки

| Сценарій | Перевірка | Результат | Деталі |
|---|---|---|---|
| 0. Середовище | GET /health → healthy, database connected | PASS | 200 |
| 0. Середовище | OpenAPI описує POST /api/v1/predictions/test-model2 | PASS | 0.1.0 |
| 1. Достатньо даних → completed | HTTP 200 | PASS | 200 |
| 1. Достатньо даних → completed | Відповідь відповідає схемі Model2PredictionResponse | PASS |  |
| 1. Достатньо даних → completed | status = completed | PASS | completed |
| 1. Достатньо даних → completed | prediction_id повернуто | PASS | 67c95594-e195-4468-9e8a-ac6d7956f901 |
| 1. Достатньо даних → completed | predicted_tenure = 17.6 міс. (еталонний розрахунок) | PASS | 17.6 |
| 1. Достатньо даних → completed | risk_score = 0.5256 (еталонний розрахунок) | PASS | 0.5256 |
| 1. Достатньо даних → completed | likely_reason = relocation | PASS | relocation |
| 1. Достатньо даних → completed | confidence = 0.4007 (еталонний розрахунок) | PASS | 0.4007 |
| 1. Достатньо даних → completed | evidence.neighbors — топ-5 у порядку спадання схожості | PASS | A-01, A-02, A-03, A-04, A-05 |
| 1. Достатньо даних → completed | evidence: schema_version, vacancy_id, model_version | PASS | {'schema_version': 'prediction-evidence-v1', 'vacancy_id': 'de000000-0000-4000-8000-00000000c001', 'model_version': 'weighted-neighbors-v2'} |
| 1. Достатньо даних → completed | Профіль чинного працівника (A-07) не використано, хоч він дуже схожий | PASS |  |
| 2. Замало даних → insufficient_data | HTTP 200 | PASS | 200 |
| 2. Замало даних → insufficient_data | status = insufficient_data | PASS | insufficient_data |
| 2. Замало даних → insufficient_data | Усі метрики null (нічого не вигадано) | PASS |  |
| 2. Замало даних → insufficient_data | evidence не містить метрик | PASS | ['model_version', 'neighbors', 'schema_version', 'status', 'vacancy_id'] |
| 2. Замало даних → insufficient_data | evidence.neighbors показує знайдені профілі (2 < N=3) | PASS | B-01, B-02 |
| 3. Ізоляція організацій | Профіль B-01 (схожість 1.0000 до кандидата A) відсутній у прогнозі A | PASS |  |
| 3. Ізоляція організацій | Усі збережені збіги прогнозу A належать організації A | PASS | 6 збігів |
| 3. Ізоляція організацій | POST з токеном організації B і кандидатом A → 404 NOT_FOUND | PASS | 404 Employee not found for the authorized tenant. |
| 3. Ізоляція організацій | Відповідь та сама, що й для кандидата, якого не існує (наявність запису не розкрито) | PASS | 404 |
| 3. Ізоляція організацій | POST з токеном організації A і вакансією організації B → 404 NOT_FOUND | PASS | 404 Vacancy not found for the authorized tenant. |
| 3. Ізоляція організацій | tenant_id у тілі запиту не приймається → 422 VALIDATION_ERROR | PASS | 422 |
| 3. Ізоляція організацій | Відхилені запити нічого не зберегли | PASS | 3 → 3 |
| 3. Ізоляція організацій | GET прогнозу A з токеном організації B → 404 NOT_FOUND | PASS | 404 |
| 3. Ізоляція організацій | GET того ж прогнозу з токеном організації A → 200, відповідь та сама, що у POST | PASS | 200 |
| 4. Історія прогнозів і підтверджувальні збіги | Повторний POST (інша вакансія) → HTTP 200 | PASS | 200 |
| 4. Історія прогнозів і підтверджувальні збіги | Створено новий запис, а не перезаписано старий | PASS | записів для кандидата A: 3 → 4 |
| 4. Історія прогнозів і підтверджувальні збіги | Перший прогноз і його збіги не змінились | PASS |  |
| 4. Історія прогнозів і підтверджувальні збіги | Кожен прогноз зберігає свою вакансію (predictions.vacancy_id) | PASS | de000000-0000-4000-8000-00000000c001, de000000-0000-4000-8000-00000000c002 |
| 4. Історія прогнозів і підтверджувальні збіги | prediction_matches: 6 збігів (усі придатні, ≤ K=10) з еталонною схожістю | PASS | A-01=0.9600, A-02=0.9231, A-03=0.8000, A-04=0.7241, A-05=0.6000, A-06=0.4706 |
| 4. Історія прогнозів і підтверджувальні збіги | Причини виходу у збігах збігаються з exit feedback | PASS |  |
| 4. Історія прогнозів і підтверджувальні збіги | Збережені метрики дорівнюють відповіді API | PASS |  |
| 4. Історія прогнозів і підтверджувальні збіги | insufficient_data теж збережено: метрики NULL, 2 збіги | PASS | 2 збіги |
| 5. Помилка валідації | Вектор з 2 значень → 422 у форматі {error: {code, message, request_id, details}} | PASS | 422 |
| 5. Помилка валідації | Нічого не збережено | PASS | 4 → 4 |
| 6. Доступ: токен і роль | POST без токена → 401 UNAUTHORIZED | PASS | 401 |
| 6. Доступ: токен і роль | POST з токеном, у якого зіпсовано підпис → 401 UNAUTHORIZED | PASS | 401 |
| 6. Доступ: токен і роль | POST з роллю viewer (лише читання) → 403 FORBIDDEN | PASS | 403 |
| 6. Доступ: токен і роль | Відхилені запити нічого не зберегли | PASS | 4 → 4 |
| 6. Доступ: токен і роль | GET прогнозу без токена → 401 UNAUTHORIZED | PASS | 401 |
| 6. Доступ: токен і роль | GET прогнозу з роллю viewer своєї організації → 200 | PASS | 200 |

## 1. Достатньо даних → completed

Запит (токен організації A, роль hr_manager):

```json
{
  "employee_id": "de000000-0000-4000-8000-00000000a100",
  "resume_id": "de000000-0000-4000-8000-00000000a200",
  "vacancy_id": "de000000-0000-4000-8000-00000000c001",
  "candidate_embedding": "<384 values, non-zero: {0: 1.0}>"
}
```

Відповідь API:

```json
{
  "prediction_id": "67c95594-e195-4468-9e8a-ac6d7956f901",
  "status": "completed",
  "predicted_tenure": 17.6,
  "risk_score": 0.5256,
  "likely_reason": "relocation",
  "evidence": {
    "schema_version": "prediction-evidence-v1",
    "status": "completed",
    "neighbors": [
      {
        "rank": 1,
        "employee_id": "de000000-0000-4000-8000-00000000a101",
        "similarity": 0.96,
        "matched_exit_reason": "relocation"
      },
      {
        "rank": 2,
        "employee_id": "de000000-0000-4000-8000-00000000a102",
        "similarity": 0.9231,
        "matched_exit_reason": "relocation"
      },
      {
        "rank": 3,
        "employee_id": "de000000-0000-4000-8000-00000000a103",
        "similarity": 0.8,
        "matched_exit_reason": "management"
      },
      {
        "rank": 4,
        "employee_id": "de000000-0000-4000-8000-00000000a104",
        "similarity": 0.7241,
        "matched_exit_reason": "career_growth"
      },
      {
        "rank": 5,
        "employee_id": "de000000-0000-4000-8000-00000000a105",
        "similarity": 0.6,
        "matched_exit_reason": "compensation"
      }
    ],
    "likely_reason": "relocation",
    "confidence": 0.4007,
    "vacancy_id": "de000000-0000-4000-8000-00000000c001",
    "model_version": "weighted-neighbors-v2"
  },
  "confidence": 0.4007
}
```


## 2. Замало даних → insufficient_data

Запит (токен організації B, роль hr_manager):

```json
{
  "employee_id": "de000000-0000-4000-8000-00000000b100",
  "resume_id": "de000000-0000-4000-8000-00000000b200",
  "vacancy_id": "de000000-0000-4000-8000-00000000c101",
  "candidate_embedding": "<384 values, non-zero: {0: 1.0}>"
}
```

Відповідь API:

```json
{
  "prediction_id": "277d8717-4096-49d8-aaa9-58124cbb208b",
  "status": "insufficient_data",
  "predicted_tenure": null,
  "risk_score": null,
  "likely_reason": null,
  "evidence": {
    "schema_version": "prediction-evidence-v1",
    "status": "insufficient_data",
    "neighbors": [
      {
        "rank": 1,
        "employee_id": "de000000-0000-4000-8000-00000000b101",
        "similarity": 1.0,
        "matched_exit_reason": "team_conflict"
      },
      {
        "rank": 2,
        "employee_id": "de000000-0000-4000-8000-00000000b102",
        "similarity": 0.96,
        "matched_exit_reason": "team_conflict"
      }
    ],
    "vacancy_id": "de000000-0000-4000-8000-00000000c101",
    "model_version": null
  },
  "confidence": null
}
```


## 3. Ізоляція організацій

Запит з токеном організації B про кандидата організації A:

```json
{
  "employee_id": "de000000-0000-4000-8000-00000000a100",
  "resume_id": "de000000-0000-4000-8000-00000000a200",
  "vacancy_id": "de000000-0000-4000-8000-00000000c101",
  "candidate_embedding": "<384 values, non-zero: {0: 1.0}>"
}
```

Відповідь API:

```json
{
  "error": {
    "code": "NOT_FOUND",
    "message": "Employee not found for the authorized tenant.",
    "request_id": "58746b96-3249-4085-82b0-72b5dd5f288e"
  }
}
```


## 3. Ізоляція організацій

GET /api/v1/predictions/67c95594-e195-4468-9e8a-ac6d7956f901 з токеном організації B:

```json
{
  "error": {
    "code": "NOT_FOUND",
    "message": "Prediction not found for the authorized tenant.",
    "request_id": "03562ba0-2b1a-49f3-af01-d4cbee7330ac"
  }
}
```


## 4. Історія прогнозів і підтверджувальні збіги

Останні записи `prediction_results` для кандидата A (`de000000-0000-4000-8000-00000000a100`):

| prediction_id | created_at (UTC) | predicted_tenure | risk_score | confidence | likely_reason | збігів |
|---|---|---:|---:|---:|---|---:|
| `ce1ae50f-6c30-4c50-a9a9-11dc15c3f259` | 2026-12-10 15:03:52 | 17.60 | 0.5256 | 0.4007 | relocation | 6 |
| `67c95594-e195-4468-9e8a-ac6d7956f901` | 2026-12-10 15:03:51 | 17.60 | 0.5256 | 0.4007 | relocation | 6 |
| `45797eb5-22c3-4c92-962f-e756a313d3e9` | 2026-12-10 14:44:49 | 17.60 | 0.5256 | 0.4007 | relocation | 6 |
| `71fbb08a-e72c-426b-a848-e5a53241cf0d` | 2026-12-10 14:44:49 | 17.60 | 0.5256 | 0.4007 | relocation | 6 |

Збережені збіги прогнозу `ce1ae50f-6c30-4c50-a9a9-11dc15c3f259`:

| Ранг | Профіль | similarity | matched_exit_reason |
|---:|---|---:|---|
| 1 | A-01 (`de000000-0000-4000-8000-00000000a101`) | 0.9600 | relocation |
| 2 | A-02 (`de000000-0000-4000-8000-00000000a102`) | 0.9231 | relocation |
| 3 | A-03 (`de000000-0000-4000-8000-00000000a103`) | 0.8000 | management |
| 4 | A-04 (`de000000-0000-4000-8000-00000000a104`) | 0.7241 | career_growth |
| 5 | A-05 (`de000000-0000-4000-8000-00000000a105`) | 0.6000 | compensation |
| 6 | A-06 (`de000000-0000-4000-8000-00000000a106`) | 0.4706 | relocation |


## 5. Помилка валідації

Відповідь API:

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "The request contains missing or invalid fields.",
    "request_id": "84718158-aa38-4be5-82f9-e902e5640bff",
    "details": [
      {
        "type": "value_error",
        "loc": [
          "body"
        ],
        "msg": "Value error, candidate_embedding must contain exactly 384 values"
      }
    ]
  }
}
```


## 6. Доступ: токен і роль

Відповідь API без токена:

```json
{
  "error": {
    "code": "UNAUTHORIZED",
    "message": "An access token is required.",
    "request_id": "fda22f3e-afa6-40db-84c7-e662fce2ac87"
  }
}
```
