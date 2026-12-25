"""Sign-in with Supabase accounts. Active when the app has a Supabase database and secret key; otherwise there is no login.

Supabase checks passwords. Who may use SeedGround, and as what, is decided by the `members` table, so an account in the
same Supabase project is not enough. The browser only holds a random session cookie that scripts cannot read.

Locked out? From the backend folder:  python -m seedground.auth
"""
import hashlib
import secrets
import sys
import threading
import time
from getpass import getpass
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from . import db, hosting, storage

COOKIE = "seedground_session"
DAYS = 7
CACHE_SECONDS = 60  # how long a request may rely on an earlier look at the database
TRIES, TRY_SECONDS = 8, 15 * 60  # wrong passwords for one account from one address
TRIES_WIDE = 40  # for one account from anywhere, or from one address for any account
MAX_REQUESTS = 50  # waiting at the same time


def enabled():
    return storage.has_key()


# --- Supabase Auth

def _call(method, path, **kw):
    """Returns (status, body). Supabase being unreachable becomes a clear error."""
    try:
        with storage.client(storage.KEY, "auth") as c:
            r = c.request(method, path, **kw)
            return r.status_code, r.json() if r.content else {}
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, "Cannot reach Supabase to check the account. Check your internet connection.") from None


def check_password(email, password):
    """Returns the Supabase user id, or None if the email or password is wrong."""
    status, body = _call("POST", "/token", params={"grant_type": "password"}, json={"email": email, "password": password})
    if status == 200:
        return body["user"]["id"]
    if status == 429:
        raise HTTPException(429, "Too many attempts. Wait a few minutes and try again.")
    if status == 400:
        return None
    raise HTTPException(502, "Supabase could not check the account. Is the secret key in .env still valid?")


def _refused(body):
    raise HTTPException(422, f"Supabase did not accept this: {body.get('msg') or body.get('message') or 'unknown reason'}")


def create_account(email, password):
    """Returns the new user id, or None if the email already has an account."""
    status, body = _call("POST", "/admin/users", json={"email": email, "password": password, "email_confirm": True})
    if status in (200, 201):
        return body["id"]
    if body.get("error_code") in ("email_exists", "user_already_exists"):
        return None
    _refused(body)


def set_password(user_id, password):
    status, body = _call("PUT", f"/admin/users/{user_id}", json={"password": password})
    if status != 200:
        _refused(body)


def find_account(email):
    [rows] = db.read(("SELECT id FROM auth.users WHERE lower(email)=?", (email,)))
    return str(rows[0]["id"]) if rows else None


# --- sessions

_cache, _lock = {}, threading.Lock()


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()  # a leaked backup or table cannot be used to sign in


def forget_cache():
    with _lock:
        _cache.clear()


def current(request: Request):
    """The signed-in member as a dict, or None."""
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    key, now = _hash(token), time.time()
    with _lock:
        hit = _cache.get(key)
    if hit and hit[1] > now:
        return hit[0]
    [rows] = db.read(("SELECT m.user_id, m.email, m.name, m.role FROM sessions s JOIN members m ON m.user_id=s.user_id WHERE s.token=? AND s.expires>?", (key, now)))
    user = dict(rows[0]) if rows else None
    if user:
        with _lock:
            _cache[key] = (user, now + CACHE_SECONDS)
    return user


def open_session(response, user_id):
    token = secrets.token_urlsafe(32)
    with db.connect() as con:
        con.finish([("DELETE FROM sessions WHERE expires<?", (time.time(),)),
                    ("INSERT INTO sessions(token,user_id,expires) VALUES(?,?,?)", (_hash(token), user_id, time.time() + DAYS * 86400))])
    # On the user's own computer the app has no HTTPS, so there the cookie cannot be marked "secure".
    response.set_cookie(COOKIE, token, max_age=DAYS * 86400, httponly=True, samesite="strict", secure=hosting.ONLINE, path="/")


def guard(request: Request):
    """Runs before every request: nothing under /api answers without a session, except signing in."""
    request.state.user = None
    path = request.url.path
    if not enabled() or not path.startswith("/api/") or path.startswith("/api/auth/"):
        return
    request.state.user = current(request)
    if not request.state.user:
        raise HTTPException(401, "Sign in to continue")


