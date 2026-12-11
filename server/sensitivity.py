"""Анализ чувствительности для задачи о закупке костюмов.

Реализованы:
  * теневые цены (двойственные оценки) ресурсов;
  * диапазоны устойчивости правых частей (ресурсов);
  * диапазоны устойчивости коэффициентов целевой функции (прибылей);
  * сокращённые стоимости (reduced costs);
  * сценарии: прибыль ±10 %, ресурс ±15 %, условие «не менее N каждого типа».

Расчёты выполняются на непрерывной (LP) постановке — так же, как это делает
надстройка «Поиск решения» при построении отчёта по устойчивости.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .optimizer import ProblemData, SolveResult, solve_lp_simplex, solve_milp

_TOL = 1e-7


# --------------------------------------------------------------------------- #
#  Определение оптимального базиса
# --------------------------------------------------------------------------- #
def _optimal_basis(prob: ProblemData, x: np.ndarray, slack: np.ndarray):
    """Возвращает (basic_indices, B, cost_B) для оптимального решения LP.

    Полная матрица ограничений имеет вид M = [A | I] (m x (n+m));
    базисные переменные — те, что положительны в оптимуме, остальные
    добираются так, чтобы матрица базиса была обратима.
    """
    n, m = prob.n_types, prob.n_resources
    M = np.hstack([prob.A, np.eye(m)])
    costs = np.concatenate([prob.c, np.zeros(m)])
    vals = np.concatenate([np.asarray(x, float), np.asarray(slack, float)])

    chosen: list[int] = []
    for idx in np.argsort(-vals):
        if len(chosen) >= m:
            break
        if vals[idx] > 1e-9:
            chosen.append(int(idx))
    for idx in range(M.shape[1]):
        if len(chosen) >= m:
            break
        if idx in chosen:
            continue
        trial = chosen + [idx]
        if np.linalg.matrix_rank(M[:, trial]) == len(trial):
            chosen.append(idx)
    B = M[:, chosen]
    return chosen, B, costs[chosen]


def _dual_and_reduced(prob: ProblemData, chosen, B, cost_B, x, slack):
    n, m = prob.n_types, prob.n_resources
    M = np.hstack([prob.A, np.eye(m)])
    costs = np.concatenate([prob.c, np.zeros(m)])
    y = cost_B @ np.linalg.inv(B)
    reduced = costs - y @ M
    return y, reduced, M, costs


# --------------------------------------------------------------------------- #
#  Анализ
# --------------------------------------------------------------------------- #
@dataclass
class SensitivityReport:
    x: list[float]
    objective: float
    binding: list[bool]
    shadow_prices: list[float]
    reduced_costs: list[float]
    rhs_increase: list[float]
    rhs_decrease: list[float]
    obj_increase: list[float]
    obj_decrease: list[float]
    critical_resource: int
    extreme_values: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        def _num(v: float):
            """JSON-совместимое число: inf/-inf → null."""
            if v is None:
                return None
            f = float(v)
            if not np.isfinite(f):
                return None
            return f

        return {
            "x": [float(v) for v in self.x],
            "objective": float(self.objective),
            "binding": [bool(v) for v in self.binding],
            "shadow_prices": [float(v) for v in self.shadow_prices],
            "reduced_costs": [float(v) for v in self.reduced_costs],
            "rhs_increase": [_num(v) for v in self.rhs_increase],
            "rhs_decrease": [_num(v) for v in self.rhs_decrease],
            "obj_increase": [_num(v) for v in self.obj_increase],
            "obj_decrease": [_num(v) for v in self.obj_decrease],
            "critical_resource": int(self.critical_resource),
        }


def analyze(prob: ProblemData, result: SolveResult | None = None) -> SensitivityReport:
    """Строит анализ чувствительности (аналог «Отчёта по устойчивости»)."""
    n, m = prob.n_types, prob.n_resources
    res = result or solve_lp_simplex(prob)
    x = np.asarray(res.x, dtype=float)
    slack = np.asarray(res.slack, dtype=float)
    slack = np.where(np.abs(slack) < 1e-8, 0.0, slack)

    chosen, B, cost_B = _optimal_basis(prob, x, slack)
    Binv = np.linalg.inv(B)
    y, reduced, M, costs = _dual_and_reduced(prob, chosen, B, cost_B, x, slack)
    y = np.where(np.abs(y) < 1e-9, 0.0, y)

    basic_set = set(chosen)

    # --- диапазоны устойчивости правых частей (ресурсов) -------------------- #
    rhs_inc = np.full(m, np.inf)
    rhs_dec = np.full(m, np.inf)
    xB = Binv @ prob.b
    for i in range(m):
        col = Binv[:, i]                      # ∂x_B/∂b_i
        lo, hi = -np.inf, np.inf              # допустимое изменение Δb_i
        for r in range(m):
            if col[r] > _TOL:
                lo = max(lo, -xB[r] / col[r])
            elif col[r] < -_TOL:
                hi = min(hi, -xB[r] / col[r])
        rhs_dec[i] = -lo if np.isfinite(lo) else np.inf
        rhs_inc[i] = hi if np.isfinite(hi) else np.inf

    # --- диапазоны устойчивости коэффициентов целевой функции ---------------- #
    obj_inc = np.full(n, np.inf)
    obj_dec = np.full(n, np.inf)
    nonbasic = [j for j in range(n + m) if j not in basic_set]
    for j in range(n):
        if j not in basic_set:
            # небазисная переменная: диапазон по её сокращённой стоимости
            rc = reduced[j]
            if rc < -_TOL:
                obj_inc[j] = -rc            # до нуля (пока переменная не войдёт)
            # уменьшение прибыли не меняет решение (пока c_j >= 0) -> ∞
            continue
        r = chosen.index(j)                 # строка базисной переменной
        row = Binv[r, :]                    # ∂y/∂c_j
        lo, hi = -np.inf, np.inf
        for k in nonbasic:
            g = row @ M[:, k]               # ∂(rc_k)/∂c_j = -g
            rc_k = reduced[k]
            if g > _TOL:                    # rc_k уменьшается с ростом c_j
                lo = max(lo, rc_k / g)      # нужно rc_k - Δ g <= 0 -> Δ >= rc_k/g
            elif g < -_TOL:
                hi = min(hi, rc_k / g)      # Δ <= rc_k/g
        obj_dec[j] = -lo if np.isfinite(lo) else np.inf
        obj_inc[j] = hi if np.isfinite(hi) else np.inf

    binding = [bool(abs(s) < 1e-6) for s in slack]
    # наиболее критичный ресурс — связанный с наибольшей тенью (по модулю)
    binding_idx = [i for i in range(m) if binding[i]]
    critical = max(binding_idx, key=lambda i: abs(y[i])) if binding_idx else -1

    return SensitivityReport(
        x=[float(v) for v in x],
        objective=float(res.objective),
        binding=binding,
        shadow_prices=[float(v) for v in y],
        reduced_costs=[float(v) for v in reduced[:n]],
        rhs_increase=[float(v) for v in rhs_inc],
        rhs_decrease=[float(v) for v in rhs_dec],
        obj_increase=[float(v) for v in obj_inc],
        obj_decrease=[float(v) for v in obj_dec],
        critical_resource=int(critical),
    )


# --------------------------------------------------------------------------- #
#  Сценарии
# --------------------------------------------------------------------------- #
def scenario_profit(prob: ProblemData, pct: float) -> list[dict]:
    """Прибыль каждого типа изменяется на pct процентов (по одному за раз).

    Возвращает для каждого типа: новое решение, прибыль, изменение.
    """
    base = solve_milp(prob).objective
    out = []
    factor = 1.0 + pct / 100.0
    for j in range(prob.n_types):
        profit = list(prob.profit)
        profit[j] *= factor
        p = ProblemData(prob.type_names, profit, prob.resource_names,
                        prob.coefficients, prob.resources)
        r = solve_milp(p)
        out.append({
            "index": j,
            "name": prob.type_names[j],
            "profit": profit[j],
            "x": [float(v) for v in r.x],
            "objective": float(r.objective),
            "delta": float(r.objective - base),
        })
    return out


def scenario_resource(prob: ProblemData, resource_index: int, pct: float) -> dict:
    """Изменение указанного ресурса на pct процентов."""
    base = solve_milp(prob).objective
    resources = list(prob.resources)
    resources[resource_index] *= 1.0 + pct / 100.0
    p = ProblemData(prob.type_names, prob.profit, prob.resource_names,
                    prob.coefficients, resources)
    r = solve_milp(p)
    return {
        "index": resource_index,
        "name": prob.resource_names[resource_index],
        "resource": resources[resource_index],
        "x": [float(v) for v in r.x],
        "objective": float(r.objective),
        "delta": float(r.objective - base),
    }


def scenario_min_quantity(prob: ProblemData, minimum: float) -> dict:
    """Условие «закупить не менее N костюмов каждого типа»."""
    base = solve_milp(prob).objective
    r = solve_milp(prob, min_per_type=minimum)
    return {
        "minimum": minimum,
        "x": [float(v) for v in r.x],
        "objective": float(r.objective),
        "delta": float(r.objective - base) if r.success else None,
        "success": r.success,
        "slack": [float(v) for v in r.slack],
    }
