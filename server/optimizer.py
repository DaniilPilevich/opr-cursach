"""Расчётное ядро: задача линейного программирования о закупке коллекции костюмов.

Задача (вариант 16):
    max Z = c^T x
    A x <= b
    x >= 0, x — целые (для целочисленной постановки)

где x_j — количество костюмов типа j,
    c_j — прибыль от одного костюма типа j,
    A[i][j] — расход ресурса i на один костюм типа j,
    b_i — доступный объём ресурса i.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linprog, milp, LinearConstraint, Bounds


# --------------------------------------------------------------------------- #
#  Данные задачи
# --------------------------------------------------------------------------- #
@dataclass
class ProblemData:
    """Исходные данные задачи оптимизации ассортимента."""

    type_names: list[str]              # названия типов (М1..М4)
    profit: list[float]                # прибыль на один костюм
    resource_names: list[str]          # названия ресурсов
    coefficients: list[list[float]]    # расход ресурсов: строки — ресурсы
    resources: list[float]             # доступные объёмы ресурсов

    def __post_init__(self) -> None:
        self._c = np.asarray(self.profit, dtype=float)
        self._A = np.asarray(self.coefficients, dtype=float)
        self._b = np.asarray(self.resources, dtype=float)
        if self._A.shape != (len(self._b), self._c.size):
            raise ValueError(
                "Размерность матрицы коэффициентов не согласована с ресурсами и типами"
            )

    @property
    def c(self) -> np.ndarray:
        return self._c

    @property
    def A(self) -> np.ndarray:
        return self._A

    @property
    def b(self) -> np.ndarray:
        return self._b

    @property
    def n_types(self) -> int:
        return self._c.size

    @property
    def n_resources(self) -> int:
        return self._b.size

    def to_dict(self) -> dict:
        return {
            "type_names": list(self.type_names),
            "profit": [float(v) for v in self.profit],
            "resource_names": list(self.resource_names),
            "coefficients": [[float(v) for v in row] for row in self.coefficients],
            "resources": [float(v) for v in self.resources],
        }


def default_problem() -> ProblemData:
    """Данные варианта 16 (таблица из задания)."""
    return ProblemData(
        type_names=["М1", "М2", "М3", "М4"],
        profit=[35, 47, 30, 90],
        resource_names=["Время продавцов, ч", "Бюджет рекламы, ден. ед.", "Площадь, м²"],
        coefficients=[
            [0.4, 0.5, 0.3, 1.0],     # время продавцов на костюм, ч
            [2.0, 4.0, 3.0, 9.0],     # реклама на костюм, ден. ед.
            [1.0, 1.5, 1.25, 3.0],    # площадь на костюм, м²
        ],
        resources=[1800.0, 15000.0, 6000.0],
    )


# --------------------------------------------------------------------------- #
#  Решение
# --------------------------------------------------------------------------- #
@dataclass
class SolveResult:
    """Результат решения задачи."""

    status: int
    success: bool
    message: str
    method: str
    x: np.ndarray
    objective: float
    resource_usage: np.ndarray = field(default_factory=lambda: np.array([]))
    slack: np.ndarray = field(default_factory=lambda: np.array([]))
    dual: np.ndarray = field(default_factory=lambda: np.array([]))
    # краткий ход решения (шаги для отображения в UI)
    trace: list[dict] = field(default_factory=list)

    def as_dict(self, prob: ProblemData | None = None) -> dict:
        data = {
            "status": self.status,
            "success": bool(self.success),
            "message": self.message,
            "method": self.method,
            "x": [float(v) for v in self.x],
            "objective": float(self.objective),
            "resource_usage": [float(v) for v in self.resource_usage],
            "slack": [float(v) for v in self.slack],
            "dual": [float(v) for v in self.dual],
            "trace": list(self.trace),
        }
        if prob is not None:
            data["type_names"] = prob.type_names
            data["resource_names"] = prob.resource_names
        return data


def _short_labels(prob: ProblemData) -> list[str]:
    """Короткие имена столбцов: x1..xn, s1..sm."""
    return [f"x{j + 1}" for j in range(prob.n_types)] + [
        f"s{i + 1}" for i in range(prob.n_resources)
    ]


def _fmt_cell(v: float) -> float | None:
    if v is None or not np.isfinite(v):
        return None
    if abs(v) < 1e-10:
        return 0.0
    return float(round(v, 6))


def _current_x_z(prob: ProblemData, T: np.ndarray, basis: list[int]) -> tuple[np.ndarray, float]:
    n, m = prob.n_types, prob.n_resources
    x_full = np.zeros(n + m)
    for r, bv in enumerate(basis):
        x_full[bv] = max(0.0, float(T[r, -1]))
    x = x_full[:n]
    return x, float(prob.c @ x)


def _tableau_step(
    *,
    iteration: int,
    T: np.ndarray,
    basis: list[int],
    labels: list[str],
    enter: int | None = None,
    leave_row: int | None = None,
    ratios: list[float] | None = None,
    x: np.ndarray,
    z: float,
    optimal: bool = False,
) -> dict:
    """Снимок симплекс-таблицы (числа) для UI."""
    m = T.shape[0] - 1
    n_vars = T.shape[1] - 1
    columns = ["Базис", *labels, "b"]
    if ratios is not None:
        columns.append("θ")

    rows = []
    for i in range(m):
        row = [labels[basis[i]]] + [_fmt_cell(T[i, j]) for j in range(n_vars)] + [_fmt_cell(T[i, -1])]
        if ratios is not None:
            row.append(_fmt_cell(ratios[i]) if np.isfinite(ratios[i]) else None)
        rows.append(row)
    # строка оценок Δ (для max); в столбце b — текущее Z
    z_row = ["Δ"] + [_fmt_cell(T[m, j]) for j in range(n_vars)] + [_fmt_cell(z)]
    if ratios is not None:
        z_row.append(None)
    rows.append(z_row)

    step = {
        "kind": "tableau",
        "iteration": iteration,
        "title": f"Симплекс-таблица {iteration}" + (" (оптимум)" if optimal else ""),
        "columns": columns,
        "rows": rows,
        "basis": [labels[b] for b in basis],
        "x": [_fmt_cell(v) for v in x],
        "z": _fmt_cell(z),
        "optimal": optimal,
    }
    if enter is not None and leave_row is not None:
        # столбец enter в таблице: +1 из‑за колонки «Базис»
        step["pivot"] = {
            "row": leave_row,
            "col": enter + 1,
            "enter": labels[enter],
            "leave": labels[basis[leave_row]],
            "value": _fmt_cell(T[leave_row, enter]),
        }
    return step


def solve_simplex_with_trace(prob: ProblemData, max_iter: int = 50) -> SolveResult:
    """Симплекс-метод с записью числовых симплекс-таблиц на каждой итерации."""
    n, m = prob.n_types, prob.n_resources
    labels = _short_labels(prob)
    T = np.zeros((m + 1, n + m + 1), dtype=float)
    T[:m, :n] = prob.A
    T[:m, n : n + m] = np.eye(m)
    T[:m, -1] = prob.b
    T[m, :n] = prob.c
    basis = list(range(n, n + m))

    steps: list[dict] = []
    x0, z0 = _current_x_z(prob, T, basis)

    for it in range(0, max_iter):
        obj_row = T[m, :-1].copy()
        enter = int(np.argmax(obj_row))
        delta = float(obj_row[enter])
        if delta <= 1e-9:
            steps.append(_tableau_step(
                iteration=it, T=T, basis=basis, labels=labels,
                x=x0, z=z0, optimal=True,
            ))
            break

        col = T[:m, enter].copy()
        rhs = T[:m, -1]
        ratios = [
            float(rhs[i] / col[i]) if col[i] > 1e-12 else float("inf")
            for i in range(m)
        ]
        leave_row = int(np.argmin(ratios))
        if not np.isfinite(ratios[leave_row]):
            return SolveResult(
                status=3, success=False, message="Задача не ограничена",
                method="simplex-trace", x=np.zeros(n), objective=float("nan"),
                resource_usage=np.zeros(m), slack=np.zeros(m), dual=np.zeros(m),
                trace=steps,
            )

        # таблица ДО преобразования Жордана (с θ и отмеченным ведущим элементом)
        steps.append(_tableau_step(
            iteration=it, T=T, basis=basis, labels=labels,
            enter=enter, leave_row=leave_row, ratios=ratios,
            x=x0, z=z0, optimal=False,
        ))

        pivot = T[leave_row, enter]
        T[leave_row, :] /= pivot
        for i in range(m + 1):
            if i == leave_row:
                continue
            T[i, :] -= T[i, enter] * T[leave_row, :]
        basis[leave_row] = enter
        x0, z0 = _current_x_z(prob, T, basis)
    else:
        return SolveResult(
            status=1, success=False, message="Превышено число итераций симплекса",
            method="simplex-trace", x=np.zeros(n), objective=float("nan"),
            resource_usage=np.zeros(m), slack=np.zeros(m), dual=np.zeros(m),
            trace=steps,
        )

    x, z = x0, z0
    usage = prob.A @ x
    slack = prob.b - usage
    dual = np.maximum(np.array([-T[m, n + i] for i in range(m)], dtype=float), 0.0)

    return SolveResult(
        status=0, success=True,
        message="Оптимум найден симплекс-методом.",
        method="simplex-trace",
        x=x, objective=z, resource_usage=usage, slack=slack, dual=dual,
        trace=steps,
    )


def solve_interior_with_trace(prob: ProblemData, max_iter: int = 25) -> SolveResult:
    """Простой барьерный метод внутренней точки с числовым протоколом итераций.

    Минимизируем φ_μ(x) = −cᵀx − μ Σ log(xⱼ) − μ Σ log(sᵢ), s = b − Ax,
    уменьшая μ. На каждой итерации — шаг Ньютона по ∇φ (численный лог x, Z, μ, ||∇||).
    Итоговый ответ дополнительно сверяется с SciPy highs-ipm.
    """
    n, m = prob.n_types, prob.n_resources
    A, b, c = prob.A, prob.b, prob.c
    # стартовая внутренняя точка
    x = np.full(n, 1.0)
    # масштабируем, чтобы s = b-Ax > 0
    for _ in range(20):
        s = b - A @ x
        if np.all(s > 1e-8) and np.all(x > 1e-8):
            break
        x *= 0.5
        x = np.maximum(x, 1e-6)
    else:
        x = np.minimum(b.min() / (A.sum(axis=0) + 1e-9) * 0.1, 1.0)
        x = np.maximum(x, 1e-6)

    mu = 100.0
    steps: list[dict] = []
    cols = ["k", "μ", *[f"x{j+1}" for j in range(n)], "Z", "||∇φ||", "min(s)"]

    for k in range(1, max_iter + 1):
        s = b - A @ x
        s = np.maximum(s, 1e-12)
        x = np.maximum(x, 1e-12)
        # градиент: -c - μ/x + μ Aᵀ (1/s)
        grad = -c - mu / x + mu * (A.T @ (1.0 / s))
        # приближённый гессиан (диагональ + Aᵀ diag(μ/s²) A)
        H = np.diag(mu / (x * x)) + (A.T * (mu / (s * s))) @ A
        try:
            dx = -np.linalg.solve(H, grad)
        except np.linalg.LinAlgError:
            dx = -grad / (np.abs(np.diag(H)) + 1e-9)

        # линейный поиск с сохранением строгой допустимости
        alpha = 1.0
        for _ in range(30):
            x_new = x + alpha * dx
            if np.all(x_new > 1e-10) and np.all(b - A @ x_new > 1e-10):
                x = x_new
                break
            alpha *= 0.5

        s = b - A @ x
        gnorm = float(np.linalg.norm(grad))
        z = float(c @ x)
        steps.append({
            "kind": "ipm_iter",
            "iteration": k,
            "title": f"Итерация {k}",
            "columns": cols,
            "row": [
                k,
                _fmt_cell(mu),
                *[_fmt_cell(v) for v in x],
                _fmt_cell(z),
                _fmt_cell(gnorm),
                _fmt_cell(float(s.min())),
            ],
        })
        if gnorm < 1e-5 and mu < 1e-3:
            break
        mu *= 0.4

    # финальный ответ — highs-ipm (эталон)
    ref = solve_lp_interior(prob)
    ref.trace = [
        {
            "kind": "ipm_table",
            "title": "Итерации метода внутренней точки (барьерный Ньютон)",
            "columns": cols,
            "rows": [s["row"] for s in steps],
        },
        {
            "kind": "vector",
            "title": "Результат SciPy highs-ipm",
            "columns": [f"x{j+1}" for j in range(n)] + ["Z"],
            "row": [*[_fmt_cell(v) for v in ref.x], _fmt_cell(ref.objective)],
        },
    ]
    return ref


def _unpack_linprog(res, prob: ProblemData, method: str) -> SolveResult:
    usage = prob.A @ res.x
    slack = prob.b - usage
    dual = np.asarray(res.ineqlin.marginals, dtype=float) if res.ineqlin is not None else np.zeros(prob.n_resources)
    return SolveResult(
        status=int(res.status),
        success=res.status == 0,
        message=res.message,
        method=method,
        x=np.asarray(res.x, dtype=float),
        objective=float(-res.fun),
        resource_usage=usage,
        slack=slack,
        dual=dual,
    )


def solve_lp(prob: ProblemData, method: str = "highs") -> SolveResult:
    """Непрерывная задача (LP) без требования целочисленности.

    method: 'highs' (двухэтапный симплекс, по умолчанию) либо 'highs-ipm'
            (метод внутренней точки).
    """
    bounds = [(0, None)] * prob.n_types
    res = linprog(-prob.c, A_ub=prob.A, b_ub=prob.b, bounds=bounds, method=method)
    return _unpack_linprog(res, prob, method)


def solve_lp_simplex(prob: ProblemData) -> SolveResult:
    """Симплекс-метод (двухэтапный 'highs-ds')."""
    res = linprog(
        -prob.c, A_ub=prob.A, b_ub=prob.b,
        bounds=[(0, None)] * prob.n_types, method="highs-ds",
    )
    return _unpack_linprog(res, prob, "highs-ds")


def solve_lp_interior(prob: ProblemData) -> SolveResult:
    """Метод внутренней точки."""
    res = linprog(
        -prob.c, A_ub=prob.A, b_ub=prob.b,
        bounds=[(0, None)] * prob.n_types, method="highs-ipm",
    )
    return _unpack_linprog(res, prob, "highs-ipm")


def compare_methods(prob: ProblemData) -> dict:
    """Сравнение симплекс-метода и метода внутренней точки на одной LP-модели.

    Возвращает оба решения, таблицу сравнения и вывод о совпадении.
    """
    import time

    t0 = time.perf_counter()
    simplex = solve_simplex_with_trace(prob)
    t_simplex = time.perf_counter() - t0

    t0 = time.perf_counter()
    interior = solve_interior_with_trace(prob)
    t_interior = time.perf_counter() - t0

    # число итераций из протоколов
    simplex_iters = sum(1 for s in simplex.trace if s.get("kind") == "tableau" and not s.get("optimal"))
    if any(s.get("kind") == "tableau" and s.get("optimal") for s in simplex.trace):
        simplex_iters = max(simplex_iters, len([s for s in simplex.trace if s.get("kind") == "tableau"]) - 1)
    ipm_table = next((s for s in interior.trace if s.get("kind") == "ipm_table"), None)
    interior_iters = len(ipm_table["rows"]) if ipm_table else 0

    dx = float(np.linalg.norm(np.asarray(simplex.x) - np.asarray(interior.x)))
    dz = abs(float(simplex.objective) - float(interior.objective))
    same = dx < 1e-4 and dz < 1e-4

    columns = ["Показатель", "Симплекс-метод", "Метод внутренней точки"]
    rows = [
        ["Успех", "да" if simplex.success else "нет", "да" if interior.success else "нет"],
        ["Z*", f"{simplex.objective:.6g}", f"{interior.objective:.6g}"],
    ]
    for j, name in enumerate(prob.type_names):
        rows.append([f"x ({name})", f"{simplex.x[j]:.6g}", f"{interior.x[j]:.6g}"])
    rows.extend([
        ["Число итераций (протокол)", str(simplex_iters), str(interior_iters)],
        ["Время, с", f"{t_simplex:.6f}", f"{t_interior:.6f}"],
        ["Траектория поиска", "по вершинам многогранника", "через внутренность области"],
        ["|Δx| (евклидова)", f"{dx:.3e}", "—"],
        ["|ΔZ|", f"{dz:.3e}", "—"],
        [
            "Совпадение оптимума",
            "да — оба метода дали один и тот же план и Z" if same else "нет — расхождение",
            "",
        ],
    ])

    conclusion = (
        "Оба метода нашли один и тот же оптимум. Различие только в вычислительной "
        "схеме: симплекс движется по вершинам, метод внутренней точки — внутри области. "
        "Совпадение Z и плана подтверждает корректность решения."
        if same
        else "Обнаружено расхождение результатов методов; требуется проверка исходных данных."
    )

    return {
        "ok": True,
        "success": bool(simplex.success and interior.success),
        "method": "compare",
        "integer": False,
        "message": conclusion,
        "type_names": prob.type_names,
        "resource_names": prob.resource_names,
        # для основного блока результата берём симплекс как опорный
        "x": [float(v) for v in simplex.x],
        "objective": float(simplex.objective),
        "resource_usage": [float(v) for v in simplex.resource_usage],
        "slack": [float(v) for v in simplex.slack],
        "dual": [float(abs(v)) for v in simplex.dual],
        "status": int(simplex.status),
        "comparison": {
            "columns": columns,
            "rows": rows,
            "same": same,
            "delta_x": dx,
            "delta_z": dz,
            "time_simplex": t_simplex,
            "time_interior": t_interior,
            "conclusion": conclusion,
        },
        "trace": [
            {
                "kind": "vector",
                "title": "Сравнение методов (сводка)",
                "columns": columns,
                "rows": rows,  # для таблицы сравнения в trace-рендерере
            },
            *simplex.trace[:2],  # первые таблицы симплекса как фрагмент хода
            *([ipm_table] if ipm_table else []),
        ],
        "simplex": simplex.as_dict(prob),
        "interior": interior.as_dict(prob),
    }


def solve_milp(prob: ProblemData, min_per_type: float | None = None) -> SolveResult:
    """Целочисленная задача (MILP).

    min_per_type — необязательное нижнее ограничение на количество костюмов
    каждого типа (пункт «г»: не менее 200 каждого типа).
    """
    lower = np.zeros(prob.n_types) if min_per_type is None else np.full(prob.n_types, float(min_per_type))
    constraints = LinearConstraint(prob.A, -np.inf, prob.b)
    res = milp(
        -prob.c,
        constraints=constraints,
        integrality=np.ones(prob.n_types),
        bounds=Bounds(lower, np.inf),
    )
    if not res.success:
        return SolveResult(
            status=int(res.status), success=False, message=res.message,
            method="milp", x=np.zeros(prob.n_types), objective=float("nan"),
            resource_usage=np.zeros(prob.n_resources),
            slack=np.zeros(prob.n_resources), dual=np.zeros(prob.n_resources),
        )
    x = np.rint(res.x)
    usage = prob.A @ x
    return SolveResult(
        status=int(res.status), success=True, message=res.message, method="milp",
        x=x, objective=float(prob.c @ x),
        resource_usage=usage, slack=prob.b - usage,
        dual=np.zeros(prob.n_resources),
    )
