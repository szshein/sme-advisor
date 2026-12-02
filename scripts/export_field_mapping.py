"""產生欄位對照表（docs/欄位對照表.xlsx）：Excel 工作表 4 的每個欄位 × 現有程式欄位。

執行：python scripts/export_field_mapping.py
內容直接由 content/field_spec.py 產生，程式改了重新執行即可，避免文件與程式不一致。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from openpyxl import Workbook  # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill  # noqa: E402

from content import field_spec as spec  # noqa: E402
from content.question_bank import get_questions  # noqa: E402

OUT = ROOT / "docs" / "欄位對照表.xlsx"
COLS = ["field_id", "github_field_id", "field_label", "consult_item", "granularity", "requirement", "required_if",
        "display_step", "data_source", "unit", "unsure_policy", "mapping_status", "note"]


def unsure_text(fid: str, category: str, requirement: str) -> str:
    """必填欄位不知道答案時的處理方式。"""
    if requirement != spec.REQUIRED:
        return ""
    collect = spec.collect_of(fid, category)
    if collect == "question":
        rules = [q["unsure"] for q in get_questions(category) if q["spec"] == fid and q.get("collect") != "derive"]
        rule = rules[0] if rules else None
    elif collect == "ask":
        rule = spec.FIELDS[fid].get("unsure")
    elif collect == "profile":
        rule = "以年營收區間中位數估計" if fid == "annual_revenue" else None
    else:
        return ""
    if rule is None:
        return "一定要填"
    return "可勾不確定，保留缺值" if rule == "missing" else f"可勾不確定：{rule}"


def main() -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "欄位對照"
    ws.append(COLS)
    m = spec.matrix()
    for fid in spec.all_field_ids():
        meta = spec.FIELDS[fid]
        rec = m.get(fid, {})
        for category in spec.CATEGORY_COLUMNS:
            req = spec.requirement(fid, category)
            if req == spec.NO_NEED:
                continue
            cond = meta.get("cond") or meta.get("req_override", {}).get(category)
            ws.append([
                fid, meta["github"] or "（無，新增）", spec.label(fid), category, spec.granularity(fid), req,
                spec.CONDITION_TEXT.get(cond, "") if cond else "", spec.display_step(fid, category),
                spec.data_source(fid, category), rec.get("unit_type") or meta.get("unit", ""),
                unsure_text(fid, category, req), meta["status"], meta["note"] or rec.get("conditions_notes", ""),
            ])

    extra = wb.create_sheet("Extra（程式有、Excel 未列）")
    extra.append(["github_field_id", "field_label", "display_step", "用途", "mapping_status"])
    for e in spec.EXTRA_FIELDS:
        extra.append([e["github"], e["label"], e["step"], e["use"], "Extra（保留，不刪除）"])

    todo = wb.create_sheet("Conflict 與 Phase 2 待處理")
    todo.append(["field_id", "field_label", "差異與建議處理方式"])
    for fid in spec.all_field_ids():
        meta = spec.FIELDS[fid]
        if meta["status"].startswith("Conflict") or "開發中" in meta["note"] or "Phase 2" in meta["note"]:
            todo.append([fid, spec.label(fid), meta["note"]])

    head = PatternFill("solid", fgColor="0D5C4A")
    for sheet in wb.worksheets:
        for cell in sheet[1]:
            cell.font, cell.fill = Font(bold=True, color="FFFFFF"), head
        for col in sheet.columns:
            width = max(len(str(c.value or "")) for c in col)
            sheet.column_dimensions[col[0].column_letter].width = min(max(10, width * 1.6), 60)
            for c in col[1:]:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        sheet.freeze_panes = "B2"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    wb.save(OUT)
    return OUT


if __name__ == "__main__":
    print(main())
