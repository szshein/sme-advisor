"""UI 輔助模組：名詞說明（轉義安全）、「不會算？」計算機、線上助理備援回答。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ui import assistant, glossary, guides  # noqa: E402
from content.question_bank import QUESTION_BANK  # noqa: E402


def test_annotate_escapes_html_and_marks_terms():
    out = glossary.annotate('<script>alert(1)</script> DSCR 很重要')
    assert "<script>" not in out and "&lt;script&gt;" in out
    assert 'class="hn-term"' in out and ">DSCR</span>" in out


def test_annotate_marks_each_concept_once():
    out = glossary.annotate("淨現值 NPV 為正，NPV 越高越好")
    assert out.count('class="hn-term"') == 1


def test_tooltip_text_cannot_break_attribute():
    for tip in glossary.TERMS.values():
        assert '"' not in tip  # data-tip 屬性以雙引號包住


def test_calculators():
    assert guides.compute("margin", [1_000_000, 680_000]) == 32.0
    assert guides.compute("margin", [0, 100]) is None
    assert guides.compute("x12", [50_000]) == 600_000
    assert guides.compute("div12", [1_200_000]) == 100_000
    assert guides.compute("diff", [3_000_000, 500_000]) == 2_500_000
    assert guides.compute("diff", [100, 500]) == 0  # 不會出現負的借款金額
    assert guides.compute("sum", [1, 2, 3]) == 6


def test_every_question_has_a_guide_and_calc_inputs_match():
    for bank in QUESTION_BANK.values():
        for q in bank:
            g = guides.guide_for(q["id"])
            assert g is not None, q["id"]
            if g.get("calc"):
                need = {"sum": 3, "x12": 1, "div12": 1, "diff": 2, "margin": 2}[g["calc"]]
                assert len(g["inputs"]) == need, q["id"]


def test_assistant_falls_back_without_api_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    text, src = assistant.answer("毛利率怎麼算？", 3, "補充細節")
    assert src == "rule" and "營收" in text
    text, _ = assistant.answer("這一步要做什麼？", 0, "開始")
    assert text == assistant.STEP_HELP[0]
