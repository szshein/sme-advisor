"""理專／客服後台：檢視預約名單與 AI 客戶摘要，每 5 秒自動更新。

開啟方式：網址加上 /advisor（例如 http://localhost:8501/advisor）。
需要密碼：在 Secrets 設定 ADVISOR_PASSWORD；沒有設定時後台一律不開放（名單含聯絡人個資）。
注意：Streamlit Community Cloud 重新部署或休眠後，名單會清空（demo 可接受）。
"""
from __future__ import annotations

import hmac
from datetime import datetime
from typing import Any, Dict, List

import streamlit as st

from content.formatting import fmt_money
from content.leads_store import BOOKING_TYPES, clear_leads, load_leads
from llm.client import secret
from ui import components as ui

PRIORITY_LABEL = {"high": "高潛力", "medium": "中潛力", "low": "低潛力"}
SOURCE_LABEL = {"llm": "AI 摘要", "cache": "AI 摘要", "fallback": "系統摘要"}
NEW_SECONDS = 120  # 幾秒內的新進件標示 NEW

ui.page_width("wide")
ui.site_top("中小企業預約名單", crumbs=["理專後台", "預約名單"], subtitle="理專後台｜內部展示用")
st.caption("客戶送出預約後即時進件，附上 AI 客戶摘要與建議開場話術。")


def require_login() -> None:
    """後台含聯絡人姓名與電話，必須輸入密碼才能檢視。登入狀態只保留在這個瀏覽器分頁。"""
    if st.session_state.get("advisor_ok"):
        return
    password = secret("ADVISOR_PASSWORD")
    if not password:
        st.warning("後台尚未設定密碼，暫不開放。請在 Secrets 加上一行：ADVISOR_PASSWORD = \"自訂密碼\"")
        st.stop()
    with st.form("advisor_login", border=True):
        st.markdown("#### 🔒 請輸入後台密碼")
        typed = st.text_input("密碼", type="password")
        ok = st.form_submit_button("登入", type="primary")
    if ok:
        if hmac.compare_digest(typed.encode("utf-8"), password.encode("utf-8")):
            st.session_state.advisor_ok = True
            st.rerun()
        st.error("密碼不正確。")
    st.stop()


require_login()

f1, f2, _ = st.columns([1.2, 1, 2])
f1.selectbox("預約類型", ["全部"] + BOOKING_TYPES, key="adv_type")
f2.selectbox("潛力", ["全部", "高潛力", "中潛力", "低潛力"], key="adv_prio")


