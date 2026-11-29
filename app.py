"""華南 中小企業財務決策顧問 — 主程式（精靈流程 Step 0–5）。

執行：streamlit run app.py
設計原則：所有數字由 engine/ 計算；LLM 只負責選題、抽取假設、合理性檢查與白話報告，且都有規則式備援。
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import streamlit as st

from content import disclaimers
from content import company_registry
from content.demo_login import authenticate
from content.financials import FIELD_LABELS as FS_LABELS, derive as fs_derive, parse_table
from content.formatting import fmt_money, fmt_pct, fmt_ratio
from content.question_bank import QUESTION_BANK, get_questions
from content.leads_store import BOOKING_TYPES, TIME_SLOTS, add_lead, deal_amount, new_booking_id, priority, tags
from content.report_export import to_html, to_markdown
from content.report_templates import FORMULAS
from engine.common import DEFAULTS
from engine.scenarios import default_trial_amount, loan_trial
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
STEPS = ["開始", "公司背景", "諮詢項目", "補充細節", "分析", "建議報告", "行動方案"]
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
    ss.setdefault("answers", {})        # 使用者明確輸入的值：id → value
    ss.setdefault("use_default", {})    # id → 是否勾選「不確定，用建議值」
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
    ss.setdefault("action", None)       # Step 6 目前展開的行動
    ss.setdefault("bookings", {})       # 預約類型 → 預約編號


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
    """把（虛構）帳戶資料帶入 Step 1，並記錄哪些欄位是帶入的。"""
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
    # 只清掉會被帶入的 Step 1 欄位，讓它們改用帳戶資料重新初始化（不要動到 Step 0 的選項）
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
    ss.use_default = {k: False for k in persona["answers"]}
    ss.free_text = persona.get("free_text", "")
    ss.entry = "login" if persona.get("account_id") else "guest"
    if persona.get("account_id"):
        apply_account(load_accounts()[persona["account_id"]])
        if jump_to == 1:
            jump_to = 2  # 登入的客戶不用再填公司背景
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
            go(2)  # 資料已由網銀帶入，跳過公司背景
    elif st.button("下一步：填寫公司資料 →", type="primary"):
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
    """把經濟部商工登記的資料帶入 Step 1，並記錄哪些欄位是帶入的。"""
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
# Step 1｜公司背景
# ---------------------------------------------------------------------------
def save_profile() -> None:
    p = st.session_state.profile
    for field in ("name", "industry", "company_type", "revenue_band", "employees", "years_operating",
                  "monthly_fixed_cost", "cash", "loan_principal", "loan_monthly_payment"):
        if f"w_{field}" in st.session_state:
            p[field] = wval(field)
    if "w_has_loan" in st.session_state:
        p["has_loan"] = wval("has_loan") == "有"
    if "w_loan_rate" in st.session_state:
        p["loan_rate"] = wval("loan_rate") / 100
    if "w_exact_toggle" in st.session_state:
        p["revenue_exact"] = wval("revenue_exact") if wval("exact_toggle") else None
    if not p["has_loan"]:
        p["loan_principal"], p["loan_monthly_payment"] = 0, 0


def _fs_preview(pending: Dict[str, Any]) -> None:
    """顯示讀到的財報數字（可修改）與程式算出的比率，按「套用」才帶入 Step 1。"""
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
    if c1.button("✓ 套用到公司背景", type="primary", disabled=not f):
        p = ss.profile
        p.update({k: v for k, v in f.items()})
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
    """Step 1 選填：上傳財報，不限格式，放上去就交給 AI 試讀；使用者核對後按「套用」才帶入。"""
    ss = st.session_state
    with st.expander("📄 有財報嗎？上傳後自動帶入（選填）", expanded=bool(ss.fs_pending)):
        if ss.fs:
            gm = fmt_pct(ss.fs["gross_margin"]) if ss.fs["gross_margin"] is not None else "—"
            nm = fmt_pct(ss.fs["net_margin"]) if ss.fs["net_margin"] is not None else "—"
            st.success(f"已套用「{ss.fs['file']}」：毛利率 {gm}、淨利率 {nm}，分析時會取代產業參考值。")
            if st.button("移除財報資料"):
                ss.fs, ss.fs_fields = None, []
                st.rerun()
        st.caption("損益表、資產負債表都可以，格式不限（PDF、Excel、CSV，或直接拍照）。放上去後 AI 會自動試讀數字，"
                   "讀完請您核對再帶入。財報內容會交給 AI 處理。")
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


def step1() -> None:
    p = st.session_state.profile
    ss = st.session_state
    st.subheader("確認公司資料" if (ss.authorized or ss.registry) else "公司背景")
    if ss.authorized:
        st.info("以下資料已由華南帳戶自動帶入，請確認是否正確。營收是依入帳推估，上傳財報可以更準確。")
    elif ss.registry:
        st.info(f"已由經濟部商工登記帶入「{ss.registry['name']}」的基本資料。營收、現金等財務數字不公開，"
                "可以上傳財報自動帶入，或直接填寫。")
    else:
        st.caption("先大概填就好，之後都可以回來修改。")
    financials_panel()
    with st.container(border=True):
        c1, c2 = st.columns(2)
        with c1:
            st.text_input("公司名稱（選填）", key=bind("name", p["name"]), placeholder="例如：精準機械股份有限公司")
            note_caption("name")
            industries = list(INDUSTRIES)
            st.selectbox("產業別", industries, key=bind("industry", p["industry"]))
            note_caption("industry")
            st.selectbox("公司型態", COMPANY_TYPES, key=bind("company_type", p["company_type"]))
            note_caption("company_type")
            st.number_input("員工數（人）", min_value=1, max_value=10000, step=1, key=bind("employees", int(p["employees"])))
            note_caption("employees")
            st.number_input("營運年數（年）", min_value=0, max_value=200, step=1,
                            key=bind("years_operating", int(p["years_operating"])))
            note_caption("years_operating")
        with c2:
            st.selectbox("年營收區間", list(REVENUE_BANDS), key=bind("revenue_band", p["revenue_band"]))
            st.toggle("我知道精確的年營收", key=bind("exact_toggle", p.get("revenue_exact") is not None))
            if wval("exact_toggle"):
                money_input("年營收（元）", "revenue_exact",
                            p.get("revenue_exact") or REVENUE_BANDS[wval("revenue_band")])
            else:
                st.caption(f"計算時以區間中位數 {fmt_money(REVENUE_BANDS[wval('revenue_band')])} 估計。")
            money_input("每月固定支出（元）", "monthly_fixed_cost", p["monthly_fixed_cost"],
                        help="房租、薪資、水電等每月固定要付的錢。系統以 3 個月固定支出作為現金安全水位。")
            money_input("目前可動用現金（元）", "cash", p["cash"], help="帳上可以隨時動用的資金。")

    with st.container(border=True):
        st.radio("目前有借款嗎？", ["無", "有"], key=bind("has_loan", "有" if p["has_loan"] else "無"), horizontal=True)
        if prefill_note("has_loan"):
            st.caption(prefill_note("has_loan").strip())
        if wval("has_loan") == "有":
            c1, c2, c3 = st.columns(3)
            with c1:
                money_input("剩餘本金（元）", "loan_principal", p["loan_principal"])
            with c2:
                st.number_input("年利率（%）", min_value=0.0, max_value=20.0, step=0.1, format="%.2f",
                                key=bind("loan_rate", float(p["loan_rate"]) * 100))
                if prefill_note("loan_rate"):
                    st.caption(prefill_note("loan_rate").strip())
            with c3:
                money_input("每月還款（元）", "loan_monthly_payment", p["loan_monthly_payment"])

    b1, b2, _ = st.columns([1, 1, 4])
    if b1.button("← 上一步"):
        save_profile()
        clear_widgets()
        go(2 if ss.authorized else 0)
    if b2.button("下一步 →", type="primary"):
        save_profile()
        go(2)


# ---------------------------------------------------------------------------
# Step 2｜諮詢項目
# ---------------------------------------------------------------------------
def company_summary_card() -> None:
    """登入的客戶跳過公司背景，改在諮詢項目上方顯示帶入的資料摘要，可再修改。"""
    ss = st.session_state
    p = ss.profile
    revenue = p.get("revenue_exact") or REVENUE_BANDS.get(p["revenue_band"])
    loan = f"現有貸款 {fmt_money(p['loan_principal'])}" if p.get("has_loan") else "無現有貸款"
    items = [p["industry"], f"員工 {p['employees']} 人", f"營運 {p['years_operating']} 年",
             f"年營收約 {fmt_money(revenue)}" + ("（依入帳推估）" if "revenue_exact" in ss.prefilled and not ss.fs else ""),
             f"可動用現金 {fmt_money(p['cash'])}", loan]
    if ss.fs:
        items.append(f"已套用財報「{ss.fs['file']}」")
    with st.container(border=True):
        c1, c2 = st.columns([4, 1.3])
        c1.markdown(f"**🏦 {ui.esc(p['name'])}**　<span class='small'>資料已由企業網銀帶入</span><br>"
                    f"<span class='muted'>{'｜'.join(ui.esc(x) for x in items)}</span>", unsafe_allow_html=True)
        if c2.button("修改／上傳財報", use_container_width=True):
            go(1)


def step2() -> None:
    ss = st.session_state
    if ss.authorized:
        company_summary_card()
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
        go(0 if ss.authorized else 1)
    if b2.button("下一步 →", type="primary", disabled=ss.category is None):
        clear_widgets()
        go(3)


# ---------------------------------------------------------------------------
# Step 3｜動態追問
# ---------------------------------------------------------------------------
def render_question(q: Dict[str, Any], default: Any, advanced: bool) -> Any:
    """畫出一題，回傳目前的值（勾選「用建議值」時回傳建議值）。"""
    ss = st.session_state
    qid = q["id"]
    ud_initial = ss.use_default.get(qid, advanced and qid not in ss.answers)
    left, right = st.columns([3, 1.3])
    with right:
        st.markdown("<div class='q-spacer'></div>", unsafe_allow_html=True)
        use_def = st.checkbox("不確定，用建議值", key=bind(f"ud_{qid}", ud_initial))
    with left:
        label = q["text"]
        if use_def:
            shown = f"{default * 100:.1f}%" if q["type"] == "percent" else (
                fmt_money(default) if q["type"] == "money" else f"{default} {q['unit']}")
            st.text_input(label, value=f"建議值：{shown}", disabled=True, help=q.get("help") or None)
            return default
        current = ss.answers.get(qid, default)
        if q["type"] == "money":
            return money_input(label, f"q_{qid}", current, help=q.get("help") or None)
        if q["type"] == "percent":
            v = st.number_input(label, min_value=float(q["min"]) * 100, max_value=float(q["max"]) * 100, step=0.5,
                                format="%.1f", key=bind(f"q_{qid}", round(float(current) * 100, 2)),
                                help=(q.get("help") or "") + "（單位：%）")
            return v / 100
        if q["type"] == "select":
            opts = q["options"]
            return st.selectbox(label, opts, key=bind(f"q_{qid}", current if current in opts else opts[0]),
                                help=q.get("help") or None)
        return st.number_input(f"{label}（{q['unit']}）", min_value=int(q["min"]), max_value=int(q["max"]), step=1,
                               key=bind(f"q_{qid}", int(current)), help=q.get("help") or None)


def step3() -> None:
    ss = st.session_state
    category = ss.category
    company = company_from_state()
    industry = industry_ref(company.industry)
    questions = get_questions(category)
    known = {"產業": company.industry, "公司型態": company.company_type, "員工數": company.employees,
             "年營收（元）": company.annual_revenue, "營運年數": company.years_operating,
             "每月固定支出（元）": company.monthly_fixed_cost, "可動用現金（元）": company.cash,
             "現有借款": "有" if company.has_loan else "無"}
    persona_id = match_persona(ss.profile, category, ss.literacy)
    with st.spinner("正在挑選最需要了解的問題…"):
        picks, ss.llm_sources["questions"] = llm.select_questions(
            category, known, ss.literacy, ss.llm_memo, persona_id, demo_on())
    picked_text = {p["id"]: p["text"] for p in picks}
    # 依題庫順序呈現（後面題目的建議值會參考前面題目的答案）
    main = [dict(q, text=picked_text[q["id"]]) for q in questions if q["id"] in picked_text]
    extra = [q for q in questions if q["id"] not in picked_text]

    st.subheader(f"{CATEGORY_INFO[category][0]} {category}：再多告訴我們一點")
    st.caption("不確定的題目可以勾選「用建議值」，系統會用產業參考值或常見假設代入，並在報告中標示。")

    values: Dict[str, Any] = {}
    flags: Dict[str, bool] = {}
    ctx = {"company": company, "industry": industry, "answers": values}

    defaults: Dict[str, Any] = {}

    def ask(q: Dict[str, Any], advanced: bool) -> None:
        default = q["default"](ctx)
        defaults[q["id"]] = default
        values[q["id"]] = render_question(q, default, advanced)
        st.markdown("<div class='q-gap'></div>", unsafe_allow_html=True)
        flags[q["id"]] = bool(wval(f"ud_{q['id']}"))

    with st.container(border=True):
        for q in main:
            ask(q, advanced=False)
    if extra:
        with st.expander(f"更多細節（選填，共 {len(extra)} 題）"):
            for q in extra:
                ask(q, advanced=True)

    st.text_area("還有什麼想補充的？（選填）", key=bind("free_text", ss.free_text),
                 placeholder="例如：客戶已下單、旺季在下半年")

    def changed(qid: str) -> bool:
        v, d = values[qid], defaults[qid]
        if isinstance(v, (int, float)) and isinstance(d, (int, float)):
            return abs(float(v) - float(d)) > 1e-6 * max(1.0, abs(float(d)))
        return v != d

    def save(all_default: bool = False) -> None:
        # 只有勾掉「用建議值」且真的改過數字，才算使用者明確輸入；沒改動的預填建議值記為系統預設
        ss.answers = {qid: v for qid, v in values.items() if not (all_default or flags[qid]) and changed(qid)}
        ss.use_default = {qid: (all_default or flags[qid]) for qid in values}
        ss.free_text = wval("free_text", "")

    b1, b2, b3, _ = st.columns([1, 1.6, 1.6, 2])
    if b1.button("← 上一步"):
        save()
        go(2)
    if b2.button("全部跳過，使用建議值"):
        save(all_default=True)
        go(4)
    if b3.button("產生分析報告 →", type="primary"):
        save()
        go(4)


# ---------------------------------------------------------------------------
# Step 4｜分析引擎
# ---------------------------------------------------------------------------
def build_assumptions() -> Assumptions:
    ss = st.session_state
    items = {k: AssumptionItem(value=v, source="user") for k, v in ss.answers.items()}
    return Assumptions(category=ss.category, items=items, free_text=ss.free_text)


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
            result = analyze(ss.category, company, industry, assumptions)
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
            f"<td><span class='src {a['source']}'>{src_label[a['source']]}</span>"
            + (f"<div class='small'>依據：「{ui.esc(a['evidence'])}」</div>" if a.get("evidence") else "")
            + "</td></tr>"
            for k, a in result["assumptions"].items())
        st.markdown(f"<div style='overflow-x:auto'><table style='width:100%'><tr><th style='text-align:left'>項目</th>"
                    f"<th style='text-align:left'>數值</th><th style='text-align:left'>來源</th></tr>{rows_html}</table></div>",
                    unsafe_allow_html=True)
        st.caption(disclaimers.ASSUMPTION_NOTICE)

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
    b1, b2, b3 = st.columns([1, 1, 2])
    if b1.button("← 修改假設"):
        clear_widgets()
        go(3)
    if b2.button("↺ 重新開始"):
        reset_all()
        st.rerun()
    if b3.button("下一步：試算與預約顧問 →", type="primary"):
        go(6)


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
# Step 6｜行動入口
# ---------------------------------------------------------------------------
ACTIONS = [
    ("trial", "🧮", "貸款試算", "調整金額、年限、利率，馬上看月付額與還款能力。"),
    ("預約中小企業顧問", "🤝", "預約中小企業顧問", "由顧問依這份報告，跟您討論融資規劃。"),
    ("預約開戶／薪轉洽談", "🏢", "預約開戶／薪轉洽談", "企業開戶、薪資轉帳服務一次辦好。"),
    ("預約理專或真人客服", "📞", "預約理專或真人客服", "有任何問題，由專人回電說明。"),
]


def loan_trial_panel(result: Dict[str, Any]) -> None:
    kind, p = result["kind"], result["params"]
    base_amount = default_trial_amount(result)
    max_wan = int(max(base_amount * 2, 1_000_000) / 10_000)
    step_wan = 10 if max_wan > 300 else 1
    default_years = {"investment": p.get("loan_years"), "financing": p.get("years")}.get(kind) or 1
    default_rate = {"investment": p.get("loan_rate"), "financing": p.get("rate")}.get(kind) or DEFAULTS["rate_short"]
    with st.container(border=True):
        st.markdown("#### 🧮 貸款試算")
        c1, c2, c3 = st.columns(3)
        amount_wan = c1.slider("借款金額（萬元）", step_wan, max_wan,
                               min(max_wan, max(step_wan, int(round(base_amount / 10_000 / step_wan) * step_wan))),
                               step=step_wan)
        years = c2.slider("還款年限（年）", 1, 10, int(min(max(round(default_years), 1), 10)))
        rate = c3.slider("年利率（%）", 1.0, 8.0, float(round(default_rate * 100, 2)), step=0.05, format="%.2f")
        trial = loan_trial(kind, p, result, amount_wan * 10_000, years, rate / 100)
        m1, m2, m3 = st.columns(3)
        with m1:
            ui.metric_card("monthly_payment", trial["monthly_payment"], "neutral", f"共 {years * 12} 期，本息平均攤還。")
        with m2:
            ui.metric_card("total_interest", trial["total_interest"], "neutral", f"借 {fmt_money(amount_wan * 10_000)}，{years} 年。")
        with m3:
            d = trial["dscr"]
            light = "green" if d is None or d >= 1.25 else ("yellow" if d >= 1.0 else "red")
            note = "銀行通常希望至少 1.25。" if d is not None else "沒有還款壓力。"
            ui.metric_card("dscr", d, light, "調整後的償債能力（基準情境）；" + note)
        if kind == "investment" and trial["capped_amount"] < amount_wan * 10_000:
            st.caption(f"借款金額不會超過投資金額，已以 {fmt_money(trial['capped_amount'])} 計算。")
        st.caption("利率為示意值，實際條件以華南銀行審核結果為準。")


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
    }
    add_lead(lead)
    return booking_id


def step6() -> None:
    ss = st.session_state
    result, report = ss.result, ss.report
    if not result:
        go(0)
    st.subheader("接下來，讓我們幫您")
    st.caption(f"根據報告結論：{report['headline']}")
    cols = st.columns(4)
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
    if ss.action == "trial":
        loan_trial_panel(result)
    elif ss.action in BOOKING_TYPES:
        booking_panel(ss.action)

    ui.section("下載報告")
    download_buttons(result, report, products_map(), key="r6")
    st.markdown(f"<div class='footer-note'>{ui.esc(disclaimers.REPORT_FOOTER)}</div>", unsafe_allow_html=True)
    if st.button("← 回到報告"):
        go(5)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def wizard_page() -> None:
    init_state()
    sidebar()
    step = st.session_state.step
    if step > 0:
        ui.stepper(step, STEPS)
    {0: step0, 1: step1, 2: step2, 3: step3, 4: step4, 5: step5, 6: step6}[step]()


# 客戶端與理專後台兩個頁面；導覽列隱藏，理專後台以網址 /advisor 開啟（Demo 模式側邊欄也有連結）
WIZARD_PAGE = st.Page(wizard_page, title=APP_NAME, icon="📊", default=True)
ADVISOR_PAGE = st.Page("pages/1_理專後台.py", title="理專後台", icon="📋", url_path="advisor")
st.navigation([WIZARD_PAGE, ADVISOR_PAGE], position="hidden").run()
