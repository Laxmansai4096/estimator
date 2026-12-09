"""Accounts as the served application runs them: passwords, self-registration, roles managed by an administrator."""
import os
import tempfile

os.environ.setdefault("ESTIMATOR_DATA_DIR", tempfile.mkdtemp(prefix="estimator_test_"))

import pytest  # noqa: E402

from estimator import api, store  # noqa: E402
from test_estimator_v2 import ASGIClient  # noqa: E402


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.delenv("ESTIMATOR_OPEN_SIGNIN", raising=False)
    store.init()
    with store.db() as c:  # the "first account is the administrator" rule needs an empty user table
        c.execute("DELETE FROM auth_tokens")
        saved = [tuple(r) for r in c.execute("SELECT id, username, display_name, role, created_at, password_hash FROM users")]
        c.execute("DELETE FROM users")
    api._failed.clear()
    yield ASGIClient(api.app)
    api._failed.clear()
    with store.db() as c:
        c.execute("DELETE FROM auth_tokens")
        c.execute("DELETE FROM users")
        c.executemany("INSERT INTO users (id, username, display_name, role, created_at, password_hash) VALUES (?,?,?,?,?,?)", saved)


def _auth(r):
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_first_account_is_admin_and_others_are_architects(client):
    assert client.get("/api/auth/info").json()["first_account"] is True
    assert client.post("/api/register", json={"username": "boss", "password": "short"}).status_code == 400
    boss = client.post("/api/register", json={"username": "boss", "password": "correct horse"})
    assert boss.json()["user"]["role"] == "ADMIN" and "password_hash" not in boss.json()["user"]
    arch = client.post("/api/register", json={"username": "newbie", "password": "battery staple", "role": "ADMIN"})
    assert arch.json()["user"]["role"] == "ARCHITECT"  # nobody can make themselves an administrator
    assert client.post("/api/register", json={"username": "newbie", "password": "another one"}).status_code == 409
    assert client.get("/api/auth/info").json()["first_account"] is False


def test_sign_in_needs_the_password(client):
    client.post("/api/register", json={"username": "boss", "password": "correct horse"})
    client.post("/api/register", json={"username": "newbie", "password": "battery staple"})
    assert client.post("/api/login", json={"username": "newbie", "role": "ADMIN"}).status_code == 401
    assert client.post("/api/login", json={"username": "newbie", "password": "wrong password"}).status_code == 401
    assert client.post("/api/login", json={"username": "nobody", "password": "battery staple"}).status_code == 401
    ok = client.post("/api/login", json={"username": "Newbie", "password": "battery staple", "role": "ADMIN"})
    assert ok.status_code == 200 and ok.json()["user"]["role"] == "ARCHITECT"


def test_admin_manages_roles_and_passwords(client):
    boss = client.post("/api/register", json={"username": "boss", "password": "correct horse"})
    arch = client.post("/api/register", json={"username": "newbie", "password": "battery staple"})
    assert client.get("/api/admin/users", headers=_auth(arch)).status_code == 403
    users = client.get("/api/admin/users", headers=_auth(boss)).json()
    nid = next(u["id"] for u in users if u["username"] == "newbie")
    assert client.patch(f"/api/admin/users/{nid}", json={"role": "ADMIN"}, headers=_auth(boss)).json()["role"] == "ADMIN"
    assert client.patch(f"/api/admin/users/{nid}", json={"role": "REVIEWER"}, headers=_auth(boss)).status_code == 400   # two roles only
    assert client.patch(f"/api/admin/users/{nid}", json={"role": "ARCHITECT"}, headers=_auth(boss)).json()["role"] == "ARCHITECT"
    # the only administrator cannot demote themselves
    assert client.patch(f"/api/admin/users/{boss.json()['user']['id']}", json={"role": "ARCHITECT"}, headers=_auth(boss)).status_code == 409
    assert client.patch(f"/api/admin/users/{nid}", json={"password": "reset by admin"}, headers=_auth(boss)).status_code == 200
    assert client.get("/api/me", headers=_auth(arch)).status_code == 401  # signed out everywhere
    again = client.post("/api/login", json={"username": "newbie", "password": "reset by admin"})
    assert client.put("/api/me/password", json={"current": "nope", "new": "my own password"}, headers=_auth(again)).status_code == 400
    assert client.put("/api/me/password", json={"current": "reset by admin", "new": "my own password"}, headers=_auth(again)).status_code == 200
    assert client.post("/api/login", json={"username": "newbie", "password": "my own password"}).status_code == 200


def test_account_from_before_passwords_sets_one_at_first_sign_in(client):
    store.login("oldtimer", "ARCHITECT")  # how accounts were created before passwords existed
    assert client.post("/api/login", json={"username": "oldtimer", "password": "short"}).status_code == 401
    assert client.post("/api/login", json={"username": "oldtimer", "password": "first real password"}).status_code == 200
    assert client.post("/api/login", json={"username": "oldtimer", "password": "something else"}).status_code == 401


def test_repeated_wrong_passwords_lock_the_name_for_a_while(client):
    client.post("/api/register", json={"username": "boss", "password": "correct horse"})
    for _ in range(8):
        assert client.post("/api/login", json={"username": "boss", "password": "guessing"}).status_code == 401
    assert client.post("/api/login", json={"username": "boss", "password": "correct horse"}).status_code == 429