def _time(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%m/%d %H:%M")
    except ValueError:
        return iso


def _is_new(iso: str) -> bool:
    try:
        return (datetime.now() - datetime.fromisoformat(iso)).total_seconds() < NEW_SECONDS
    except ValueError:
        return False


def lead_card(lead: Dict[str, Any]) -> str:
    e = ui.esc
    c = lead.get("company", {})
    contact = lead.get("contact", {})
    new = _is_new(lead.get("created_at", ""))
    chips = "".join(f"<span class='chip'>{e(t)}</span>" for t in lead.get("tags", []) + lead.get("key_needs", []))
    metrics = "".join(f"<div><b>{e(m['name'])}</b>{e(m['value'])}</div>" for m in lead.get("key_metrics", []))
    products = "、".join(lead.get("products", [])) or "—"
    prio = lead.get("priority", "low")
    prio = prio if prio in PRIORITY_LABEL else "low"  # 放進 class 屬性前先比對白名單
    return (
        f"<div class='lead{' is-new' if new else ''}'>"
        f"<div class='top'><div><span class='co'>{e(c.get('name') or '（未填公司名稱）')}</span>"
        f"　<span class='meta'>{e(c.get('industry', ''))}｜{e(lead.get('category', ''))}｜年營收 {e(fmt_money(c.get('annual_revenue')))}</span></div>"
        f"<div>{'<span class=newtag>NEW</span> ' if new else ''}<span class='prio {prio}'>{PRIORITY_LABEL.get(prio, prio)}</span> "
        f"{ui.light_badge(lead.get('overall_light', 'neutral'))}</div></div>"
        f"<div class='meta'>{e(lead.get('booking_type', ''))}｜預約編號 {e(lead.get('id', ''))}｜{e(_time(lead.get('created_at', '')))}"
        f"｜{SOURCE_LABEL.get(lead.get('summary_source'), '系統摘要')}</div>"
        f"<div class='row'>{chips}</div>"
        f"<div class='summary'>{e(lead.get('summary', ''))}</div>"
        f"<div class='opening'>💬 建議開場：{e(lead.get('opening_line', ''))}</div>"
        f"<div class='grid'>{metrics}<div><b>建議產品</b>{e(products)}</div>"
        f"<div><b>需求金額</b>{e(fmt_money(lead.get('amount')))}</div></div>"
        f"<div class='grid'><div><b>聯絡人</b>{e(contact.get('name', ''))}</div><div><b>電話</b>{e(contact.get('phone', ''))}</div>"
        f"<div><b>方便時段</b>{e(contact.get('time_slot', ''))}</div></div>"
        f"<div class='grid'><div><b>進件方式</b>{e(lead.get('entry', '—'))}</div>"
        f"<div><b>統一編號</b>{e(c.get('tax_id') or '—')}</div>"
        + (f"<div><b>登記代表人</b>{e(c['representative'])}</div>" if c.get("representative") else "")
        + (f"<div><b>登記地址</b>{e(c['address'])}</div>" if c.get("address") else "")
        + "</div>"
        "</div>"
    )


@st.fragment(run_every=5)
def board() -> None:
    leads: List[Dict[str, Any]] = load_leads()
    today = datetime.now().strftime("%Y-%m-%d")
    kpis = [
        (len(leads), "全部預約"),
        (sum(1 for x in leads if x.get("created_at", "").startswith(today)), "今日進件"),
        (sum(1 for x in leads if x.get("priority") == "high"), "高潛力"),
        (sum(1 for x in leads if _is_new(x.get("created_at", ""))), f"{NEW_SECONDS // 60} 分鐘內新進件"),
    ]
    tiles = "".join(f"<div class='kpi'><div class='n'>{n}</div><div class='l'>{label}</div></div>" for n, label in kpis)
    st.markdown(f"<div class='kpis'>{tiles}</div>", unsafe_allow_html=True)  # 手機上自動排成 2×2

    t, p = st.session_state.get("adv_type", "全部"), st.session_state.get("adv_prio", "全部")
    shown = [x for x in leads if (t == "全部" or x.get("booking_type") == t)
             and (p == "全部" or PRIORITY_LABEL.get(x.get("priority")) == p)]
    st.caption(f"最後更新：{datetime.now():%H:%M:%S}（每 5 秒自動更新）")
    if not shown:
        st.info("目前沒有符合條件的預約。客戶在報告頁送出預約後，會即時出現在這裡。")
    for lead in shown:
        st.markdown(lead_card(lead), unsafe_allow_html=True)


board()

with st.expander("管理"):
    if st.button("登出後台"):
        st.session_state.advisor_ok = False
        st.rerun()
    st.caption("清除所有預約（展示用）。此動作無法復原。")
    if st.session_state.get("confirm_clear"):
        c1, c2, _ = st.columns([1, 1, 3])
        if c1.button("確定清除", type="primary"):
            clear_leads()
            st.session_state.confirm_clear = False
            st.rerun()
        if c2.button("取消"):
            st.session_state.confirm_clear = False
            st.rerun()
    elif st.button("清除全部預約"):
        st.session_state.confirm_clear = True
        st.rerun()

st.markdown("<div style='height:48px'></div>", unsafe_allow_html=True)
ui.site_footer()
