"""Клиент-серверное приложение: расчёт оптимального ассортимента костюмов.

Точка сборки Flask-приложения (фабрика create_app).
"""

from __future__ import annotations

import os
from pathlib import Path

from flask import Flask, render_template
from werkzeug.middleware.proxy_fix import ProxyFix

from .models import User, db


def _database_uri() -> str:
    url = os.environ.get("DATABASE_URL")
    if url:
        # Render Postgres иногда отдаёт postgres:// — SQLAlchemy ждёт postgresql://
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://") :]
        return url
    # локально / на бесплатном Render: SQLite в instance/
    root = Path(__file__).resolve().parent.parent
    instance = root / "instance"
    instance.mkdir(exist_ok=True)
    return "sqlite:///" + str(instance / "opr.db").replace("\\", "/")


def create_app() -> Flask:
    app = Flask(__name__, template_folder="templates", static_folder="static")

    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "opr-cursach-dev-key-change-me"),
        SQLALCHEMY_DATABASE_URI=_database_uri(),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        JSON_AS_ASCII=False,
        PERMANENT_SESSION_LIFETIME=60 * 60 * 8,
        SESSION_COOKIE_SAMESITE="Lax",
    )

    # HTTPS за прокси Render / аналогов
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)

    from .api import api
    app.register_blueprint(api)

    with app.app_context():
        db.create_all()
        _seed_default_users()

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/health")
    def health():
        return {"ok": True}

    return app


def _seed_default_users() -> None:
    """Создаёт учётные записи по умолчанию, если база пуста."""
    if User.query.count() > 0:
        return
    defaults = [
        ("admin", "admin123", "admin"),
        ("analyst", "analyst123", "user"),
        ("viewer", "viewer123", "viewer"),
    ]
    for username, password, role in defaults:
        user = User(username=username, role=role)
        user.set_password(password)
        db.session.add(user)
    db.session.commit()
