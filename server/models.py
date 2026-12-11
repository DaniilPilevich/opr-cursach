"""Модели базы данных (пользователи и история расчётов)."""

from __future__ import annotations

import json
from datetime import datetime

from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()

# иерархия ролей: чем больше число, тем больше прав
ROLE_LEVEL = {"viewer": 1, "user": 2, "admin": 3}
ROLE_TITLES = {
    "viewer": "Наблюдатель (только просмотр)",
    "user": "Аналитик (расчёты)",
    "admin": "Администратор (полный доступ)",
}


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(16), nullable=False, default="user")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    runs = db.relationship("Run", backref="user", lazy=True, cascade="all, delete-orphan")

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def level(self) -> int:
        return ROLE_LEVEL.get(self.role, 0)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "username": self.username,
            "role": self.role,
            "role_title": ROLE_TITLES.get(self.role, self.role),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Setting(db.Model):
    """Хранилище базовых (эталонных) данных задачи."""

    __tablename__ = "settings"

    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.Text, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Run(db.Model):
    """Сохранённый расчёт (для истории и «только просмотра»)."""

    __tablename__ = "runs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    kind = db.Column(db.String(32), nullable=False)       # solve / sensitivity / scenario
    payload = db.Column(db.Text, nullable=False)          # входные данные (JSON)
    result = db.Column(db.Text, nullable=False)           # результат (JSON)

    def to_dict(self, with_data: bool = True) -> dict:
        data = {
            "id": self.id,
            "user": self.user.username if self.user else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "kind": self.kind,
        }
        if with_data:
            data["payload"] = json.loads(self.payload)
            data["result"] = json.loads(self.result)
        return data
