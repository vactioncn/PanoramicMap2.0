#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
任务全景图 · 自托管服务（纯 Python 标准库，零第三方依赖）

存储：SQLite（单文件 data.db）
功能：登录 / 退出 / 会话校验 / 全景图数据读写 / 账户管理（增删改）

运行：
    python3 server.py
    # 自定义端口：  PORT=8080 python3 server.py
    # 默认管理员：  首次启动自动创建 admin / admin（请尽快在「设置 → 账户管理」改密码）
"""

import os
import sys
import json
import time
import base64
import hmac
import hashlib
import secrets
import sqlite3
import mimetypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "data.db")
PORT = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else int(os.environ.get("PORT", "8000"))
COOKIE_NAME = "tlp_session"
SESSION_DAYS = int(os.environ.get("SESSION_DAYS", "7"))

SECTIONS = ["journey", "roles", "tools", "services", "foundation"]

# 仅允许对外提供的静态文件类型（其余一律 404）
STATIC_EXT = {".html", ".css", ".js", ".png", ".jpg", ".jpeg", ".svg", ".ico", ".webp", ".woff", ".woff2"}
# 无需登录即可访问的路径
PUBLIC_PATHS = {"/login.html"}


# ───────────────────────── 数据库 ─────────────────────────
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def hash_password(password):
    salt = secrets.token_bytes(16)
    iters = 200000
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters)
    return "pbkdf2$%d$%s$%s" % (
        iters,
        base64.b64encode(salt).decode(),
        base64.b64encode(dk).decode(),
    )


def verify_password(password, stored):
    try:
        algo, iters, salt_b64, dk_b64 = stored.split("$")
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(dk_b64)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iters), dklen=len(expected))
        return hmac.compare_digest(dk, expected)
    except Exception:
        return False


def init_db():
    conn = get_db()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions(
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS app_state(
            id INTEGER PRIMARY KEY CHECK (id = 1),
            json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.commit()

    # 首次启动：创建默认管理员
    if conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"] == 0:
        conn.execute(
            "INSERT INTO users(username, password_hash, is_admin, created_at) VALUES(?,?,1,?)",
            ("admin", hash_password("admin"), now_iso()),
        )
        conn.commit()
        print("=" * 60)
        print(" 已创建默认管理员账号： admin / admin")
        print(" 请登录后在「设置 → 账户管理」中尽快修改密码！")
        print("=" * 60)

    # 首次启动：把随包的 data.json 灌进数据库作为初始数据
    if conn.execute("SELECT COUNT(*) AS c FROM app_state").fetchone()["c"] == 0:
        seed = {"version": 4, "updatedAt": now_iso(), "items": {s: [] for s in SECTIONS}}
        seed_path = os.path.join(BASE_DIR, "data.json")
        if os.path.exists(seed_path):
            try:
                with open(seed_path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict) and isinstance(loaded.get("items"), dict):
                    seed = loaded
            except Exception as e:
                print("读取 data.json 失败，使用空白初始数据：", e)
        conn.execute(
            "INSERT INTO app_state(id, json, updated_at) VALUES(1, ?, ?)",
            (json.dumps(seed, ensure_ascii=False), now_iso()),
        )
        conn.commit()
    conn.close()


def is_valid_state(value):
    return (
        isinstance(value, dict)
        and isinstance(value.get("items"), dict)
        and all(isinstance(value["items"].get(s), list) for s in SECTIONS)
    )


# ───────────────────────── 会话 ─────────────────────────
def create_session(conn, user_id):
    token = secrets.token_urlsafe(32)
    expires = int(time.time()) + SESSION_DAYS * 86400
    conn.execute("INSERT INTO sessions(token, user_id, expires_at) VALUES(?,?,?)", (token, user_id, expires))
    conn.commit()
    return token, expires


def session_user(conn, token):
    if not token:
        return None
    row = conn.execute(
        "SELECT s.expires_at AS exp, u.id AS id, u.username AS username, u.is_admin AS is_admin "
        "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ?",
        (token,),
    ).fetchone()
    if not row:
        return None
    if row["exp"] < int(time.time()):
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
        conn.commit()
        return None
    return row


# ───────────────────────── HTTP 处理 ─────────────────────────
class Handler(BaseHTTPRequestHandler):
    server_version = "TaskLandscape/1.0"

    # -- 工具方法 --
    def _cookies(self):
        raw = self.headers.get("Cookie", "")
        jar = {}
        for part in raw.split(";"):
            if "=" in part:
                k, v = part.strip().split("=", 1)
                jar[k] = v
        return jar

    def _body_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return None

    def _send_json(self, status, payload, extra_headers=None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _set_cookie(self, token, max_age):
        secure = "; Secure" if os.environ.get("FORCE_SECURE_COOKIE") else ""
        return ("Set-Cookie", "%s=%s; Max-Age=%d; Path=/; HttpOnly; SameSite=Lax%s" % (COOKIE_NAME, token, max_age, secure))

    def _clear_cookie(self):
        return ("Set-Cookie", "%s=; Max-Age=0; Path=/; HttpOnly; SameSite=Lax" % COOKIE_NAME)

    def _current_user(self, conn):
        return session_user(conn, self._cookies().get(COOKIE_NAME))

    def log_message(self, fmt, *args):
        # 安静一点的日志
        print("%s - %s" % (self.address_string(), fmt % args))

    # -- 静态文件 --
    def _serve_static(self, path):
        rel = path.lstrip("/")
        if rel == "":
            rel = "index.html"
        full = os.path.normpath(os.path.join(BASE_DIR, rel))
        if not full.startswith(BASE_DIR + os.sep) and full != os.path.join(BASE_DIR, rel):
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        ext = os.path.splitext(full)[1].lower()
        if ext not in STATIC_EXT or not os.path.isfile(full):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        try:
            with open(full, "rb") as f:
                data = f.read()
        except OSError:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _redirect_login(self):
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", "/login.html")
        self.end_headers()

    # -- GET --
    def do_GET(self):
        path = urlparse(self.path).path
        conn = get_db()
        try:
            if path.startswith("/api/"):
                self._handle_api_get(conn, path)
                return
            # 静态资源
            if path in PUBLIC_PATHS:
                self._serve_static(path)
                return
            # 其余页面需要登录
            if not self._current_user(conn):
                self._redirect_login()
                return
            self._serve_static(path)
        finally:
            conn.close()

    def _handle_api_get(self, conn, path):
        user = self._current_user(conn)
        if path == "/api/me":
            if not user:
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "未登录"})
                return
            self._send_json(HTTPStatus.OK, {"user": {"id": user["id"], "username": user["username"], "is_admin": bool(user["is_admin"])}})
            return
        if path == "/api/state":
            if not user:
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "未登录"})
                return
            row = conn.execute("SELECT json FROM app_state WHERE id = 1").fetchone()
            if not row:
                self._send_json(HTTPStatus.OK, {"version": 4, "items": {s: [] for s in SECTIONS}})
                return
            self.send_response(HTTPStatus.OK)
            body = row["json"].encode("utf-8")
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/users":
            if not user or not user["is_admin"]:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "需要管理员权限"})
                return
            rows = conn.execute("SELECT id, username, is_admin, created_at FROM users ORDER BY id").fetchall()
            users = [{"id": r["id"], "username": r["username"], "is_admin": bool(r["is_admin"]), "created_at": r["created_at"]} for r in rows]
            self._send_json(HTTPStatus.OK, {"users": users})
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "未知接口"})

    # -- POST --
    def do_POST(self):
        path = urlparse(self.path).path
        conn = get_db()
        try:
            if path == "/api/login":
                self._handle_login(conn)
                return
            if path == "/api/logout":
                self._handle_logout(conn)
                return
            user = self._current_user(conn)
            if not user:
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "未登录"})
                return
            if path == "/api/state":
                self._handle_save_state(conn)
                return
            if path == "/api/users":
                self._handle_create_user(conn, user)
                return
            if path.startswith("/api/users/") and path.endswith("/update"):
                self._handle_update_user(conn, user, path)
                return
            if path.startswith("/api/users/") and path.endswith("/delete"):
                self._handle_delete_user(conn, user, path)
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "未知接口"})
        finally:
            conn.close()

    def _handle_login(self, conn):
        body = self._body_json()
        if body is None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "请求格式错误"})
            return
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        if not username or not password:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "请输入用户名和密码"})
            return
        row = conn.execute("SELECT id, password_hash, is_admin FROM users WHERE username = ?", (username,)).fetchone()
        if not row or not verify_password(password, row["password_hash"]):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "用户名或密码错误"})
            return
        token, expires = create_session(conn, row["id"])
        max_age = SESSION_DAYS * 86400
        self._send_json(
            HTTPStatus.OK,
            {"ok": True, "user": {"username": username, "is_admin": bool(row["is_admin"])}},
            extra_headers=[self._set_cookie(token, max_age)],
        )

    def _handle_logout(self, conn):
        token = self._cookies().get(COOKIE_NAME)
        if token:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            conn.commit()
        self._send_json(HTTPStatus.OK, {"ok": True}, extra_headers=[self._clear_cookie()])

    def _handle_save_state(self, conn):
        body = self._body_json()
        if body is None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "请求格式错误"})
            return
        state = body.get("state", body)
        if not is_valid_state(state):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "数据结构非法"})
            return
        state["updatedAt"] = now_iso()
        conn.execute(
            "INSERT INTO app_state(id, json, updated_at) VALUES(1, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET json = excluded.json, updated_at = excluded.updated_at",
            (json.dumps(state, ensure_ascii=False), now_iso()),
        )
        conn.commit()
        self._send_json(HTTPStatus.OK, {"ok": True, "updatedAt": state["updatedAt"]})

    def _handle_create_user(self, conn, user):
        if not user["is_admin"]:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "需要管理员权限"})
            return
        body = self._body_json() or {}
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        is_admin = 1 if body.get("is_admin") else 0
        if not username or not password:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "用户名和密码不能为空"})
            return
        if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            self._send_json(HTTPStatus.CONFLICT, {"error": "用户名已存在"})
            return
        conn.execute(
            "INSERT INTO users(username, password_hash, is_admin, created_at) VALUES(?,?,?,?)",
            (username, hash_password(password), is_admin, now_iso()),
        )
        conn.commit()
        self._send_json(HTTPStatus.OK, {"ok": True})

    def _path_user_id(self, path):
        try:
            return int(path.split("/")[3])
        except (IndexError, ValueError):
            return None

    def _handle_update_user(self, conn, user, path):
        uid = self._path_user_id(path)
        if uid is None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "无效用户"})
            return
        target = conn.execute("SELECT id, is_admin FROM users WHERE id = ?", (uid,)).fetchone()
        if not target:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "用户不存在"})
            return
        body = self._body_json() or {}
        # 改密码：管理员可改任何人；普通用户只能改自己
        if "password" in body:
            new_pass = str(body.get("password", ""))
            if not new_pass:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "密码不能为空"})
                return
            if not user["is_admin"] and user["id"] != uid:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "无权修改他人密码"})
                return
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new_pass), uid))
        # 改管理员标志：仅管理员可操作
        if "is_admin" in body:
            if not user["is_admin"]:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "需要管理员权限"})
                return
            new_admin = 1 if body.get("is_admin") else 0
            if not new_admin and target["is_admin"]:
                admins = conn.execute("SELECT COUNT(*) AS c FROM users WHERE is_admin = 1").fetchone()["c"]
                if admins <= 1:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "至少保留一名管理员"})
                    return
            conn.execute("UPDATE users SET is_admin = ? WHERE id = ?", (new_admin, uid))
        conn.commit()
        self._send_json(HTTPStatus.OK, {"ok": True})

    def _handle_delete_user(self, conn, user, path):
        if not user["is_admin"]:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "需要管理员权限"})
            return
        uid = self._path_user_id(path)
        if uid is None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "无效用户"})
            return
        if uid == user["id"]:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "不能删除当前登录账号"})
            return
        target = conn.execute("SELECT is_admin FROM users WHERE id = ?", (uid,)).fetchone()
        if not target:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "用户不存在"})
            return
        if target["is_admin"]:
            admins = conn.execute("SELECT COUNT(*) AS c FROM users WHERE is_admin = 1").fetchone()["c"]
            if admins <= 1:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "至少保留一名管理员"})
                return
        conn.execute("DELETE FROM users WHERE id = ?", (uid,))
        conn.commit()
        self._send_json(HTTPStatus.OK, {"ok": True})


def main():
    init_db()
    httpd = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print("任务全景图 已启动： http://0.0.0.0:%d  （数据库：%s）" % (PORT, DB_PATH))
    print("按 Ctrl+C 停止。")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止…")
        httpd.shutdown()


if __name__ == "__main__":
    main()
