"""華南 中小企業財務決策顧問 — 主程式（精靈流程 Step 0–6）。

執行：streamlit run app.py
設計原則：所有數字由 engine/ 計算；LLM 只負責選題、抽取假設、合理性檢查與白話報告，且都有規則式備援。
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import streamlit as st

from content import disclaimers
from content import company_registry
from content.demo_login import authenticate
from content.financials import FIELD_LABELS as FS_LABELS, derive as fs_derive, parse_table
from content.formatting import fmt_money, fmt_pct, fmt_ratio
from content import field_spec as spec
from content.question_bank import QUESTION_BANK, get_questions, not_applicable
from content.leads_store import BOOKING_TYPES, TIME_SLOTS, add_lead, deal_amount, new_booking_id, priority, tags
from content.report_export import to_html, to_markdown
from content.report_templates import FORMULAS
from engine.acquisition import acquisition_comparison
from engine.capacity import (
    HEALTH_LABELS, affordable_payment, applicable_metrics, borrowing_capacity, capacity_assessment, financial_health,
    health_light,
)
from engine.common import DEFAULTS, existing_operating_cash_flow
from engine import whatif
from engine.builder import analyze, complete_assumptions
from llm import client as llm_client
from llm import tasks as llm
from llm.demo import match_persona
from models.schemas import (
    CATEGORIES, COMPANY_TYPES, REVENUE_BANDS, AssumptionItem, Assumptions, CompanyProfile, IndustryRef,
)
from ui import components as ui

APP_NAME = "華南 中小企業財務決策顧問"
TAGLINE = "輸入公司現況與想做的決策，幾分鐘看懂這筆錢該不該花、怎麼借最安心。"
STEPS = ["開始", "諮詢項目", "公司背景", "財務數據", "建議報告"]
STEP_INDEX = {0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 5: 4}  # 分析（4）只是載入畫面，進度條顯示在「建議報告」
LITERACY = ["完全不懂", "略懂", "熟悉"]
DATA = Path(__file__).parent / "data"

CATEGORY_INFO = {
    "擴廠或新增產線": ("🏭", "新廠房、新產線、展店，評估多久能回本。"),
    "購買設備": ("⚙️", "機台、車輛等設備，值不值得買、怎麼貸。"),
    "增聘人員": ("🧑‍💼", "多請人划不划算、現金撐不撐得住。"),
    "長短期融資": ("🔄", "週轉金該借短期還是長期，比較給您看。"),
    "貸款": ("🏦", "借這筆錢每月要還多少、付不付得起。"),
    "其他": ("💬", "用一句話描述，我們幫您判斷屬於哪一類。"),
}

st.set_page_config(page_title=APP_NAME, page_icon="📊", layout="wide")  # 兩個頁面共用
ui.load_css()


# ---------------------------------------------------------------------------
# 資料載入
# ---------------------------------------------------------------------------
@st.cache_data
def _read_json(name: str, mtime: float) -> Any:
    """讀取 data/ 底下的 JSON。檔案修改時間是快取鍵的一部分：檔案一更新（例如從 GitHub 上傳新版），就會重新讀取。"""
    with open(DATA / name, encoding="utf-8") as f:
        return json.load(f)


def data_json(name: str) -> Any:
    return _read_json(name, (DATA / name).stat().st_mtime)


def load_industries() -> Dict[str, Dict[str, Any]]:
    return data_json("industry_defaults.json")["industries"]


def load_personas() -> List[Dict[str, Any]]:
    return data_json("demo_personas.json")["personas"]


def products_map() -> Dict[str, Dict[str, Any]]:
    return {p["id"]: p for p in data_json("hnb_products.json")}


def load_accounts() -> Dict[str, Dict[str, Any]]:
    return {a["account_id"]: a for a in data_json("mock_accounts.json")["accounts"]}


INDUSTRIES = load_industries()
QTYPES = {q["id"]: q for bank in QUESTION_BANK.values() for q in bank}


# ---------------------------------------------------------------------------
# 狀態管理
# ---------------------------------------------------------------------------
def default_profile() -> Dict[str, Any]:
    return {
        "name": "", "industry": next(iter(INDUSTRIES)), "company_type": COMPANY_TYPES[1], "employees": 5,
        "revenue_band": "500 萬–3,000 萬", "revenue_exact": None, "years_operating": 5,
        "monthly_fixed_cost": 500_000, "has_loan": False, "loan_principal": 0, "loan_rate": 0.03,
        "loan_monthly_payment": 0, "cash": 2_000_000,
    }


def init_state() -> None:
    ss = st.session_state
    ss.setdefault("step", 0)
    ss.setdefault("profile", default_profile())
    ss.setdefault("is_customer", "否")
    ss.setdefault("literacy", "略懂")
    ss.setdefault("category", None)
    ss.setdefault("other_text", "")
    ss.setdefault("other_guess", None)
    ss.setdefault("answers", {})        # 使用者填寫的值：id → value（沒填的題目不在這裡）
    ss.setdefault("free_text", "")
    ss.setdefault("result", None)
    ss.setdefault("report", None)
    ss.setdefault("llm_memo", {})       # 同一組輸入的 LLM 結果，避免重新執行時重複呼叫
    ss.setdefault("llm_sources", {})    # 各任務的結果來源（llm／cache／fallback），只在側邊欄顯示
    ss.setdefault("streamed", False)
    ss.setdefault("authorized", False)  # 強化版：是否已授權帶入帳戶資料
    ss.setdefault("account_id", None)
    ss.setdefault("prefilled", [])      # 由帳戶資料帶入的欄位
    ss.setdefault("fs", None)           # 已套用的財報：檔名、毛利率、淨利率
    ss.setdefault("fs_fields", [])      # 由財報帶入的欄位
    ss.setdefault("fs_pending", None)   # 已讀取、等待使用者確認的財報
    ss.setdefault("entry", None)        # 入口：login／taxid／manual
    ss.setdefault("registry", None)     # 經濟部商工登記查詢結果
    ss.setdefault("registry_error", None)
    ss.setdefault("registry_fields", [])  # 由商工登記帶入的欄位
    ss.setdefault("persona_id", None)
    ss.setdefault("action", None)       # 報告頁下方目前展開的行動（試算／預約）
    ss.setdefault("bookings", {})       # 預約類型 → 預約編號
    ss.setdefault("extra", {})          # 財務數據頁新增欄位（Excel field_id → 值；None＝不確定，保留缺值）
    ss.setdefault("unsure", set())      # 勾選「不確定／暫時無法提供」的欄位
    ss.setdefault("confirmed", set())   # 使用者在財務數據頁確認過的公司財務欄位
    ss.setdefault("derived", {})        # 由系統推算的題目：id → 推算方式（顯示在假設表）
    ss.setdefault("l3", {})             # 進階財務資料（Excel field_id → 值）
    ss.setdefault("advanced", None)     # 是否要進階分析：None／"yes"／"no"
    ss.setdefault("fs_changed", False)  # 報告產生後才套用財報，需要重新分析


def demo_on() -> bool:
    return bool(st.session_state.get("demo_mode", False))


def clear_widgets() -> None:
    for key in [k for k in st.session_state.keys() if str(k).startswith("w_")]:
        del st.session_state[key]


def reset_all() -> None:
    for key in list(st.session_state.keys()):
        if key != "demo_mode":  # 側邊欄開關保留，避免重設已建立的 widget
            del st.session_state[key]
    init_state()


def go(step: int) -> None:
    st.session_state.step = step
    st.rerun()


def bind(name: str, value: Any) -> str:
    """以已儲存的值初始化 widget（換頁時 Streamlit 會清掉 widget 狀態，所以每頁離開前都要存回）。"""
    key = f"w_{name}"
    if key not in st.session_state:
        st.session_state[key] = value
    return key


def wval(name: str, fallback: Any = None) -> Any:
    return st.session_state.get(f"w_{name}", fallback)


PREFILL_NOTE = "　🔗 已由帳戶資料帶入"
FS_NOTE = "　📄 已由財報帶入"
REGISTRY_NOTE = "　🏛️ 已由商工登記帶入"


def prefill_note(field: str) -> str:
    """欄位旁的來源標示：財報 > 帳戶資料 > 商工登記（越精確的來源越優先）。"""
    ss = st.session_state
    if field in ss.get("fs_fields", []):
        return FS_NOTE
    if field in ss.get("prefilled", []):
        return "　🔗 依帳戶入帳推估，建議確認或上傳財報" if field == "revenue_exact" else PREFILL_NOTE
    return REGISTRY_NOTE if field in ss.get("registry_fields", []) else ""


def note_caption(field: str) -> None:
    if prefill_note(field):
        st.caption(prefill_note(field).strip())


def band_for(revenue: float) -> str:
    """年營收 → 年營收區間（帶入精確營收時，區間也跟著對上）。"""
    if revenue < 5_000_000:
        return "500 萬以下"
    if revenue < 30_000_000:
        return "500 萬–3,000 萬"
    if revenue < 100_000_000:
        return "3,000 萬–1 億"
    return "1 億以上"


def money_input(label: str, name: str, value: float, help: Optional[str] = None, min_value: int = 0) -> int:
    key = bind(name, int(value or 0))
    v = st.number_input(label, min_value=min_value, step=10_000, key=key, help=help, format="%d")
    st.caption(f"＝ {fmt_money(v)}{prefill_note(name)}")
    return int(v)


def apply_account(account: Dict[str, Any]) -> None:
    """把（虛構）帳戶資料帶入公司背景，並記錄哪些欄位是帶入的。"""
    ss = st.session_state
    p = ss.profile
    loan = account.get("existing_loan")
    p.update({"name": account["company_name"], "industry": account["industry"],
              "company_type": account.get("company_type", p["company_type"]),
              "employees": account.get("employees", p["employees"]),
              "years_operating": account.get("years_operating", p["years_operating"]),
              "monthly_fixed_cost": account["monthly_avg_expense"], "cash": account["cash"],
              "has_loan": bool(loan), "loan_principal": loan["principal"] if loan else 0,
              "loan_rate": loan["annual_rate"] if loan else 0.03,
              "loan_monthly_payment": loan["monthly_payment"] if loan else 0})
    if account.get("annual_inflow"):
        p["revenue_exact"] = account["annual_inflow"]
        p["revenue_band"] = band_for(account["annual_inflow"])
    ss.prefilled = ["name", "industry", "company_type", "employees", "years_operating", "monthly_fixed_cost", "cash",
                    "has_loan"] + (["revenue_exact"] if account.get("annual_inflow") else []) + \
        (["loan_principal", "loan_rate", "loan_monthly_payment"] if loan else [])
    ss.authorized, ss.account_id = True, account["account_id"]
    ss.is_customer = "是"
    # 只清掉會被帶入的公司背景欄位，讓它們改用帳戶資料重新初始化（不要動到 Step 0 的選項）
    for field in ss.prefilled + ["exact_toggle", "revenue_exact", "revenue_band"]:
        st.session_state.pop(f"w_{field}", None)


def revoke_account() -> None:
    ss = st.session_state
    ss.authorized, ss.account_id, ss.prefilled = False, None, []


def company_from_state() -> CompanyProfile:
    p = dict(st.session_state.profile)
    return CompanyProfile(**p, is_customer=st.session_state.is_customer == "是")


def industry_ref(name: str) -> IndustryRef:
    """產業參考值；使用者套用了財報時，毛利率與淨利率改用財報的實際數字。"""
    ref = dict(INDUSTRIES[name])
    fs = st.session_state.get("fs")
    own_gm = st.session_state.get("extra", {}).get("gross_margin")
    if own_gm is not None and not (fs and fs.get("gross_margin") is not None):
        ref["gross_margin"], ref["source"] = own_gm, "您填寫的公司毛利率"
    if fs and (fs.get("gross_margin") is not None or fs.get("net_margin") is not None):
        if fs.get("gross_margin") is not None:
            ref["gross_margin"] = fs["gross_margin"]
        if fs.get("net_margin") is not None:
            ref["net_margin"] = fs["net_margin"]
        ref["source"] = "財報（毛利率、淨利率）"
    return IndustryRef(**ref)


# ---------------------------------------------------------------------------
# 側邊欄
# ---------------------------------------------------------------------------
def load_persona(persona: Dict[str, Any], jump_to: int) -> None:
    ss = st.session_state
    reset_all()
    ss.profile = {**default_profile(), **persona["company"]}
    ss.is_customer = "是" if persona["is_customer"] else "否"
    ss.literacy = persona["literacy_level"]
    ss.category = persona["category"]
    ss.answers = dict(persona["answers"])
    ss.extra = dict(persona.get("extra", {}))
    ss.free_text = persona.get("free_text", "")
    ss.confirmed = set(FIN_PROFILE_FIELDS)
    # 示範案例沒有提供的必填新增欄位，視為「不確定」（保留缺值）
    v = {"category": ss.category, "industry": ss.profile["industry"], **ss.answers, **ss.extra}
    ss.unsure = {f["id"] for f in spec.step_fields(ss.category, "ask", v)
                 if f["requirement"] == spec.REQUIRED and f["id"] not in ss.extra and f.get("unsure") is not None}
    ss.entry = "login" if persona.get("account_id") else "guest"
    if persona.get("account_id"):
        apply_account(load_accounts()[persona["account_id"]])
        ss.profile.update(persona["company"])  # 以案例資料為準（與帳戶資料一致）
    go(jump_to)


def sidebar() -> None:
    with st.sidebar:
        st.markdown(f"### {APP_NAME}")
        demo = st.toggle("Demo 模式", key="demo_mode", help="快速載入三個示範案例。")
        if demo:
            personas = load_personas()
            labels = [p["label"] for p in personas]
            idx = st.selectbox("示範案例", range(len(personas)), format_func=lambda i: labels[i])
            c1, c2 = st.columns(2)
            if c1.button("帶入資料", use_container_width=True):
                load_persona(personas[idx], 1)
            if c2.button("直接看報告", type="primary", use_container_width=True):
                load_persona(personas[idx], 4)
            st.page_link(ADVISOR_PAGE, label="開啟理專後台", icon="📋")
        with st.expander("AI 狀態"):
            status = llm_client.status()
            model = llm_client.settings()["model"]
            st.caption({"ok": f"🟢 已設定金鑰（{model}）",
                        "no_key": "⚪ 未設定金鑰：報告使用規則式文字",
                        "down": "🟠 暫時無法連線：自動使用備援"}[status])
            names = {"questions": "追問選題", "extract": "假設抽取", "sanity": "合理性檢查", "report": "白話報告",
                     "classify": "需求分類", "lead": "客戶摘要"}
            labels = {"llm": "AI", "cache": "Demo 快取", "fallback": "規則式備援", "skip": "未使用"}
            for task, src in st.session_state.get("llm_sources", {}).items():
                st.caption(f"{names.get(task, task)}：{labels.get(src, src)}")
            for err in llm.recent_errors()[-2:]:
                st.caption(f"⚠️ {err}")
        st.divider()
        if st.button("↺ 重新開始", use_container_width=True):
            reset_all()
            st.rerun()
        with st.expander("免責聲明"):
            st.caption(disclaimers.REPORT_FOOTER)
            st.caption(disclaimers.PLACEHOLDER_NOTICE)
            st.caption(disclaimers.ASSUMPTION_NOTICE)


# ---------------------------------------------------------------------------
# Step 0｜入口
# ---------------------------------------------------------------------------
ENTRIES = [
    ("login", "🏦", "有，我有華南企業網銀", "登入後，公司與帳戶資料直接帶入，不用再填。"),
    ("guest", "🏢", "沒有往來（或先不登入）", "輸入統編、上傳財報，或自行填寫公司資料。"),
]


def choose_entry(entry: str) -> None:
    """切換入口時，清掉另一個入口帶入的資料，避免混在一起（已套用的財報保留）。"""
    ss = st.session_state
    if ss.entry == entry:
        return
    if ss.authorized:
        revoke_account()
    ss.entry, ss.registry, ss.registry_error, ss.registry_fields = entry, None, None, []
    fs, fs_fields = ss.fs, ss.fs_fields
    ss.profile = default_profile()
    ss.fs, ss.fs_fields = fs, fs_fields
    clear_widgets()


def step0() -> None:
    ss = st.session_state
    st.markdown(f'<div class="hero"><h1>{ui.esc(APP_NAME)}</h1><p>{ui.esc(TAGLINE)}</p></div>',
                unsafe_allow_html=True)
    c1, c2, c3 = st.columns(3)
    for col, (icon, title, body) in zip((c1, c2, c3), [
        ("🧮", "數字由程式精算", "淨現值、回收期、償債能力，用標準財務公式計算。"),
        ("🗣️", "白話解釋", "依您對財務的熟悉程度，用聽得懂的話說明。"),
        ("🤝", "接軌真人顧問", "看完報告，一鍵預約華南中小企業顧問。"),
    ]):
        col.markdown(f'<div class="card"><h3>{icon} {title}</h3><div class="muted">{body}</div></div>',
                     unsafe_allow_html=True)

    ui.section("您跟華南銀行有往來嗎？")
    cols = st.columns(2)
    for col, (eid, icon, title, desc) in zip(cols, ENTRIES):
        with col.container(border=True):
            st.markdown(f"**{icon} {title}**")
            st.caption(desc)
            chosen = ss.entry == eid
            if st.button("已選擇 ✓" if chosen else "選擇", key=f"entry_{eid}", type="primary" if chosen else "secondary",
                         use_container_width=True):
                choose_entry(eid)
                st.rerun()

    if ss.entry == "login":
        login_panel()
    elif ss.entry == "guest":
        guest_panel()
    if not ss.entry:
        return

    with st.container(border=True):
        st.radio("您對財務分析的熟悉程度？", LITERACY, key=bind("literacy", ss.literacy), horizontal=True,
                 help="會影響報告的用語深淺；選「熟悉」可展開看計算公式。")

    if ss.entry == "login":
        if st.button("下一步：選擇諮詢項目 →", type="primary", disabled=not ss.authorized):
            ss.literacy, ss.is_customer = wval("literacy", ss.literacy), "是"
            go(1)
    elif st.button("下一步：選擇諮詢項目 →", type="primary"):
        ss.literacy, ss.is_customer = wval("literacy", ss.literacy), "否"
        go(1)


def login_panel() -> None:
    """有往來：展示版企業網銀登入。只接受三組公開的展示帳號，並提醒不要輸入真實網銀帳密。"""
    ss = st.session_state
    accounts = load_accounts()
    if ss.authorized:
        acc = accounts[ss.account_id]
        st.success(f"✅ 已登入「{acc['company_name']}」並授權，帶入 {len(ss.prefilled)} 項資料，下一步直接選擇諮詢項目。")
        st.caption(disclaimers.MOCK_DATA_NOTICE)
        if st.button("登出"):
            revoke_account()
            ss.profile = default_profile()
            clear_widgets()
            st.rerun()
        return
    with st.container(border=True):
        st.markdown("#### 🏦 企業網銀登入（展示版）")
        st.warning("這是展示版，只能用下方的展示帳號登入。請勿輸入您真實的網銀帳號密碼。")
        st.caption("展示帳號（點一下自動填入帳號密碼）")
        cols = st.columns(len(accounts))
        for col, acc in zip(cols, accounts.values()):
            if col.button(f"{acc.get('demo_label', acc['company_name'])}｜{acc['username']}", key=f"demo_acc_{acc['account_id']}",
                          use_container_width=True):
                st.session_state["w_login_user"], st.session_state["w_login_pw"] = acc["username"], acc["password"]
                st.rerun()
        with st.form("bank_login", border=False):
            user = st.text_input("使用者代號", key="w_login_user")
            pw = st.text_input("密碼", type="password", key="w_login_pw")
            consent = st.checkbox("我同意授權讀取存款、支出、薪轉與貸款資料，僅用於本次財務分析與顧問諮詢"
                                  "（90 天內有效，可隨時撤回）", key="w_login_consent")
            submitted = st.form_submit_button("登入並授權", type="primary")
        st.caption(disclaimers.MOCK_DATA_NOTICE)
    if submitted:
        acc = authenticate(user, pw, accounts)
        if acc is None:
            st.error("使用者代號或密碼不正確。展示版只接受上方三組展示帳號。")
        elif not consent:
            st.error("請先勾選同意授權，系統才能帶入您的帳戶資料。")
        else:
            with st.spinner("正在登入並讀取帳戶資料…"):
                time.sleep(1.2)
            for key in ("w_login_user", "w_login_pw", "w_login_consent"):  # 登入後立即丟棄帳密
                st.session_state.pop(key, None)
            ss.literacy = wval("literacy", ss.literacy)
            apply_account(acc)
            st.rerun()


@st.cache_data(ttl=86400, show_spinner=False)
def registry_lookup(tax_id: str) -> Dict[str, Any]:
    return company_registry.lookup(tax_id)


def apply_registry(info: Dict[str, Any]) -> None:
    """把經濟部商工登記的資料帶入公司背景，並記錄哪些欄位是帶入的。"""
    ss = st.session_state
    p = ss.profile
    fields = ["name"]
    p.update({"name": info["name"], "tax_id": info["tax_id"], "address": info.get("address"),
              "representative": info.get("representative"), "registry_kind": info.get("organization")})
    if info.get("years_operating") is not None:
        p["years_operating"] = info["years_operating"]
        fields.append("years_operating")
    if info.get("industry_guess"):
        p["industry"] = info["industry_guess"]
        fields.append("industry")
    if info.get("is_manufacturer"):
        p["company_type"] = "製造工廠"
        fields.append("company_type")
    ss.registry, ss.registry_fields = info, fields
    for field in fields:
        st.session_state.pop(f"w_{field}", None)


def guest_panel() -> None:
    """沒有往來：先用統編帶入公司基本資料（選填），下一步可上傳財報或自行填寫。"""
    ss = st.session_state
    with st.container(border=True):
        st.markdown("#### 🔎 輸入統一編號（選填）")
        st.caption("從經濟部商工登記帶入公司名稱、產業、營運年數。沒有統編也可以直接按下一步自行填寫。")
        c1, c2 = st.columns([3, 1])
        tax_id = c1.text_input("統一編號（8 碼）", max_chars=8, key=bind("tax_id", ss.profile.get("tax_id", "")),
                               placeholder="例如：22099131")
        c2.markdown("<div style='height:1.9rem'></div>", unsafe_allow_html=True)
        if c2.button("查詢", type="primary", use_container_width=True):
            tax_id = (tax_id or "").strip()
            if not company_registry.valid_tax_id(tax_id):
                ss.registry, ss.registry_error = None, "統一編號格式不正確，請確認是 8 位數字。"
            else:
                try:
                    with st.spinner("正在查詢經濟部商工登記…"):
                        apply_registry(registry_lookup(tax_id))
                    ss.registry_error = None
                except company_registry.RegistryError as exc:
                    ss.registry, ss.registry_error = None, str(exc)
            st.rerun()
        if ss.registry_error:
            st.error(ss.registry_error + "。查不到也沒關係，下一步可以直接填寫。")
        info = ss.registry
        if info:
            setup = info.get("setup_date")
            rows = [
                ("名稱", info["name"]),
                ("類型", f"{info.get('kind')}（{info.get('organization')}）"),
                ("登記狀態", info.get("status") or "—"),
                ("設立日期", f"{setup:%Y/%m/%d}（營運約 {info['years_operating']} 年）" if setup else "—"),
                ("資本額", (f"{info['capital'] / 1e8:,.1f}".rstrip("0").rstrip(".") + " 億元" if info["capital"] >= 1e8
                         else fmt_money(info["capital"])) if info.get("capital") else "—"),
                ("地址", info.get("address") or "—"),
                ("產業判斷", f"{info['industry_guess']}（依營業項目「{info['industry_basis']}」）" if info.get("industry_guess")
                 else "無法從營業項目判斷，下一步請自行選擇"),
            ]
            body = "".join(f"<tr><td style='width:22%'>{ui.esc(k)}</td><td>{ui.esc(v)}</td></tr>" for k, v in rows)
            st.markdown(f"<div class='card' style='overflow-x:auto'><table style='width:100%'>{body}</table></div>",
                        unsafe_allow_html=True)
            if not info.get("active"):
                st.warning(f"這個統編目前的登記狀態是「{info.get('status')}」，請確認是否輸入正確。")
            st.caption("資料來源：經濟部商工登記公示資料（公開資訊）。營收、現金等財務數字不公開，下一步可以上傳財報自動帶入。")


# ---------------------------------------------------------------------------
# Step 2｜公司背景
# ---------------------------------------------------------------------------
FIN_PROFILE_FIELDS = ["revenue_exact", "monthly_fixed_cost", "cash", "has_loan", "loan_principal",
                      "loan_monthly_payment", "loan_rate"]


def save_profile() -> None:
    """公司背景頁（Step 3）：只存基本資料；財務數字在財務數據頁另外儲存。"""
    p = st.session_state.profile
    for field in ("name", "industry", "company_type", "revenue_band", "employees", "years_operating"):
        if f"w_{field}" in st.session_state:
            p[field] = wval(field)


def _fs_preview(pending: Dict[str, Any]) -> None:
    """顯示讀到的財報數字（可修改）與程式算出的比率，按「套用」才帶入財務數據與進階資料。"""
    import pandas as pd
    ss = st.session_state
    st.markdown(f"**讀取結果：{ui.esc(pending['file'])}**" + ("　<span class='ai-tag'>AI 試讀</span>" if pending.get("by_ai") else ""),
                unsafe_allow_html=True)
    for n in pending.get("notes", []):
        st.caption(n)
    rows = [{"項目": FS_LABELS[f["field"]], "報表上的科目": str(f["label"])[:40], "金額（元）": round(pending["values"][f["field"]])}
            for f in pending["found"]]
    edited = st.data_editor(pd.DataFrame(rows), hide_index=True, use_container_width=True, key="fs_editor",
                            disabled=["項目", "報表上的科目"],
                            column_config={"金額（元）": st.column_config.NumberColumn(format="localized", step=1000)})
    label_to_id = {v: k for k, v in FS_LABELS.items()}
    values = {label_to_id[r["項目"]]: float(r["金額（元）"]) for _, r in edited.iterrows() if pd.notna(r["金額（元）"])}
    d = fs_derive(values, pending["months"])
    f, r = d["fields"], d["ratios"]
    lines = []
    if "revenue_exact" in f:
        lines.append(f"年營收：{fmt_money(f['revenue_exact'])}")
    if r["gross_margin"] is not None:
        lines.append(f"毛利率：{fmt_pct(r['gross_margin'])}（取代產業參考值）")
    if r["net_margin"] is not None:
        lines.append(f"淨利率：{fmt_pct(r['net_margin'])}（用於估算現有營業現金流）")
    if "monthly_fixed_cost" in f:
        lines.append(f"每月固定支出：{fmt_money(f['monthly_fixed_cost'])}（營業費用 ÷ 12，推估）")
    if "cash" in f:
        lines.append(f"可動用現金：{fmt_money(f['cash'])}")
    if "loan_principal" in f:
        lines.append(f"借款餘額：{fmt_money(f['loan_principal'])}（短期＋長期借款）")
    st.markdown("**將帶入的數字（由程式計算）**\n\n" + "\n".join(f"- {x}" for x in lines))
    for w in d["warnings"]:
        st.warning(w)
    c1, c2, _ = st.columns([1.2, 1, 3])
    if c1.button("✓ 套用財報數字", type="primary", disabled=not (f or d["spec"])):
        p = ss.profile
        p.update({k: v for k, v in f.items()})
        if "revenue_exact" in f:
            p["revenue_band"] = band_for(f["revenue_exact"])
            ss.unsure.discard("annual_revenue")
        l3_ids = {x["id"] for x in spec.step_fields(ss.category, "l3")} if ss.category else set()  # 只存這個項目需要的
        ss.l3 = {**ss.l3, **{k: v for k, v in d["spec"].items() if k in l3_ids}}
        if "operating_expense" in d["spec"]:
            ss.extra["operating_expense"] = d["spec"]["operating_expense"]
        if r["gross_margin"] is not None:
            ss.extra["gross_margin"] = r["gross_margin"]
        ss.confirmed |= {k for k in f if k in FIN_PROFILE_FIELDS}
        ss.fs_changed = ss.result is not None
        ss.fs = {"file": pending["file"], "gross_margin": r["gross_margin"], "net_margin": r["net_margin"],
                 "by_ai": bool(pending.get("by_ai"))}
        ss.fs_fields = list(f) + (["loan_principal"] if "loan_principal" in f else [])
        for field in list(f) + ["exact_toggle", "revenue_exact"]:
            st.session_state.pop(f"w_{field}", None)
        ss.fs_pending = None
        st.session_state.pop("fs_editor", None)
        st.rerun()
    if c2.button("取消"):
        ss.fs_pending = None
        st.rerun()


AI_FILE_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                 ".webp": "image/webp", ".heic": "image/heic", ".heif": "image/heif"}


def _read_financials(name: str, data: bytes, mime: Optional[str]) -> Dict[str, Any]:
    """任何格式都先請 AI 試讀；AI 不能用時，Excel／CSV 改由程式依科目名稱解析。"""
    lower = name.lower()
    ext = next((e for e in AI_FILE_TYPES if lower.endswith(e)), None)
    is_sheet = lower.endswith((".xlsx", ".xlsm", ".csv", ".txt"))
    if not (ext or is_sheet):
        raise ValueError("這個檔案格式目前讀不了。請改上傳 PDF、Excel、CSV，或直接拍一張財報的照片")
    if llm_client.is_configured():
        try:
            with st.spinner("AI 正在讀取財報數字…"):
                parsed = llm.read_financials_file(data, mime or AI_FILE_TYPES.get(ext, "application/pdf"), name)
            parsed["by_ai"] = True
            return parsed
        except Exception as exc:
            if not is_sheet:
                raise ValueError(f"AI 這次沒有讀到財報內容（{str(exc)[:80]}）。可以再上傳一次，或直接在下方手動填寫")
    elif not is_sheet:
        raise ValueError("目前 AI 無法使用，PDF 和照片暫時讀不了，請直接在下方手動填寫")
    parsed = parse_table(name, data)  # 備援：程式依科目名稱解析試算表
    parsed["notes"] = ["AI 暫時無法使用，已改由系統依科目名稱解析，請仔細核對。"] + parsed.get("notes", [])
    return parsed


def financials_panel() -> None:
    """進階財務分析：上傳財報，不限格式，放上去就交給 AI 試讀；使用者核對後按「套用」才帶入。"""
    ss = st.session_state
    with st.container():
        if ss.fs:
            gm = fmt_pct(ss.fs["gross_margin"]) if ss.fs["gross_margin"] is not None else "—"
            nm = fmt_pct(ss.fs["net_margin"]) if ss.fs["net_margin"] is not None else "—"
            st.success(f"已套用「{ss.fs['file']}」：毛利率 {gm}、淨利率 {nm}，分析時會取代產業參考值。")
            if st.button("移除財報資料"):
                ss.fs, ss.fs_fields = None, []
                st.rerun()
        st.caption("損益表、資產負債表都可以，格式不限（PDF、Excel、CSV，或直接拍照）。放上去後 AI 會自動試讀數字，"
                   "讀完請您核對再帶入。")
        agree = st.checkbox("我同意將上傳的財報交由第三方 AI 服務讀取數字，僅用於本次財務分析。", key="fs_ai_consent")
        if not agree:
            st.caption("勾選同意後才能上傳；不想交給 AI 處理，可以改用「手動輸入」。")
            return
        up = st.file_uploader("上傳財報", key="fs_upload")
        if up is not None and ss.get("fs_read_id") != up.file_id:  # 新上傳的檔案才讀，避免重複呼叫 AI
            ss.fs_read_id = up.file_id
            try:
                parsed = _read_financials(up.name, up.getvalue(), up.type)
                ss.fs_pending = {"file": up.name, **parsed}
                st.session_state.pop("fs_editor", None)
                ss.fs_error = None
            except Exception as exc:
                ss.fs_pending, ss.fs_error = None, str(exc)
        if ss.get("fs_error"):
            st.error(ss.fs_error)
        if ss.fs_pending:
            _fs_preview(ss.fs_pending)


def step_company() -> None:
    """Step 3 公司背景：只蒐集 L1 基本資料（Excel 對五個諮詢項目皆為必填）；財務數字在下一頁。"""
    p = st.session_state.profile
    ss = st.session_state
    st.subheader("確認公司資料" if (ss.authorized or ss.registry) else "公司背景")
    if ss.authorized:
        st.info("以下資料已由華南帳戶自動帶入，請確認是否正確。營收、現金與借款會在下一頁「財務數據」確認。")
    elif ss.registry:
        st.info(f"已由經濟部商工登記帶入「{ss.registry['name']}」的基本資料。財務數字不公開，會在下一頁填寫。")
    else:
        st.caption("先大概填就好，之後都可以回來修改。標 * 為必填。")
    with st.container(border=True):
        c1, c2 = st.columns(2)
        with c1:
            st.text_input("公司名稱（選填）", key=bind("name", p["name"]), placeholder="例如：精準機械股份有限公司")
            note_caption("name")
            if p.get("tax_id"):
                st.text_input("統一編號", value=p["tax_id"], disabled=True)
            industries = list(INDUSTRIES)
            st.selectbox("產業別　*", industries, key=bind("industry", p["industry"]))
            note_caption("industry")
            st.selectbox("公司型態　*", COMPANY_TYPES, key=bind("company_type", p["company_type"]))
            note_caption("company_type")
        with c2:
            st.number_input("員工數（人）　*", min_value=1, max_value=10000, step=1,
                            key=bind("employees", int(p["employees"])))
            note_caption("employees")
            st.number_input("營運年數（年）　*", min_value=0, max_value=200, step=1,
                            key=bind("years_operating", int(p["years_operating"])))
            note_caption("years_operating")
            st.selectbox("年營收區間　*", list(REVENUE_BANDS), key=bind("revenue_band", p["revenue_band"]))
            note_caption("revenue_band")

    b1, b2, _ = st.columns([1, 1, 4])
    if b1.button("← 上一步"):
        save_profile()
        clear_widgets()
        go(1)
    if b2.button("下一步 →", type="primary"):
        save_profile()
        clear_widgets()
        go(3)


# ---------------------------------------------------------------------------
# Step 1｜諮詢項目
# ---------------------------------------------------------------------------
def step_category() -> None:
    ss = st.session_state
    st.subheader("您想評估哪一種決策？")
    options = CATEGORIES + ["其他"]
    for row in range(0, len(options), 3):
        cols = st.columns(3)
        for col, cat in zip(cols, options[row:row + 3]):
            icon, desc = CATEGORY_INFO[cat]
            selected = ss.category == cat or (cat == "其他" and ss.get("picking_other"))
            with col.container(border=True):
                st.markdown(f"**{icon} {cat}**")
                st.caption(desc)
                if st.button("已選擇 ✓" if selected else "選擇", key=f"cat_{cat}",
                             type="primary" if selected else "secondary", use_container_width=True):
                    if cat == "其他":
                        ss.picking_other, ss.category = True, None
                    else:
                        ss.picking_other, ss.category, ss.other_guess = False, cat, None
                    st.rerun()

    if ss.get("picking_other"):
        with st.container(border=True):
            text = st.text_area("請用一句話描述您的需求", key=bind("other_text", ss.other_text),
                                placeholder="例如：想在台中再開一家分店，不知道要準備多少錢")
            if st.button("幫我判斷", disabled=not text.strip()):
                ss.other_text = text
                with st.spinner("判斷中…"):
                    ss.other_guess, ss.llm_sources["classify"] = llm.classify(text, ss.llm_memo)
            if ss.other_guess:
                cat, _, reason = ss.other_guess
                st.success(f"我們判斷您的需求屬於：**{cat}**　{reason}")
                choice = st.selectbox("確認或改選", CATEGORIES, index=CATEGORIES.index(cat), key="w_other_pick")
                if st.button("確認這個項目", type="primary"):
                    ss.category, ss.picking_other = choice, False
                    st.rerun()

    b1, b2, _ = st.columns([1, 1, 4])
    if b1.button("← 上一步"):
        go(0)
    if b2.button("下一步 →", type="primary", disabled=ss.category is None):
        clear_widgets()
        go(2)


# ---------------------------------------------------------------------------
# Step 4｜財務數據（依 Excel 工作表 4 動態呈現 L1／L2 欄位：Required 在上、Optional 收合）
# ---------------------------------------------------------------------------
UNIT_TYPES = ("int", "years", "months", "float")


def _widget(f: Dict[str, Any], key: str, current: Any, label: str, help_text: Optional[str], disabled: bool) -> Any:
    """依欄位型態畫出輸入元件（空白開始；已有資料則帶回），回傳目前的值；沒填回傳 None。"""
    t = f["type"]
    if t == "money":
        lo = 0 if f.get("allow_negative") is not True else -10**13
        lo = int(f["min"]) if f.get("required") and "min" in f else lo
        v = st.number_input(label, min_value=lo, max_value=int(f.get("max", 10**13)), step=10_000, format="%d",
                            key=bind(key, None if current is None else int(current)), help=help_text,
                            placeholder="請輸入金額（元）", disabled=disabled)
        if not disabled:
            st.caption("尚未填寫" if v is None else f"＝ {fmt_money(v)}")
        return None if v is None else int(v)
    if t == "percent":
        v = st.number_input(label, min_value=float(f.get("min", 0.0)) * 100, max_value=float(f.get("max", 1.0)) * 100,
                            step=0.5, format="%.1f", key=bind(key, None if current is None else round(float(current) * 100, 2)),
                            help=help_text, placeholder="請輸入百分比（%）", disabled=disabled)
        return None if v is None else v / 100
    if t == "select":
        opts = f["options"]
        return st.selectbox(label, opts, index=None, key=bind(key, current if current in opts else None),
                            help=help_text, placeholder="請選擇", disabled=disabled)
    if t == "multiselect":
        v = st.multiselect(label, f["options"], key=bind(key, list(current or [])), help=help_text,
                           placeholder="可複選", disabled=disabled)
        return v or None
    if t == "float":
        v = st.number_input(label, min_value=float(f.get("min", 0.0)), max_value=float(f.get("max", 10**9)), step=0.5,
                            key=bind(key, None if current is None else float(current)), help=help_text,
                            placeholder=f"請輸入{f.get('unit', '')}", disabled=disabled)
        return v
    v = st.number_input(label, min_value=int(f.get("min", 0)), max_value=int(f.get("max", 10**9)), step=1,
                        key=bind(key, None if current is None else int(current)), help=help_text,
                        placeholder=f"請輸入{f.get('unit', '')}數", disabled=disabled)
    return None if v is None else int(v)


def field_input(f: Dict[str, Any], key: str, current: Any, unsure_now: bool) -> Tuple[Any, bool]:
    """一個欄位：必填且允許「不確定」時，旁邊多一個勾選框。回傳 (值, 是否勾選不確定)。"""
    unit = f"（{f['unit']}）" if f["type"] in UNIT_TYPES and f.get("unit") else ""
    label = f["text"] + unit + ("　*" if f["required"] else "　（選填）")
    rule = f.get("unsure")
    notes = [f.get("help"), f.get("blank")]
    if f["required"] and rule and rule != "missing":
        notes.append(f"不確定時：{rule}。")
    help_text = "　".join(x for x in notes if x) or None
    if f["required"] and rule is not None:
        left, right = st.columns([3, 1.4])
        with right:
            st.markdown("<div class='q-spacer'></div>", unsafe_allow_html=True)
            unsure = st.checkbox("不確定／暫時無法提供", key=bind(f"u_{key}", unsure_now))
        with left:
            value = _widget(f, key, current, label, help_text, disabled=unsure)
        if unsure:
            st.caption("保留為缺值，不代入任何數字。" if rule == "missing" else f"系統將{rule}，並在報告標示為系統假設。")
        return (None if unsure else value), unsure
    return _widget(f, key, current, label, help_text, disabled=False), False


def ask_field(f: Dict[str, Any]) -> Dict[str, Any]:
    return {**f, "text": f.get("q") or f["label"], "required": f["requirement"] == spec.REQUIRED}


def current_values(category: str, questions: List[Dict[str, Any]]) -> Dict[str, Any]:
    """本次執行開始時所有欄位的值（含畫面上剛改的），用來判斷條件式欄位要不要出現。"""
    ss = st.session_state
    v: Dict[str, Any] = {"category": category, "industry": ss.profile["industry"]}
    for q in questions:
        v[q["id"]] = None if wval(f"u_q_{q['id']}", "q:" + q["id"] in ss.unsure) else wval(f"q_{q['id']}", ss.answers.get(q["id"]))
    for q in questions:  # 百分比欄位：畫面上是 %，內部存小數
        if q["type"] == "percent" and f"w_q_{q['id']}" in st.session_state and isinstance(v.get(q["id"]), (int, float)):
            v[q["id"]] = v[q["id"]] / 100
    for fid, meta in spec.FIELDS.items():
        if fid in v:
            continue
        val = wval(f"x_{fid}", ss.extra.get(fid))
        if meta.get("type") == "percent" and f"w_x_{fid}" in st.session_state and isinstance(val, (int, float)):
            val = val / 100
        v[fid] = None if wval(f"u_x_{fid}", fid in ss.unsure) else val
    v["loan_mode"] = wval("x_loan_mode", ss.extra.get("loan_mode"))
    return v


def profile_section(missing: List[str]) -> Dict[str, Any]:
    """公司財務現況（Excel：年營收、每月固定支出、現金、借款總額、每月還款皆為必填）。回傳要存回 profile 的值。"""
    ss = st.session_state
    p = ss.profile
    known = set(ss.prefilled) | set(ss.fs_fields) | ss.confirmed

    def init(field: str) -> Any:
        return p.get(field) if field in known else None

    out: Dict[str, Any] = {}
    st.markdown("**公司財務現況**")
    c1, c2 = st.columns(2)
    with c1:
        rev_unsure_init = "revenue_exact" in known and p.get("revenue_exact") is None
        rev_f = {"id": "annual_revenue", "text": "過去一年的營收大約多少？", "type": "money", "required": True,
                 "unsure": f"以年營收區間（{p['revenue_band']}）中位數 {fmt_money(REVENUE_BANDS[p['revenue_band']])} 估計"}
        rev, rev_unsure = field_input(rev_f, "fin_revenue", init("revenue_exact"), rev_unsure_init)  # 勾選框 key：u_fin_revenue
        note_caption("revenue_exact")
        out["revenue_exact"], out["_rev_unsure"] = rev, rev_unsure
        if rev is None and not rev_unsure:
            missing.append("年營收")
        fixed = _widget({"type": "money", "required": True}, "fin_monthly_fixed_cost", init("monthly_fixed_cost"),
                        "每月固定支出（房租、薪資、水電等）　*",
                        "不含借款本息。系統以 3 個月固定支出作為現金安全水位。", False)
        note_caption("monthly_fixed_cost")
        out["monthly_fixed_cost"] = fixed
        if fixed is None:
            missing.append("每月固定支出")
    with c2:
        cash = _widget({"type": "money", "required": True}, "fin_cash", init("cash"), "目前可動用的現金　*",
                       "帳上可以隨時動用的資金。", False)
        note_caption("cash")
        out["cash"] = cash
        if cash is None:
            missing.append("可動用現金")
    loan_init = ("有" if p["has_loan"] else "無") if "has_loan" in known else None
    has = st.radio("目前有借款嗎？　*", ["無", "有"], index=None, key=bind("fin_has_loan", loan_init), horizontal=True)
    note_caption("has_loan")
    out["has_loan"] = has
    if has is None:
        missing.append("目前有沒有借款")
    if has == "有":
        c1, c2, c3 = st.columns(3)
        with c1:
            out["loan_principal"] = _widget({"type": "money", "required": True}, "fin_loan_principal",
                                            init("loan_principal"), "現有借款總額　*", "所有銀行（含他行）的剩餘本金。", False)
            note_caption("loan_principal")
        with c2:
            out["loan_monthly_payment"] = _widget({"type": "money", "required": True}, "fin_loan_monthly_payment",
                                                  init("loan_monthly_payment"), "每月還款（本金＋利息）　*", None, False)
            note_caption("loan_monthly_payment")
        with c3:
            rate = _widget({"type": "percent", "min": 0.0, "max": 0.2}, "fin_loan_rate",
                           init("loan_rate"), "現有借款年利率（選填）", None, False)
            out["loan_rate"] = rate
            note_caption("loan_rate")
        for k, t in (("loan_principal", "現有借款總額"), ("loan_monthly_payment", "每月還款")):
            if out[k] is None:
                missing.append(t)
    return out


def apply_profile(values: Dict[str, Any]) -> None:
    ss = st.session_state
    p = ss.profile
    if values.get("_rev_unsure"):
        p["revenue_exact"] = None
        ss.unsure.add("annual_revenue")
    elif values.get("revenue_exact") is not None:
        p["revenue_exact"] = values["revenue_exact"]
        p["revenue_band"] = band_for(values["revenue_exact"])
        ss.unsure.discard("annual_revenue")
    for k in ("monthly_fixed_cost", "cash"):
        if values.get(k) is not None:
            p[k] = values[k]
    if values.get("has_loan") is not None:
        p["has_loan"] = values["has_loan"] == "有"
        if p["has_loan"]:
            for k in ("loan_principal", "loan_monthly_payment"):
                if values.get(k) is not None:
                    p[k] = values[k]
            if values.get("loan_rate") is not None:
                p["loan_rate"] = values["loan_rate"]
        else:
            p["loan_principal"], p["loan_monthly_payment"] = 0, 0
    ss.confirmed |= {k for k in FIN_PROFILE_FIELDS if k == "revenue_exact" or values.get(k) is not None}


def derive_loan_capacity(answers: Dict[str, Any]) -> Optional[float]:
    """貸款「想知道最多可以借多少」：依償債能力反推借款金額（目標 DSCR 1.25）。"""
    company = company_from_state()
    industry = industry_ref(company.industry)
    years = answers.get("years") or (1 if answers.get("purpose") == "週轉" else 5)
    rate = answers.get("rate") or (DEFAULTS["rate_short"] if years <= 1 else DEFAULTS["rate_long"])
    cfads = existing_operating_cash_flow(company.annual_revenue, industry.net_margin)
    pmt = affordable_payment(cfads, company.existing_monthly_payment * 12, DEFAULTS["dscr_green"])
    amount = round(borrowing_capacity(pmt, rate, int(round(years * 12))), -4)
    return amount if amount >= 10_000 else None


def step_financials() -> None:
    ss = st.session_state
    category = ss.category
    company = company_from_state()
    questions = [q for q in get_questions(category) if q.get("collect") != "derive"]
    known = {"產業": company.industry, "公司型態": company.company_type, "員工數": company.employees,
             "年營收區間": company.revenue_band, "營運年數": company.years_operating}
    persona_id = match_persona(ss.profile, category, ss.literacy)
    with st.spinner("正在整理需要的財務數據…"):
        picks, ss.llm_sources["questions"] = llm.select_questions(
            category, known, ss.literacy, ss.llm_memo, persona_id, demo_on())
    picked_text = {p["id"]: p["text"] for p in picks}  # AI 只改寫題目用語，不得省略必填題

    st.subheader(f"{CATEGORY_INFO[category][0]} {category}：財務數據")
    st.caption("標 * 為必填；不知道答案的必填題，可勾「不確定／暫時無法提供」。補充財務數據為選填，有資料再填。")

    v = current_values(category, questions)
    missing: List[str] = []
    q_values: Dict[str, Any] = {}
    q_unsure: Dict[str, bool] = {}
    x_values: Dict[str, Any] = {}
    x_unsure: Dict[str, bool] = {}

    def ask_q(q: Dict[str, Any]) -> None:
        if not_applicable(q, v):
            return
        q = dict(q, text=picked_text.get(q["id"], q["text"]))
        val, uns = field_input(q, f"q_{q['id']}", ss.answers.get(q["id"]), "q:" + q["id"] in ss.unsure)
        q_values[q["id"]], q_unsure["q:" + q["id"]] = val, uns
        if q["required"] and val is None and not uns:
            missing.append(q["text"])
        st.markdown("<div class='q-gap'></div>", unsafe_allow_html=True)

    def ask_x(f: Dict[str, Any]) -> None:
        f = ask_field(f)
        val, uns = field_input(f, f"x_{f['id']}", ss.extra.get(f["id"]), f["id"] in ss.unsure)
        x_values[f["id"]], x_unsure[f["id"]] = val, uns
        if f["required"] and val is None and not uns:
            missing.append(f["text"])
        st.markdown("<div class='q-gap'></div>", unsafe_allow_html=True)

    asks = spec.step_fields(category, "ask", v)
    triggers = {"financing_option"}  # 會決定其他題目要不要出現的選填題，放在必要區塊
    req_asks = [f for f in asks if f["requirement"] == spec.REQUIRED or f["id"] in triggers]
    opt_asks = [f for f in asks if f["requirement"] == spec.OPTIONAL and f["id"] not in triggers]

    # Section A：必要財務數據
    ui.section("必要財務數據")
    with st.container(border=True):
        prof = profile_section(missing)
    with st.container(border=True):
        st.markdown(f"**{category}的規劃**")
        loan_mode = None
        if category == "貸款":
            loan_mode = st.radio("您想了解什麼？　*", spec.LOAN_MODES, horizontal=True,
                                 key=bind("x_loan_mode", ss.extra.get("loan_mode", spec.LOAN_MODES[0])))
        if category == "長短期融資":
            st.caption("借款金額由下面三種用途加總，不用另外填。")
        for f in [f for f in req_asks if f["id"] in ("capex", "permanent_wc", "temporary_wc")]:
            ask_x(f)
        if category == "長短期融資":
            parts = [x_values.get(k) for k in ("capex", "permanent_wc", "temporary_wc")]
            if all(x is not None for x in parts):
                total = sum(parts)
                st.info(f"這次的資金需求合計 {fmt_money(total)}。")
                if total <= 0:
                    missing.append("三種用途至少要有一項大於 0")
        for q in questions:
            if q["required"] and not (q["id"] == "amount" and loan_mode == spec.LOAN_MODES[1]):
                ask_q(q)
        if loan_mode == spec.LOAN_MODES[1]:
            st.caption("系統會依您的現金流與既有還款，反推可負擔的借款金額（目標償債覆蓋率 1.25 倍，示意情境）。")
        for f in req_asks:
            if f["id"] not in ("capex", "permanent_wc", "temporary_wc"):
                ask_x(f)

    # Section B：補充財務數據（預設收合）
    opt_qs = [q for q in questions if not q["required"]]
    n_opt = len(opt_qs) + len(opt_asks)
    if n_opt:
        with st.expander(f"補充財務數據（選填，共 {n_opt} 題）"):
            st.caption("有資料再填，沒填不影響產生報告。題目說明會寫出沒填時系統怎麼處理。")
            for q in opt_qs:
                ask_q(q)
            for f in opt_asks:
                ask_x(f)

    st.text_area("還有什麼想補充的？（選填）", key=bind("free_text", ss.free_text),
                 placeholder="例如：客戶已下單、旺季在下半年")

    def save() -> None:
        apply_profile(prof)
        ss.answers = {k: val for k, val in q_values.items() if val is not None}
        for k, uns in {**q_unsure, **x_unsure}.items():
            (ss.unsure.add if uns else ss.unsure.discard)(k)
        ss.extra = {**ss.extra, **x_values}
        if loan_mode is not None:
            ss.extra["loan_mode"] = loan_mode
        ss.free_text = wval("free_text", "")
        ss.derived = {}
        if category == "長短期融資":
            parts = [ss.extra.get(k) or 0 for k in ("capex", "permanent_wc", "temporary_wc")]
            ss.answers["amount"] = sum(parts)
            ss.derived["amount"] = ("user", "長期資本支出＋常態周轉金＋暫時周轉金加總")
        if loan_mode == spec.LOAN_MODES[1]:
            ss.answers.pop("amount", None)

    if missing:
        st.warning("還有必填資料沒填：" + "、".join(f"「{t}」" for t in missing))
    b1, b2, _ = st.columns([1, 1.6, 3.6])
    if b1.button("← 上一步"):
        save()
        clear_widgets()
        go(2)
    if b2.button("產生分析報告 →", type="primary", disabled=bool(missing)):
        save()
        if loan_mode == spec.LOAN_MODES[1]:
            amount = derive_loan_capacity(ss.answers)
            if amount is None:
                st.error("依目前的現金流與既有還款，算不出可負擔的新增借款。請改選「已有預計借款金額」，或預約顧問討論。")
                return
            ss.answers["amount"] = amount
            ss.derived["amount"] = ("default", "依償債能力反推（目標 DSCR 1.25 倍，示意情境）")
        clear_widgets()
        go(4)


# ---------------------------------------------------------------------------
# Step 4｜分析引擎
# ---------------------------------------------------------------------------
def build_assumptions() -> Assumptions:
    """使用者填的值標為 user；系統推算的（例如依償債能力反推的借款金額）依推算方式標示。"""
    ss = st.session_state
    items = {}
    for k, v in ss.answers.items():
        source, how = ss.derived.get(k, ("user", None))
        items[k] = AssumptionItem(value=v, source=source, evidence=how)
    return Assumptions(category=ss.category, items=items, free_text=ss.free_text)


def compare_options() -> Dict[str, Any]:
    """長短期融資：使用者填了長短期利率或長期期限時，改用使用者的數字比較。"""
    x = st.session_state.extra
    out: Dict[str, Any] = {}
    if x.get("short_term_rate") is not None:
        out["short_rate"] = x["short_term_rate"]
    if x.get("long_term_rate") is not None:
        out["long_rate"] = x["long_term_rate"]
    if x.get("long_term_months"):
        out["long_years"] = x["long_term_months"] / 12
    return out


def step4() -> None:
    ss = st.session_state
    st.subheader("正在為您分析")
    demo = demo_on()
    try:
        with st.status("分析中…", expanded=True) as status:
            st.write("① 整理假設中…")
            company = company_from_state()
            industry = industry_ref(company.industry)
            assumptions = build_assumptions()
            effective = {k: v.value for k, v in
                         complete_assumptions(ss.category, company, industry, assumptions).items.items()}
            persona_id = match_persona(ss.profile, ss.category, ss.literacy, effective, ss.free_text)
            sources: Dict[str, str] = {"questions": ss.llm_sources.get("questions", "skip")}
            if ss.free_text.strip():
                st.write("　解讀您的補充說明…")
                current = complete_assumptions(ss.category, company, industry, assumptions)
                current_values = {k: v.value for k, v in current.items.items()}
                extracted, sources["extract"] = llm.extract_assumptions(
                    ss.category, ss.free_text, current_values, ss.llm_memo, persona_id, demo)
                for item in extracted:
                    if item["field"] not in ss.answers:  # 使用者明確輸入的值優先
                        assumptions.items[item["field"]] = AssumptionItem(
                            value=item["value"], source="llm", evidence=item["evidence_quote"])
            else:
                time.sleep(0.4)
            st.write("② 計算現金流與報酬…")
            result = analyze(ss.category, company, industry, assumptions,
                             compare_options() if ss.category == "長短期融資" else None)
            time.sleep(0.4)
            st.write("③ 壓力測試：樂觀／基準／悲觀三情境…")
            ai_warnings, sources["sanity"] = llm.sanity_check(result, ss.llm_memo, persona_id, demo)
            result["warnings"] = result["warnings"] + ai_warnings
            st.write("④ 撰寫建議…")
            report, sources["report"] = llm.write_report(result, ss.literacy, products_map(), ss.llm_memo,
                                                         persona_id, demo)
            status.update(label="分析完成", state="complete")
        ss.result, ss.report, ss.streamed = result, report, False
        ss.persona_id, ss.bookings, ss.action = persona_id, {}, None
        ss.analysis_no = ss.get("analysis_no", 0) + 1  # 新的分析：互動試算的拉桿回到原本規劃
        ss.llm_sources = sources
        go(5)
    except Exception as exc:  # 計算失敗時不讓畫面壞掉
        st.error(f"分析時發生問題，請檢查輸入的數字是否合理。（{exc}）")
        if st.button("← 回上一步修改"):
            go(3)


# ---------------------------------------------------------------------------
# Step 5｜建議報告
# ---------------------------------------------------------------------------
def fmt_assumption(qid: str, value: Any) -> str:
    q = QTYPES.get(qid, {})
    t = q.get("type")
    if t == "money":
        return fmt_money(value)
    if t == "percent":
        return fmt_pct(value)
    if t == "select":
        return str(value)
    return f"{value:g} {q.get('unit', '')}" if isinstance(value, (int, float)) else str(value)


def whatif_panel(result: Dict[str, Any]) -> None:
    """左邊「如果情況變了」（外部風險）、右邊「您可以怎麼做」（可控對策），用既有引擎即時重算。"""
    ss = st.session_state
    kind = result["kind"]
    base = whatif.to_params(kind, result["params"])
    ver = f"{ss.get('analysis_no', 0)}_{ss.get('wi_reset', 0)}"
    k = lambda name: f"wi_{name}_{ver}"  # noqa: E731
    pct = dict(min_value=-30, max_value=30, value=0, step=5, format="%d%%")
    risk: Dict[str, Any] = {}
    levers: Dict[str, Any] = {}
    with st.container(border=True, key="whatif_panel"):
        left, right = st.columns(2)
        with left:
            st.markdown("**如果情況變了**")
            st.caption("外部變化，您比較難控制。")
            label = {"investment": "新增營收比預期", "hiring": "每位新人帶來的營收比預期",
                     "financing": "公司營收比預期"}[kind]
            risk["revenue"] = st.slider(f"{label}（%）", key=k("revenue"), **pct) / 100
            risk["margin"] = st.slider("毛利率比預期（%）", key=k("margin"), **pct) / 100
            if kind == "investment":
                risk["fixed"] = st.slider("新增固定開銷比預期（%）", key=k("fixed"), **pct) / 100
            if kind in ("investment", "hiring"):
                risk["delay"] = st.slider("營收晚幾個月才開始（月）", 0, 12, 0, key=k("delay"))
        with right:
            st.markdown("**您可以怎麼做**")
            st.caption("您可以自己決定的規劃。")
            if kind == "investment":
                levers["scale"] = st.slider("投資規模（%）", -50, 30, 0, step=5, format="%d%%", key=k("scale"),
                                            help="營收與固定開銷同比例調整，例如分階段投資。") / 100
                cap_wan = int(round(base.capex * (1 + levers["scale"]) / 10_000))
                loan_wan = st.slider("借款金額（萬元）", 0, max(cap_wan, 1), min(int(round(base.loan_amount / 10_000)), cap_wan),
                                     key=k("loan_amount"), help="其餘由自有資金支應。")
                levers["loan_amount"] = loan_wan * 10_000
                if levers["loan_amount"] > 0:
                    levers["loan_years"] = st.slider("貸款年限（年）", 1, 20, int(min(max(round(base.loan_years), 1), 20)),
                                                     key=k("loan_years"))
            elif kind == "hiring":
                levers["headcount"] = st.slider("增聘人數（人）", 1, max(10, base.headcount * 3), int(base.headcount),
                                                key=k("headcount"))
                levers["monthly_salary"] = st.slider("每位月薪（元）", 27_470, int(max(150_000, base.monthly_salary * 2)),
                                                     int(base.monthly_salary), step=1_000, key=k("salary"))
            else:
                amt_wan = int(round(base.amount / 10_000))
                levers["amount"] = st.slider("借款金額（萬元）", 1, max(amt_wan * 2, 100), amt_wan, key=k("amount")) * 10_000
                levers["years"] = st.slider("還款年限（年）", 1, 20, int(min(max(round(base.years), 1), 20)), key=k("years"))
            if kind == "financing" or levers.get("loan_amount", 0) > 0:
                risk["rate_add"] = st.slider("如果利率上升（碼，1 碼＝0.25%）", 0, 8, 0, key=k("rate")) * 0.0025

        before = whatif.evaluate(kind, whatif.apply(kind, base, {}, {}))
        after = whatif.evaluate(kind, whatif.apply(kind, base, risk, levers))
        rows = [(m, before["metrics"].get(m), after["metrics"].get(m), before["lights"][m], after["lights"][m])
                for m in result["main_metrics"]]
        rows += [(m, before["extra"].get(m), after["extra"].get(m), None, None)
                 for m in ("monthly_payment", "total_interest", "min_cash")
                 if m not in result["main_metrics"] and (m in before["extra"] or m in after["extra"])]
        cell = lambda m, v, light: ui.esc(ui.fmt_metric(m, v) if v is not None else "—") + (  # noqa: E731
            f" {ui.light_badge(light)}" if light else "")
        body = "".join(f"<tr><td>{ui.esc(ui.metric_name(m))}</td><td>{cell(m, b, lb)}</td><td><b>{cell(m, a, la)}</b></td></tr>"
                       for m, b, a, lb, la in rows)
        st.markdown(f"<div style='overflow-x:auto'><table style='width:100%;border-collapse:collapse'>"
                    f"<tr><th style='text-align:left'>指標</th><th style='text-align:left'>原本規劃</th>"
                    f"<th style='text-align:left'>調整後</th></tr>{body}</table></div>", unsafe_allow_html=True)
        st.markdown(f"整體評估：{ui.light_badge(before['overall'])} → {ui.light_badge(after['overall'])}",
                    unsafe_allow_html=True)

        goal = {"investment": "這筆投資仍然划算、也還得起", "hiring": "增聘後每月仍可打平、現金不見底",
                "financing": "仍然還得起、現金不見底"}[kind]
        lines = []
        for name, m in whatif.safety_margins(kind, base, risk, levers).items():
            what = "營收再比目前設定少" if name == "revenue" else "利率再上升"
            amount = f"{m['value']:.0%}" if name == "revenue" else f"{m['value'] / 0.0025:.1f} 碼（{m['value']:.2%}）"
            if m["status"] == "fail_now":
                lines.append(f"在目前的設定下，已經無法做到「{goal}」。")
                break
            lines.append(f"{what} {amount} 以內，{goal}" + ("（再壞也撐得住）。" if m["status"] == "always" else "。"))
        st.markdown("**安全邊際**\n\n" + "\n".join(f"- {x}" for x in lines))
        tips = whatif.suggestions(kind, base, risk, levers)
        if tips:
            st.markdown("**可以怎麼調整**\n\n" + "\n".join(f"- {x}" for x in tips))
        else:
            st.markdown("**可以怎麼調整**\n\n- 在這個情境下，目前的規劃沒有明顯問題。")
        if st.button("↺ 回到原本規劃", key=k("reset")):
            ss.wi_reset = ss.get("wi_reset", 0) + 1
            st.rerun()
        st.caption("數字由計算引擎用同一套公式重算；營收變動同時套用在新增營收與現有營收（與三情境相同）。"
                   "利率為示意值，實際條件以華南銀行審核結果為準。")


def acquisition_panel(result: Dict[str, Any]) -> None:
    """現金購買／貸款購買／租賃的稅前折現總成本與現金水位比較。"""
    ss = st.session_state
    x, p, c = ss.extra, result["params"], result["company"]
    price = float(p["capex"])
    notes: List[str] = []
    chosen = x.get("financing_option") or ["現金購買", "貸款購買"]
    keys = [{"現金購買": "cash", "貸款購買": "loan", "租賃": "lease"}[o] for o in chosen]
    maint = x.get("maintenance_cost")
    if maint is None:
        maint = price * 0.05
        notes.append("沒有填年維護費，以設備價格 5% 估計。")
    salvage = x.get("salvage_value")
    if salvage is None:
        salvage = 0.0
        notes.append("沒有填期末殘值，以 0 計算。")
    loan = float(p.get("loan_amount") or 0)
    if "loan" in keys and loan <= 0:
        loan = round(price * 0.8, -4)
        notes.append("您沒有規劃借款；貸款購買以借設備價格 8 成試算。")
    lease = None
    if "lease" in keys:
        need = {"monthly_lease_payment": "每月租金", "lease_term_months": "租期", "lease_deposit": "押金",
                "lease_maintenance_cost": "租期中自行負擔的維護費"}
        lack = [t for k, t in need.items() if x.get(k) is None]
        if lack:
            keys.remove("lease")
            notes.append("租賃資料不足（缺" + "、".join(lack) + "），暫不比較租賃。")
        else:
            lease = {"monthly": x["monthly_lease_payment"], "months": x["lease_term_months"], "deposit": x["lease_deposit"],
                     "refund": x.get("lease_deposit_refund"), "buyout": x.get("lease_buyout_price"),
                     "maintenance_annual": x["lease_maintenance_cost"], "end": x.get("lease_end_strategy")}
    if not keys:
        st.caption("資料不足，暫時無法比較取得方式。")
        return
    ocf = existing_operating_cash_flow(c["annual_revenue"], result["industry"]["net_margin"])
    safety = x.get("minimum_cash_buffer") or 3 * c["monthly_fixed_cost"]
    out = acquisition_comparison(
        price, float(p["life_years"]), DEFAULTS["discount_rate"], fees=float(x.get("acquisition_fees") or 0),
        maintenance_annual=float(maint), salvage=float(salvage), loan_amount=loan, loan_rate=float(p["loan_rate"]),
        loan_years=float(p["loan_years"]), lease=lease, start_cash=float(c["cash"]),
        monthly_base_flow=ocf / 12 - (c.get("loan_monthly_payment") or 0 if c.get("has_loan") else 0),
        safety_level=float(safety), options=keys)
    opts = out["options"]
    wan = lambda v: "—" if v is None else (f"{v / 10_000:,.1f} 萬" if abs(v) >= 10_000 else f"{v:,.0f} 元")  # noqa: E731
    rows = [
        ("初期支出", [wan(o["upfront"]) for o in opts]),
        ("每月付款", [wan(o["monthly_payment"]) for o in opts]),
        ("設備所有權", [o["ownership"] for o in opts]),
        ("折現後總成本", [wan(o["pv_cost"]) if o["complete"] else "無法完整比較" for o in opts]),
        ("未來最低現金水位", [wan(o["min_cash"]) for o in opts]),
        ("是否低於安全水位", ["⚠️ 是" if o["below_safety"] else "否" for o in opts]),
        ("適用情境", [o["suits"] for o in opts]),
    ]
    head = "".join(f"<th style='text-align:left'>{ui.esc(o['label'])}"
                   + (" ✅ 建議" if o["key"] == out["recommend"] else "") + "</th>" for o in opts)
    body = "".join(f"<tr><td>{ui.esc(n)}</td>" + "".join(f"<td>{ui.esc(v)}</td>" for v in vals) + "</tr>"
                   for n, vals in rows)
    st.markdown(f"<div class='card' style='overflow-x:auto'><div class='muted' style='margin-bottom:8px'>"
                f"設備使用期間 {out['months'] // 12} 年｜折現率 {DEFAULTS['discount_rate']:.0%}｜稅前折現總成本｜"
                f"安全水位 {fmt_money(out['safety_level'])}</div>"
                f"<table style='width:100%;border-collapse:collapse'><tr><th style='text-align:left'>項目</th>{head}</tr>"
                f"{body}</table><div style='margin-top:10px'><b>{ui.esc(out['advice'])}</b></div></div>",
                unsafe_allow_html=True)
    for n in notes + [x for o in opts for x in o["notes"]]:
        st.caption("・" + n)
    st.caption("比較只計設備相關現金支出（不含新增營收，三種方案相同）；不含稅務與會計差異。最低現金水位以目前營運現金流估算。")


def advanced_section(result: Dict[str, Any]) -> None:
    """Section B／C：初步報告後，詢問是否補充 L3 進階財務資料。"""
    ss = st.session_state
    category = result["category"]
    v = {"category": category, "industry": result["company"]["industry"], **ss.answers, **ss.extra}
    fields = spec.step_fields(category, "l3", v)
    if not fields:
        return
    ui.section("進階財務分析")
    if ss.advanced == "no":
        st.caption("已保留目前的分析結果，您仍可下載報告、試算貸款或預約顧問。")
        if st.button("我改變主意，想取得更深入的分析", key="adv_reopen"):
            ss.advanced = "yes"
            st.rerun()
        return
    if ss.advanced != "yes":
        n_req = sum(f["requirement"] == spec.REQUIRED for f in fields)
        need = f"補充 {len(fields)} 項財務報表資料" + (f"（其中 {n_req} 項是進階分析的必要資料）" if n_req else "")
        with st.container(key="locked_zone"):
            with st.container(key="locked_content"):
                health_placeholder(category_metrics(fields), UPCOMING.get(category, []))
            with st.container(key="unlock_overlay"):
                st.markdown("<div class='unlock-title'>🔒 想取得更深入的財務建議嗎？</div>"
                            "<div class='unlock-sub'>若您願意補充更完整的企業財務資訊，我們將能進一步了解公司的財務結構、"
                            f"資金需求及償債能力，提供更詳細的財務分析。只要{need}，可上傳財報自動帶入。</div>",
                            unsafe_allow_html=True)
                if st.button("🔓 是，我想取得更深入的分析", type="primary", key="adv_yes", use_container_width=True):
                    ss.advanced = "yes"
                    st.rerun()
                if st.button("暫時不需要，保留目前的分析結果", key="adv_no", use_container_width=True):
                    ss.advanced = "no"
                    st.rerun()
        return
    with st.container(border=True, key="advanced_panel"):
        st.markdown("#### 進階財務資料")
        st.caption("可以上傳財務報表自動帶入，或直接手動輸入。這些資料只用於本次進階分析。")
        tab_up, tab_manual = st.tabs(["上傳財務報表", "手動輸入"])
        with tab_up:
            financials_panel()
        with tab_manual:
            l3_manual(fields)
        if st.button("收起進階分析", key="adv_close"):
            ss.advanced = None
            st.rerun()
    health_section(result, category_metrics(fields))


# 依 Excel 工作表 6 各指標的適用項目：需要 L3 資料、但計算尚在開發中的進階分析
UPCOMING = {
    "擴廠或新增產線": ["營運資金缺口（現金轉換週期）"],
    "長短期融資": ["營運資金缺口（現金轉換週期）", "長短期資金配置建議"],
    "貸款": ["多年度財報趨勢分析"],
}


def category_metrics(fields: List[Dict[str, Any]]) -> List[str]:
    """這個諮詢項目的進階欄位算得出的健康度指標。"""
    return applicable_metrics(f["id"] for f in fields)


def l3_manual(fields: List[Dict[str, Any]]) -> None:
    ss = st.session_state
    req = [f for f in fields if f["requirement"] == spec.REQUIRED]
    st.caption(f"標 * 的 {len(req)} 項是進階分析需要的資料（不是使用平台的必填）；其他為選填。")
    with st.form("l3_form", border=False):
        cols = st.columns(2)
        vals: Dict[str, Any] = {}
        inputs = [f for f in fields if f.get("type") in ("money",)]
        for i, f in enumerate(sorted(inputs, key=lambda f: f["requirement"] != spec.REQUIRED)):
            with cols[i % 2]:
                label = f.get("q") or f["label"]
                vals[f["id"]] = st.number_input(
                    label + ("　*" if f["requirement"] == spec.REQUIRED else "　（選填）"), value=ss.l3.get(f["id"]),
                    min_value=None if f.get("allow_negative") else 0, step=10_000, format="%d", placeholder="元",
                    key=f"l3_{f['id']}")
        later = [f for f in fields if f.get("type") in ("loans", "note")]
        for f in later:
            st.caption(f"・{f['label']}：{spec.FIELDS[f['id']].get('note') or '請上傳財報或預約顧問提供（輸入介面開發中）'}")
        saved = st.form_submit_button("儲存進階資料", type="primary")
    if saved:
        ss.l3 = {**ss.l3, **{k: v for k, v in vals.items() if v is not None}}
        st.success(f"已儲存 {sum(v is not None for v in vals.values())} 項進階資料。")


def health_placeholder(metrics: List[str], upcoming: List[str]) -> None:
    """解鎖前的示意畫面：只放這個諮詢項目算得出的指標，且只有假的版面、沒有真實數字（避免從網頁原始碼看到）。"""
    cards = "".join(
        f"<div class='card'><div class='muted'>{ui.esc(HEALTH_LABELS[m][0])}</div>"
        f"<div style='font-size:1.4rem;font-weight:700'>0.00 倍</div><div class='small'>{ui.esc(HEALTH_LABELS[m][1])}</div></div>"
        for m in metrics)
    more = "".join(f"<div class='card' style='margin-top:10px'><b>{ui.esc(x)}</b>"
                   "<div class='muted'>依您補充的財務報表資料分析。</div></div>" for x in upcoming)
    st.markdown(f"<div class='section-title'>企業財務健康度</div><div class='kpis'>{cards}</div>{more}",
                unsafe_allow_html=True)


def health_section(result: Dict[str, Any], metrics: List[str]) -> None:
    """企業財務健康度：只顯示這個諮詢項目算得出的指標；缺資料的指標標示原因，不當成 0。"""
    ss = st.session_state
    c = result["company"]
    if not ss.l3:
        st.caption("提供進階資料後，這裡會顯示企業財務健康度（利息保障倍數、流動比率、負債比等）。")
        return
    ds = (c.get("loan_monthly_payment") or 0) * 12 if c.get("has_loan") else 0.0
    health = financial_health(ss.l3, ds)
    ui.section("企業財務健康度")
    cards = []
    for mid in metrics:
        m = health[mid]
        name, formula, unit = HEALTH_LABELS[mid]
        if m["value"] is None:
            value, light = ("不適用" if m["status"] == "na" else "資料不足"), "neutral"
        else:
            value = f"{m['value']:.0%}" if unit == "%" else f"{m['value']:.2f} 倍"
            light = health_light(mid, m["value"])
        cards.append(f"<div class='card'><div class='muted'>{ui.esc(name)}</div>"
                     f"<div style='font-size:1.4rem;font-weight:700'>{ui.esc(value)} {ui.light_badge(light) if m['value'] is not None else ''}</div>"
                     f"<div class='small'>{ui.esc(formula)}</div>"
                     + (f"<div class='small'>{ui.esc(m['note'])}</div>" if m["note"] else "") + "</div>")
    st.markdown(f"<div class='kpis'>{''.join(cards)}</div>", unsafe_allow_html=True)
    st.caption("燈號為一般參考水準，不代表銀行授信標準。")
    upcoming = UPCOMING.get(result["category"], [])
    if upcoming:
        st.info(f"🚧 進階報告開發中：{'、'.join(upcoming)}，將於後續版本提供。")
    if ss.get("fs_changed"):
        if st.button("用新的財報數字重新分析", type="primary", key="adv_rerun"):
            ss.fs_changed = False
            clear_widgets()
            go(4)


def capacity_panel(result: Dict[str, Any]) -> None:
    """企業借款負擔能力評估：拉桿調整可供償債現金流、既有本息、目標 DSCR 與利率，反推可負擔月付額與各期限參考本金。"""
    c, p = result["company"], result["params"]
    cfads0 = existing_operating_cash_flow(c["annual_revenue"], result["industry"]["net_margin"])
    ds0 = (c.get("loan_monthly_payment") or 0) * 12 if c.get("has_loan") else 0.0
    rate0 = float(p.get("rate") or DEFAULTS["rate_long"])
    to_wan = lambda x: int(round(max(x, 0) / 10_000))  # noqa: E731
    cf_max = max(100, to_wan(cfads0) * 3)
    ds_max = max(50, to_wan(ds0) * 3, to_wan(cfads0))
    with st.container(border=True, key="capacity_panel"):
        st.markdown("#### 企業借款負擔能力評估")
        st.caption("互動試算示意｜本息平均攤還")
        cf = st.slider("年度可供償債現金流（萬元）", 0, cf_max, min(to_wan(cfads0), cf_max), step=1 if cf_max <= 500 else 10,
                       help="預設以「年營收 × 產業淨利率」估算，可依實際狀況調整。", key="cap_cf")
        ds = st.slider("既有年度本息支出（萬元）", 0, ds_max, min(to_wan(ds0), ds_max), step=1 if ds_max <= 500 else 10,
                       help="預設為目前每月還款 × 12。", key="cap_ds")
        target = st.slider("目標 DSCR（倍）", 1.0, 3.0, float(DEFAULTS["dscr_green"]), step=0.05, format="%.2f",
                           help="可供償債現金流至少要是本息支出的幾倍。此為示意情境，不代表銀行授信標準。", key="cap_dscr")
        rate = st.slider("新增貸款年利率（%）", 1.0, 8.0, float(round(min(max(rate0 * 100, 1.0), 8.0), 2)), step=0.05,
                         format="%.2f", key="cap_rate") / 100
        out = capacity_assessment(cf * 10_000, ds * 10_000, target, rate)
        st.markdown("<hr style='margin:6px 0 10px'>", unsafe_allow_html=True)
        st.markdown(f"<div class='cap-sub'>可負擔新增月付額</div>"
                    f"<div class='cap-big'>NT$ {out['monthly_payment']:,.0f}</div>", unsafe_allow_html=True)
        st.markdown("**不同期限下的參考借款本金**")
        top = max([r["theory"] for r in out["rows"]] + [1.0])
        bars = "".join(
            f"<div class='cap-row'><div class='cap-head'><span>{r['months'] // 12} 年期</span>"
            f"<b>{r['theory'] / 10_000:,.1f} 萬元</b></div>"
            f"<div class='cap-track'><div class='cap-fill' style='width:{r['theory'] / top * 100:.1f}%'></div></div>"
            f"<div class='small'>壓力情境（現金流 −20%、利率 +1%）：{r['stress'] / 10_000:,.1f} 萬元</div></div>"
            for r in out["rows"])
        st.markdown(bars, unsafe_allow_html=True)
        if out["monthly_payment"] <= 0:
            st.warning("依目前設定，可供償債現金流扣掉既有本息後沒有餘裕，暫時不建議新增借款。")
        st.caption("以上為依償債能力反推的理論本金，仍須檢查逐月現金水位、既有債務到期壓力及營收下行情境，"
                   "不代表銀行核貸額度。")


def step5() -> None:
    ss = st.session_state
    result, report = ss.result, ss.report
    if not result:
        go(0)
    products = products_map()
    lit = ss.literacy
    company = result["company"]
    title = company.get("name") or "您的公司"
    st.markdown(f"<div class='muted'>{ui.esc(title)}｜{ui.esc(result['category'])}｜{ui.esc(company['industry'])}</div>",
                unsafe_allow_html=True)

    # 1. 一句話結論（第一次顯示時逐字呈現）
    light = report["overall_light"]
    if not ss.streamed:
        ui.type_out(st.empty(), lambda parts, cur: ui.headline_html(parts[0], light, cur), [report["headline"]])
    else:
        ui.headline_card(report["headline"], light)

    # 2. 關鍵指標
    ui.section("關鍵指標")
    explain = {e["metric_id"]: e["plain_text"] for e in report["metric_explanations"]}
    cols = st.columns(len(result["main_metrics"]))
    for col, mid in zip(cols, result["main_metrics"]):
        with col:
            ui.metric_card(mid, result["base"]["metrics"].get(mid), result["metric_lights"][mid], explain.get(mid, ""))
    if lit == "熟悉":
        with st.expander("📐 查看計算公式"):
            for mid in result["main_metrics"]:
                st.markdown(f"- **{mid.upper()}**：{FORMULAS.get(mid, '')}")
            st.caption(disclaimers.ASSUMPTION_NOTICE)

    # 融資：長短期比較
    cmp = result.get("comparison")
    if cmp:
        ui.section("短期週轉 vs. 長期貸款")
        rows = [("每月還款", fmt_money(cmp["short"]["monthly_payment"]), fmt_money(cmp["long"]["monthly_payment"])),
                ("總利息", fmt_money(cmp["short"]["total_interest"]), fmt_money(cmp["long"]["total_interest"])),
                ("DSCR（最低年度）", fmt_ratio(cmp["short"]["dscr"]), fmt_ratio(cmp["long"]["dscr"])),
                ("24 個月最低現金", fmt_money(cmp["short"]["min_cash"]), fmt_money(cmp["long"]["min_cash"]))]
        rec_s = " ✅ 建議" if cmp["recommend"] == "short" else ""
        rec_l = " ✅ 建議" if cmp["recommend"] == "long" else ""
        body = "".join(f"<tr><td>{a}</td><td>{b}</td><td>{c}</td></tr>" for a, b, c in rows)
        st.markdown(
            f"<div class='card' style='overflow-x:auto'><table style='width:100%;border-collapse:collapse'>"
            f"<tr><th style='text-align:left'>項目</th><th style='text-align:left'>短期週轉（1 年，{fmt_pct(cmp['short']['rate'])}）{rec_s}</th>"
            f"<th style='text-align:left'>長期貸款（{cmp['long']['years']:.0f} 年，{fmt_pct(cmp['long']['rate'])}）{rec_l}</th></tr>"
            f"{body}</table><div class='muted' style='margin-top:10px'>{ui.esc(cmp['reason'])}</div></div>",
            unsafe_allow_html=True)

    # 3. 三情境比較
    ui.section("三情境比較")
    smetrics = ui.scenario_metrics(result)
    for col, mid in zip(st.columns(len(smetrics)), smetrics):
        with col:
            st.plotly_chart(ui.scenario_chart(result, mid), use_container_width=True, config=ui.CHART_CONFIG)
    notes = report["scenario_notes"]
    cols = st.columns(3)
    for col, s in zip(cols, ("optimistic", "base", "pessimistic")):
        col.markdown(f"<div class='scn'><b><span class='sw' style='background:{ui.SCENARIO_COLORS[s]}'></span>"
                     f"{ui.SCENARIO_LABELS[s]}</b>{ui.esc(notes[s])}</div>", unsafe_allow_html=True)

    # 4. 現金水位
    ui.section("未來 24 個月現金水位")
    st.plotly_chart(ui.cash_chart(result), use_container_width=True, config=ui.CHART_CONFIG)
    cash, pcash = result["base"]["cash"], result["scenarios"]["pessimistic"]["cash"]
    msg = (f"基準情境最低現金約 {fmt_money(cash['min_cash'])}（第 {cash['min_month']} 個月），"
           f"悲觀情境約 {fmt_money(pcash['min_cash'])}（第 {pcash['min_month']} 個月）；安全水位 {fmt_money(cash['safety_level'])}。")
    st.caption(("⚠️ " if pcash["first_below_month"] is not None else "") + msg)

    # 強化版：授權後才有的歷史存款走勢
    if ss.authorized and ss.account_id:
        acc = load_accounts()[ss.account_id]
        ui.section("近 12 個月存款餘額（授權帳戶資料）")
        st.plotly_chart(ui.balance_chart(acc["balance_12m"], result["base"]["cash"]["safety_level"]),
                        use_container_width=True, config=ui.CHART_CONFIG)
        bal = acc["balance_12m"]
        st.caption(f"過去 12 個月存款介於 {fmt_money(min(bal))} 到 {fmt_money(max(bal))}。{disclaimers.MOCK_DATA_NOTICE}")

    # 5. 敏感度
    sens = result["sensitivity"]
    if sens["rows"]:
        ui.section("哪個假設影響最大？")
        st.plotly_chart(ui.tornado_chart(result), use_container_width=True, config=ui.CHART_CONFIG)
        zero = [r["variable"] for r in sens["rows"] if r["impact"] == 0]
        if zero:
            st.caption(f"「{'、'.join(zero)}」不影響{ui.esc(ui.metric_name(sens['target']))}，因此沒有長條。")

    # 5-1. 互動試算：如果情況變了 × 您可以怎麼做（原「貸款試算」併入）
    ui.section("如果……會怎樣？動手試試看")
    whatif_panel(result)

    # 6. 風險與可信度
    ui.section("主要風險與資料可信度")
    c1, c2 = st.columns([1, 1.6])
    cred = result["credibility"]
    with c1:
        notes_html = "".join(f"<li>{ui.esc(n)}</li>" for n in cred["notes"])
        st.markdown(f"<div class='card'><div class='cred'><div class='score'>{cred['score']}</div>"
                    f"<div><b>資料可信度：{cred['level']}</b><div class='lv'>滿分 100</div></div></div>"
                    f"<ul class='muted' style='margin:12px 0 0 0;padding-left:18px'>{notes_html}</ul></div>",
                    unsafe_allow_html=True)
    with c2:
        if result["warnings"]:
            for w in result["warnings"]:
                tag = {"high": "高", "medium": "中", "low": "低"}[w["severity"]]
                ai = "<span class='ai-tag'>AI 檢查</span>" if w.get("by") == "ai" else ""
                st.markdown(f"<div class='warn {w['severity']}'><div class='t'>⚠️ {ui.esc(w['title'])}"
                            f"<span class='small'>（風險：{tag}）</span>{ai}</div>"
                            f"<div class='muted'>{ui.esc(w['explanation'])}</div></div>", unsafe_allow_html=True)
        else:
            st.markdown("<div class='warn low'><div class='t'>✅ 沒有發現明顯的風險警示</div></div>",
                        unsafe_allow_html=True)

    with st.expander("查看本次使用的假設與來源"):
        src_label = {"user": "您輸入", "default": "系統預設", "llm": "AI 推斷"}
        rows_html = "".join(
            f"<tr><td>{ui.esc(a['label'])}</td><td>{ui.esc(fmt_assumption(k, a['value']))}</td>"
            f"<td><span class='src {a['source']}'>"
            f"{'系統假設（您勾選不確定）' if 'q:' + k in ss.unsure and a['source'] == 'default' else src_label[a['source']]}</span>"
            + (f"<div class='small'>依據：「{ui.esc(a['evidence'])}」</div>" if a.get("evidence") else "")
            + "</td></tr>"
            for k, a in result["assumptions"].items())
        st.markdown(f"<div style='overflow-x:auto'><table style='width:100%'><tr><th style='text-align:left'>項目</th>"
                    f"<th style='text-align:left'>數值</th><th style='text-align:left'>來源</th></tr>{rows_html}</table></div>",
                    unsafe_allow_html=True)
        gaps = [spec.label(f) for f in sorted(ss.unsure) if f in spec.FIELDS and spec.FIELDS[f].get("unsure") == "missing"]
        assumed = [spec.label(f) for f in sorted(ss.unsure) if f in spec.FIELDS and spec.FIELDS[f].get("unsure") not in (None, "missing")]
        if assumed:
            st.caption("以下資料您勾選不確定，已依題目說明的方式假設：" + "、".join(assumed) + "。")
        if "annual_revenue" in ss.unsure:
            st.caption("年營收：您勾選不確定，以年營收區間中位數估計。")
        if gaps:
            st.caption("以下資料暫時無法提供，已保留缺值、未代入任何數字：" + "、".join(gaps) + "。")
        st.caption(disclaimers.ASSUMPTION_NOTICE)

    # 設備取得方式比較（購買設備）
    if result["category"] == "購買設備":
        ui.section("設備取得方式比較")
        acquisition_panel(result)

    # 借款負擔能力（融資／貸款）
    if result["kind"] == "financing":
        ui.section("企業借款負擔能力")
        capacity_panel(result)

    # 7. 建議的財務策略
    if report["strategies"]:
        ui.section("建議的財務策略")
        strategies = report["strategies"]
        if not ss.streamed:
            flat = [x for s in strategies for x in (s["title"], s["detail"])]

            def render(parts: List[str], cur: bool) -> str:
                items = [{"title": parts[2 * i], "detail": parts[2 * i + 1]} for i in range(len(strategies))]
                return ui.strategies_html([it for it in items if it["title"]], cur)

            ui.type_out(st.empty(), render, flat)
        else:
            st.markdown(ui.strategies_html(strategies), unsafe_allow_html=True)

    # 8. 對應的華南服務
    ui.section("適合您的華南服務")
    reasons = {r["product_id"]: r["reason"] for r in report["product_reasons"]}
    pids = result["products"]
    cols = st.columns(len(pids))
    for col, pid in zip(cols, pids):
        prod = products[pid]
        col.markdown(f"<div class='product'><div class='pn'>{ui.esc(prod['name'])}</div>"
                     f"<div class='ps'>{ui.esc(prod['summary'])}</div>"
                     f"<div class='why'><b>為什麼適合您：</b>{ui.esc(reasons.get(pid, ''))}</div>"
                     f"<div class='cta'>下一步：{ui.esc(prod['cta'])} →</div></div>", unsafe_allow_html=True)

    # 9. 免責聲明
    st.markdown(f"<div class='footer-note'>{ui.esc(disclaimers.REPORT_FOOTER)}<br>{ui.esc(disclaimers.PLACEHOLDER_NOTICE)}</div>",
                unsafe_allow_html=True)

    ss.streamed = True  # 動畫只播一次
    download_buttons(result, report, products, key="r5")

    # 進階財務分析入口（L3）
    advanced_section(result)

    # 接下來：貸款試算、預約顧問（原「行動方案」頁併入報告）
    actions_section(result, report)

    b1, b2, _ = st.columns([1, 1, 2])
    if b1.button("← 修改財務數據"):
        clear_widgets()
        go(3)
    if b2.button("↺ 重新開始"):
        reset_all()
        st.rerun()


def download_buttons(result: Dict[str, Any], report: Dict[str, Any], products: Dict[str, Dict[str, Any]],
                     key: str) -> None:
    name = (result["company"].get("name") or "報告").replace("/", "_")
    stamp = datetime.now().strftime("%Y%m%d")
    c1, c2, _ = st.columns([1, 1, 2])
    c1.download_button("⬇️ 下載 HTML 報告", data=to_html(result, report, products).encode("utf-8"),
                       file_name=f"財務建議報告_{name}_{stamp}.html", mime="text/html", key=f"dl_html_{key}",
                       use_container_width=True)
    c2.download_button("⬇️ 下載 Markdown", data=to_markdown(result, report, products).encode("utf-8"),
                       file_name=f"財務建議報告_{name}_{stamp}.md", mime="text/markdown", key=f"dl_md_{key}",
                       use_container_width=True)


# ---------------------------------------------------------------------------
# 報告頁下方｜行動入口（貸款試算、預約）
# ---------------------------------------------------------------------------
ACTIONS = [
    ("預約中小企業顧問", "🤝", "預約中小企業顧問", "由顧問依這份報告，跟您討論融資規劃。"),
    ("預約開戶／薪轉洽談", "🏢", "預約開戶／薪轉洽談", "企業開戶、薪資轉帳服務一次辦好。"),
    ("預約理專或真人客服", "📞", "預約理專或真人客服", "有任何問題，由專人回電說明。"),
]


def booking_panel(booking_type: str) -> None:
    ss = st.session_state
    if booking_type in ss.bookings:
        st.success(f"✅ 已為您預約「{booking_type}」，顧問將於 1 個工作天內聯繫。預約編號：**{ss.bookings[booking_type]}**")
        return
    with st.form(f"form_{booking_type}", border=True):
        st.markdown(f"#### {booking_type}")
        c1, c2 = st.columns(2)
        name = c1.text_input("聯絡人姓名", max_chars=30)
        phone = c2.text_input("聯絡電話", max_chars=20, placeholder="例如：0912345678 或 02-23456789")
        slot = st.selectbox("方便聯繫的時段", TIME_SLOTS)
        agree = st.checkbox(disclaimers.CONSENT_TEXT)
        st.caption(f"[個人資料告知事項]({disclaimers.PRIVACY_LINK})")
        submitted = st.form_submit_button("送出預約", type="primary")
    if not submitted:
        return
    digits = re.sub(r"[\s\-()]", "", phone)
    errors = []
    if not name.strip():
        errors.append("請填寫聯絡人姓名。")
    if not re.fullmatch(r"0\d{8,9}", digits):
        errors.append("請填寫正確的電話號碼（手機 10 碼或市話含區碼）。")
    if not agree:
        errors.append("請勾選同意個資使用。")
    if errors:
        for e in errors:
            st.error(e)
        return
    with st.spinner("正在為您安排顧問…"):
        booking_id = submit_booking(booking_type, name.strip(), digits, slot)
    ss.bookings[booking_type] = booking_id
    st.rerun()


def submit_booking(booking_type: str, name: str, phone: str, slot: str) -> str:
    """產生理專客戶摘要（AI，失敗用規則式），連同報告重點寫入 leads.json。"""
    ss = st.session_state
    result, report, products = ss.result, ss.report, products_map()
    summary, source = llm.lead_summary(result, booking_type, products, ss.llm_memo, ss.persona_id, demo_on())
    ss.llm_sources["lead"] = source
    now = datetime.now()
    booking_id = new_booking_id(now)
    c = result["company"]
    lead = {
        "id": booking_id,
        "created_at": now.isoformat(timespec="seconds"),
        "booking_type": booking_type,
        "contact": {"name": name, "phone": phone, "time_slot": slot},
        "company": {**{k: c.get(k) for k in ("name", "industry", "company_type", "employees", "annual_revenue",
                                             "years_operating", "cash")},
                    **{k: ss.profile.get(k) for k in ("tax_id", "address", "representative", "registry_kind")}},
        "entry": "網銀登入" if ss.authorized else ("統編查詢" if ss.registry else "手動填寫"),
        "category": result["category"],
        "headline": report["headline"],
        "overall_light": result["overall_light"],
        "key_metrics": [{"name": ui.metric_name(m), "value": ui.fmt_metric(m, result["base"]["metrics"].get(m)),
                         "light": result["metric_lights"][m]} for m in result["main_metrics"]],
        "products": [products[p]["name"] for p in result["products"] if p != "advisor_booking"],
        "amount": deal_amount(result),
        "priority": priority(result),
        "ai_priority": summary.get("priority"),
        "tags": tags(result, c.get("is_customer", False), ss.authorized) + (["已上傳財報"] if ss.get("fs") else []),
        "key_needs": summary.get("key_needs", []),
        "summary": summary["summary"],
        "opening_line": summary["opening_line"],
        "summary_source": source,
        "warnings": [w["title"] for w in result["warnings"]],
        "extra_data": {spec.label(k): v for k, v in ss.extra.items() if v is not None and k in spec.FIELDS},
        "advanced_data": {spec.label(k): v for k, v in ss.l3.items()},
        "unsure_fields": sorted(spec.label(k) for k in ss.unsure if k in spec.FIELDS),
    }
    add_lead(lead)
    return booking_id


def actions_section(result: Dict[str, Any], report: Dict[str, Any]) -> None:
    ss = st.session_state
    ui.section("接下來，讓我們幫您")
    cols = st.columns(len(ACTIONS))
    for col, (aid, icon, title, desc) in zip(cols, ACTIONS):
        with col.container(border=True):
            done = aid in ss.bookings
            st.markdown(f"**{icon} {title}**" + (" ✅" if done else ""))
            st.caption(desc)
            selected = ss.action == aid
            if st.button("收合" if selected else ("查看預約" if done else "開啟"), key=f"act_{aid}",
                         type="primary" if selected else "secondary", use_container_width=True):
                ss.action = None if selected else aid
                st.rerun()
    if ss.action in BOOKING_TYPES:
        booking_panel(ss.action)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def wizard_page() -> None:
    init_state()
    sidebar()
    step = min(st.session_state.step, 5)
    if step > 0:
        ui.stepper(STEP_INDEX[step], STEPS)
    {0: step0, 1: step_category, 2: step_company, 3: step_financials, 4: step4, 5: step5}[step]()


# 客戶端與理專後台兩個頁面；導覽列隱藏，理專後台以網址 /advisor 開啟（Demo 模式側邊欄也有連結）
WIZARD_PAGE = st.Page(wizard_page, title=APP_NAME, icon="📊", default=True)
ADVISOR_PAGE = st.Page("pages/1_理專後台.py", title="理專後台", icon="📋", url_path="advisor")
st.navigation([WIZARD_PAGE, ADVISOR_PAGE], position="hidden").run()
