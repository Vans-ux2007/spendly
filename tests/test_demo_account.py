"""The demo account's password is public, so deployments set DEMO_ACCOUNT=off."""

import database.db as db


def sign_in_as_demo(client):
    return client.post("/login", data={"email": db.DEMO_EMAIL, "password": "demo123"})


def test_demo_account_is_seeded_and_can_sign_in_by_default(client, monkeypatch):
    monkeypatch.delenv("DEMO_ACCOUNT", raising=False)
    db.seed_db()
    assert sign_in_as_demo(client).status_code == 302


def test_demo_account_is_not_seeded_when_off(app, monkeypatch):
    monkeypatch.setenv("DEMO_ACCOUNT", "off")
    db.seed_db()
    assert db.get_user_by_email(db.DEMO_EMAIL) is None


def test_existing_demo_account_cannot_sign_in_when_off(client, monkeypatch):
    monkeypatch.delenv("DEMO_ACCOUNT", raising=False)
    db.seed_db()
    monkeypatch.setenv("DEMO_ACCOUNT", "off")
    assert sign_in_as_demo(client).status_code == 401
    with client.session_transaction() as sess:
        assert "user_id" not in sess


def test_other_users_can_still_sign_in_when_off(client, user, monkeypatch):
    monkeypatch.setenv("DEMO_ACCOUNT", "off")
    response = client.post(
        "/login", data={"email": user["email"], "password": user["password"]}
    )
    assert response.status_code == 302
