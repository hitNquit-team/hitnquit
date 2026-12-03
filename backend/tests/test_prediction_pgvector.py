from __future__ import annotations

import pytest

from app.services.similarity_search import find_similar_profiles


EMBEDDING_DIMENSION = 384


def _vector(first: float, second: float = 0.0) -> list[float]:
    return [first, second] + [0.0] * (EMBEDDING_DIMENSION - 2)


@pytest.mark.asyncio
async def test_pgvector_orders_by_cosine_similarity(
    test_db_session,
    prediction_scenario,
    cosine_similarity,
) -> None:
    vectors = [
        _vector(0.6, 0.8),
        _vector(1.0),
        _vector(0.8, 0.6),
    ]
    history = [
        {
            "key": f"order-{index}",
            "embedding": vector,
            "tenure": 18 + index,
            "exit_reason": f"reason-{index}",
        }
        for index, vector in enumerate(vectors)
    ]
    scenario = await prediction_scenario(history)

    results = await find_similar_profiles(
        test_db_session,
        tenant_id=scenario["tenant_id"],
        candidate_embedding=scenario["candidate_embedding"],
        limit=10,
        candidate_employee_id=scenario["candidate_id"],
    )

    expected_order = sorted(
        zip(scenario["neighbor_ids"], vectors),
        key=lambda profile: cosine_similarity(
            scenario["candidate_embedding"],
            profile[1],
        ),
        reverse=True,
    )
    assert [profile.employee_id for profile in results] == [
        employee_id for employee_id, _ in expected_order
    ]
    assert [round(profile.similarity, 4) for profile in results] == [
        round(
            cosine_similarity(scenario["candidate_embedding"], vector),
            4,
        )
        for _, vector in expected_order
    ]


@pytest.mark.asyncio
async def test_more_similar_other_tenant_profile_is_never_returned(
    test_db_session,
    prediction_scenario,
    other_tenant_id,
) -> None:
    history = [
        {
            "key": "tenant-local-a",
            "embedding": _vector(0.8, 0.6),
            "tenure": 18,
            "exit_reason": "local-a",
        },
        {
            "key": "tenant-local-b",
            "embedding": _vector(0.6, 0.8),
            "tenure": 24,
            "exit_reason": "local-b",
        },
        {
            "key": "tenant-foreign-best",
            "tenant_id": other_tenant_id,
            "embedding": _vector(1.0),
            "tenure": 36,
            "exit_reason": "foreign",
        },
    ]
    scenario = await prediction_scenario(history)
    foreign_id = scenario["neighbor_ids"][2]

    results = await find_similar_profiles(
        test_db_session,
        tenant_id=scenario["tenant_id"],
        candidate_embedding=scenario["candidate_embedding"],
        limit=2,
        candidate_employee_id=scenario["candidate_id"],
    )

    assert [profile.employee_id for profile in results] == scenario["neighbor_ids"][:2]
    assert foreign_id not in {profile.employee_id for profile in results}
    assert all(profile.similarity < 1.0 for profile in results)