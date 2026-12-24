"""Client-isolated persistence.

Hierarchy: Client -> Project -> (requirements, turns, documents, assumptions, client questions, estimates).

Isolation rules enforced here, not in callers:
  * Every project-scoped read and write takes a Scope(client_id, project_id) and filters on BOTH ids.
  * A Scope can only be obtained through `scope_for()`, which checks the project belongs to the client
    and the user may access that client.
  * Files live under data/clients/<client_id>/<project_id>/ with server-generated names.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

DATA_DIR = Path(os.environ.get("ESTIMATOR_DATA_DIR", Path(__file__).resolve().parent.parent / "estimator_data"))
DB_PATH = DATA_DIR / "estimator.sqlite3"
_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, display_name TEXT,
  role TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS auth_tokens (token TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS clients (id TEXT PRIMARY KEY, name TEXT NOT NULL, industry TEXT, created_by TEXT NOT NULL,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS client_members (client_id TEXT NOT NULL, user_id TEXT NOT NULL, PRIMARY KEY (client_id, user_id));
CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, client_id TEXT NOT NULL REFERENCES clients(id), name TEXT NOT NULL,
  status TEXT NOT NULL, intake_text TEXT DEFAULT '', profile_json TEXT DEFAULT '{}', tailoring_json TEXT DEFAULT '{}',
  created_by TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, client_id TEXT NOT NULL, project_id TEXT NOT NULL,
  filename TEXT NOT NULL, stored_path TEXT NOT NULL, text TEXT NOT NULL, meta_json TEXT DEFAULT '{}', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS requirements (id TEXT PRIMARY KEY, client_id TEXT NOT NULL, project_id TEXT NOT NULL,
  ref TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL, category TEXT, priority TEXT, kind TEXT DEFAULT 'requirement',
  source_quote TEXT DEFAULT '', status TEXT NOT NULL, confidence REAL DEFAULT 0, rubric_json TEXT DEFAULT '{}',
  pending_json TEXT DEFAULT '{}', rounds INTEGER DEFAULT 0, position INTEGER DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS turns (id TEXT PRIMARY KEY, client_id TEXT NOT NULL, project_id TEXT NOT NULL,
  requirement_id TEXT, role TEXT NOT NULL, content TEXT NOT NULL, meta_json TEXT DEFAULT '{}', created_by TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assumptions (id TEXT PRIMARY KEY, client_id TEXT NOT NULL, project_id TEXT NOT NULL,
  requirement_id TEXT, dimension TEXT, text TEXT NOT NULL, origin TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS client_questions (id TEXT PRIMARY KEY, client_id TEXT NOT NULL, project_id TEXT NOT NULL,
  requirement_id TEXT, dimension TEXT, question TEXT NOT NULL, status TEXT NOT NULL, answer TEXT DEFAULT '',
  created_at TEXT NOT NULL, answered_at TEXT);
CREATE TABLE IF NOT EXISTS estimates (id TEXT PRIMARY KEY, client_id TEXT NOT NULL, project_id TEXT NOT NULL, version INTEGER NOT NULL,
  status TEXT NOT NULL, inputs_json TEXT NOT NULL, model_json TEXT NOT NULL, result_json TEXT NOT NULL,
  created_by TEXT NOT NULL, created_at TEXT NOT NULL, reviewed_by TEXT, review_comment TEXT DEFAULT '', reviewed_at TEXT);
CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY AUTOINCREMENT, client_id TEXT, project_id TEXT, user_id TEXT,
  action TEXT NOT NULL, detail TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS client_settings (client_id TEXT PRIMARY KEY, meta_json TEXT NOT NULL DEFAULT '{}', updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_req_scope ON requirements(client_id, project_id);
CREATE INDEX IF NOT EXISTS ix_turn_scope ON turns(client_id, project_id, requirement_id);
CREATE INDEX IF NOT EXISTS ix_est_scope ON estimates(client_id, project_id);
"""

PROJECT_TABLES = ("documents", "requirements", "turns", "assumptions", "client_questions", "estimates")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex


@contextmanager
def db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


