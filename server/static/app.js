/* Клиент: вход, вкладки, расчёты, устойчивость, сценарии, история, пользователи */

(() => {
  "use strict";

  const state = {
    user: null,
    problem: null,
    baseProblem: null,
    lastSolve: null,
    traceSteps: [],
    traceIndex: 0,
  };

  // эталон Excel Solver (вариант 16)
  const EXCEL_REF = { x: [500, 2000, 2000, 0], z: 171500 };

  const chartInstances = {};

  function destroyChart(id) {
    if (chartInstances[id]) {
      chartInstances[id].destroy();
      delete chartInstances[id];
    }
  }

  function makeChart(canvasId, config) {
    destroyChart(canvasId);
    const el = document.getElementById(canvasId);
    if (!el || typeof Chart === "undefined") return null;
    chartInstances[canvasId] = new Chart(el, config);
    return chartInstances[canvasId];
  }

  // ---------- утилиты ----------
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

  function fmt(v, digits = 2) {
    if (v == null || Number.isNaN(v)) return "—";
    if (!Number.isFinite(v)) return v > 0 ? "∞" : "−∞";
    const n = Number(v);
    if (Number.isInteger(n) || Math.abs(n - Math.round(n)) < 1e-9) {
      return Math.round(n).toLocaleString("ru-RU");
    }
    return n.toLocaleString("ru-RU", {
      minimumFractionDigits: 0,
      maximumFractionDigits: digits,
    });
  }

  function showMsg(el, text, kind = "err") {
    if (!el) return;
    el.className = `msg ${kind}`;
    el.textContent = text;
    el.classList.remove("hidden");
  }

  function clearMsg(el) {
    if (!el) return;
    el.classList.add("hidden");
    el.textContent = "";
  }

  function flash(text, kind = "ok") {
    const box = $("#global-msg");
    box.innerHTML = `<div class="msg ${kind}">${escapeHtml(text)}</div>`;
    setTimeout(() => {
      if (box.innerHTML.includes(escapeHtml(text))) box.innerHTML = "";
    }, 4000);
  }

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function api(path, options = {}) {
    const opts = {
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    };
    if (opts.body && typeof opts.body === "object") {
      opts.body = JSON.stringify(opts.body);
    }
    const res = await fetch(`/api${path}`, opts);
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = { ok: false, error: `HTTP ${res.status}` };
    }
    if (!res.ok) {
      const err = new Error(data.error || `Ошибка ${res.status}`);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  function cloneProblem(p) {
    return JSON.parse(JSON.stringify(p));
  }

  function canEdit() {
    return state.user && (state.user.role === "user" || state.user.role === "admin");
  }

  function isAdmin() {
    return state.user && state.user.role === "admin";
  }

  // ---------- вход / сессия ----------
  async function checkSession() {
    try {
      const data = await api("/auth/me");
      if (data.ok && data.user) {
        await enterApp(data.user);
        return;
      }
    } catch {
      /* гость */
    }
    showLogin();
  }

  function showLogin() {
    $("#login-view").classList.remove("hidden");
    $("#app-view").classList.add("hidden");
    state.user = null;
  }

  async function enterApp(user) {
    state.user = user;
    $("#login-view").classList.add("hidden");
    $("#app-view").classList.remove("hidden");
    $("#user-label").textContent = user.username;
    const badge = $("#user-role");
    badge.textContent = user.role_title || user.role;
    badge.className = `badge ${user.role === "admin" ? "admin" : user.role === "user" ? "user" : ""}`;

    $$("[data-admin]").forEach((el) => {
      el.classList.toggle("hidden", !isAdmin());
    });

    // viewer не может менять данные и запускать расчёты
    const locked = !canEdit();
    ["apply-data", "solve-btn", "sens-btn", "scen-btn"].forEach((id) => {
      const btn = document.getElementById(id);
      if (btn) btn.disabled = locked;
    });

    await loadProblem();
    switchTab("data");
  }

  $("#login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearMsg($("#login-error"));
    const fd = new FormData(e.target);
    const username = String(fd.get("username") || "").trim();
    const password = String(fd.get("password") || "");
    try {
      const data = await api("/auth/login", {
        method: "POST",
        body: { username, password },
      });
      await enterApp(data.user);
    } catch (err) {
      showMsg($("#login-error"), err.message || "Ошибка входа", "err");
    }
  });

  $("#logout-btn").addEventListener("click", async () => {
    try {
      await api("/auth/logout", { method: "POST", body: {} });
    } catch {
      /* ignore */
    }
    showLogin();
  });

  // ---------- вкладки ----------
  function switchTab(name) {
    $$("#tabs button").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === name);
    });
    $$(".tab-panel").forEach((p) => p.classList.add("hidden"));
    const panel = $(`#panel-${name}`);
    if (panel) panel.classList.remove("hidden");

    if (name === "hist") loadHistory();
    if (name === "users" && isAdmin()) loadUsers();
    if (name === "scen") fillScenarioResourceSelect();
  }

  $("#tabs").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-tab]");
    if (!btn || btn.classList.contains("hidden")) return;
    switchTab(btn.dataset.tab);
  });

  // ---------- данные задачи ----------
  async function loadProblem() {
    const data = await api("/problem");
    state.baseProblem = cloneProblem(data.problem);
    state.problem = cloneProblem(data.problem);
    renderProblemEditor();
  }

  function renderProblemEditor() {
    const p = state.problem;
    const table = $("#data-table");
    const n = p.type_names.length;
    const m = p.resource_names.length;

    let html = "<thead><tr><th>Показатель</th>";
    for (let j = 0; j < n; j++) html += `<th>${escapeHtml(p.type_names[j])}</th>`;
    html += "</tr></thead><tbody>";

    html += "<tr><td>Прибыль, ден. ед.</td>";
    for (let j = 0; j < n; j++) {
      html += `<td><input type="number" step="any" data-kind="profit" data-j="${j}" value="${p.profit[j]}"></td>`;
    }
    html += "</tr>";

    for (let i = 0; i < m; i++) {
      html += `<tr><td>${escapeHtml(p.resource_names[i])} (на 1 шт.)</td>`;
      for (let j = 0; j < n; j++) {
        html += `<td><input type="number" step="any" data-kind="coef" data-i="${i}" data-j="${j}" value="${p.coefficients[i][j]}"></td>`;
      }
      html += "</tr>";
    }
    html += "</tbody>";
    table.innerHTML = html;

    const box = $("#resource-inputs");
    box.innerHTML = p.resource_names
      .map(
        (name, i) => `
      <div>
        <label>${escapeHtml(name)}</label>
        <input type="number" step="any" data-kind="resource" data-i="${i}" value="${p.resources[i]}">
      </div>`
      )
      .join("");

    const readonly = !canEdit();
    $$("#data-table input, #resource-inputs input").forEach((inp) => {
      inp.disabled = readonly;
    });
  }

  function readProblemFromForm() {
    const p = cloneProblem(state.problem);
    $$("#data-table input, #resource-inputs input").forEach((inp) => {
      const kind = inp.dataset.kind;
      const j = Number(inp.dataset.j);
      const i = Number(inp.dataset.i);
      const val = Number(inp.value);
      if (kind === "profit") p.profit[j] = val;
      if (kind === "coef") p.coefficients[i][j] = val;
      if (kind === "resource") p.resources[i] = val;
    });
    return p;
  }

  $("#apply-data").addEventListener("click", () => {
    if (!canEdit()) return flash("Недостаточно прав", "err");
    state.problem = readProblemFromForm();
    flash("Изменения применены к текущей сессии расчётов", "ok");
  });

  $("#reset-variant16").addEventListener("click", async () => {
    try {
      const data = await api("/problem/default");
      state.problem = cloneProblem(data.problem);
      renderProblemEditor();
      flash("Загружены эталонные данные варианта 16", "ok");
    } catch (err) {
      flash(err.message, "err");
    }
  });

  $("#export-solve").addEventListener("click", async () => {
    if (!state.lastSolve) return flash("Сначала решите задачу", "err");
    try {
      await downloadSolveExcel(state.lastSolve);
    } catch (err) {
      flash(err.message || "Ошибка экспорта", "err");
    }
  });

  $("#save-base").addEventListener("click", async () => {
    if (!isAdmin()) return;
    try {
      const problem = readProblemFromForm();
      const data = await api("/problem", { method: "PUT", body: { problem } });
      state.baseProblem = cloneProblem(data.problem);
      state.problem = cloneProblem(data.problem);
      renderProblemEditor();
      flash("Базовые данные сохранены", "ok");
    } catch (err) {
      flash(err.message, "err");
    }
  });

  // ---------- решение ----------
  function syncSolveControls() {
    const method = $("#solve-method").value;
    const intSel = $("#solve-integer");
    // симплекс / внутренняя точка / сравнение работают только на непрерывной LP
    if (method === "interior" || method === "compare" || method === "simplex") {
      if (method === "interior" || method === "compare") {
        intSel.value = "0";
      }
    }
  }

  $("#solve-method").addEventListener("change", syncSolveControls);
  $("#solve-integer").addEventListener("change", () => {
    // для MILP метод LP не применяется — оставляем выбор, но предупредим при solve
  });

  $("#solve-btn").addEventListener("click", async () => {
    if (!canEdit()) return flash("Роль «наблюдатель» не может запускать расчёты", "err");
    let integer = $("#solve-integer").value === "1";
    const method = $("#solve-method").value;
    // внутренняя точка и сравнение — только непрерывная LP
    if (method === "interior" || method === "compare") {
      integer = false;
      $("#solve-integer").value = "0";
    }
    if (integer && (method === "interior" || method === "compare")) {
      flash("Метод внутренней точки доступен только для непрерывной постановки", "info");
    }
    const problem = readProblemFromForm();
    state.problem = problem;
    try {
      const data = await api("/solve", {
        method: "POST",
        body: { problem, integer, method },
      });
      state.lastSolve = data;
      const exp = $("#export-solve");
      if (exp) exp.disabled = !data.success;
      renderSolveResult(data);
    } catch (err) {
      flash(err.message, "err");
    }
  });

  function excelRefBanner(data) {
    if (!data || !data.success || !data.x) return "";
    const sameZ = Math.abs(Number(data.objective) - EXCEL_REF.z) < 0.51;
    const sameX = EXCEL_REF.x.every((v, i) => Math.abs(Number(data.x[i]) - v) < 0.51);
    if (sameZ && sameX) {
      return `<div class="ref-banner">
        <span class="tag ok">совпало с Excel</span>
        <span>Эталон Solver: план <b>500 / 2000 / 2000 / 0</b>, Z* = <b>171 500</b></span>
      </div>`;
    }
    return `<div class="ref-banner warn">
      <span class="tag warn">отличается от эталона</span>
      <span>Excel Solver (вар. 16): 500 / 2000 / 2000 / 0, Z = 171 500.
      Сейчас: ${data.x.map((v) => fmt(v, 2)).join(" / ")}, Z = ${fmt(data.objective)}</span>
    </div>`;
  }

  async function downloadSolveExcel(data) {
    const res = await fetch("/api/export/solve", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ result: data }),
    });
    if (!res.ok) {
      let msg = `Ошибка экспорта (${res.status})`;
      try {
        const j = await res.json();
        if (j.error) msg = j.error;
      } catch {
        /* ignore */
      }
      throw new Error(msg);
    }
    const blob = await res.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "OPR_reshenie_var16.xlsx";
    a.click();
    URL.revokeObjectURL(a.href);
    flash("Excel-отчёт сохранён", "ok");
  }

  function renderComparison(cmp) {
    if (!cmp) return "";
    const head = (cmp.columns || []).map((c) => `<th>${escapeHtml(c)}</th>`).join("");
    const body = (cmp.rows || [])
      .map((row) => `<tr>${row.map((v) => `<td>${escapeHtml(String(v))}</td>`).join("")}</tr>`)
      .join("");
    const tag = cmp.same
      ? '<span class="tag ok">результаты совпали</span>'
      : '<span class="tag crit">есть расхождение</span>';
    return `
      <div class="panel">
        <h2>Сравнение методов ${tag}</h2>
        <p class="muted small">Симплекс-метод и метод внутренней точки на одной и той же непрерывной модели.</p>
        <div style="overflow-x:auto">
          <table class="res-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>
        </div>
        <p style="margin-top:12px">${escapeHtml(cmp.conclusion || "")}</p>
      </div>`;
  }

  function renderSolveResult(data) {
    const box = $("#solve-result");
    if (!data.success) {
      box.innerHTML = `<div class="panel"><div class="msg err">${escapeHtml(data.message || "Решение не найдено")}</div></div>`;
      return;
    }

    const names = data.type_names || state.problem.type_names;
    const rnames = data.resource_names || state.problem.resource_names;

    // теневые цены из linprog для max-задачи приходят со знаком «−» — показываем модуль
    const dual = (data.dual || []).map((v) => Math.abs(v));

    let html = `
      ${excelRefBanner(data)}
      ${renderComparison(data.comparison)}
      <div class="panel">
        <div class="stat-grid">
          <div class="stat"><div class="label">Прибыль Z, ден. ед.</div><div class="value accent">${fmt(data.objective, 2)}</div></div>
          <div class="stat"><div class="label">Метод</div><div class="value" style="font-size:16px">${escapeHtml(data.method)}${data.integer ? " · MILP" : ""}</div></div>
          <div class="stat"><div class="label">Статус</div><div class="value" style="font-size:16px"><span class="tag ok">оптимум</span></div></div>
        </div>
      </div>
      <div class="two-col">
        <div class="panel">
          <h2>Оптимальный план закупки</h2>
          <div class="chart-wrap"><canvas id="chart-plan"></canvas></div>
        </div>
        <div class="panel">
          <h2>Использование ресурсов</h2>
          <div class="chart-wrap"><canvas id="chart-resources"></canvas></div>
          <table style="margin-top:12px">
            <thead><tr><th>Ресурс</th><th>Использовано</th><th>Запас</th><th>Остаток</th>${dual.length ? "<th>Теневая цена</th>" : ""}</tr></thead>
            <tbody>
              ${rnames
                .map((name, i) => {
                  const usage = data.resource_usage[i];
                  const slack = data.slack[i];
                  const limit = usage + slack;
                  const binding = Math.abs(slack) < 1e-6;
                  return `<tr>
                    <td>${escapeHtml(name)}${binding ? ' <span class="tag crit">связан</span>' : ""}</td>
                    <td class="num">${fmt(usage)}</td>
                    <td class="num">${fmt(limit)}</td>
                    <td class="num">${fmt(slack)}</td>
                    ${dual.length ? `<td class="num">${fmt(dual[i], 4)}</td>` : ""}
                  </tr>`;
                })
                .join("")}
            </tbody>
          </table>
          <p class="muted small" style="margin-top:10px">${escapeHtml(data.message || "")}</p>
        </div>
      </div>
      ${renderTrace(data.trace)}`;
    box.innerHTML = html;
    bindTraceNav();

    const shortRes = ["Труд", "Реклама", "Площадь"];
    makeChart("chart-plan", {
      type: "bar",
      data: {
        labels: names,
        datasets: [{
          label: "Количество, шт.",
          data: data.x,
          backgroundColor: "#0284c7",
          borderRadius: 6,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          title: { display: true, text: "План закупки, шт." },
        },
        scales: {
          y: { beginAtZero: true, title: { display: true, text: "шт." } },
        },
      },
    });
    makeChart("chart-resources", {
      type: "bar",
      data: {
        labels: rnames.map((_, i) => shortRes[i] || `R${i + 1}`),
        datasets: [
          {
            label: "Использовано",
            data: data.resource_usage,
            backgroundColor: "#0284c7",
            borderRadius: 6,
          },
          {
            label: "Лимит",
            data: data.resource_usage.map((u, i) => u + data.slack[i]),
            backgroundColor: "#94a3b8",
            borderRadius: 6,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          title: { display: true, text: "Ресурсы: факт и лимит (свои единицы)" },
        },
        scales: { y: { beginAtZero: true } },
      },
    });
  }

  function cellStr(v) {
    if (v === null || v === undefined) return "—";
    if (typeof v === "number") return fmt(v, 4);
    return escapeHtml(String(v));
  }

  function renderTrace(trace) {
    if (!trace || !trace.length) return "";
    const tableaux = trace.filter((s) => s.kind === "tableau");
    const other = trace.filter((s) => s.kind !== "tableau");

    state.traceSteps = tableaux;
    state.traceIndex = 0;

    let html = `
      <div class="panel">
        <h2>Ход решения (вычислительный протокол)</h2>`;

    if (tableaux.length) {
      html += `
        <p class="muted small">
          Симплекс-таблицы по шагам. Жёлтым отмечен ведущий элемент (pivot).
          Листайте итерации кнопками — как в учебных демонстрациях.
        </p>
        <div class="trace-nav">
          <button type="button" class="btn ghost" id="trace-prev">◀ Назад</button>
          <div class="step-label" id="trace-label">Шаг 1 / ${tableaux.length}</div>
          <button type="button" class="btn ghost" id="trace-next">Вперёд ▶</button>
          <select id="trace-jump" style="max-width:220px">
            ${tableaux
              .map(
                (s, i) =>
                  `<option value="${i}">${escapeHtml(s.title || "Таблица " + i)}</option>`
              )
              .join("")}
          </select>
        </div>
        <div id="trace-step-view">${renderTraceStep(tableaux[0])}</div>`;
    }

    if (other.length) {
      html += `
        <h3 style="margin-top:16px">Дополнительно</h3>
        <div class="trace-list">${other.map((s) => renderTraceStep(s)).join("")}</div>`;
    }

    html += `</div>`;
    return html;
  }

  function bindTraceNav() {
    const prev = $("#trace-prev");
    const next = $("#trace-next");
    const jump = $("#trace-jump");
    const label = $("#trace-label");
    const view = $("#trace-step-view");
    if (!view || !state.traceSteps.length) return;

    const show = (idx) => {
      const n = state.traceSteps.length;
      state.traceIndex = Math.max(0, Math.min(n - 1, idx));
      view.innerHTML = renderTraceStep(state.traceSteps[state.traceIndex]);
      if (label) label.textContent = `Шаг ${state.traceIndex + 1} / ${n}`;
      if (jump) jump.value = String(state.traceIndex);
      if (prev) prev.disabled = state.traceIndex <= 0;
      if (next) next.disabled = state.traceIndex >= n - 1;
    };

    if (prev) prev.onclick = () => show(state.traceIndex - 1);
    if (next) next.onclick = () => show(state.traceIndex + 1);
    if (jump) jump.onchange = () => show(Number(jump.value));
    show(0);
  }

  function renderTraceStep(step) {
    if (step.kind === "tableau") {
      const pivot = step.pivot || null;
      const head = (step.columns || [])
        .map((c) => `<th>${escapeHtml(c)}</th>`)
        .join("");
      const body = (step.rows || [])
        .map((row, ri) => {
          const cells = row
            .map((v, ci) => {
              const isPivot = pivot && ri === pivot.row && ci === pivot.col;
              return `<td class="num${isPivot ? " pivot" : ""}">${cellStr(v)}</td>`;
            })
            .join("");
          return `<tr>${cells}</tr>`;
        })
        .join("");
      const meta = pivot
        ? `<div class="muted small" style="margin:6px 0">pivot: ${escapeHtml(pivot.enter)} → выходит ${escapeHtml(pivot.leave)}; значение = ${cellStr(pivot.value)}; Z = ${cellStr(step.z)}</div>`
        : `<div class="muted small" style="margin:6px 0">базис: ${(step.basis || []).map(escapeHtml).join(", ")}; Z = ${cellStr(step.z)}</div>`;
      return `
        <div class="trace-block">
          <div class="trace-title">${escapeHtml(step.title || "")}</div>
          ${meta}
          <div class="trace-scroll"><table class="trace-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>
        </div>`;
    }

    if (step.kind === "ipm_table") {
      const head = (step.columns || []).map((c) => `<th>${escapeHtml(c)}</th>`).join("");
      const body = (step.rows || [])
        .map((row) => `<tr>${row.map((v) => `<td class="num">${cellStr(v)}</td>`).join("")}</tr>`)
        .join("");
      return `
        <div class="trace-block">
          <div class="trace-title">${escapeHtml(step.title || "")}</div>
          <div class="trace-scroll"><table class="trace-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>
        </div>`;
    }

    if (step.kind === "vector") {
      const head = (step.columns || []).map((c) => `<th>${escapeHtml(c)}</th>`).join("");
      let body;
      if (step.rows && step.rows.length) {
        body = step.rows
          .map((row) => `<tr>${row.map((v) => `<td class="num">${cellStr(v)}</td>`).join("")}</tr>`)
          .join("");
      } else {
        body = `<tr>${(step.row || []).map((v) => `<td class="num">${cellStr(v)}</td>`).join("")}</tr>`;
      }
      return `
        <div class="trace-block">
          <div class="trace-title">${escapeHtml(step.title || "")}</div>
          <div class="trace-scroll"><table class="trace-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>
        </div>`;
    }

    // запасной вариант
    return `
      <div class="trace-block">
        <div class="trace-title">${escapeHtml(step.title || "")}</div>
        <div class="trace-text">${escapeHtml(step.text || "")}</div>
      </div>`;
  }

  // ---------- устойчивость ----------
  $("#sens-btn").addEventListener("click", async () => {
    if (!canEdit()) return flash("Недостаточно прав", "err");
    const problem = readProblemFromForm();
    state.problem = problem;
    try {
      const data = await api("/sensitivity", { method: "POST", body: { problem } });
      renderSensitivity(data);
    } catch (err) {
      flash(err.message, "err");
    }
  });

  function renderSensitivity(data) {
    const box = $("#sens-result");
    const names = data.type_names;
    const rnames = data.resource_names;
    const short = data.resource_short || rnames;
    const crit = data.critical_resource;

    let html = `
      <div class="panel">
        <div class="stat-grid">
          <div class="stat"><div class="label">Z (LP)</div><div class="value accent">${fmt(data.objective)}</div></div>
          <div class="stat"><div class="label">Критичный ресурс</div><div class="value" style="font-size:15px">${
            crit >= 0 ? escapeHtml(short[crit] || rnames[crit]) : "—"
          }</div></div>
        </div>
      </div>
      <div class="panel">
        <h2>Теневые цены ресурсов</h2>
        <div class="chart-wrap"><canvas id="chart-shadow"></canvas></div>
      </div>
      <div class="panel">
        <h2>Теневые цены и диапазоны ресурсов</h2>
        <table>
          <thead><tr><th>Ресурс</th><th>Теневая цена</th><th>Связан</th><th>Допуск −</th><th>Допуск +</th></tr></thead>
          <tbody>
            ${rnames
              .map(
                (name, i) => `<tr>
              <td>${escapeHtml(name)}${i === crit ? ' <span class="tag crit">критичен</span>' : ""}</td>
              <td class="num">${fmt(data.shadow_prices[i], 4)}</td>
              <td>${data.binding[i] ? '<span class="tag warn">да</span>' : "нет"}</td>
              <td class="num">${fmt(data.rhs_decrease[i])}</td>
              <td class="num">${fmt(data.rhs_increase[i])}</td>
            </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
      <div class="panel">
        <h2>Диапазоны устойчивости прибылей и reduced costs</h2>
        <table>
          <thead><tr><th>Тип</th><th>x*</th><th>Reduced cost</th><th>c −</th><th>c +</th></tr></thead>
          <tbody>
            ${names
              .map(
                (name, j) => `<tr>
              <td>${escapeHtml(name)}</td>
              <td class="num">${fmt(data.x[j], 4)}</td>
              <td class="num">${fmt(data.reduced_costs[j], 4)}</td>
              <td class="num">${fmt(data.obj_decrease[j])}</td>
              <td class="num">${fmt(data.obj_increase[j])}</td>
            </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>`;
    box.innerHTML = html;

    const critName = crit >= 0 ? short[crit] || rnames[crit] : "—";
    makeChart("chart-shadow", {
      type: "bar",
      data: {
        labels: short,
        datasets: [{
          label: "Теневая цена",
          data: data.shadow_prices,
          backgroundColor: ["#dc2626", "#d97706", "#0284c7"],
          borderRadius: 6,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          title: {
            display: true,
            text: `Теневые цены (критичный ресурс: ${critName})`,
          },
        },
        scales: {
          y: {
            beginAtZero: true,
            title: { display: true, text: "прирост Z на +1 ед. ресурса" },
          },
        },
      },
    });
  }

  // ---------- сценарии ----------
  function fillScenarioResourceSelect() {
    const sel = $("#scen-index");
    if (!state.problem) return;
    sel.innerHTML = state.problem.resource_names
      .map((n, i) => `<option value="${i}">${escapeHtml(n)}</option>`)
      .join("");
  }

  function updateScenarioControls() {
    const kind = $("#scen-kind").value;
    $("#scen-pct-wrap").classList.toggle("hidden", kind === "min");
    $("#scen-index-wrap").classList.toggle("hidden", kind !== "resource");
    $("#scen-min-wrap").classList.toggle("hidden", kind !== "min");
    if (kind === "resource" && Number($("#scen-pct").value) === 10) {
      $("#scen-pct").value = 15;
    }
    if (kind === "profit" && Number($("#scen-pct").value) === 15) {
      $("#scen-pct").value = 10;
    }
  }

  $("#scen-kind").addEventListener("change", updateScenarioControls);
  updateScenarioControls();

  $("#scen-btn").addEventListener("click", async () => {
    if (!canEdit()) return flash("Недостаточно прав", "err");
    const problem = readProblemFromForm();
    state.problem = problem;
    const kind = $("#scen-kind").value;
    const pct = Number($("#scen-pct").value);
    const index = Number($("#scen-index").value);
    const minimum = Number($("#scen-min").value);

    try {
      if (kind === "profit") {
        // задание требует ±%: считаем оба направления
        const plus = await api("/scenarios", {
          method: "POST",
          body: { problem, kind: "profit", pct: Math.abs(pct) },
        });
        const minus = await api("/scenarios", {
          method: "POST",
          body: { problem, kind: "profit", pct: -Math.abs(pct) },
        });
        renderProfitScenarios(plus, minus);
      } else if (kind === "resource") {
        const data = await api("/scenarios", {
          method: "POST",
          body: { problem, kind: "resource", pct: Math.abs(pct), index },
        });
        renderResourceScenario(data);
      } else {
        const data = await api("/scenarios", {
          method: "POST",
          body: { problem, kind: "min", minimum },
        });
        renderMinScenario(data);
      }
    } catch (err) {
      flash(err.message, "err");
    }
  });

  function xCells(x, names) {
    return names.map((n, j) => `${escapeHtml(n)}=${fmt(x[j], 2)}`).join("; ");
  }

  function renderProfitScenarios(plus, minus) {
    const box = $("#scen-result");
    const names = plus.type_names;
    const pct = Math.abs(plus.pct);
    let html = `<div class="panel"><h2>Прибыль типа ±${pct} %</h2>
      <table><thead><tr><th>Тип</th><th>Новая прибыль</th><th>План</th><th>Z</th><th>ΔZ</th></tr></thead><tbody>`;
    html += `<tr><td colspan="5" class="muted">Увеличение +${pct} %</td></tr>`;
    for (const it of plus.items) {
      html += `<tr>
        <td>${escapeHtml(it.name)}</td>
        <td class="num">${fmt(it.profit)}</td>
        <td class="small">${xCells(it.x, names)}</td>
        <td class="num">${fmt(it.objective)}</td>
        <td class="num">${fmt(it.delta)}</td>
      </tr>`;
    }
    html += `<tr><td colspan="5" class="muted">Уменьшение −${pct} %</td></tr>`;
    for (const it of minus.items) {
      html += `<tr>
        <td>${escapeHtml(it.name)}</td>
        <td class="num">${fmt(it.profit)}</td>
        <td class="small">${xCells(it.x, names)}</td>
        <td class="num">${fmt(it.objective)}</td>
        <td class="num">${fmt(it.delta)}</td>
      </tr>`;
    }
    html += `</tbody></table>
      <div class="chart-wrap tall"><canvas id="chart-scen"></canvas></div>
    </div>`;
    box.innerHTML = html;

    const labels = [
      ...plus.items.map((it) => `${it.name} +${pct}%`),
      ...minus.items.map((it) => `${it.name} −${pct}%`),
    ];
    const deltas = [
      ...plus.items.map((it) => it.delta),
      ...minus.items.map((it) => it.delta),
    ];
    makeChart("chart-scen", {
      type: "bar",
      data: {
        labels,
        datasets: [{
          label: "ΔZ, ден. ед.",
          data: deltas,
          backgroundColor: deltas.map((v) => (v >= 0 ? "#16a34a" : "#dc2626")),
          borderRadius: 6,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          title: { display: true, text: "Изменение прибыли ΔZ по сценариям, ден. ед." },
        },
      },
    });
  }

  function renderResourceScenario(data) {
    const box = $("#scen-result");
    const names = data.type_names;
    const pct = Math.abs(data.pct);
    const rows = [
      ["+" + pct + " %", data.plus],
      ["−" + pct + " %", data.minus],
    ];
    let html = `<div class="panel"><h2>Изменение ресурса «${escapeHtml(data.plus.name)}» на ±${pct} %</h2>
      <table><thead><tr><th>Сценарий</th><th>Объём</th><th>План</th><th>Z</th><th>ΔZ</th></tr></thead><tbody>`;
    for (const [label, it] of rows) {
      html += `<tr>
        <td>${label}</td>
        <td class="num">${fmt(it.resource)}</td>
        <td class="small">${xCells(it.x, names)}</td>
        <td class="num">${fmt(it.objective)}</td>
        <td class="num">${fmt(it.delta)}</td>
      </tr>`;
    }
    html += `</tbody></table>
      <div class="chart-wrap"><canvas id="chart-scen"></canvas></div>
    </div>`;
    box.innerHTML = html;

    makeChart("chart-scen", {
      type: "bar",
      data: {
        labels: [`+${pct}%`, `−${pct}%`],
        datasets: [{
          label: "ΔZ, ден. ед.",
          data: [data.plus.delta, data.minus.delta],
          backgroundColor: ["#16a34a", "#dc2626"],
          borderRadius: 6,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          title: { display: true, text: `ΔZ при изменении «${data.plus.name}», ден. ед.` },
        },
      },
    });
  }

  function renderMinScenario(data) {
    const box = $("#scen-result");
    const it = data.item;
    const names = data.type_names;
    if (!it.success) {
      box.innerHTML = `<div class="panel"><div class="msg err">При минимуме ${fmt(it.minimum)} допустимого решения нет</div></div>`;
      return;
    }
    box.innerHTML = `<div class="panel">
      <h2>Не менее ${fmt(it.minimum)} костюмов каждого типа</h2>
      <div class="stat-grid">
        <div class="stat"><div class="label">Z</div><div class="value accent">${fmt(it.objective)}</div></div>
        <div class="stat"><div class="label">ΔZ к базовому</div><div class="value">${fmt(it.delta)}</div></div>
      </div>
      <div class="chart-wrap"><canvas id="chart-scen"></canvas></div>
      <p class="small" style="margin-top:12px">${xCells(it.x, names)}</p>
      <p class="muted small">Остатки ресурсов: ${(it.slack || []).map(fmt).join("; ")}</p>
    </div>`;

    makeChart("chart-scen", {
      type: "bar",
      data: {
        labels: names,
        datasets: [{
          label: "Количество, шт.",
          data: it.x,
          backgroundColor: "#0284c7",
          borderRadius: 6,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          title: { display: true, text: `План при минимуме ${fmt(it.minimum)} шт. каждого типа` },
        },
        scales: {
          y: { beginAtZero: true, title: { display: true, text: "шт." } },
        },
      },
    });
  }

  // ---------- история ----------
  async function loadHistory() {
    const box = $("#hist-result");
    try {
      const data = await api("/history");
      if (!data.runs.length) {
        box.innerHTML = `<p class="muted">История пуста</p>`;
        return;
      }
      box.innerHTML = `<table>
        <thead><tr><th>ID</th><th>Когда</th><th>Тип</th><th>Пользователь</th><th></th></tr></thead>
        <tbody>
          ${data.runs
            .map(
              (r) => `<tr>
            <td>${r.id}</td>
            <td>${escapeHtml(r.created_at || "")}</td>
            <td>${escapeHtml(r.kind)}</td>
            <td>${escapeHtml(r.user || "")}</td>
            <td><button class="btn ghost" data-run="${r.id}">Открыть</button>
                ${canEdit() ? `<button class="btn danger" data-del="${r.id}">Удалить</button>` : ""}</td>
          </tr>`
            )
            .join("")}
        </tbody>
      </table>
      <div id="hist-detail" style="margin-top:12px"></div>`;
    } catch (err) {
      box.innerHTML = `<div class="msg err">${escapeHtml(err.message)}</div>`;
    }
  }

  $("#hist-refresh").addEventListener("click", loadHistory);

  $("#hist-result").addEventListener("click", async (e) => {
    const openBtn = e.target.closest("[data-run]");
    const delBtn = e.target.closest("[data-del]");
    if (openBtn) {
      try {
        const data = await api(`/history/${openBtn.dataset.run}`);
        $("#hist-detail").innerHTML = `<pre style="white-space:pre-wrap;background:var(--panel-2);padding:12px;border-radius:8px;overflow:auto;max-height:420px">${escapeHtml(
          JSON.stringify(data.run, null, 2)
        )}</pre>`;
      } catch (err) {
        flash(err.message, "err");
      }
    }
    if (delBtn) {
      try {
        await api(`/history/${delBtn.dataset.del}`, { method: "DELETE" });
        loadHistory();
      } catch (err) {
        flash(err.message, "err");
      }
    }
  });

  // ---------- пользователи ----------
  async function loadUsers() {
    const data = await api("/users");
    const roleSel = $("#nu-role");
    roleSel.innerHTML = data.roles
      .map((r) => `<option value="${r.value}">${escapeHtml(r.title)}</option>`)
      .join("");

    $("#users-result").innerHTML = `<table>
      <thead><tr><th>ID</th><th>Имя</th><th>Роль</th><th>Создан</th><th></th></tr></thead>
      <tbody>
        ${data.users
          .map(
            (u) => `<tr>
          <td>${u.id}</td>
          <td>${escapeHtml(u.username)}</td>
          <td>
            <select data-role-user="${u.id}">
              ${data.roles
                .map(
                  (r) =>
                    `<option value="${r.value}" ${r.value === u.role ? "selected" : ""}>${escapeHtml(r.title)}</option>`
                )
                .join("")}
            </select>
          </td>
          <td class="small">${escapeHtml(u.created_at || "")}</td>
          <td>
            <button class="btn ghost" data-save-user="${u.id}">Сохранить роль</button>
            <button class="btn danger" data-del-user="${u.id}">Удалить</button>
          </td>
        </tr>`
          )
          .join("")}
      </tbody>
    </table>`;
  }

  $("#nu-create").addEventListener("click", async () => {
    try {
      await api("/users", {
        method: "POST",
        body: {
          username: $("#nu-username").value.trim(),
          password: $("#nu-password").value,
          role: $("#nu-role").value,
        },
      });
      $("#nu-username").value = "";
      $("#nu-password").value = "";
      flash("Пользователь создан", "ok");
      loadUsers();
    } catch (err) {
      flash(err.message, "err");
    }
  });

  $("#users-result").addEventListener("click", async (e) => {
    const save = e.target.closest("[data-save-user]");
    const del = e.target.closest("[data-del-user]");
    if (save) {
      const id = save.dataset.saveUser;
      const role = $(`select[data-role-user="${id}"]`).value;
      try {
        await api(`/users/${id}`, { method: "PUT", body: { role } });
        flash("Роль обновлена", "ok");
      } catch (err) {
        flash(err.message, "err");
      }
    }
    if (del) {
      try {
        await api(`/users/${del.dataset.delUser}`, { method: "DELETE" });
        loadUsers();
      } catch (err) {
        flash(err.message, "err");
      }
    }
  });

  // ---------- старт ----------
  checkSession();
})();
