"""Аутентификация и разграничение прав доступа."""

from __future__ import annotations

from functools import wraps

from flask import jsonify, session, g

from .models import User, ROLE_LEVEL


def current_user() -> User | None:
    uid = session.get("user_id")
    if uid is None:
        return None
    if not hasattr(g, "_current_user"):
        g._current_user = db_get_user(uid)
    return g._current_user


def db_get_user(uid: int) -> User | None:
    return User.query.get(uid)


def login_user(user: User) -> None:
    session.clear()
    session["user_id"] = user.id
    session["role"] = user.role
    session.permanent = True


def logout_user() -> None:
    session.clear()


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if current_user() is None:
            return jsonify({"ok": False, "error": "Требуется вход в систему"}), 401
        return view(*args, **kwargs)

    return wrapper


def role_required(min_role: str):
    """Декоратор: доступ только для роли не ниже min_role."""

    min_level = ROLE_LEVEL[min_role]

    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            user = current_user()
            if user is None:
                return jsonify({"ok": False, "error": "Требуется вход в систему"}), 401
            if user.level < min_level:
                return jsonify({"ok": False, "error": "Недостаточно прав доступа"}), 403
            return view(*args, **kwargs)

        return wrapper

    return decorator