MIGRATIONS = {"client_questions": [("owner", "TEXT DEFAULT 'client_business'"), ("why", "TEXT DEFAULT ''"),
                                  ("options_json", "TEXT DEFAULT '[]'"), ("assumption_if_unknown", "TEXT DEFAULT ''"),
                                  ("answer_source", "TEXT DEFAULT ''"),
                                  # as in the workbook's question list: Blocker / High / Medium / Low, and the kind of question
                                  ("priority", "TEXT DEFAULT ''"), ("category", "TEXT DEFAULT ''")],
              # 0 = the AI's source quote was not found in the client material; the architect must keep or delete it
              "requirements": [("source_verified", "INTEGER DEFAULT 1")],
              "users": [("password_hash", "TEXT DEFAULT ''")],
              # solution outline, technical design, bill of materials and sizing inputs of the project
              "projects": [("extras_json", "TEXT DEFAULT '{}'")]}


def init() -> None:
    with _lock, db() as c:
        c.executescript(SCHEMA)
        for table, cols in MIGRATIONS.items():
            have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
            for name, decl in cols:
                if name not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
        # two roles only: the reviewer role was removed, and approval became "mark as final"
        c.execute("UPDATE users SET role='ARCHITECT' WHERE role='REVIEWER'")
        c.execute("UPDATE estimates SET status='final' WHERE status='approved'")
        c.execute("UPDATE estimates SET status='draft' WHERE status IN ('submitted','rejected')")
    migrate_folders()


def _row(r: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    if r is None:
        return None
    d = dict(r)
    for k in list(d):
        if k.endswith("_json"):
            d[k[:-5]] = json.loads(d.pop(k) or "{}")
    return d


def _rows(rs: Iterable[sqlite3.Row]) -> List[Dict[str, Any]]:
    return [_row(r) for r in rs]


class AccessDenied(Exception):
    pass


class NotFound(Exception):
    pass


@dataclass(frozen=True)
class Scope:
    client_id: str
    project_id: str
    user_id: str

    def folder(self, sub: str = "") -> Path:
        # ids are server-generated hex; re-validate anyway so a path can never escape DATA_DIR
        for part in (self.client_id, self.project_id):
            if not part.isalnum():
                raise AccessDenied("Invalid id")
        p = project_dir(self.client_id, self.project_id) / sub
        p.mkdir(parents=True, exist_ok=True)
        return p


def _slug(name: str) -> str:
    out = "".join(ch if ch.isalnum() else "_" for ch in (name or "").strip())
    while "__" in out:
        out = out.replace("__", "_")
    return out.strip("_")[:40] or "untitled"


def _named(parent: Path, name: str, item_id: str) -> Path:
    """A folder a person can recognise: <name>_<first 8 of the id>. The id part finds it again after a rename."""
    tag = "_" + item_id[:8]
    if parent.exists():
        for child in parent.iterdir():
            if child.is_dir() and child.name.endswith(tag):
                return child
    return parent / (_slug(name) + tag)


def project_dir(client_id: str, project_id: str) -> Path:
    """estimator_data/projects/<Client>_<id>/<Project>_<id>, holding `input` (what was uploaded) and `output` (estimates)."""
    with db() as c:
        cl = c.execute("SELECT name FROM clients WHERE id=?", (client_id,)).fetchone()
        pr = c.execute("SELECT name FROM projects WHERE id=? AND client_id=?", (project_id, client_id)).fetchone()
    cdir = _named(DATA_DIR / "projects", cl["name"] if cl else "client", client_id)
    return _named(cdir, pr["name"] if pr else "project", project_id)


def migrate_folders() -> int:
    """Move uploads from the old estimator_data/clients/<id>/<id>/uploads layout into the named project folders."""
    import shutil
    old = DATA_DIR / "clients"
    if not old.exists():
        return 0
    moved = 0
    with db() as c:
        docs = [dict(r) for r in c.execute("SELECT id, client_id, project_id, stored_path FROM documents")]
    for d in docs:
        src = Path(d["stored_path"])
        if not src.exists() or old not in src.parents:
            continue
        dest_dir = project_dir(d["client_id"], d["project_id"]) / "input"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / src.name
        shutil.move(str(src), str(dest))
        with _lock, db() as c:
            c.execute("UPDATE documents SET stored_path=? WHERE id=?", (str(dest), d["id"]))
        moved += 1
    if not any(f.is_file() for f in old.rglob("*")):
        shutil.rmtree(old, ignore_errors=True)
    return moved


# --------------------------------------------------------------------------- users and auth
class AuthError(Exception):
    pass


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return "pbkdf2$240000$" + salt.hex() + "$" + hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 240000).hex()


