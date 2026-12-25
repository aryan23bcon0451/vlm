import json

import httpx
import pytest
from test_app import ME, api, png  # noqa: F401

from seedground import auth, db, storage
from seedground.main import app

ADMIN = {"email": "Boss@Farm.org", "name": "Boss", "password": "correct horse"}


class Supabase:
    """Imitates Supabase Auth."""

    def __init__(self):
        self.users, self.down = {}, False

    def __call__(self, req):
        if self.down:
            raise httpx.ConnectError("down")
        assert req.headers["apikey"] == "sb_secret_x" and "authorization" not in req.headers
        path, body = req.url.path.removeprefix("/auth/v1"), json.loads(req.content)
        if path == "/token":
            u = self.users.get(body["email"])
            return httpx.Response(200, json={"user": {"id": u[0]}}) if u and u[1] == body["password"] else httpx.Response(400, json={"error_code": "invalid_credentials"})
        if path == "/admin/users":
            if body["email"] in self.users:
                return httpx.Response(422, json={"error_code": "email_exists", "msg": "exists"})
            self.users[body["email"]] = [f"id-{len(self.users)}", body["password"]]
            return httpx.Response(200, json={"id": self.users[body["email"]][0]})
        for u in self.users.values():
            if path == f"/admin/users/{u[0]}":
                u[1] = body["password"]
                return httpx.Response(200, json={})
        return httpx.Response(404, json={"msg": "no user"})


@pytest.fixture
def cloud(api, monkeypatch):
    fake, real = Supabase(), httpx.Client
    monkeypatch.setattr(storage, "has_key", lambda: True)
    monkeypatch.setattr(storage, "enabled", lambda: False)  # no photo copies here
    monkeypatch.setattr(storage, "KEY", "sb_secret_x")
    monkeypatch.setattr(storage, "project", lambda: "abc")
    monkeypatch.setattr(storage.httpx, "Client", lambda **k: real(transport=httpx.MockTransport(fake), **k))
    monkeypatch.setattr(auth, "find_account", lambda email: fake.users[email][0] if email in fake.users else None)
    auth.forget_cache()
    auth._failures.clear()
    yield fake
    auth.forget_cache()


def post(c, path, **body):
    return c.post("/api/auth" + path, json=body, headers=ME)


def person(api, email, password):
    """A second browser."""
    api.cookies.clear()
    return post(api, "/login", email=email, password=password)


def test_everything_is_closed_without_a_session(api, cloud):
    assert api.get("/api/auth/me").json() == {"login": True, "setup": True, "user": None}
    checked = 0
    for r in app.routes:
        path = getattr(r, "path", "")
        if not path.startswith("/api/") or path.startswith("/api/auth/"):
            continue
        for method in r.methods - {"HEAD"}:
            url = path.replace("{image_id}", "1").replace("{dataset_id}", "1").replace("{release_id}", "1")
            assert api.request(method, url, headers=ME, json={}).status_code == 401, (method, path)
            checked += 1
    assert checked > 20
    for path in ("/members",):
        assert api.get("/api/auth" + path, headers=ME).status_code == 401
    assert post(api, "/password", current="x", new="long enough").status_code == 401
    api.cookies.set(auth.COOKIE, "made-up")
    assert api.get("/api/datasets").status_code == 401
    assert api.get("/openapi.json").status_code != 200 or "paths" not in api.get("/openapi.json").text


def test_setup_works_once_and_names_cannot_be_faked(api, cloud):
    assert post(api, "/setup", **{**ADMIN, "password": "short"}).status_code == 422
    r = post(api, "/setup", **ADMIN)
    assert r.status_code == 200 and "httponly" in r.headers["set-cookie"].lower() and "samesite=strict" in r.headers["set-cookie"].lower()
    assert api.get("/api/auth/me").json()["user"]["role"] == "admin"
    ds = api.post("/api/datasets", json={"name": "D"}, headers={"X-Actor": "Somebody else"}).json()["id"]
    i = api.post(f"/api/datasets/{ds}/images", files=[("files", ("a.png", png()))], headers={"X-Actor": "Somebody else"}).json()["added"][0]
    assert api.get(f"/api/images/{i}").json()["events"][0]["actor"] == "Boss"
    assert api.post("/api/datasets", json={"name": "E"}).status_code == 422  # without the header, as from another website
    api.cookies.clear()
    assert post(api, "/setup", email="evil@x.org", name="Evil", password="long enough").status_code == 409
    assert "evil@x.org" not in cloud.users
    token_rows = db.read(("SELECT token FROM sessions", ()))[0]
    assert len(token_rows) == 1 and token_rows[0]["token"] not in r.headers["set-cookie"]


