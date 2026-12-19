"""Live bed totals use exactly the existing Phase 2 accepted set."""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event

from app.db.models import MapsCensusStatus
from app.schemas.api import MapsPlaceUpdate
from app.services.scraping.maps_census_service import maps_census_service as service
from tests.test_maps_accepted_facilities_count import _accepted_place, _create_run
from tests.test_maps_place_manual_edit import _client_app


@pytest.mark.asyncio
@pytest.mark.parametrize("status", list(MapsCensusStatus))
async def test_total_beds_all_run_states(db, auth, status):
    run = await _create_run(db, auth)
    run.status = status
    cases = [
        (30, {}),
        (25, {}),
        (None, {"max_beds": 60}),
        (15, {}),
        (0, {}),
        (-10, {}),
        (100, {"client_eligibility": "excluded"}),
        (100, {"keep_drop_decision": "drop"}),
        (100, {"keep_drop_decision": None}),
        (100, {"international_phone_number": None}),
        (100, {"raw_website": None}),
    ]
    for i, (beds, overrides) in enumerate(cases):
        db.add(_accepted_place(run.id, str(i), str(i), bed_count=beds, **overrides))
    await db.commit()
    assert (await service.get_run(db, auth, run.id)).total_beds == 70
    assert (await service.list_runs(db, auth))[0].total_beds == 70
    page = await service.list_places(db, auth, run.id, accepted_only=True, limit=1, offset=2)
    assert len(page.items) == 1
    await service.list_places(db, auth, run.id, client_eligibility="excluded")
    assert (await service.get_run(db, auth, run.id)).total_beds == 70


@pytest.mark.asyncio
async def test_bed_edits_eligibility_addition_and_deletion_refresh(db, auth):
    run = await _create_run(db, auth)
    place = _accepted_place(run.id, "one", "One", bed_count=None, max_beds=999)
    db.add(place)
    await db.commit()

    async def check(expected):
        assert (await service.get_run(db, auth, run.id)).total_beds == expected
        assert (await service.list_runs(db, auth))[0].total_beds == expected

    await check(0)
    for value in (8, 25, None, 0, 30):
        await service.update_place(db, auth, run.id, place.id, MapsPlaceUpdate(bed_count=value))
        await check(value or 0)
    place.client_eligibility = "excluded"
    await db.commit()
    await check(0)
    place.client_eligibility = "eligible"
    await db.commit()
    await check(30)
    # Background enrichment writes the same persisted field.
    place.bed_count = 45
    await db.commit()
    await check(45)
    db.add(_accepted_place(run.id, "two", "Two", bed_count=5))
    await db.commit()
    await check(50)
    await service.delete_place(db, auth, run.id, place.id)
    await check(5)


@pytest.mark.asyncio
async def test_multiple_runs_zero_defaults_and_no_n_plus_one(db, auth):
    runs = [await _create_run(db, auth) for _ in range(4)]
    db.add(_accepted_place(runs[0].id, "one", "One", bed_count=12))
    db.add(_accepted_place(runs[1].id, "two", "Two", bed_count=90))
    db.add(_accepted_place(runs[2].id, "three", "Three", max_beds=100))
    await db.commit()
    statements = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    engine = db.bind.sync_engine
    event.listen(engine, "before_cursor_execute", capture)
    try:
        summaries = await service.list_runs(db, auth)
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert len(statements) == 3
    expected = dict(zip([r.id for r in runs], [12, 90, 0, 0]))
    assert {r.id: r.total_beds for r in summaries} == expected
    for run in runs:
        assert (await service.get_run(db, auth, run.id)).total_beds == expected[run.id]


@pytest.mark.asyncio
async def test_api_responses_serialize_the_same_live_total(db, auth):
    run = await _create_run(db, auth)
    db.add(_accepted_place(run.id, "api", "API", bed_count=8450, max_beds=1))
    await db.commit()
    async with AsyncClient(
        transport=ASGITransport(app=_client_app(db, auth)), base_url="http://test"
    ) as client:
        overview = await client.get("/api/v1/maps/runs")
        detail = await client.get(f"/api/v1/maps/runs/{run.id}")
    assert overview.status_code == detail.status_code == 200
    assert overview.json()[0]["total_beds"] == detail.json()["total_beds"] == 8450