def signed_in(request: Request):
    user = current(request) if enabled() else None
    if not user:
        raise HTTPException(401, "Sign in to continue")
    return user


def admin(request: Request):
    """For actions that remove work or change rules. Without a login everyone is in charge."""
    if enabled() and signed_in(request)["role"] != "admin":
        raise HTTPException(403, "Only an administrator can do this")


# --- API

def from_page(x_actor: Annotated[str, Header(max_length=600)]):
    """Other websites cannot send this header, so they cannot post here through the browser."""


router = APIRouter(prefix="/api/auth", dependencies=[Depends(from_page)])
public = APIRouter(prefix="/api/auth")
Me = Annotated[dict, Depends(signed_in)]
Email = Annotated[str, Field(min_length=3, max_length=254, pattern=r"^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$")]
Password = Annotated[str, Field(min_length=8, max_length=72)]
Name = Annotated[str, Field(min_length=1, max_length=60, pattern=r"\S")]
Role = Literal["admin", "member"]


class LoginBody(BaseModel):
    email: Email
    password: str = Field(min_length=1, max_length=200)


class AccountBody(BaseModel):
    email: Email
    name: Name
    password: Password


class MemberBody(AccountBody):
    role: Role = "member"


class PasswordBody(BaseModel):
    current: str = Field(max_length=200)
    new: Password


class ResetBody(BaseModel):
    new: Password


class RoleBody(BaseModel):
    role: Role


def _member(user_id, email, name, role):
    return ("INSERT INTO members(user_id,email,name,role,created_at) VALUES(?,?,?,?,?)", (user_id, email, name, role, time.time()))


@public.get("/me")
def me(request: Request):
    if not enabled():
        return {"login": False, "setup": False, "user": None}
    user = current(request)
    setup = not user and not db.read(("SELECT 1 FROM members LIMIT 1", ()))[0]
    return {"login": True, "setup": setup, "user": user}


def admit():
    """Lets in everybody whose request was switched to approved in the Supabase dashboard, as members.
    A request whose name or email is already taken stays on the list."""
    with db.connect() as con:
        con.finish([("INSERT INTO members(user_id,email,name,role,created_at) SELECT r.user_id, r.email, r.name, 'member', r.created_at FROM access_requests r "
                     "WHERE r.approved AND NOT EXISTS(SELECT 1 FROM members m WHERE m.user_id=r.user_id OR lower(m.email)=lower(r.email) OR lower(m.name)=lower(r.name))", ()),
                    ("DELETE FROM access_requests WHERE user_id IN (SELECT user_id FROM members)", ())])


_failures = {}


def _slow_down(limits, message):
    """Refuses when any (key, limit) was counted that often in the last 15 minutes."""
    since = time.time() - TRY_SECONDS
    with _lock:
        for key in [k for k, times in _failures.items() if times[-1] < since]:
            del _failures[key]
        if any(sum(t > since for t in _failures.get(key, [])) >= limit for key, limit in limits):
            raise HTTPException(429, message)


def _count(limits):
    with _lock:
        for key, _ in limits:
            _failures.setdefault(key, []).append(time.time())


def verify(email, password, request):
    ip = hosting.client_ip(request)
    limits = [((email, ip), TRIES), (("account", email), TRIES_WIDE), (("address", ip), TRIES_WIDE)]
    _slow_down(limits, "Too many wrong passwords. Wait 15 minutes and try again.")
    user_id = check_password(email, password)
    if not user_id:
        _count(limits)
    return user_id


@router.post("/setup")
def setup(body: AccountBody, request: Request, response: Response):
    """Creates the first administrator. Refused as soon as anybody is a member."""
    if not enabled():
        raise HTTPException(404, "Not found")
    if hosting.ONLINE:  # a stranger could be faster than the owner
        raise HTTPException(403, "Create the administrator on your own computer first, then sign in here.")
    if db.read(("SELECT 1 FROM members LIMIT 1", ()))[0]:
        raise HTTPException(409, "SeedGround already has an administrator. Sign in instead.")
    email = body.email.strip().lower()
    user_id = create_account(email, body.password) or verify(email, body.password, request)
    if not user_id:
        raise HTTPException(422, "This email already has a Supabase account with another password. Enter that password.")
    with db.connect() as con:
        if con.many([("SELECT 1 FROM members LIMIT 1", ())])[0]:
            raise HTTPException(409, "SeedGround already has an administrator. Sign in instead.")
        con.finish([_member(user_id, email, body.name.strip(), "admin")])
    open_session(response, user_id)
    return {"ok": True}