def _password_ok(password: str, stored: str) -> bool:
    try:
        _, rounds, salt, digest = stored.split("$")
        got = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), int(rounds)).hex()
        return hmac.compare_digest(got, digest)
    except (ValueError, AttributeError):
        return False


def _public(u) -> Dict[str, Any]:
    d = _row(u)
    d["has_password"] = bool(d.pop("password_hash", ""))
    return d


def _session(c, uid: str) -> Dict[str, Any]:
    token = secrets.token_urlsafe(32)
    exp = (datetime.now(timezone.utc) + timedelta(hours=12)).isoformat()
    c.execute("INSERT INTO auth_tokens VALUES (?,?,?)", (token, uid, exp))
    c.execute("DELETE FROM auth_tokens WHERE expires_at < ?", (now(),))
    return {"token": token, "user": _public(c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone())}


def login(username: str, role: str, display_name: str = "") -> Dict[str, Any]:
    """Name-and-role sign-in with no password. Only for automated runs (ESTIMATOR_OPEN_SIGNIN=1) and scripts on this machine."""
    username = username.strip().lower()
    with _lock, db() as c:
        u = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if u is None:
            uid = new_id()
            c.execute("INSERT INTO users (id, username, display_name, role, created_at) VALUES (?,?,?,?,?)",
                      (uid, username, display_name or username, role, now()))
        else:
            uid = u["id"]
            c.execute("UPDATE users SET role=?, display_name=? WHERE id=?", (role, display_name or u["display_name"], uid))
        return _session(c, uid)


def user_count() -> int:
    with db() as c:
        return c.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def register(username: str, password: str, display_name: str = "", role: str = "ARCHITECT") -> Dict[str, Any]:
    """Create an account. The very first account becomes the administrator."""
    username = username.strip().lower()
    with _lock, db() as c:
        if c.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            raise AuthError("That user name is taken. Sign in instead, or choose another name.")
        if c.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            role = "ADMIN"
        uid = new_id()
        c.execute("INSERT INTO users (id, username, display_name, role, created_at, password_hash) VALUES (?,?,?,?,?,?)",
                  (uid, username, display_name.strip() or username, role, now(), hash_password(password)))
        return _session(c, uid)


def authenticate(username: str, password: str) -> Dict[str, Any]:
    username = username.strip().lower()
    with _lock, db() as c:
        u = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if u is None:
            raise AuthError("User name or password is not correct.")
        if not u["password_hash"]:
            # an account from before passwords existed: the first sign-in sets its password
            if len(password) < 8:
                raise AuthError("This account has no password yet. Enter a new one of at least 8 characters to set it.")
            c.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(password), u["id"]))
        elif not _password_ok(password, u["password_hash"]):
            raise AuthError("User name or password is not correct.")
        return _session(c, u["id"])


def list_users() -> List[Dict[str, Any]]:
    with db() as c:
        return [_public(r) for r in c.execute("SELECT * FROM users ORDER BY username")]


def update_user(uid: str, role: Optional[str] = None, password: Optional[str] = None, display_name: Optional[str] = None) -> Dict[str, Any]:
    with _lock, db() as c:
        u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if u is None:
            raise NotFound("No such user")
        if role and role != u["role"]:
            if u["role"] == "ADMIN" and c.execute("SELECT COUNT(*) FROM users WHERE role='ADMIN'").fetchone()[0] <= 1:
                raise AuthError("This is the only administrator. Make someone else an administrator first.")
            c.execute("UPDATE users SET role=? WHERE id=?", (role, uid))
        if display_name:
            c.execute("UPDATE users SET display_name=? WHERE id=?", (display_name.strip(), uid))
        if password:
            c.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(password), uid))
            c.execute("DELETE FROM auth_tokens WHERE user_id=?", (uid,))   # sign the account out everywhere
        return _public(c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone())


