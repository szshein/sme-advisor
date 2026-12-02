"""財報上傳：解析、單位換算、比率計算與 AI 讀取的後處理。"""
import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from content.financials import derive, match_field, number_in_text, parse_amount, parse_table, table_text  # noqa: E402

TEMPLATE_CSV = (
    "項目,金額\n單位,元\n期間（月）,12\n營業收入,40000000\n營業成本,30000000\n營業費用,6500000\n"
    "利息費用,90000\n本期淨利,2800000\n現金及約當現金,6000000\n短期借款,0\n長期借款,3000000\n"
)
from llm import tasks  # noqa: E402
from llm.schemas import FinancialsOut  # noqa: E402


def test_template_parses_and_derives():
    t = parse_table("範本.csv", TEMPLATE_CSV.encode("utf-8-sig"))
    assert t["values"]["revenue"] == 40_000_000 and t["months"] == 12
    d = derive(t["values"], t["months"])
    assert d["ratios"]["gross_margin"] == pytest.approx(0.25)          # (4000 − 3000) / 4000
    assert d["ratios"]["net_margin"] == pytest.approx(0.07)            # 280 / 4000
    assert d["fields"]["monthly_fixed_cost"] == round(6_500_000 / 12)
    assert d["fields"]["cash"] == 6_000_000
    assert d["fields"]["loan_principal"] == 3_000_000 and d["fields"]["has_loan"] is True


@pytest.mark.parametrize("text,value", [
    ("12,000,000", 12_000_000), ("(1,234)", -1234), ("（500）", -500), ("1,200萬", 12_000_000),
    ("3.5千元", 3500), ("-5", -5), ("", None), ("備註", None),
])
def test_parse_amount(text, value):
    assert parse_amount(text) == value


@pytest.mark.parametrize("label,field", [
    ("營業收入淨額", "revenue"), ("銷貨收入", "revenue"), ("營業成本", "cogs"), ("本期淨利（淨損）", "net_income"),
    ("營業淨利", "operating_income"), ("累計折舊", None), ("非流動資產合計", None), ("資產總計", "total_assets"), ("營業外收入及支出", None), ("現金及約當現金", "cash"), ("長期借款", "long_debt"),
])
def test_match_field(label, field):
    assert match_field(label) == field


def test_unit_in_thousands_and_last_column_is_used():
    csv_text = "公司損益表\n單位：新台幣千元\n項目,上期,本期\n營業收入,30000,40000\n營業成本,(22000),(30000)\n營業淨利,1000,1500\n本期淨利,2000,2800\n"
    t = parse_table("fs.csv", csv_text.encode("utf-8"))
    assert t["values"]["revenue"] == 40_000_000          # 千元 × 1000，取最後一欄
    assert t["values"]["cogs"] == -30_000_000            # 括號為負數
    assert "net_income" in t["values"] and t["values"]["net_income"] == 2_800_000
    assert any("千元" in n for n in t["notes"])


def test_negative_cogs_still_gives_margin():
    """部分報表把成本寫成負數；毛利率以絕對值計算才合理。"""
    d = derive({"revenue": 40_000_000, "cogs": -30_000_000}, 12)
    assert d["ratios"]["gross_margin"] == pytest.approx(0.25)


def test_big5_csv():
    data = "項目,金額\n營業收入,1000000\n本期淨利,100000\n".encode("big5")
    assert parse_table("舊系統匯出.csv", data)["values"]["revenue"] == 1_000_000


def test_xlsx():
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    for row in [("單位：元", None), ("營業收入", 18_000_000), ("營業成本", 7_200_000), ("本期淨利", 1_440_000)]:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    d = derive(parse_table("fs.xlsx", buf.getvalue())["values"])
    assert d["ratios"]["gross_margin"] == pytest.approx(0.6)
    assert d["ratios"]["net_margin"] == pytest.approx(0.08)


def test_half_year_is_annualized():
    d = derive({"revenue": 10_000_000, "opex": 1_200_000, "cash": 500_000}, months=6)
    assert d["fields"]["revenue_exact"] == 20_000_000      # 損益科目 × 2
    assert d["fields"]["monthly_fixed_cost"] == 200_000     # 全年營業費用 240 萬 ÷ 12
    assert d["fields"]["cash"] == 500_000                   # 資產負債科目不換算
    assert any("6 個月" in w for w in d["warnings"])


