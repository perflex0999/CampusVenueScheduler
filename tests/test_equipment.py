import pytest

from app.schemas import ApiError
from app.services.equipment_service import available_quantities, validate_items


def test_available_quantities_counts_only_approved(db, insert_reservation):
    insert_reservation("E1", start="10:00", end="12:00", status="APPROVED", equip={1: 2})
    insert_reservation("E2", start="10:30", end="11:30", status="PENDING_VENUE", equip={1: 5})
    occupied = available_quantities(db, "2099-01-01", "09:00", "12:30")
    assert occupied[1] == 2


def test_validate_items_rejects_over_max_per_booking(db):
    with pytest.raises(ApiError):
        validate_items(db, {"EQ-001": 6}, ("2099-01-01", "10:00", "12:00"))


def test_validate_items_draft_skips_availability(db):
    result = validate_items(db, {"EQ-001": 100}, ("2099-01-01", "10:00", "12:00"), draft=True)
    assert result == [(1, 100)]


def test_validate_items_rejects_inactive_equipment(db):
    db.execute("UPDATE equipments SET is_active = 0 WHERE id = 1")
    with pytest.raises(ApiError):
        validate_items(db, {"EQ-001": 1}, ("2099-01-01", "10:00", "12:00"))



def test_back_to_back_borrowings_share_inventory_across_a_longer_query(db, insert_reservation):
    left = insert_reservation("LEFT", start="10:00", end="11:00", equip={3: 2})
    insert_reservation("RIGHT", start="11:00", end="12:00", equip={3: 2})
    interval = ("2099-01-01", "10:30", "11:30")
    assert available_quantities(db, *interval)[3] == 2
    assert available_quantities(db, *interval, exclude=left)[3] == 2
    assert validate_items(db, {"EQ-003": 2}, interval) == [(3, 2)]

    insert_reservation("OVERLAP", start="11:00", end="11:30", equip={3: 1})
    assert available_quantities(db, *interval)[3] == 3
    with pytest.raises(ApiError) as error:
        validate_items(db, {"EQ-003": 2}, interval)
    assert error.value.status == 409


def test_stock_lowering_and_inventory_use_the_same_peak(manager, db, insert_reservation, future_day):
    request = {"id": "EQ-PEAK", "name": "回归物资", "total": 5, "limit": 4, "unit": "套", "enabled": True}
    assert manager.post("/api/equipments", json=request).status_code == 201
    item_id = db.execute("SELECT id FROM equipments WHERE equipment_code = 'EQ-PEAK'").fetchone()[0]
    insert_reservation("STOCK-A", day=future_day, start="10:00", end="11:00", equip={item_id: 2})
    insert_reservation("STOCK-B", day=future_day, start="11:00", end="12:00", equip={item_id: 2})
    insert_reservation("STOCK-C", day=future_day, start="10:30", end="11:00", equip={item_id: 1})
    route = "/api/equipments/EQ-PEAK"
    blocked = manager.patch(route, json={**request, "total": 2})
    assert blocked.status_code == 409
    assert blocked.get_json()["field"] == "total"
    assert db.execute("SELECT total_qty FROM equipments WHERE id = ?", (item_id,)).fetchone()[0] == 5
    assert manager.patch(route, json={**request, "total": 3}).status_code == 200
    response = manager.get("/api/equipments", query_string={"date": future_day, "start": "10:00", "end": "12:00"})
    assert response.status_code == 200
    item = next(item for item in response.get_json()["items"] if item["id"] == "EQ-PEAK")
    assert (item["total"], item["available"]) == (3, 0)