@router.post("/login")
def login(body: LoginBody, request: Request, response: Response):
    if not enabled():
        raise HTTPException(404, "Not found")
    user_id = verify(body.email.strip().lower(), body.password, request)
    look = ("SELECT 1 FROM members WHERE user_id=?", (user_id,)), ("SELECT approved FROM access_requests WHERE user_id=?", (user_id,))
    member, waiting = db.read(*look) if user_id else ([], [])
    if waiting and waiting[0]["approved"] and not member:
        admit()
        member, waiting = db.read(*look)
    if waiting and not member:  # only said to somebody who knows the password
        raise HTTPException(403, "Your request is waiting for the administrator. You can sign in once it is approved.")
    # The same answer for every other reason, so nobody can find out which emails have access.
    if not member:
        raise HTTPException(422, "Wrong email or password, or this account has no access to SeedGround.")
    open_session(response, user_id)
    return {"ok": True}


@router.post("/request")
def request_access(body: AccountBody, request: Request):
    """Anyone may ask. This gives no access: it only puts the person on the administrator's list."""
    if not enabled():
        raise HTTPException(404, "Not found")
    email, name = body.email.strip().lower(), body.name.strip()
    limits = [(("request", hosting.client_ip(request)), 10)]
    _slow_down(limits, "Too many requests. Wait 15 minutes and try again.")
    _count(limits)
    members, waiting, same_name = db.read(
        ("SELECT 1 FROM members LIMIT 1", ()), ("SELECT email FROM access_requests", ()),
        ("SELECT email FROM members WHERE lower(name)=lower(?) UNION ALL SELECT email FROM access_requests WHERE lower(name)=lower(?)", (name, name)))
    if not members:
        raise HTTPException(409, "SeedGround has no administrator yet")
    if any(r["email"] != email for r in same_name):
        raise HTTPException(409, "Somebody already uses this name. Add your surname or an initial.")
    if len(waiting) >= MAX_REQUESTS:
        raise HTTPException(429, "Too many requests are waiting. Ask the administrator to look at them first.")
    user_id = create_account(email, body.password) or verify(email, body.password, request)
    if not user_id:
        raise HTTPException(422, "This email already has an account with another password. Enter that password.")
    if db.read(("SELECT 1 FROM members WHERE user_id=?", (user_id,)))[0]:
        raise HTTPException(409, "You already have access. Sign in instead.")
    try:
        with db.connect() as con:
            con.finish([("INSERT INTO access_requests(user_id,email,name,created_at) VALUES(?,?,?,?) ON CONFLICT(user_id) DO NOTHING", (user_id, email, name, time.time()))])
    except db.IntegrityError:
        raise HTTPException(409, "Somebody already uses this name. Add your surname or an initial.") from None
    return {"ok": True}


@router.get("/requests", dependencies=[Depends(admin)])
def requests():
    waiting = ("SELECT user_id, email, name, created_at, approved FROM access_requests ORDER BY created_at", ())
    [rows] = db.read(waiting)
    if any(r["approved"] for r in rows):
        admit()
        [rows] = db.read(waiting)
    return [{k: r[k] for k in ("user_id", "email", "name", "created_at")} for r in rows]


def _waiting(user_id):
    [rows] = db.read(("SELECT user_id, email, name FROM access_requests WHERE user_id=?", (user_id,)))
    if not rows:
        raise HTTPException(404, "This request was already handled")
    return rows[0]


@router.post("/requests/{user_id}/approve", dependencies=[Depends(admin)])
def approve(user_id: str, body: RoleBody):
    r = _waiting(user_id)
    try:
        with db.connect() as con:
            con.finish([_member(user_id, r["email"], r["name"], body.role), ("DELETE FROM access_requests WHERE user_id=?", (user_id,))])
    except db.IntegrityError:
        raise HTTPException(409, "Someone with this email or name already has access") from None
    return {"ok": True}


