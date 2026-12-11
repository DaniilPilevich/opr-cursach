"""REST API: аутентификация, расчёты, анализ чувствительности, управление."""

from __future__ import annotations

import json

from flask import Blueprint, jsonify, request, send_file
from io import BytesIO

from . import sensitivity as S
from .auth import current_user, login_required, login_user, logout_user, role_required
from .export_excel import build_solve_workbook
from .models import ROLE_LEVEL, ROLE_TITLES, Run, Setting, User, db
from .optimizer import (
    ProblemData,
    compare_methods,
    default_problem,
    solve_interior_with_trace,
    solve_milp,
    solve_simplex_with_trace,
)

api = Blueprint("api", __name__, url_prefix="/api")

BASE_PROBLEM_KEY = "base_problem"


# --------------------------------------------------------------------------- #
#  Вспомогательные функции
# --------------------------------------------------------------------------- #
def _base_problem() -> ProblemData:
    row = db.session.get(Setting, BASE_PROBLEM_KEY)
    if row is None:
        return default_problem()
    data = json.loads(row.value)
    return ProblemData(
        data["type_names"], data["profit"], data["resource_names"],
        data["coefficients"], data["resources"],
    )


def _parse_problem(body: dict) -> ProblemData:
    data = body.get("problem") or _base_problem().to_dict()
    return ProblemData(
        type_names=list(data["type_names"]),
        profit=[float(v) for v in data["profit"]],
        resource_names=list(data["resource_names"]),
        coefficients=[[float(v) for v in row] for row in data["coefficients"]],
        resources=[float(v) for v in data["resources"]],
    )


def _save_run(kind: str, payload: dict, result: dict) -> None:
    user = current_user()
    if user is None:
        return
    run = Run(user_id=user.id, kind=kind,
              payload=json.dumps(payload, ensure_ascii=False),
              result=json.dumps(result, ensure_ascii=False))
    db.session.add(run)
    db.session.commit()


def _error(message: str, code: int = 400):
    return jsonify({"ok": False, "error": message}), code


# --------------------------------------------------------------------------- #
#  Аутентификация
# --------------------------------------------------------------------------- #
@api.post("/auth/login")
def auth_login():
    body = request.get_json(silent=True) or {}
    username = (body.get("username") or "").strip()
    password = body.get("password") or ""
    user = User.query.filter_by(username=username).first()
    if user is None or not user.check_password(password):
        return _error("Неверное имя пользователя или пароль", 401)
    login_user(user)
    return jsonify({"ok": True, "user": user.to_dict()})


@api.post("/auth/logout")
def auth_logout():
    logout_user()
    return jsonify({"ok": True})


@api.get("/auth/me")
def auth_me():
    user = current_user()
    if user is None:
        return jsonify({"ok": False, "user": None})
    return jsonify({"ok": True, "user": user.to_dict()})


# --------------------------------------------------------------------------- #
#  Базовые данные задачи
# --------------------------------------------------------------------------- #
@api.get("/problem")
@login_required
def get_problem():
    return jsonify({"ok": True, "problem": _base_problem().to_dict()})


@api.get("/problem/default")
@login_required
def get_default_problem():
    """Эталонные данные варианта 16 (не зависят от сохранённых настроек)."""
    return jsonify({"ok": True, "problem": default_problem().to_dict()})


@api.put("/problem")
@role_required("admin")
def update_problem():
    body = request.get_json(silent=True) or {}
    prob = _parse_problem(body)
    row = db.session.get(Setting, BASE_PROBLEM_KEY)
    if row is None:
        row = Setting(key=BASE_PROBLEM_KEY, value=json.dumps(prob.to_dict(), ensure_ascii=False))
        db.session.add(row)
    else:
        row.value = json.dumps(prob.to_dict(), ensure_ascii=False)
    db.session.commit()
    return jsonify({"ok": True, "problem": prob.to_dict()})


# --------------------------------------------------------------------------- #
#  Расчёты
# --------------------------------------------------------------------------- #
@api.post("/solve")
@role_required("user")
def post_solve():
    body = request.get_json(silent=True) or {}
    try:
        prob = _parse_problem(body)
    except (KeyError, ValueError) as exc:
        return _error(f"Некорректные данные задачи: {exc}")

    integer = bool(body.get("integer", False))
    method = body.get("method", "simplex")

    # внутренняя точка и сравнение — только LP (целочисленность отключаем)
    if method in ("interior", "compare"):
        integer = False

    # сравнение двух методов всегда на непрерывной постановке
    if method == "compare":
        data = compare_methods(prob)
        data["integer"] = False
        _save_run("solve", {"problem": prob.to_dict(), "integer": False, "method": "compare"}, data)
        return jsonify(data)

    if method == "interior":
        result = solve_interior_with_trace(prob)
    elif integer:
        # ход решения = симплекс-таблицы LP + итоговый целочисленный вектор
        lp_trace = solve_simplex_with_trace(prob)
        result = solve_milp(prob)
        result.trace = [
            *lp_trace.trace,
            {
                "kind": "vector",
                "title": "MILP: целочисленное решение",
                "columns": [f"x{j+1}" for j in range(prob.n_types)] + ["Z_LP", "Z_MILP"],
                "row": [
                    *[float(v) for v in result.x],
                    float(lp_trace.objective),
                    float(result.objective),
                ],
            },
        ]
    else:
        result = solve_simplex_with_trace(prob)

    payload = {"problem": prob.to_dict(), "integer": integer, "method": method}
    data = result.as_dict(prob)
    data["ok"] = True
    data["integer"] = integer
    _save_run("solve", payload, data)
    return jsonify(data)


