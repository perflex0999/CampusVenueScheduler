from datetime import timedelta

import pytest

from app.schemas import now


@pytest.fixture
def editable_venue(manager):
    payload = {
        "id": "ROUND-2", "name": "回归测试场地", "building": "测试楼", "type": "活动室",
        "capacity": 50, "open": "08:00", "close": "22:00", "maintenance": False,
    }
    assert manager.post("/api/venues", json=payload).status_code == 201
    return payload


@pytest.mark.parametrize("status", ["APPROVED", "PENDING_VENUE"])
def test_venue_cannot_enter_maintenance_with_occupying_reservation(
    manager, db, editable_venue, insert_reservation, future_day, status,
):
    venue_id = db.execute("SELECT id FROM venues WHERE venue_code = 'ROUND-2'").fetchone()["id"]
    reservation_id = insert_reservation("ACTIVE", venue_id=venue_id, day=future_day, status=status)
    response = manager.patch("/api/venues/ROUND-2", json={**editable_venue, "maintenance": True})
    assert response.status_code == 409
    assert response.get_json()["field"] == "maintenance"
    assert db.execute("SELECT status FROM venues WHERE id = ?", (venue_id,)).fetchone()["status"] == "AVAILABLE"
    assert db.execute("SELECT status FROM reservations WHERE id = ?", (reservation_id,)).fetchone()["status"] == status


def test_venue_edit_ignores_unarchived_end_boundary_but_protects_in_progress(
    manager, db, editable_venue, insert_reservation, monkeypatch,
):
    date = (now().date() - timedelta(days=1)).isoformat()
    monkeypatch.setattr("app.services.venue_service.timestamp", lambda: f"{date} 12:00:00")
    venue_id = db.execute("SELECT id FROM venues WHERE venue_code = 'ROUND-2'").fetchone()["id"]
    insert_reservation("ENDED", venue_id=venue_id, day=date, start="10:00", end="12:00")
    insert_reservation("ONGOING", venue_id=venue_id, day=date, start="11:30", end="12:30")
    payload = {**editable_venue, "capacity": 5}
    response = manager.patch("/api/venues/ROUND-2", json=payload)
    assert response.status_code == 409
    assert response.get_json()["field"] == "capacity"
    monkeypatch.setattr("app.services.venue_service.timestamp", lambda: f"{date} 12:30:00")
    assert manager.patch("/api/venues/ROUND-2", json={**payload, "maintenance": True}).status_code == 200
    assert db.execute("SELECT status FROM reservations WHERE reservation_code = 'ENDED'").fetchone()[0] == "APPROVED"


@pytest.mark.parametrize("password", ["      ", "\t\n\u3000 \t\n"])
def test_new_password_not_all_whitespace(student, admin, client, password):
    personal = student.patch("/api/auth/password", json={
        "current": "123456", "password": password, "confirm": password,
    })
    reset = admin.patch("/api/admin/users/student_01", json={"password": password, "role": "student", "enabled": True})
    for response in (personal, reset):
        assert response.status_code == 400
        assert response.get_json()["field"] == "password"
    assert client.post("/api/auth/login", json={"username": "student_01", "password": "123456"}).status_code == 200


def test_profile_rejects_empty_domain_labels_and_preserves_patch_semantics(student):
    route = "/api/auth/profile"
    valid = {"phone": "13000000000", "email": "user@dept.example.com"}
    assert student.patch(route, json=valid).status_code == 200
    for email in ("user@.com", "user@domain.", "user@a..com", "user@", "user@@example.com"):
        response = student.patch(route, json={"email": email, "phone": ""})
        assert response.status_code == 400
        assert response.get_json()["field"] == "email"
    profile = student.get("/api/workspace").get_json()["profile"]
    assert all(profile[key] == value for key, value in valid.items())
    assert student.patch(route, json={"phone": ""}).status_code == 200
    profile = student.get("/api/workspace").get_json()["profile"]
    assert profile["email"] == valid["email"] and profile["phone"] == ""
    assert student.patch(route, json={"email": ""}).status_code == 200
    assert student.get("/api/workspace").get_json()["profile"]["email"] == ""


def test_method_not_allowed_keeps_allow_header_and_error_format(client):
    response = client.get("/api/auth/login")
    assert response.status_code == 405
    assert "POST" in response.headers["Allow"]
    assert response.get_json()["field"] is None
