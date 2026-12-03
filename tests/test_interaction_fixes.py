"""Regression tests for booking, reset, rate-source, and benchmark controls."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
APP = str(ROOT / "app.py")


def report(demo_index: int):
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    at.button(key=f"demo_report_{demo_index}").click().run()
    for _ in range(5):
        if at.session_state.step == 4:
            at.run()
    assert not at.exception
    return at


def test_reference_rate_restores_previous_manual_value():
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    at.session_state.step, at.session_state.category, at.session_state.entry = 3, "長短期融資", "guest"
    at.run()
    rate = at.number_input(key="w_x_short_term_rate")
    rate.set_value(4.5).run()
    at.checkbox(key="w_u_x_short_term_rate").check().run()
    assert at.number_input(key="w_x_short_term_rate").value == pytest.approx(3.0)
    at.checkbox(key="w_u_x_short_term_rate").uncheck().run()
    assert at.number_input(key="w_x_short_term_rate").value == pytest.approx(4.5)


def test_legacy_invalid_history_opens_as_blank_for_correction():
    at = report(1)  # 製造業、歷史資料不完整
    at.session_state.l3["fs_history_3y"] = {"2023": 0, "2024": -1}
    at.run()
    at.button(key="p3_benchmark_supply").click().run()
    assert at.number_input(key="p3_benchmark_h23").value is None
    assert at.number_input(key="p3_benchmark_h24").value is None
    assert not at.exception


def test_product_booking_opens_contextual_dialog_in_place():
    at = report(0)
    at.button(key="p3_book_hn_equipment_loan").click().run()
    request = at.session_state.booking_request
    assert request["type"] == "預約中小企業顧問"
    assert "購置機器設備貸款" in request["context"]
    assert any(b.label == "確認預約" for b in at.button)
    assert not at.exception


def test_restart_requires_confirmation_before_reset():
    at = report(0)
    at.button(key="s5_restart").click().run()
    assert at.session_state.step == 5 and at.session_state.result
    at.button(key="restart_confirm").click().run()
    assert at.session_state.step == 0 and not at.session_state.result
    assert not at.exception