@api.post("/export/solve")
@role_required("user")
def export_solve():
    """Скачать оформленный Excel-отчёт по последнему (переданному) решению."""
    body = request.get_json(silent=True) or {}
    data = body.get("result") or body
    if not data.get("x") and data.get("result"):
        data = data["result"]
    if not data.get("success", True) and data.get("x") is None:
        return _error("Нет данных решения для экспорта")
    try:
        content = build_solve_workbook(data)
    except Exception as exc:
        return _error(f"Не удалось сформировать Excel: {exc}", 500)
    return send_file(
        BytesIO(content),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name="OPR_reshenie_var16.xlsx",
    )


@api.post("/sensitivity")
@role_required("user")
def post_sensitivity():
    body = request.get_json(silent=True) or {}
    try:
        prob = _parse_problem(body)
    except (KeyError, ValueError) as exc:
        return _error(f"Некорректные данные задачи: {exc}")

    report = S.analyze(prob)
    data = {"ok": True, **report.as_dict()}
    data["type_names"] = prob.type_names
    data["resource_names"] = prob.resource_names
    data["resource_short"] = ["Время", "Реклама", "Площадь"][: prob.n_resources]
    _save_run("sensitivity", {"problem": prob.to_dict()}, data)
    return jsonify(data)


@api.post("/scenarios")
@role_required("user")
def post_scenarios():
    body = request.get_json(silent=True) or {}
    try:
        prob = _parse_problem(body)
    except (KeyError, ValueError) as exc:
        return _error(f"Некорректные данные задачи: {exc}")

    kind = body.get("kind", "profit")
    pct = float(body.get("pct", 10))

    if kind == "profit":
        items = S.scenario_profit(prob, pct)
        result = {"kind": kind, "pct": pct, "items": items}
    elif kind == "resource":
        index = int(body.get("index", 0))
        plus = S.scenario_resource(prob, index, abs(pct))
        minus = S.scenario_resource(prob, index, -abs(pct))
        result = {"kind": kind, "pct": pct, "index": index, "plus": plus, "minus": minus}
    elif kind == "min":
        minimum = float(body.get("minimum", 200))
        result = {"kind": kind, "item": S.scenario_min_quantity(prob, minimum)}
    else:
        return _error(f"Неизвестный тип сценария: {kind}")

    data = {"ok": True, "type_names": prob.type_names,
            "resource_names": prob.resource_names, **result}
    _save_run("scenario", {"problem": prob.to_dict(), **body}, data)
    return jsonify(data)


# --------------------------------------------------------------------------- #
#  История расчётов
# --------------------------------------------------------------------------- #
@api.get("/history")
@login_required
def get_history():
    user = current_user()
    query = Run.query
    if user.role != "admin":
        query = query.filter_by(user_id=user.id)
    runs = query.order_by(Run.created_at.desc()).limit(100).all()
    return jsonify({"ok": True, "runs": [r.to_dict(with_data=False) for r in runs]})


@api.get("/history/<int:run_id>")
@login_required
def get_run(run_id: int):
    user = current_user()
    run = db.session.get(Run, run_id)
    if run is None:
        return _error("Запись не найдена", 404)
    if user.role != "admin" and run.user_id != user.id:
        return _error("Нет доступа к этой записи", 403)
    return jsonify({"ok": True, "run": run.to_dict()})


@api.delete("/history/<int:run_id>")
@role_required("user")
def delete_run(run_id: int):
    user = current_user()
    run = db.session.get(Run, run_id)
    if run is None:
        return _error("Запись не найдена", 404)
    if user.role != "admin" and run.user_id != user.id:
        return _error("Нет доступа к этой записи", 403)
    db.session.delete(run)
    db.session.commit()
    return jsonify({"ok": True})


# --------------------------------------------------------------------------- #
#  Управление пользователями (только администратор)
# --------------------------------------------------------------------------- #
@api.get("/users")
@role_required("admin")
def list_users():
    users = User.query.order_by(User.id).all()
    return jsonify({"ok": True, "users": [u.to_dict() for u in users],
                    "roles": [{"value": k, "title": v} for k, v in ROLE_TITLES.items()]})


@api.post("/users")
@role_required("admin")
def create_user():
    body = request.get_json(silent=True) or {}
    username = (body.get("username") or "").strip()
    password = body.get("password") or ""
    role = body.get("role", "user")
    if not username or not password:
        return _error("Нужно указать имя и пароль")
    if role not in ROLE_LEVEL:
        return _error("Недопустимая роль")
    if User.query.filter_by(username=username).first() is not None:
        return _error("Пользователь с таким именем уже существует")
    user = User(username=username, role=role)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return jsonify({"ok": True, "user": user.to_dict()})


@api.put("/users/<int:user_id>")
@role_required("admin")
def update_user(user_id: int):
    body = request.get_json(silent=True) or {}
    user = db.session.get(User, user_id)
    if user is None:
        return _error("Пользователь не найден", 404)
    if "role" in body:
        if body["role"] not in ROLE_LEVEL:
            return _error("Недопустимая роль")
        user.role = body["role"]
    if body.get("password"):
        user.set_password(body["password"])
    db.session.commit()
    return jsonify({"ok": True, "user": user.to_dict()})


@api.delete("/users/<int:user_id>")
@role_required("admin")
def delete_user(user_id: int):
    user = db.session.get(User, user_id)
    if user is None:
        return _error("Пользователь не найден", 404)
    if user.id == current_user().id:
        return _error("Нельзя удалить самого себя")
    db.session.delete(user)
    db.session.commit()
    return jsonify({"ok": True})
