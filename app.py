from __future__ import annotations

import hmac
import os
import secrets
from datetime import timedelta
from functools import wraps

from flask import Flask, flash, redirect, render_template, request, session, url_for

from ptx_mobile.config import Settings
from ptx_mobile.transmittal import TransmittalService


settings = Settings.from_env()
app = Flask(__name__)
app.secret_key = settings.flask_secret_key or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=settings.session_cookie_secure,
    PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
)


def csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = csrf_token


def valid_csrf() -> bool:
    expected = session.get("csrf_token", "")
    supplied = request.form.get("csrf_token", "")
    return bool(expected and supplied and hmac.compare_digest(expected, supplied))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("authenticated"):
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


@app.get("/login")
def login():
    return render_template("login.html", config_errors=settings.web_config_errors())


@app.post("/login")
def login_post():
    if not valid_csrf():
        flash("Phiên đăng nhập không hợp lệ. Thử lại.", "error")
        return redirect(url_for("login"))
    if settings.web_config_errors():
        flash("Server chưa cấu hình password/secret.", "error")
        return redirect(url_for("login"))

    username_ok = hmac.compare_digest(request.form.get("username", ""), settings.app_username)
    password_ok = hmac.compare_digest(request.form.get("password", ""), settings.app_password)
    if not (username_ok and password_ok):
        flash("Sai tài khoản hoặc mật khẩu.", "error")
        return redirect(url_for("login"))

    session.clear()
    session["authenticated"] = True
    session["csrf_token"] = secrets.token_urlsafe(32)
    session.permanent = True
    return redirect(url_for("index"))


@app.post("/logout")
@login_required
def logout():
    if valid_csrf():
        session.clear()
    return redirect(url_for("login"))


def build_service():
    errors = settings.dropbox_config_errors() + settings.google_config_errors()
    if errors:
        raise RuntimeError(" | ".join(errors))
    return TransmittalService(settings)


@app.get("/")
@login_required
def index():
    try:
        service = build_service()
        health = service.preflight()
        plans = service.scan()
        return render_template(
            "index.html",
            plans=plans,
            health=health,
            projects_root=settings.projects_root,
            google_enabled=settings.enable_google_sheets,
        )
    except Exception as exc:
        return render_template(
            "index.html",
            plans=[],
            health={},
            projects_root=settings.projects_root,
            google_enabled=settings.enable_google_sheets,
            fatal_error=str(exc),
        )


@app.post("/run")
@login_required
def run_transmittal():
    if not valid_csrf():
        flash("Phiên thao tác không hợp lệ. Tải lại trang.", "error")
        return redirect(url_for("index"))

    selected = request.form.getlist("selected")
    if not selected:
        flash("Chưa chọn file nào.", "error")
        return redirect(url_for("index"))

    try:
        service = build_service()
        service.preflight()
        results = []
        for filename in selected:
            force = request.form.get(f"force::{filename}") == "1"
            results.append(service.execute_one(filename, force_lower_revision=force))
        return render_template("result.html", results=results)
    except Exception as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))


@app.get("/healthz")
def healthz():
    return {"ok": True}, 200


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    app.run(host="0.0.0.0", port=port, debug=False)
