# Демо Моделі 2: результат запуску

Згенеровано `python -m scripts.demo_model2`. Не редагуйте вручну.

| Параметр | Значення |
|---|---|
| Час запуску (UTC) | 2026-12-03 13:26:03 |
| API | http://localhost:8000 (Hit&Quit API 0.1.0) |
| PostgreSQL | PostgreSQL 16.15 (Ubuntu 16.15-0ubuntu0.24.04.1) |
| pgvector | 0.6.0 |
| Alembic revision | c4e7a1d2f903 |
| Python / платформа | 3.13.18 / Linux-6.18.44-fc-v1157-x86_64-with-glibc2.39 |

**Підсумок: 33/33 перевірок пройдено — PASS.**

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
| A-07 (`de000000-0000-4000-8000-00000000a107`) | A | 0.9900 | 12 | — | very similar but has no exit feedback: not eligible |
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
| 1. Достатньо даних → completed | prediction_id повернуто | PASS | 876029d3-5a56-4ee3-8874-5c7fec2f237c |
| 1. Достатньо даних → completed | predicted_tenure = 17.6 міс. (еталонний розрахунок) | PASS | 17.6 |
| 1. Достатньо даних → completed | risk_score = 0.5256 (еталонний розрахунок) | PASS | 0.5256 |
| 1. Достатньо даних → completed | likely_reason = relocation | PASS | relocation |
| 1. Достатньо даних → completed | confidence = 0.3766 (еталонний розрахунок) | PASS | 0.3766 |
| 1. Достатньо даних → completed | evidence.neighbors — топ-5 у порядку спадання схожості | PASS | A-01, A-02, A-03, A-04, A-05 |
| 1. Достатньо даних → completed | evidence: schema_version, vacancy_id, model_version | PASS | {'schema_version': 'prediction-evidence-v1', 'vacancy_id': 'de000000-0000-4000-8000-00000000c001', 'model_version': 'weighted-neighbors-v1'} |
| 1. Достатньо даних → completed | Профіль без exit feedback (A-07) не використано, хоч він дуже схожий | PASS |  |
| 2. Замало даних → insufficient_data | HTTP 200 | PASS | 200 |
| 2. Замало даних → insufficient_data | status = insufficient_data | PASS | insufficient_data |
| 2. Замало даних → insufficient_data | Усі метрики null (нічого не вигадано) | PASS |  |
| 2. Замало даних → insufficient_data | evidence не містить метрик | PASS | ['model_version', 'neighbors', 'schema_version', 'status', 'vacancy_id'] |
| 2. Замало даних → insufficient_data | evidence.neighbors показує знайдені профілі (2 < N=3) | PASS | B-01, B-02 |
| 3. Ізоляція організацій | Профіль B-01 (схожість 1.0000 до кандидата A) відсутній у прогнозі A | PASS |  |
| 3. Ізоляція організацій | Усі збережені збіги прогнозу A належать організації A | PASS | 6 збігів |
| 3. Ізоляція організацій | POST з tenant_id організації B і кандидатом A → 422 VALIDATION_ERROR | PASS | 422 employee does not belong to the authorized tenant |
| 3. Ізоляція організацій | Відхилений запит нічого не зберіг | PASS | 1 → 1 |
| 3. Ізоляція організацій | GET прогнозу A з tenant_id організації B → 404 NOT_FOUND | PASS | 404 |
| 3. Ізоляція організацій | GET того ж прогнозу з tenant_id організації A → 200, ті самі метрики | PASS | 200 |
| 4. Історія прогнозів і підтверджувальні збіги | Повторний POST (інша вакансія) → HTTP 200 | PASS | 200 |
| 4. Історія прогнозів і підтверджувальні збіги | Створено новий запис, а не перезаписано старий | PASS | записів для кандидата A: 1 → 2 |
| 4. Історія прогнозів і підтверджувальні збіги | Перший прогноз і його збіги не змінились | PASS |  |
| 4. Історія прогнозів і підтверджувальні збіги | prediction_matches: 6 збігів (усі придатні, ≤ K=10) з еталонною схожістю | PASS | A-01=0.9600, A-02=0.9231, A-03=0.8000, A-04=0.7241, A-05=0.6000, A-06=0.4706 |
| 4. Історія прогнозів і підтверджувальні збіги | Причини виходу у збігах збігаються з exit feedback | PASS |  |
| 4. Історія прогнозів і підтверджувальні збіги | Збережені метрики дорівнюють відповіді API | PASS |  |
| 4. Історія прогнозів і підтверджувальні збіги | insufficient_data теж збережено: метрики NULL, 2 збіги | PASS | 2 збіги |
| 5. Помилка валідації | Вектор з 2 значень → 422 у форматі {error: {code, message, request_id, details}} | PASS | 422 |
| 5. Помилка валідації | Нічого не збережено | PASS | 2 → 2 |