def check_password(uid: str, password: str) -> bool:
    with db() as c:
        u = c.execute("SELECT password_hash FROM users WHERE id=?", (uid,)).fetchone()
    return bool(u) and (not u["password_hash"] or _password_ok(password, u["password_hash"]))


def user_for_token(token: str) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    with db() as c:
        r = c.execute("SELECT u.* FROM auth_tokens t JOIN users u ON u.id=t.user_id WHERE t.token=? AND t.expires_at > ?",
                      (token, now())).fetchone()
    return _public(r) if r else None


def logout(token: str) -> None:
    with _lock, db() as c:
        c.execute("DELETE FROM auth_tokens WHERE token=?", (token,))


# --------------------------------------------------------------------------- clients
def _can_access_client(c, user: Dict[str, Any], client_id: str) -> bool:
    if user["role"] == "ADMIN":
        return c.execute("SELECT 1 FROM clients WHERE id=?", (client_id,)).fetchone() is not None
    return c.execute("SELECT 1 FROM client_members WHERE client_id=? AND user_id=?", (client_id, user["id"])).fetchone() is not None


def list_clients(user) -> List[Dict[str, Any]]:
    with db() as c:
        if user["role"] == "ADMIN":
            rs = c.execute("SELECT * FROM clients ORDER BY name")
        else:
            rs = c.execute("SELECT c.* FROM clients c JOIN client_members m ON m.client_id=c.id WHERE m.user_id=? ORDER BY c.name",
                           (user["id"],))
        return _rows(rs)


def create_client(user, name: str, industry: str = "") -> Dict[str, Any]:
    cid = new_id()
    with _lock, db() as c:
        c.execute("INSERT INTO clients VALUES (?,?,?,?,?)", (cid, name.strip(), industry.strip(), user["id"], now()))
        c.execute("INSERT INTO client_members VALUES (?,?)", (cid, user["id"]))
        _audit(c, cid, None, user["id"], "client.create", name)
    return get_client(user, cid)


def get_client(user, client_id: str) -> Dict[str, Any]:
    with db() as c:
        if not _can_access_client(c, user, client_id):
            raise AccessDenied("No access to this client")
        return _row(c.execute("SELECT * FROM clients WHERE id=?", (client_id,)).fetchone())


def add_member(user, client_id: str, username: str) -> None:
    with _lock, db() as c:
        if not _can_access_client(c, user, client_id):
            raise AccessDenied("No access to this client")
        u = c.execute("SELECT id FROM users WHERE username=?", (username.strip().lower(),)).fetchone()
        if not u:
            raise NotFound("No account with that user name")
        c.execute("INSERT OR IGNORE INTO client_members VALUES (?,?)", (client_id, u["id"]))


def list_members(user, client_id: str) -> List[Dict[str, Any]]:
    with db() as c:
        if not _can_access_client(c, user, client_id):
            raise AccessDenied("No access to this client")
        return [dict(r) for r in c.execute("SELECT u.username, u.display_name FROM client_members m JOIN users u ON u.id=m.user_id "
                                           "WHERE m.client_id=? ORDER BY u.username", (client_id,))]


def get_client_meta(client_id: str) -> Dict[str, Any]:
    with db() as c:
        row = c.execute("SELECT meta_json FROM client_settings WHERE client_id=?", (client_id,)).fetchone()
        return json.loads(row["meta_json"]) if row and row["meta_json"] else {}


def set_client_meta(client_id: str, meta: Dict[str, Any]) -> None:
    with _lock, db() as c:
        c.execute(
            "INSERT INTO client_settings (client_id, meta_json, updated_at) VALUES (?,?,?) "
            "ON CONFLICT(client_id) DO UPDATE SET meta_json=excluded.meta_json, updated_at=excluded.updated_at",
            (client_id, json.dumps(meta or {}), now()),
        )