def test_members_and_roles(api, cloud):
    post(api, "/setup", **ADMIN)
    assert post(api, "/members", email="asha@farm.org", name="Asha", password="asha password").json() == {"existing_account": False}
    assert post(api, "/members", email="other@farm.org", name="asha", password="long enough").status_code == 409
    asha = next(m for m in api.get("/api/auth/members", headers=ME).json() if not m["you"])["user_id"]
    boss = next(m for m in api.get("/api/auth/members", headers=ME).json() if m["you"])["user_id"]
    assert post(api, f"/members/{boss}/remove").status_code == 409
    assert person(api, "asha@farm.org", "asha password").status_code == 200
    token = api.cookies[auth.COOKIE]
    assert api.post("/api/datasets", json={"name": "D"}, headers=ME).status_code == 200
    assert api.post("/api/datasets/1/delete", json={"name": "D"}, headers=ME).status_code == 403
    assert api.post("/api/images/delete", json={"ids": [1]}, headers=ME).status_code == 403
    assert api.put("/api/settings", json=api.get("/api/settings").json(), headers=ME).status_code == 403
    assert api.get("/api/auth/members", headers=ME).status_code == 403
    assert post(api, f"/members/{asha}/role", role="admin").status_code == 403
    assert person(api, "boss@farm.org", ADMIN["password"]).status_code == 200
    assert post(api, f"/members/{asha}/remove").status_code == 200
    api.cookies.clear()
    api.cookies.set(auth.COOKIE, token)
    assert api.get("/api/datasets").status_code == 401  # removed at once, not when the session ends
    assert person(api, "asha@farm.org", "asha password").status_code == 422  # still a Supabase account, but no access
    person(api, "boss@farm.org", ADMIN["password"])
    assert post(api, "/members", email="asha@farm.org", name="Asha", password="something else").json() == {"existing_account": True}


def test_passwords(api, cloud):
    post(api, "/setup", **ADMIN)
    old = api.cookies[auth.COOKIE]
    assert post(api, "/password", current="wrong", new="a new password").status_code == 422
    assert post(api, "/password", current=ADMIN["password"], new="a new password").status_code == 200
    assert api.get("/api/datasets").status_code == 200
    api.cookies.clear()
    api.cookies.set(auth.COOKIE, old)
    assert api.get("/api/datasets").status_code == 401
    assert person(api, "boss@farm.org", "a new password").status_code == 200
    post(api, "/logout")
    assert api.get("/api/datasets").status_code == 401
    assert [person(api, "boss@farm.org", "guess").status_code for _ in range(auth.TRIES + 1)][-1] == 429
    assert person(api, "boss@farm.org", "a new password").status_code == 429


def test_sessions_expire_and_outages_are_explained(api, cloud):
    post(api, "/setup", **ADMIN)
    with db.connect() as con:
        con.execute("UPDATE sessions SET expires=1")
    auth.forget_cache()
    assert api.get("/api/datasets").status_code == 401
    cloud.down = True
    r = person(api, "boss@farm.org", ADMIN["password"])
    assert r.status_code == 503 and "internet" in r.json()["detail"]


def test_no_login_without_supabase(api):
    assert api.get("/api/auth/me").json() == {"login": False, "setup": False, "user": None}
    assert api.get("/api/datasets").status_code == 200
    assert post(api, "/setup", **ADMIN).status_code == 404


ASHA = {"email": "Asha@Farm.org", "name": "Asha", "password": "asha password"}


