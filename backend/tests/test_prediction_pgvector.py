from __future__ import annotations

import pytest
from sqlalchemy import text

from app.services.similarity_search import HNSW_EF_SEARCH, find_similar_profiles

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
        zip(scenario["neighbor_ids"], vectors, strict=True),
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


@pytest.mark.asyncio
async def test_index_search_in_savepoint_session_keeps_tenant_scope_and_settings(
    test_db_session,
    prediction_scenario,
    other_tenant_id,
) -> None:
    # More foreign profiles than one index pass yields, all closer than the local ones.
    foreign = [
        {
            "key": f"savepoint-foreign-{index}",
            "tenant_id": other_tenant_id,
            "embedding": _vector(1.0, 0.001 * index),
            "tenure": 36,
            "exit_reason": "foreign",
        }
        for index in range(HNSW_EF_SEARCH + 20)
    ]
    local = [
        {
            "key": f"savepoint-local-{index}",
            "embedding": _vector(0.8 - 0.01 * index, 0.6),
            "tenure": 12 + index,
            "exit_reason": f"local-{index}",
        }
        for index in range(12)
    ]
    scenario = await prediction_scenario([*local, *foreign])
    read_settings = text(
        "SELECT name, setting, reset_val FROM pg_settings "
        "WHERE name IN ('hnsw.ef_search', 'plan_cache_mode') ORDER BY name"
    )
    # Order by the HNSW index, as the planner does for a tenant with many profiles.
    await test_db_session.execute(text("SET LOCAL enable_sort = off"))

    results = await find_similar_profiles(
        test_db_session,
        tenant_id=scenario["tenant_id"],
        candidate_embedding=scenario["candidate_embedding"],
        limit=10,
        candidate_employee_id=scenario["candidate_id"],
    )
    inside = [(row.name, row.setting) for row in await test_db_session.execute(read_settings)]
    # Ends the session's savepoint; the connection's outer transaction stays open.
    await test_db_session.rollback()
    after = (await test_db_session.execute(read_settings)).all()

    assert [profile.employee_id for profile in results] == scenario["neighbor_ids"][:10]
    assert inside == [("hnsw.ef_search", str(HNSW_EF_SEARCH)), ("plan_cache_mode", "force_custom_plan")]
    assert [(row.name, row.setting) for row in after] == [(row.name, row.reset_val) for row in after]
    assert [row.name for row in after] == ["hnsw.ef_search", "plan_cache_mode"]