## 1. Достатньо даних → completed

Запит:

```json
{
  "tenant_id": "de000000-0000-4000-8000-00000000a000",
  "employee_id": "de000000-0000-4000-8000-00000000a100",
  "resume_id": "de000000-0000-4000-8000-00000000a200",
  "vacancy_id": "de000000-0000-4000-8000-00000000c001",
  "candidate_embedding": "<384 values, non-zero: {0: 1.0}>"
}
```

Відповідь API:

```json
{
  "prediction_id": "876029d3-5a56-4ee3-8874-5c7fec2f237c",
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
    "confidence": 0.3766,
    "vacancy_id": "de000000-0000-4000-8000-00000000c001",
    "model_version": "weighted-neighbors-v1"
  },
  "confidence": 0.3766
}
```


## 2. Замало даних → insufficient_data

Запит:

```json
{
  "tenant_id": "de000000-0000-4000-8000-00000000b000",
  "employee_id": "de000000-0000-4000-8000-00000000b100",
  "resume_id": "de000000-0000-4000-8000-00000000b200",
  "vacancy_id": "de000000-0000-4000-8000-00000000c001",
  "candidate_embedding": "<384 values, non-zero: {0: 1.0}>"
}
```

Відповідь API:

```json
{
  "prediction_id": "926bf751-7220-408a-86dc-2acee34bf2a5",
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
    "vacancy_id": "de000000-0000-4000-8000-00000000c001",
    "model_version": null
  },
  "confidence": null
}
```


## 3. Ізоляція організацій

Запит з чужим tenant_id:

```json
{
  "tenant_id": "de000000-0000-4000-8000-00000000b000",
  "employee_id": "de000000-0000-4000-8000-00000000a100",
  "resume_id": "de000000-0000-4000-8000-00000000a200",
  "vacancy_id": "de000000-0000-4000-8000-00000000c001",
  "candidate_embedding": "<384 values, non-zero: {0: 1.0}>"
}
```

Відповідь API:

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "employee does not belong to the authorized tenant",
    "request_id": "18e01f75-58f7-4471-881c-3fd52a726191"
  }
}
```


## 3. Ізоляція організацій

GET /api/v1/predictions/876029d3-5a56-4ee3-8874-5c7fec2f237c?tenant_id=<B>:

```json
{
  "error": {
    "code": "NOT_FOUND",
    "message": "Prediction not found for the authorized tenant.",
    "request_id": "9d05f483-79d2-468e-8b87-200f1c7ba920"
  }
}
```


## 4. Історія прогнозів і підтверджувальні збіги

Останні записи `prediction_results` для кандидата A (`de000000-0000-4000-8000-00000000a100`):

| prediction_id | created_at (UTC) | predicted_tenure | risk_score | confidence | likely_reason | збігів |
|---|---|---:|---:|---:|---|---:|
| `3a665f72-d238-4e9f-957b-581cbe8895b0` | 2026-12-03 13:26:03 | 17.60 | 0.5256 | 0.3766 | relocation | 6 |
| `876029d3-5a56-4ee3-8874-5c7fec2f237c` | 2026-12-03 13:26:03 | 17.60 | 0.5256 | 0.3766 | relocation | 6 |

Збережені збіги прогнозу `3a665f72-d238-4e9f-957b-581cbe8895b0`:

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
    "message": "The prediction request contains missing or invalid fields.",
    "request_id": "18eb1a2e-915a-478f-83e9-469d5e12cf6c",
    "details": [
      {
        "type": "value_error",
        "loc": [
          "body"
        ],
        "msg": "Value error, candidate_embedding must contain exactly 384 values",
        "input": {
          "tenant_id": "de000000-0000-4000-8000-00000000a000",
          "employee_id": "de000000-0000-4000-8000-00000000a100",
          "resume_id": "de000000-0000-4000-8000-00000000a200",
          "vacancy_id": "de000000-0000-4000-8000-00000000c001",
          "candidate_embedding": [
            1.0,
            0.0
          ]
        },
        "ctx": {
          "error": {}
        }
      }
    ]
  }
}
```