# --------------------------------------------------------------------------- projects
def list_projects(user, client_id: str) -> List[Dict[str, Any]]:
    with db() as c:
        if not _can_access_client(c, user, client_id):
            raise AccessDenied("No access to this client")
        return _rows(c.execute("SELECT id, client_id, name, status, created_at, updated_at FROM projects "
                               "WHERE client_id=? ORDER BY updated_at DESC", (client_id,)))


def create_project(user, client_id: str, name: str) -> Scope:
    pid = new_id()
    with _lock, db() as c:
        if not _can_access_client(c, user, client_id):
            raise AccessDenied("No access to this client")
        c.execute("INSERT INTO projects (id, client_id, name, status, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                  (pid, client_id, name.strip(), "intake", user["id"], now(), now()))
        _audit(c, client_id, pid, user["id"], "project.create", name)
    return Scope(client_id, pid, user["id"])


def scope_for(user, client_id: str, project_id: str) -> Scope:
    with db() as c:
        if not _can_access_client(c, user, client_id):
            raise AccessDenied("No access to this client")
        if c.execute("SELECT 1 FROM projects WHERE id=? AND client_id=?", (project_id, client_id)).fetchone() is None:
            raise NotFound("Project not found for this client")
    return Scope(client_id, project_id, user["id"])


def get_project(s: Scope) -> Dict[str, Any]:
    with db() as c:
        return _row(c.execute("SELECT * FROM projects WHERE id=? AND client_id=?", (s.project_id, s.client_id)).fetchone())


def update_project(s: Scope, **fields) -> None:
    allowed = {"name", "status", "intake_text", "profile_json", "tailoring_json", "extras_json"}
    sets, vals = [], []
    for k, v in fields.items():
        if k not in allowed:
            raise ValueError(k)
        sets.append(f"{k}=?")
        vals.append(json.dumps(v) if k.endswith("_json") else v)
    with _lock, db() as c:
        c.execute(f"UPDATE projects SET {', '.join(sets)}, updated_at=? WHERE id=? AND client_id=?",
                  (*vals, now(), s.project_id, s.client_id))


def delete_project(s: Scope) -> None:
    import shutil
    folder = project_dir(s.client_id, s.project_id)
    with _lock, db() as c:
        for t in PROJECT_TABLES:
            c.execute(f"DELETE FROM {t} WHERE client_id=? AND project_id=?", (s.client_id, s.project_id))
        c.execute("DELETE FROM projects WHERE id=? AND client_id=?", (s.project_id, s.client_id))
        _audit(c, s.client_id, s.project_id, s.user_id, "project.delete", "")
    shutil.rmtree(folder, ignore_errors=True)


def delete_client(user: Dict[str, Any], client_id: str) -> None:
    import shutil
    with _lock, db() as c:
        cl = c.execute("SELECT name FROM clients WHERE id=?", (client_id,)).fetchone()
        if not cl:
            raise NotFound("Client not found")
        if not _can_access_client(c, user, client_id):
            raise AccessDenied("You do not have access to this client")
        folder = _named(DATA_DIR / "projects", cl["name"], client_id)
        for t in PROJECT_TABLES:
            c.execute(f"DELETE FROM {t} WHERE client_id=?", (client_id,))
        c.execute("DELETE FROM projects WHERE client_id=?", (client_id,))
        c.execute("DELETE FROM client_members WHERE client_id=?", (client_id,))
        c.execute("DELETE FROM clients WHERE id=?", (client_id,))
        _audit(c, client_id, "", user["id"], "client.delete", cl["name"])
    shutil.rmtree(folder, ignore_errors=True)


# --------------------------------------------------------------------------- generic scoped helpers
def _insert(table: str, s: Scope, row: Dict[str, Any]) -> str:
    row = dict(row)
    row.setdefault("id", new_id())
    row["client_id"], row["project_id"] = s.client_id, s.project_id
    for k in list(row):
        if isinstance(row[k], (dict, list)):
            row[k] = json.dumps(row[k])
    cols = ", ".join(row)
    with _lock, db() as c:
        c.execute(f"INSERT INTO {table} ({cols}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
    return row["id"]


def _update(table: str, s: Scope, item_id: str, **fields) -> None:
    if not fields:
        return
    vals = [json.dumps(v) if isinstance(v, (dict, list)) else v for v in fields.values()]
    with _lock, db() as c:
        cur = c.execute(f"UPDATE {table} SET {', '.join(f'{k}=?' for k in fields)} WHERE id=? AND client_id=? AND project_id=?",
                        (*vals, item_id, s.client_id, s.project_id))
        if cur.rowcount == 0:
            raise NotFound(f"{table} item not found in this project")


def _select(table: str, s: Scope, where: str = "", args: tuple = (), order: str = "created_at") -> List[Dict[str, Any]]:
    sql = f"SELECT * FROM {table} WHERE client_id=? AND project_id=?" + (f" AND {where}" if where else "") + f" ORDER BY {order}"
    with db() as c:
        return _rows(c.execute(sql, (s.client_id, s.project_id, *args)))


def _get(table: str, s: Scope, item_id: str) -> Dict[str, Any]:
    r = _select(table, s, "id=?", (item_id,))
    if not r:
        raise NotFound(f"{table} item not found in this project")
    return r[0]


def _delete(table: str, s: Scope, where: str, args: tuple) -> None:
    with _lock, db() as c:
        c.execute(f"DELETE FROM {table} WHERE client_id=? AND project_id=? AND {where}", (s.client_id, s.project_id, *args))


# documents
def add_document(s: Scope, filename: str, stored_path: str, text: str, meta: Dict[str, Any]) -> str:
    return _insert("documents", s, {"filename": filename, "stored_path": stored_path, "text": text, "meta_json": meta,
                                    "created_at": now()})


def list_documents(s: Scope) -> List[Dict[str, Any]]:
    return _select("documents", s)


# requirements
def replace_requirements(s: Scope, reqs: List[Dict[str, Any]]) -> None:
    for t in ("requirements", "turns", "client_questions"):
        _delete(t, s, "1=1", ())
    _delete("assumptions", s, "origin != 'manual'", ())
    for i, r in enumerate(reqs):
        add_requirement(s, r, position=i)


def add_requirement(s: Scope, r: Dict[str, Any], position: Optional[int] = None) -> str:
    if position is None:
        position = len(list_requirements(s))
    return _insert("requirements", s, {
        "ref": r["ref"], "title": r["title"], "description": r["description"], "category": r.get("category", "Functional"),
        "priority": r.get("priority", "Must"), "kind": r.get("kind", "requirement"), "source_quote": r.get("source_quote", ""),
        "source_verified": int(r.get("source_verified", 1)),
        "status": "open", "confidence": 0.0, "rubric_json": {}, "pending_json": {}, "rounds": 0, "position": position,
        "created_at": now(), "updated_at": now()})


def list_requirements(s: Scope) -> List[Dict[str, Any]]:
    return _select("requirements", s, order="position")


def get_requirement(s: Scope, rid: str) -> Dict[str, Any]:
    return _get("requirements", s, rid)


def update_requirement(s: Scope, rid: str, **fields) -> None:
    fields["updated_at"] = now()
    for k in ("rubric", "pending"):
        if k in fields:
            fields[f"{k}_json"] = fields.pop(k)
    _update("requirements", s, rid, **fields)


def delete_requirement(s: Scope, rid: str) -> None:
    for t, col in (("turns", "requirement_id"), ("client_questions", "requirement_id"), ("assumptions", "requirement_id")):
        _delete(t, s, f"{col}=?", (rid,))
    _delete("requirements", s, "id=?", (rid,))


# conversation turns
def add_turn(s: Scope, requirement_id: Optional[str], role: str, content: str, meta: Optional[Dict] = None) -> str:
    return _insert("turns", s, {"requirement_id": requirement_id, "role": role, "content": content,
                                "meta_json": meta or {}, "created_by": s.user_id, "created_at": now()})


def list_turns(s: Scope, requirement_id: Optional[str] = None) -> List[Dict[str, Any]]:
    if requirement_id:
        return _select("turns", s, "requirement_id=?", (requirement_id,))
    return _select("turns", s)


# assumptions
def add_assumption(s: Scope, text: str, origin: str, requirement_id: Optional[str] = None, dimension: str = "",
                   status: str = "proposed") -> str:
    return _insert("assumptions", s, {"requirement_id": requirement_id, "dimension": dimension, "text": text,
                                      "origin": origin, "status": status, "created_at": now()})


def list_assumptions(s: Scope) -> List[Dict[str, Any]]:
    return _select("assumptions", s)


def update_assumption(s: Scope, aid: str, **fields) -> None:
    _update("assumptions", s, aid, **fields)


def delete_assumption(s: Scope, aid: str) -> None:
    _delete("assumptions", s, "id=?", (aid,))


# client questions
QUESTION_OWNERS = {
    "client_business": "Client business (process, rules, volumes, acceptance)",
    "client_it": "Client IT (systems, APIs, data access, security)",
    "internal_team": "Our internal team (SMEs, delivery, infra)",
    "architect": "Me, later (I will look it up)",
}


def add_client_question(s: Scope, requirement_id: str, dimension: str, question: str, owner: str = "client_business",
                        why: str = "", options: Optional[List[str]] = None, assumption_if_unknown: str = "") -> str:
    if owner not in QUESTION_OWNERS:
        owner = "client_business"
    return _insert("client_questions", s, {"requirement_id": requirement_id, "dimension": dimension, "question": question,
                                           "status": "open", "owner": owner, "why": why or "", "options_json": options or [],
                                           "assumption_if_unknown": assumption_if_unknown or "", "created_at": now()})


def list_client_questions(s: Scope) -> List[Dict[str, Any]]:
    return _select("client_questions", s)


def get_client_question(s: Scope, qid: str) -> Dict[str, Any]:
    return _get("client_questions", s, qid)


def update_client_question(s: Scope, qid: str, **fields) -> None:
    _update("client_questions", s, qid, **fields)


# estimates
def add_estimate(s: Scope, inputs: Dict, model: Dict, result: Dict) -> Dict[str, Any]:
    with db() as c:
        v = c.execute("SELECT COALESCE(MAX(version),0)+1 FROM estimates WHERE client_id=? AND project_id=?",
                      (s.client_id, s.project_id)).fetchone()[0]
    eid = _insert("estimates", s, {"version": v, "status": "draft", "inputs_json": inputs, "model_json": model,
                                   "result_json": result, "created_by": s.user_id, "created_at": now()})
    return get_estimate(s, eid)


def list_estimates(s: Scope) -> List[Dict[str, Any]]:
    with db() as c:
        rs = c.execute("SELECT id, version, status, created_by, created_at, reviewed_by, review_comment, reviewed_at, "
                       "json_extract(result_json,'$.summary.total') AS total FROM estimates "
                       "WHERE client_id=? AND project_id=? ORDER BY version DESC", (s.client_id, s.project_id))
        return [dict(r) for r in rs]


def get_estimate(s: Scope, eid: str) -> Dict[str, Any]:
    return _get("estimates", s, eid)


def update_estimate(s: Scope, eid: str, **fields) -> None:
    _update("estimates", s, eid, **fields)


# audit
def _audit(c, client_id, project_id, user_id, action, detail) -> None:
    c.execute("INSERT INTO audit (client_id, project_id, user_id, action, detail, created_at) VALUES (?,?,?,?,?,?)",
              (client_id, project_id, user_id, action, (detail or "")[:500], now()))


def audit(s: Scope, action: str, detail: str = "") -> None:
    with _lock, db() as c:
        _audit(c, s.client_id, s.project_id, s.user_id, action, detail)


def list_audit(s: Scope, limit: int = 200) -> List[Dict[str, Any]]:
    with db() as c:
        return [dict(r) for r in c.execute("SELECT a.*, u.username FROM audit a LEFT JOIN users u ON u.id=a.user_id "
                                           "WHERE a.client_id=? AND a.project_id=? ORDER BY a.id DESC LIMIT ?",
                                           (s.client_id, s.project_id, limit))]


def client_name(s: Scope) -> str:
    with db() as c:
        r = c.execute("SELECT name FROM clients WHERE id=?", (s.client_id,)).fetchone()
    return r["name"] if r else ""