def test_access_needs_approval(api, cloud):
    assert post(api, "/request", **ASHA).status_code == 409  # nobody could approve it yet
    assert cloud.users == {}
    post(api, "/setup", **ADMIN)
    api.cookies.clear()
    r = post(api, "/request", **ASHA)
    assert r.status_code == 200 and "set-cookie" not in r.headers
    assert post(api, "/request", **ASHA).status_code == 200  # asking twice is harmless
    assert post(api, "/request", **{**ASHA, "password": "not hers at all"}).status_code == 422
    assert post(api, "/request", email="x@farm.org", name="boss", password="long enough").status_code == 409
    assert "x@farm.org" not in cloud.users
    r = person(api, "asha@farm.org", ASHA["password"])
    assert r.status_code == 403 and "waiting" in r.json()["detail"] and "set-cookie" not in r.headers
    assert person(api, "asha@farm.org", "wrong").status_code == 422  # strangers do not learn about the request
    assert api.get("/api/datasets").status_code == 401
    uid = cloud.users["asha@farm.org"][0]
    assert api.get("/api/auth/requests", headers=ME).status_code == 401
    assert post(api, f"/requests/{uid}/approve", role="admin").status_code == 401  # nobody approves themselves

    person(api, "boss@farm.org", ADMIN["password"])
    assert [(r["name"], r["email"]) for r in api.get("/api/auth/requests", headers=ME).json()] == [("Asha", "asha@farm.org")]
    assert post(api, f"/requests/{uid}/decline").status_code == 200
    assert post(api, f"/requests/{uid}/approve", role="member").status_code == 404
    assert person(api, "asha@farm.org", ASHA["password"]).status_code == 422
    assert post(api, "/request", **ASHA).status_code == 200
    person(api, "boss@farm.org", ADMIN["password"])
    assert post(api, f"/requests/{uid}/approve", role="member").status_code == 200
    assert api.get("/api/auth/requests", headers=ME).json() == []

    assert person(api, "asha@farm.org", ASHA["password"]).status_code == 200
    assert api.get("/api/auth/me").json()["user"]["role"] == "member"
    assert api.get("/api/auth/requests", headers=ME).status_code == 403
    assert post(api, "/requests/any/approve", role="admin").status_code == 403
    assert post(api, "/request", **ASHA).status_code == 409


def test_waiting_requests_are_limited(api, cloud, monkeypatch):
    post(api, "/setup", **ADMIN)
    monkeypatch.setattr(auth, "MAX_REQUESTS", 1)
    assert post(api, "/request", **ASHA).status_code == 200
    assert post(api, "/request", email="b@farm.org", name="B", password="long enough").status_code == 429
    assert "b@farm.org" not in cloud.users


def test_approving_in_the_supabase_table_editor(api, cloud):
    post(api, "/setup", **ADMIN)
    ravi = {"email": "ravi@farm.org", "name": "Ravi", "password": "ravi password"}
    post(api, "/request", **ASHA)
    post(api, "/request", **ravi)
    assert person(api, "asha@farm.org", ASHA["password"]).status_code == 403
    with db.connect() as con:
        con.execute("UPDATE access_requests SET approved=TRUE WHERE name='Asha'")
    assert person(api, "asha@farm.org", "wrong").status_code == 422
    assert person(api, "asha@farm.org", ASHA["password"]).status_code == 200
    assert api.get("/api/auth/me").json()["user"]["role"] == "member"
    assert person(api, "ravi@farm.org", ravi["password"]).status_code == 403  # only the approved one

    person(api, "boss@farm.org", ADMIN["password"])
    with db.connect() as con:
        con.execute("UPDATE access_requests SET name='ASHA', approved=TRUE")  # a name that is taken
    assert len(api.get("/api/auth/requests", headers=ME).json()) == 1
    with db.connect() as con:
        con.execute("UPDATE access_requests SET name='Ravi'")
    assert api.get("/api/auth/requests", headers=ME).json() == []  # moves to People without signing in first
    assert len(api.get("/api/auth/members", headers=ME).json()) == 3
    db.init()  # starting again changes nothing
    assert len(api.get("/api/auth/members", headers=ME).json()) == 3