@router.post("/requests/{user_id}/decline", dependencies=[Depends(admin)])
def decline(user_id: str):
    """The person may ask again. Their Supabase account stays, but it opens nothing here."""
    _waiting(user_id)
    with db.connect() as con:
        con.finish([("DELETE FROM access_requests WHERE user_id=?", (user_id,))])
    return {"ok": True}


@router.post("/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        with db.connect() as con:
            con.finish([("DELETE FROM sessions WHERE token=?", (_hash(token),))])
        forget_cache()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


def end_sessions(user_id):
    with db.connect() as con:
        con.finish([("DELETE FROM sessions WHERE user_id=?", (user_id,))])
    forget_cache()


@router.post("/password")
def change_password(body: PasswordBody, user: Me, request: Request, response: Response):
    if verify(user["email"], body.current, request) != user["user_id"]:
        raise HTTPException(422, "The current password is wrong")
    set_password(user["user_id"], body.new)
    end_sessions(user["user_id"])  # signs out every other browser
    open_session(response, user["user_id"])
    return {"ok": True}


@router.get("/members", dependencies=[Depends(admin)])
def members(user: Me):
    [rows] = db.read(("SELECT user_id, email, name, role FROM members ORDER BY created_at", ()))
    return [{**dict(r), "you": r["user_id"] == user["user_id"]} for r in rows]


@router.post("/members", dependencies=[Depends(admin)])
def add_member(body: MemberBody, user: Me):
    email, name = body.email.strip().lower(), body.name.strip()
    [taken] = db.read(("SELECT email FROM members WHERE lower(email)=? OR lower(name)=lower(?)", (email, name)))
    if taken:
        raise HTTPException(409, "Someone with this email or name already has access")
    user_id = create_account(email, body.password)
    existing = user_id is None
    if existing:
        user_id = find_account(email)
        if not user_id:
            raise HTTPException(422, "Supabase has this email but its account could not be found")
    try:
        with db.connect() as con:
            con.finish([_member(user_id, email, name, body.role), ("DELETE FROM access_requests WHERE user_id=?", (user_id,))])
    except db.IntegrityError:
        raise HTTPException(409, "Someone with this email or name already has access") from None
    return {"existing_account": existing}


def _other(user_id, user):
    if user_id == user["user_id"]:
        raise HTTPException(409, "You cannot do this to your own account, so there is always an administrator")
    if not db.read(("SELECT 1 FROM members WHERE user_id=?", (user_id,)))[0]:
        raise HTTPException(404, "Member not found")


@router.post("/members/{user_id}/remove", dependencies=[Depends(admin)])
def remove_member(user_id: str, user: Me):
    _other(user_id, user)
    with db.connect() as con:
        con.finish([("DELETE FROM sessions WHERE user_id=?", (user_id,)), ("DELETE FROM members WHERE user_id=?", (user_id,))])
    forget_cache()
    return {"ok": True}


@router.post("/members/{user_id}/role", dependencies=[Depends(admin)])
def change_role(user_id: str, body: RoleBody, user: Me):
    _other(user_id, user)
    with db.connect() as con:
        con.finish([("UPDATE members SET role=? WHERE user_id=?", (body.role, user_id))])
    forget_cache()
    return {"ok": True}


@router.post("/members/{user_id}/password", dependencies=[Depends(admin)])
def reset_password(user_id: str, body: ResetBody, user: Me):
    _other(user_id, user)
    set_password(user_id, body.new)
    end_sessions(user_id)
    return {"ok": True}


def main():
    if not enabled():
        sys.exit("Sign-in is not in use, so there is no password to reset.")
    try:
        [rows] = db.read(("SELECT user_id, email, name FROM members ORDER BY created_at", ()))
        if not rows:
            sys.exit("Nobody has an account yet. Open SeedGround to create the first one.")
        email = input("Email of the account to reset: ").strip().lower()
        row = next((r for r in rows if r["email"] == email), None)
        if not row:
            sys.exit("No SeedGround member has that email.")
        password = getpass("New password (at least 8 characters, not shown): ")
        if not 8 <= len(password) <= 72:
            sys.exit("Use 8 to 72 characters. Nothing was changed.")
        set_password(row["user_id"], password)
        end_sessions(row["user_id"])
        print("Done. Sign in with the new password.")
    except HTTPException as e:
        sys.exit(str(e.detail))
    finally:
        db.postgres.close_all()


if __name__ == "__main__":
    main()
