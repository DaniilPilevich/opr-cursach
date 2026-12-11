# -*- coding: utf-8 -*-
"""Оформленный Excel-отчёт по результату решения."""

from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

THIN = Border(
    left=Side(style="thin", color="94A3B8"),
    right=Side(style="thin", color="94A3B8"),
    top=Side(style="thin", color="94A3B8"),
    bottom=Side(style="thin", color="94A3B8"),
)
FILL_TITLE = PatternFill("solid", fgColor="0F172A")
FILL_HEAD = PatternFill("solid", fgColor="1E3A5F")
FILL_BLOCK = PatternFill("solid", fgColor="E2E8F0")
FILL_OK = PatternFill("solid", fgColor="DCFCE7")
FILL_SOFT = PatternFill("solid", fgColor="F8FAFC")
FONT_WHITE = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
FONT_HEAD = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
FONT_BOLD = Font(name="Calibri", size=11, bold=True)
FONT_NORM = Font(name="Calibri", size=11)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)


def _head(ws, row, cols, values, fill=FILL_BLOCK, font=FONT_BOLD):
    for j, v in enumerate(values, 1):
        cell = ws.cell(row, j, v)
        cell.fill = fill
        cell.font = font if fill != FILL_HEAD else FONT_HEAD
        if fill == FILL_HEAD:
            cell.font = FONT_HEAD
        cell.border = THIN
        cell.alignment = CENTER


def _row(ws, row, values, fills=None):
    for j, v in enumerate(values, 1):
        cell = ws.cell(row, j, v)
        cell.border = THIN
        cell.font = FONT_NORM
        cell.alignment = CENTER if j > 1 else LEFT
        if fills and j - 1 < len(fills) and fills[j - 1]:
            cell.fill = fills[j - 1]


def build_solve_workbook(data: dict) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Результат"

    for i, w in enumerate([28, 16, 16, 16, 16, 18], 1):
        ws.column_dimensions[get_column_letter(i)].width = w

    names = data.get("type_names") or [f"М{j+1}" for j in range(len(data.get("x") or []))]
    rnames = data.get("resource_names") or []
    x = data.get("x") or []
    usage = data.get("resource_usage") or []
    slack = data.get("slack") or []
    dual = [abs(float(v)) for v in (data.get("dual") or [])]

    ws.merge_cells("A1:F1")
    ws["A1"] = "Отчёт решения — закупка коллекции костюмов (вариант 16)"
    ws["A1"].fill = FILL_TITLE
    ws["A1"].font = FONT_WHITE
    ws["A1"].alignment = CENTER
    ws.row_dimensions[1].height = 26

    ws.merge_cells("A2:F2")
    method = data.get("method", "")
    integer = "целочисленная (MILP)" if data.get("integer") else "непрерывная (LP)"
    ws["A2"] = f"Метод: {method} · постановка: {integer}"
    ws["A2"].font = Font(name="Calibri", size=10, italic=True, color="64748B")

    # Сводка
    ws.merge_cells("A4:B4")
    ws["A4"] = "1. Сводка"
    ws["A4"].fill = FILL_HEAD
    ws["A4"].font = FONT_HEAD
    ws["B4"].fill = FILL_HEAD

    _head(ws, 5, 2, ["Показатель", "Значение"])
    _row(ws, 6, ["Прибыль Z*, ден. ед.", float(data.get("objective") or 0)], [FILL_SOFT, FILL_OK])
    ws["B6"].number_format = "# ##0.00"
    _row(ws, 7, ["Статус", "оптимум" if data.get("success") else "ошибка"], [FILL_SOFT, FILL_OK])
    _row(
        ws, 8,
        ["Эталон Excel", "500 / 2000 / 2000 / 0 · Z = 171 500"],
        [FILL_SOFT, FILL_SOFT],
    )

    # План
    ws.merge_cells("A10:B10")
    ws["A10"] = "2. Оптимальный план закупки"
    ws["A10"].fill = FILL_HEAD
    ws["A10"].font = FONT_HEAD
    ws["B10"].fill = FILL_HEAD

    _head(ws, 11, 2, ["Тип костюма", "Количество, шт."])
    for i, (name, val) in enumerate(zip(names, x)):
        r = 12 + i
        _row(ws, r, [name, float(val)], [FILL_SOFT, FILL_OK])
        ws.cell(r, 2).number_format = "0"

    # Ресурсы
    start = 12 + len(x) + 1
    ws.merge_cells(f"A{start}:E{start}")
    ws.cell(start, 1, "3. Использование ресурсов")
    ws.cell(start, 1).fill = FILL_HEAD
    ws.cell(start, 1).font = FONT_HEAD
    for j in range(1, 6):
        ws.cell(start, j).fill = FILL_HEAD

    _head(ws, start + 1, 5, ["Ресурс", "Использовано", "Запас", "Остаток", "Статус"])
    for i, name in enumerate(rnames):
        u = float(usage[i]) if i < len(usage) else 0.0
        s = float(slack[i]) if i < len(slack) else 0.0
        limit = u + s
        binding = abs(s) < 1e-6
        r = start + 2 + i
        _row(
            ws, r,
            [name, u, limit, s, "связан" if binding else "остаток"],
            [FILL_SOFT, None, None, None, FILL_OK if binding else FILL_SOFT],
        )
        for col in range(2, 5):
            ws.cell(r, col).number_format = "# ##0.00"

    # Теневые цены, если есть
    row = start + 2 + len(rnames) + 1
    if dual:
        ws.merge_cells(f"A{row}:B{row}")
        ws.cell(row, 1, "4. Теневые цены (если считались)")
        ws.cell(row, 1).fill = FILL_HEAD
        ws.cell(row, 1).font = FONT_HEAD
        ws.cell(row, 2).fill = FILL_HEAD
        _head(ws, row + 1, 2, ["Ресурс", "Теневая цена"])
        for i, name in enumerate(rnames):
            r = row + 2 + i
            val = dual[i] if i < len(dual) else 0.0
            _row(ws, r, [name, val], [FILL_SOFT, FILL_OK])
            ws.cell(r, 2).number_format = "0.0000"
        row = row + 2 + len(rnames) + 1

    # Сравнение методов
    cmp_ = data.get("comparison")
    if cmp_ and cmp_.get("rows"):
        ws.merge_cells(f"A{row}:C{row}")
        ws.cell(row, 1, "5. Сравнение методов")
        for j in range(1, 4):
            ws.cell(row, j).fill = FILL_HEAD
            ws.cell(row, j).font = FONT_HEAD
        cols = cmp_.get("columns") or ["Показатель", "Симплекс", "Внутр. точка"]
        _head(ws, row + 1, 3, cols[:3])
        for i, crow in enumerate(cmp_["rows"]):
            r = row + 2 + i
            vals = list(crow[:3]) + [""] * max(0, 3 - len(crow))
            _row(ws, r, vals[:3], [FILL_SOFT, None, None])

    ws2 = wb.create_sheet("Пояснение")
    ws2.column_dimensions["A"].width = 90
    ws2["A1"] = "Кратко"
    ws2["A1"].font = FONT_BOLD
    ws2["A3"] = "Файл сформирован клиент-серверным приложением курсового проекта ОПР (вариант 16)."
    ws2["A4"] = "Лист «Результат» содержит план закупки, загрузку ресурсов и сверку с эталоном Excel Solver."
    ws2["A5"] = "Эталон: x = (500; 2000; 2000; 0), Z = 171 500 ден. ед."

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
