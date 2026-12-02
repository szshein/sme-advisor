"""合併 UI/UX 改版後的畫面行為：補充財務數據開關收合後不遺失答案、「不會算？」計算機帶入、展示工具選單載入案例後收合。

（「不確定」勾選框只出現在必填題，補充區皆為選填，所以收合只需保留答案。）
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest

APP = str(ROOT / "app.py")


def at_financials(category):
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    ss = at.session_state
    ss.step, ss.category, ss.entry = 3, category, "guest"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def number(at, key):
    return next(n for n in at.number_input if n.key == key)


def test_optional_answers_survive_toggle_off_and_on():
    at = at_financials("增聘人員")
    assert not any(n.key == "w_q_ramp_months" for n in at.number_input)  # 預設收合
    at.toggle(key="w_show_extra").set_value(True).run()
    number(at, "w_q_ramp_months").set_value(5).run()
    at.toggle(key="w_show_extra").set_value(False).run()
    assert not at.exception
    assert at.session_state.answers.get("ramp_months") == 5  # 收合當下就存回
    at.run()  # 再重新執行一次（widget 狀態已被清掉），答案仍在
    assert at.session_state.answers.get("ramp_months") == 5
    at.toggle(key="w_show_extra").set_value(True).run()
    assert number(at, "w_q_ramp_months").value == 5  # 重新打開時帶回原本的答案


def test_calculator_fills_question_and_clears_unsure():
    at = at_financials("購買設備")
    assert number(at, "w_q_gross_margin").value is None
    at.checkbox(key="w_u_q_gross_margin").check().run()
    number(at, "w_calc_q_gross_margin_0").set_value(1_000_000).run()
    number(at, "w_calc_q_gross_margin_1").set_value(680_000).run()
    next(b for b in at.button if b.key == "calc_apply_q_gross_margin").click().run()
    assert not at.exception
    assert number(at, "w_q_gross_margin").value == pytest.approx(32.0)
    assert at.checkbox(key="w_u_q_gross_margin").value is False


def test_demo_menu_key_changes_after_loading_persona():
    """載入示範案例後 menu_ver 遞增，「展示工具」選單在元件樹的位置改變（前端會重新建立而收合）。"""
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    assert "menu_ver" not in at.session_state
    next(b for b in at.button if b.key == "demo_fill_0").click().run()
    assert not at.exception
    assert at.session_state.menu_ver == 1 and at.session_state.step == 1