def test_loss_and_missing_revenue_warn():
    d = derive({"revenue": 5_000_000, "net_income": -300_000})
    assert d["ratios"]["net_margin"] == pytest.approx(-0.06)
    assert any("虧損" in w for w in d["warnings"])
    assert any("缺少營業收入" in w for w in derive({"cash": 1}).get("warnings"))


def test_no_recognisable_rows():
    with pytest.raises(ValueError):
        parse_table("x.csv", "姓名,電話\n王小明,0912\n".encode("utf-8"))


def test_ai_reading_is_post_processed_by_program(monkeypatch):
    fake = FinancialsOut(unit="新台幣千元", period_months=12, items=[
        {"field": "revenue", "value": 40000, "source_text": "營業收入 40,000"},
        {"field": "cogs", "value": 30000, "source_text": "營業成本 30,000"},
        {"field": "made_up", "value": 1, "source_text": "?"},
        {"field": "revenue", "value": 99999, "source_text": "重複"},
    ])
    monkeypatch.setattr(tasks, "call_json", lambda *a, **k: fake)
    r = tasks.read_financials_file(b"%PDF-fake", "application/pdf")
    assert r["values"] == {"revenue": 40_000_000, "cogs": 30_000_000}   # 單位由程式換算；未知與重複欄位剔除
    assert derive(r["values"])["ratios"]["gross_margin"] == pytest.approx(0.25)


# ---------------------------------------------------------------------------
# 任何格式都交給 AI 試讀：試算表會轉成文字，AI 讀出的數字必須出現在原表格
# ---------------------------------------------------------------------------
SHEET = "公司損益表\n單位：新台幣千元\n會計科目,本期\n銷貨收入淨額,\"40,000\"\n銷貨成本,\"(30,000)\"\n本期淨利,\"2,800\"\n"


def test_table_text_and_number_check():
    t = table_text("fs.csv", SHEET.encode("utf-8"))
    assert "銷貨收入淨額 | 40,000" in t
    assert number_in_text(40000, t) and number_in_text(-30000, t) and number_in_text(2800, t)
    assert not number_in_text(4000, t)        # 不能只因為是 40000 的一部分就算符合
    assert not number_in_text(12345, t)


def test_spreadsheet_goes_to_ai_and_made_up_numbers_are_dropped(monkeypatch):
    seen = {}

    def fake(prompt, schema, **kw):
        seen["prompt"], seen["file"] = prompt, kw.get("file")
        return FinancialsOut(unit="元", period_months=12, items=[      # AI 單位講錯，表格寫千元
            {"field": "revenue", "value": 40000, "source_text": "銷貨收入淨額 40,000"},
            {"field": "cogs", "value": -30000, "source_text": "銷貨成本 (30,000)"},
            {"field": "net_income", "value": 9999, "source_text": "編造的數字"},
        ])
    monkeypatch.setattr(tasks, "call_json", fake)
    r = tasks.read_financials_file(SHEET.encode("utf-8"), "text/csv", "fs.csv")
    assert seen["file"] is None and "銷貨收入淨額" in seen["prompt"]          # 以文字送出，不送檔案
    assert r["values"] == {"revenue": 40_000_000, "cogs": -30_000_000}      # 表格單位為準；編造的淨利被剔除
    assert derive(r["values"])["ratios"]["gross_margin"] == pytest.approx(0.25)


def test_pdf_is_sent_as_file(monkeypatch):
    seen = {}

    def fake(prompt, schema, **kw):
        seen["file"] = kw.get("file")
        return FinancialsOut(unit="元", period_months=12, items=[{"field": "revenue", "value": 1000000, "source_text": "x"}])
    monkeypatch.setattr(tasks, "call_json", fake)
    tasks.read_financials_file(b"%PDF", "application/pdf", "fs.pdf")
    assert seen["file"] == (b"%PDF", "application/pdf")
