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
from ui import assistant
from ui import components as ui
from ui import guides as calc_guides
from ui.product_profiles import LOAN_PRODUCTS, PROFILES

APP_NAME = "華南銀行中小企業 AI 財務決策助理"
TAGLINE = "輸入公司現況與想做的決策，幾分鐘看懂這筆錢該不該花、怎麼借最安心。"
STEPS = ["開始", "公司背景", "諮詢項目", "補充細節", "分析", "建議報告", "行動方案"]
LITERACY = ["完全不懂", "略懂", "熟悉"]
DATA = Path(__file__).parent / "data"

# 類別 → (圖示名稱（ui/icons.py）, 說明)
CATEGORY_INFO = {
    "擴廠或新增產線": ("factory", "新廠房、新產線、展店，評估多久能回本。"),
    "購買設備": ("gear", "機台、車輛等設備，值不值得買、怎麼貸。"),
    "增聘人員": ("people", "多請人划不划算、現金撐不撐得住。"),
    "長短期融資": ("cycle", "週轉金該借短期還是長期，比較給您看。"),
    "貸款": ("bank", "借這筆錢每月要還多少、付不付得起。"),
    "其他": ("chat", "用一句話描述，我們幫您判斷屬於哪一類。"),
}
LITERACY_HINT = {"完全不懂": "完全不懂（全部用白話說明）", "略懂": "略懂（重點＋簡短解釋）", "熟悉": "熟悉（可展開計算公式）"}

st.set_page_config(page_title=APP_NAME, page_icon="📊", layout="wide", initial_sidebar_state="collapsed")  # 兩個頁面共用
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
    """Demo 模式：手動開啟，或從展示工具載入示範案例時自動開啟（demo_loaded）。"""
    return bool(st.session_state.get("demo_mode", False) or st.session_state.get("demo_loaded", False))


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


def prefill_source(field: str) -> Optional[tuple]:
    """欄位的資料來源：財報 > 帳戶資料 > 商工登記（越精確的來源越優先）。回傳 (badge 種類, 文字)。"""
    ss = st.session_state
    if field in ss.get("fs_fields", []):
        return ("fs", "已由財報帶入")
    if field in ss.get("prefilled", []):
        return ("account", "依帳戶入帳推估，建議確認或上傳財報" if field == "revenue_exact" else "已由帳戶資料帶入")
    return ("registry", "已由商工登記帶入") if field in ss.get("registry_fields", []) else None


def prefill_note(field: str) -> str:
    src = prefill_source(field)
    return src[1] if src else ""


def source_html(field: str) -> str:
    src = prefill_source(field)
    return ui.source_badge(*src) if src else ""


def note_caption(field: str) -> None:
    if prefill_source(field):
        st.markdown(f"<div class='hn-src'>{source_html(field)}</div>", unsafe_allow_html=True)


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
    st.markdown(f"<div class='hn-src small'>＝ {ui.esc(fmt_money(v))}　{source_html(name)}</div>", unsafe_allow_html=True)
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
    ss.demo_loaded = True  # 示範案例使用 demo 快取（取代原本需先打開 Demo 模式開關）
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
    """展示工具（原側邊欄內容，改放在頁首右上角的選單）：Demo 案例、AI 狀態、重新開始、免責聲明。"""
    with st.popover("展示工具", use_container_width=True):
        # 選單內的元件一觸發重新執行就會收合，所以示範案例直接做成一鍵按鈕（不需要先選再按）
        st.markdown("**示範案例**")
        for i, persona in enumerate(load_personas()):
            st.caption(persona["label"])
            c1, c2 = st.columns(2)
            if c1.button("帶入資料", use_container_width=True, key=f"demo_fill_{i}"):
                load_persona(persona, 1)
            if c2.button("看報告", type="primary", use_container_width=True, key=f"demo_report_{i}"):
                load_persona(persona, 4)
        st.toggle("Demo 模式（使用示範快取）", key="demo_mode", help="載入示範案例時會自動使用；也可以手動開啟。")
        st.page_link(ADVISOR_PAGE, label="開啟理專後台")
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
        if st.button("重新開始", use_container_width=True):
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
    ("login", "bank", "有，我有華南企業網銀", "授權後，公司與帳戶資料直接帶入，不用再填。"),
    ("guest", "building", "沒有往來（或先不登入）", "輸入統編、上傳財報，或自行填寫公司資料。"),
]
VALUE_PROPS = [
    ("calculator", "數字由程式精算", "淨現值、回收期、償債能力，皆以標準財務公式計算。"),
    ("chat", "白話解釋", "依您對財務的熟悉程度，用聽得懂的話說明。"),
    ("handshake", "接軌專人顧問", "看完報告，一鍵預約華南中小企業顧問。"),
]
CONSENT_ITEMS = [
    ("讀取項目", "存款餘額與近 12 個月走勢、每月平均支出、薪轉人數、既有貸款"),
    ("使用目的", "僅用於本次財務分析與顧問諮詢"),
    ("有效期間", "90 天，可隨時撤回"),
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
    icons_html = "".join(f'<div class="i">{ui.icons.svg(ic, 52)}<b>{ui.esc(t)}</b><span>{ui.esc(d)}</span></div>'
                         for ic, t, d in VALUE_PROPS)
    st.markdown(f'<div class="hn-iconrow">{icons_html}</div>', unsafe_allow_html=True)

    ui.heading_center("您跟華南銀行有往來嗎？")
    cols = st.columns(2)
    for col, (eid, icon, title, desc) in zip(cols, ENTRIES):
        with col:
            if ui.selection_card(f"entry{eid}", icon, title, desc, ss.entry == eid, f"entry_{eid}"):
                choose_entry(eid)
                st.rerun()

    if ss.entry == "login":
        login_panel()
    elif ss.entry == "guest":
        guest_panel()
    if not ss.entry:
        return

    with ui.panel("literacy", "您對財務分析的熟悉程度？", "lightbulb", "會影響報告的用語深淺，不會改變任何計算結果。"):
        st.radio("熟悉程度", LITERACY, key=bind("literacy", ss.literacy), horizontal=True,
                 format_func=lambda x: LITERACY_HINT.get(x, x), label_visibility="collapsed")

    with st.container(key="hn_actions"):
        if ss.entry == "login":
            if ui.cta_button("確認使用資料，選擇諮詢項目", "go_s2", disabled=not ss.authorized):
                ss.literacy, ss.is_customer = wval("literacy", ss.literacy), "是"
                go(2)  # 資料已由網銀帶入，跳過公司背景
        elif ui.cta_button("開始填寫公司資料", "go_s1"):
            ss.literacy, ss.is_customer = wval("literacy", ss.literacy), "否"
            go(1)


def login_panel() -> None:
    """有往來：展示版資料帶入。不提供帳號密碼欄位（避免被誤認為正式網銀登入頁）；
    選擇展示企業後，仍以 authenticate() 驗證該展示帳號，再依授權帶入資料。"""
    ss = st.session_state
    accounts = load_accounts()
    if ss.authorized:
        acc = accounts[ss.account_id]
        with ui.panel("login_ok", f"已授權帶入「{acc['company_name']}」", "check-circle",
                      f"共帶入 {len(ss.prefilled)} 項資料，下一步直接選擇諮詢項目。{disclaimers.MOCK_DATA_NOTICE}"):
            if ui.back_button("撤回授權並清除資料", "logout"):
                revoke_account()
                ss.profile = default_profile()
                clear_widgets()
                st.rerun()
        return
    with ui.panel("login", "選擇展示企業（展示版）", "lock",
                  "展示版不需要、也不接受任何真實網銀帳號密碼。請選擇一間虛構企業，體驗授權後自動帶入資料。"):
        picked = st.session_state.get("w_login_pick")
        cols = st.columns(len(accounts))
        for i, (col, acc) in enumerate(zip(cols, accounts.values())):
            with col:
                desc = f"{acc['industry']}｜員工 {acc.get('employees', '—')} 人"
                if ui.selection_card(f"acc{i}", "building", acc.get("demo_label", acc["company_name"]), desc,
                                     picked == acc["account_id"], f"demo_acc_{acc['account_id']}", label="選這間"):
                    st.session_state["w_login_pick"] = acc["account_id"]
                    st.rerun()
        rows = "".join(f"<tr><th style='width:22%'>{ui.esc(k)}</th><td>{ui.esc(v)}</td></tr>" for k, v in CONSENT_ITEMS)
        st.markdown(f"<table class='hn-table' style='margin:8px 0 12px'>{rows}</table>", unsafe_allow_html=True)
        consent = st.checkbox("我已了解上述內容，同意授權讀取帳戶資料", key="w_login_consent")
        submitted = ui.cta_button("授權並帶入資料", "login_submit", disabled=not picked)
    if submitted:
        acc = accounts.get(picked)
        acc = authenticate(acc["username"], acc["password"], accounts) if acc else None
        if acc is None:
            st.error("請先選擇一間展示企業。")
        elif not consent:
            st.error("請先勾選同意授權，系統才能帶入帳戶資料。")
        else:
            with st.spinner("正在讀取展示帳戶資料…"):
                time.sleep(1.2)
            for key in ("w_login_pick", "w_login_consent"):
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
    with ui.panel("taxid", "輸入統一編號（選填）", "search",
                  "從經濟部商工登記帶入公司名稱、產業、營運年數。沒有統編也可以直接開始填寫。"):
        c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
        tax_id = c1.text_input("統一編號（8 碼）", max_chars=8, key=bind("tax_id", ss.profile.get("tax_id", "")),
                               placeholder="例如：22099131")
        with c2:
            clicked = st.button("查詢商工登記", type="primary", use_container_width=True, key="taxid_lookup")
        if clicked:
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
            st.error(ss.registry_error + "。查不到也沒關係，可以直接開始填寫。")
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
            body = "".join(f"<tr><th style='width:22%'>{ui.esc(k)}</th><td>{ui.esc(v)}</td></tr>" for k, v in rows)
            st.markdown(f"<div style='overflow-x:auto'><table class='hn-table'>{body}</table></div>", unsafe_allow_html=True)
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
    st.markdown(f"**讀取結果：{ui.esc(pending['file'])}**　" + (ui.source_badge("ai", "AI 試讀") if pending.get("by_ai") else ""),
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
    if c1.button("確認套用財報數字", type="primary", disabled=not f):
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
    with st.expander("有財報嗎？上傳後自動帶入（選填）", expanded=bool(ss.fs_pending), icon=":material/upload_file:"):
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
    if ss.authorized:
        st.info("以下資料已由華南帳戶自動帶入，請確認是否正確。營收是依入帳推估，上傳財報可以更準確。")
    elif ss.registry:
        st.info(f"已由經濟部商工登記帶入「{ss.registry['name']}」的基本資料。營收、現金等財務數字不公開，"
                "可以上傳財報自動帶入，或直接填寫。")
    else:
        st.caption("先大概填就好，之後都可以回來修改。標示「選填」的欄位可以留白。")
    financials_panel()
    with ui.panel("profile", "公司基本資料", "building"):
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

    with ui.panel("loan", "現有借款", "bank"):
        st.radio("目前有借款嗎？", ["無", "有"], key=bind("has_loan", "有" if p["has_loan"] else "無"), horizontal=True)
        note_caption("has_loan")
        if wval("has_loan") == "有":
            c1, c2, c3 = st.columns(3)
            with c1:
                money_input("剩餘本金（元）", "loan_principal", p["loan_principal"])
            with c2:
                st.number_input("年利率（%）", min_value=0.0, max_value=20.0, step=0.1, format="%.2f",
                                key=bind("loan_rate", float(p["loan_rate"]) * 100))
                note_caption("loan_rate")
            with c3:
                money_input("每月還款（元）", "loan_monthly_payment", p["loan_monthly_payment"])

    with st.container(key="hn_actions"):
        b1, _, b2 = st.columns([1, 2, 1.6], vertical_alignment="center")
        with b1:
            back = ui.back_button("← 上一步", "s1_back")
        with b2:
            nxt = ui.cta_button("確認資料，選擇諮詢項目", "s1_next", use_container_width=True)
    if back:
        save_profile()
        clear_widgets()
        go(2 if ss.authorized else 0)
    if nxt:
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
    with ui.panel("summary"):
        c1, c2 = st.columns([3.6, 1.6], vertical_alignment="center")
        c1.markdown(f"<div class='hn-panel-title'>{ui.icons.svg('building', 24)}{ui.esc(p['name'])}　{ui.source_badge('account', '資料已由帳戶帶入')}</div>"
                    f"<span class='muted'>{'｜'.join(ui.esc(x) for x in items)}</span>", unsafe_allow_html=True)
        if c2.button("修改或上傳財報", use_container_width=True, key="s2_edit"):
            go(1)


def step2() -> None:
    ss = st.session_state
    if ss.authorized:
        company_summary_card()
    ui.heading_center("您這次想評估哪一項經營決策？")
    options = CATEGORIES + ["其他"]
    for row in range(0, len(options), 3):
        cols = st.columns(3)
        for col, cat in zip(cols, options[row:row + 3]):
            icon, desc = CATEGORY_INFO[cat]
            selected = ss.category == cat or (cat == "其他" and ss.get("picking_other"))
            with col:
                if ui.selection_card(f"cat{options.index(cat)}", icon, cat, desc, selected, f"cat_{cat}"):
                    if cat == "其他":
                        ss.picking_other, ss.category = True, None
                    else:
                        ss.picking_other, ss.category, ss.other_guess = False, cat, None
                    st.rerun()

    if ss.get("picking_other"):
        with ui.panel("other", "用一句話描述您的需求", "chat", "AI 會判斷屬於哪一類，您可以再確認或改選。"):
            text = st.text_area("需求描述", key=bind("other_text", ss.other_text), label_visibility="collapsed",
                                placeholder="例如：想在台中再開一家分店，不知道要準備多少錢")
            if ui.ai_button("請 AI 判斷需求類別", "classify", disabled=not text.strip()):
                ss.other_text = text
                with st.spinner("判斷中…"):
                    ss.other_guess, ss.llm_sources["classify"] = llm.classify(text, ss.llm_memo)
            if ss.other_guess:
                cat, _, reason = ss.other_guess
                st.success(f"判斷結果：**{cat}**。{reason}")
                choice = st.selectbox("確認或改選", CATEGORIES, index=CATEGORIES.index(cat), key="w_other_pick")
                if st.button("確認諮詢項目", type="primary", key="other_confirm"):
                    ss.category, ss.picking_other = choice, False
                    st.rerun()

    with st.container(key="hn_actions"):
        b1, _, b2 = st.columns([1, 2, 1.6], vertical_alignment="center")
        with b1:
            back = ui.back_button("← 上一步", "s2_back")
        with b2:
            nxt = ui.cta_button("下一步：補充細節", "s2_next", disabled=ss.category is None, use_container_width=True)
    if back:
        go(0 if ss.authorized else 1)
    if nxt:
        clear_widgets()
        go(3)


# ---------------------------------------------------------------------------
# Step 3｜動態追問
# ---------------------------------------------------------------------------
def _apply_calc(qid: str, value: Any) -> None:
    """「不會算？」計算機的帶入按鈕（callback）：寫回題目欄位，並取消「用建議值」。"""
    st.session_state[f"w_q_{qid}"] = value
    st.session_state[f"w_ud_{qid}"] = False


def question_guide(q: Dict[str, Any]) -> None:
    """題目下方的教學：算法、要準備的資料、小計算機（結果一鍵帶入）。"""
    g = calc_guides.guide_for(q["id"])
    if not g:
        return
    qid = q["id"]
    with st.expander("不會算？看算法與要準備的資料", icon=":material/calculate:"):
        st.markdown(f"<div class='hn-guide-how'>{ui.term(g['how'])}</div>", unsafe_allow_html=True)
        if g.get("docs"):
            st.markdown(f"<p class='hn-guide-docs'><b>建議準備：</b>{ui.esc('、'.join(g['docs']))}</p>", unsafe_allow_html=True)
        kind = g.get("calc")
        if not kind:
            return
        labels = g["inputs"]
        cols = st.columns(len(labels))
        vals = [c.number_input(lbl, min_value=0, step=10_000, format="%d", key=f"w_calc_{qid}_{i}")
                for i, (c, lbl) in enumerate(zip(cols, labels))]
        out = calc_guides.compute(kind, vals)
        if out is None:
            st.caption("請輸入大於 0 的營收，才能算出毛利率。")
            return
        if q["type"] == "percent":
            value = float(min(max(round(out, 1), float(q["min"]) * 100), float(q["max"]) * 100))
            shown = f"{value:.1f}%"
        else:
            value = int(min(max(round(out), int(q.get("min", 0))), int(q.get("max", 10**12))))
            shown = fmt_money(value)
        st.markdown(f"<div class='hn-calc-out'>計算結果：<b>{ui.esc(shown)}</b></div>", unsafe_allow_html=True)
        st.button(f"帶入 {shown}", key=f"calc_apply_{qid}", on_click=_apply_calc, args=(qid, value),
                  disabled=not any(vals))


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
            value = default
        else:
            current = ss.answers.get(qid, default)
            if q["type"] == "money":
                value = money_input(label, f"q_{qid}", current, help=q.get("help") or None)
            elif q["type"] == "percent":
                v = st.number_input(label, min_value=float(q["min"]) * 100, max_value=float(q["max"]) * 100, step=0.5,
                                    format="%.1f", key=bind(f"q_{qid}", round(float(current) * 100, 2)),
                                    help=(q.get("help") or "") + "（單位：%）")
                value = v / 100
            elif q["type"] == "select":
                opts = q["options"]
                value = st.selectbox(label, opts, key=bind(f"q_{qid}", current if current in opts else opts[0]),
                                     help=q.get("help") or None)
            else:
                value = st.number_input(f"{label}（{q['unit']}）", min_value=int(q["min"]), max_value=int(q["max"]), step=1,
                                        key=bind(f"q_{qid}", int(current)), help=q.get("help") or None)
        question_guide(q)
    return value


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

    ui.section("請補充以下資訊", "不確定的題目可以勾選「不確定，用建議值」，系統會用產業參考值或常見假設代入，並在報告中標示來源。")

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

    with ui.panel("questions"):
        for q in main:
            ask(q, advanced=False)
    def keep(q: Dict[str, Any]) -> None:
        """「更多細節」收合時不畫出題目，但保留原本的答案與建議值設定（與原本 expander 收合時的行為一致）。"""
        default = q["default"](ctx)
        defaults[q["id"]] = default
        values[q["id"]] = ss.answers.get(q["id"], default)
        flags[q["id"]] = bool(ss.use_default.get(q["id"], q["id"] not in ss.answers))

    if extra:
        # 原本用 expander；題目內有「不會算？」說明（也是 expander），Streamlit 不允許巢狀，所以改用開關
        if st.toggle(f"顯示更多細節（選填，共 {len(extra)} 題）", key="w_show_extra"):
            with ui.panel("extra"):
                for q in extra:
                    ask(q, advanced=True)
        else:
            for q in extra:
                keep(q)

    with ui.panel("free", "還有什麼想補充的？（選填）", "pencil", "例如訂單、旺季、合約等，AI 會讀取並納入假設，報告中會標示依據。"):
        st.text_area("補充說明", key=bind("free_text", ss.free_text), label_visibility="collapsed",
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

    with st.container(key="hn_actions"):
        b1, _, b2, b3 = st.columns([1, 0.6, 1.6, 1.6], vertical_alignment="center")
        with b1:
            back = ui.back_button("← 上一步", "s3_back")
        skip = b2.button("全部使用建議值", use_container_width=True, key="s3_skip")
        with b3:
            run = ui.cta_button("開始財務分析", "s3_run", use_container_width=True)
    if back:
        save()
        go(2)
    if skip:
        save(all_default=True)
        go(4)
    if run:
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
    st.markdown(f"<div class='hn-meta'>{ui.esc(title)}｜{ui.esc(result['category'])}｜{ui.esc(company['industry'])}</div>",
                unsafe_allow_html=True)

    # 1. 一句話結論（第一次顯示時逐字呈現）
    light = report["overall_light"]
    if not ss.streamed:
        ui.type_out(st.empty(), lambda parts, cur: ui.headline_html(parts[0], light, cur), [report["headline"]])
    else:
        ui.headline_card(report["headline"], light)

    # 2. 關鍵指標
    ui.section("關鍵指標", "基準情境；燈號依常見銀行審核標準判斷。")
    explain = {e["metric_id"]: e["plain_text"] for e in report["metric_explanations"]}
    cols = st.columns(len(result["main_metrics"]))
    for col, mid in zip(cols, result["main_metrics"]):
        with col:
            ui.metric_card(mid, result["base"]["metrics"].get(mid), result["metric_lights"][mid], explain.get(mid, ""))
    if lit == "熟悉":
        with st.expander("查看計算公式", icon=":material/functions:"):
            for mid in result["main_metrics"]:
                st.markdown(f"- **{mid.upper()}**：{FORMULAS.get(mid, '')}")
            st.caption(disclaimers.ASSUMPTION_NOTICE)

    main, side = st.columns([7, 3], gap="large")
    with main:
        # 融資：長短期比較
        cmp = result.get("comparison")
        if cmp:
            ui.section("短期週轉 vs. 長期貸款")
            rows = [("每月還款", fmt_money(cmp["short"]["monthly_payment"]), fmt_money(cmp["long"]["monthly_payment"])),
                    ("總利息", fmt_money(cmp["short"]["total_interest"]), fmt_money(cmp["long"]["total_interest"])),
                    ("DSCR（最低年度）", fmt_ratio(cmp["short"]["dscr"]), fmt_ratio(cmp["long"]["dscr"])),
                    ("24 個月最低現金", fmt_money(cmp["short"]["min_cash"]), fmt_money(cmp["long"]["min_cash"]))]
            rec = "<span class='hn-tag'>建議</span>"
            body = "".join(f"<tr><td>{ui.esc(a)}</td><td>{ui.esc(b)}</td><td>{ui.esc(c)}</td></tr>" for a, b, c in rows)
            st.markdown(
                f"<div class='card hn-cmp' style='overflow-x:auto'><table class='hn-table'>"
                f"<tr><th>項目</th><th>短期週轉（1 年，{fmt_pct(cmp['short']['rate'])}） {rec if cmp['recommend'] == 'short' else ''}</th>"
                f"<th>長期貸款（{cmp['long']['years']:.0f} 年，{fmt_pct(cmp['long']['rate'])}） {rec if cmp['recommend'] == 'long' else ''}</th></tr>"
                f"{body}</table><div class='muted' style='margin-top:10px'>{ui.esc(cmp['reason'])}</div></div>",
                unsafe_allow_html=True)

        # 3. 三情境比較
        ui.section("三情境比較", "樂觀、基準、悲觀三種假設下的結果。")
        smetrics = ui.scenario_metrics(result)
        for col, mid in zip(st.columns(len(smetrics)), smetrics):
            with col:
                st.plotly_chart(ui.scenario_chart(result, mid), use_container_width=True, config=ui.CHART_CONFIG)
        notes = report["scenario_notes"]
        cols = st.columns(3)
        for col, s in zip(cols, ("optimistic", "base", "pessimistic")):
            col.markdown(f"<div class='scn'><b><span class='sw' style='background:{ui.SCENARIO_COLORS[s]}'></span>"
                         f"{ui.SCENARIO_LABELS[s]}</b>{ui.term(notes[s])}</div>", unsafe_allow_html=True)

        # 4. 現金水位
        ui.section("未來 24 個月現金水位")
        st.plotly_chart(ui.cash_chart(result), use_container_width=True, config=ui.CHART_CONFIG)
        cash, pcash = result["base"]["cash"], result["scenarios"]["pessimistic"]["cash"]

        def low(c: Dict[str, Any]) -> str:
            return "目前即為最低點" if c["min_month"] == 0 else f"第 {c['min_month']} 個月最低，約 {fmt_money(c['min_cash'])}"

        risk = pcash["first_below_month"] is not None
        msg = f"基準情境{low(cash)}；悲觀情境{low(pcash)}。安全水位 {fmt_money(cash['safety_level'])}。"
        if risk:
            st.markdown(f"<div class='warn high'><div class='t'>{ui.icons.svg('alert', 18)}悲觀情境下，第 {pcash['first_below_month']} 個月"
                        f"現金會低於安全水位</div><div class='muted'>{ui.esc(msg)}</div></div>", unsafe_allow_html=True)
        else:
            ui.chart_note(msg + "資料來源：您的輸入與產業參考值，由本系統財務引擎計算。")

        # 強化版：授權後才有的歷史存款走勢
        if ss.authorized and ss.account_id:
            acc = load_accounts()[ss.account_id]
            ui.section("近 12 個月存款餘額", "授權帳戶資料（展示用虛構資料）。")
            st.plotly_chart(ui.balance_chart(acc["balance_12m"], result["base"]["cash"]["safety_level"]),
                            use_container_width=True, config=ui.CHART_CONFIG)
            bal = acc["balance_12m"]
            ui.chart_note(f"過去 12 個月存款介於 {fmt_money(min(bal))} 到 {fmt_money(max(bal))}。{disclaimers.MOCK_DATA_NOTICE}")

        # 5. 敏感度
        sens = result["sensitivity"]
        if sens["rows"]:
            ui.section("哪個假設影響最大？", f"各項假設上下變動 20% 時，{ui.metric_name(sens['target'])}的變化。")
            st.plotly_chart(ui.tornado_chart(result), use_container_width=True, config=ui.CHART_CONFIG)
            zero = [r["variable"] for r in sens["rows"] if r["impact"] == 0]
            if zero:
                ui.chart_note(f"「{'、'.join(zero)}」不影響{ui.metric_name(sens['target'])}，因此未列出。")

    with side:
        # 6. 風險與可信度
        ui.section("主要風險提示")
        if result["warnings"]:
            order = {"high": 0, "medium": 1, "low": 2}
            for w in sorted(result["warnings"], key=lambda x: order.get(x["severity"], 3)):
                sev = w["severity"] if w["severity"] in order else "low"
                tag = {"high": "高風險", "medium": "中度風險", "low": "低風險"}[sev]
                ai = ui.source_badge("ai", "AI 檢查") if w.get("by") == "ai" else ""
                st.markdown(f"<div class='warn {sev}'><div class='t'>{ui.icons.svg('alert', 18)}{ui.esc(w['title'])}</div>"
                            f"<div class='small' style='margin-bottom:4px'>{tag} {ai}</div>"
                            f"<div class='muted'>{ui.term(w['explanation'])}</div></div>", unsafe_allow_html=True)
        else:
            st.markdown(f"<div class='warn low'><div class='t'>{ui.icons.svg('check-circle', 18)}沒有發現明顯的風險</div></div>",
                        unsafe_allow_html=True)

        cred = result["credibility"]
        st.markdown(f"<div class='section-title'>資料{ui.term('可信度')}</div>", unsafe_allow_html=True)
        notes_html = "".join(f"<li>{ui.term(n)}</li>" for n in cred["notes"])
        st.markdown(f"<div class='card'><div class='cred'><div class='score'>{int(cred['score'])}</div>"
                    f"<div><b>{ui.esc(cred['level'])}</b><div class='lv'>滿分 100</div></div></div>"
                    f"<div class='hn-bar'><i style='width:{max(0, min(100, int(cred['score'])))}%'></i></div>"
                    f"<ul class='muted' style='margin:12px 0 0 0;padding-left:18px;font-size:14px'>{notes_html}</ul></div>",
                    unsafe_allow_html=True)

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

        with st.expander("本次使用的假設與來源", icon=":material/list_alt:"):
            src_label = {"user": "您輸入", "default": "系統預設", "llm": "AI 推斷"}
            rows_html = "".join(
                f"<tr><td>{ui.esc(a['label'])}</td><td>{ui.esc(fmt_assumption(k, a['value']))}</td>"
                f"<td><span class='src {ui.esc(a['source'])}'>{src_label.get(a['source'], '')}</span>"
                + (f"<div class='small'>依據：「{ui.esc(a['evidence'])}」</div>" if a.get("evidence") else "")
                + "</td></tr>"
                for k, a in result["assumptions"].items())
            st.markdown(f"<div style='overflow-x:auto'><table class='hn-table'><tr><th>項目</th><th>數值</th><th>來源</th></tr>"
                        f"{rows_html}</table></div>", unsafe_allow_html=True)
            st.caption(disclaimers.ASSUMPTION_NOTICE)

    # 8. 適合您的華南方案（仿官網貸款頁；試算數字由 engine.loan_trial 依本次條件計算）
    ui.heading_center("適合您的華南方案")
    st.markdown("<p class='hn-sub' style='text-align:center'>依本次分析結果挑選。試算數字由本系統依您的條件計算，"
                f"利率為{ui.term('示意利率')}，不代表核貸條件。</p>", unsafe_allow_html=True)
    reasons = {r["product_id"]: r["reason"] for r in report["product_reasons"]}
    plans = [pid for pid in result["products"] if pid != "advisor_booking"]
    for rank, pid in enumerate(plans):
        plan_card(pid, products[pid], reasons.get(pid, ""), result, top=rank == 0)
    with ui.panel("plan_more"):
        c1, c2 = st.columns([3, 1.4], vertical_alignment="center")
        c1.markdown(f"<div class='hn-panel-title'>{ui.icons.svg('handshake', 24)}想知道實際利率與額度？</div>"
                    f"<p class='hn-panel-desc'>{ui.esc(products['advisor_booking']['summary'])}"
                    f"實際條件以華南銀行審核結果為準。</p>", unsafe_allow_html=True)
        if c2.button("預約企業金融顧問", key="plan_cta_advisor", use_container_width=True):
            ss.action = "預約中小企業顧問"
            go(6)

    ss.streamed = True  # 動畫只播一次
    with st.container(key="hn_actions"):
        b1, b2, b3, b4, b5 = st.columns([1.1, 1.3, 1.3, 0.6, 2], vertical_alignment="center")
        with b1:
            back = ui.back_button("← 調整財務假設", "s5_back")
        name = (result["company"].get("name") or "報告").replace("/", "_")
        stamp = datetime.now().strftime("%Y%m%d")
        b2.download_button("下載報告（HTML）", data=to_html(result, report, products).encode("utf-8"),
                           file_name=f"財務建議報告_{name}_{stamp}.html", mime="text/html", key="dl_html_r5",
                           use_container_width=True)
        b3.download_button("下載 Markdown", data=to_markdown(result, report, products).encode("utf-8"),
                           file_name=f"財務建議報告_{name}_{stamp}.md", mime="text/markdown", key="dl_md_r5",
                           use_container_width=True)
        with b5:
            nxt = ui.cta_button("查看金融方案與預約顧問", "s5_next", use_container_width=True)
    if back:
        clear_widgets()
        go(3)
    if nxt:
        go(6)
    ui.notice_band("貼心提醒", [disclaimers.REPORT_FOOTER, disclaimers.PLACEHOLDER_NOTICE])


def plan_trial(result: Dict[str, Any], pid: str) -> Dict[str, Any]:
    """方案卡的試算：沿用 Step 6 貸款試算的預設條件，並以 ±0.5 個百分點比較利率變動（皆由 engine.loan_trial 計算）。"""
    kind, p = result["kind"], result["params"]
    amount = default_trial_amount(result)
    years = {"investment": p.get("loan_years"), "financing": p.get("years")}.get(kind) or 1
    rate = {"investment": p.get("loan_rate"), "financing": p.get("rate")}.get(kind) or DEFAULTS["rate_short"]
    if pid == "short_term_working_capital":  # 短期週轉金一律以 1 年、短期示意利率試算（使用者自己填的短期利率優先）
        user_short_rate = kind == "financing" and (p.get("years") or 1) <= 1 and p.get("rate")
        years, rate = 1, (p["rate"] if user_short_rate else DEFAULTS["rate_short"])
    years = int(min(max(round(years), 1), 10))
    rows = [(r, loan_trial(kind, p, result, amount, years, r)) for r in (max(rate - 0.005, 0.0), rate, rate + 0.005)]
    return {"amount": amount, "years": years, "rate": rate, "rows": rows}


def plan_card(pid: str, prod: Dict[str, Any], reason: str, result: Dict[str, Any], top: bool) -> None:
    ss = st.session_state
    prof = PROFILES.get(pid, {})
    name = prod["name"].replace("[待確認]", "").strip()
    fields = {k: v for k, v in prof.items() if k not in ("icon", "tag")}
    badges = (("<span class='hn-tag'>最適合您</span> " if top else "")
              + (f"<span class='hn-badge registry'>{ui.esc(prof['tag'])}</span> " if prof.get("tag") else "")
              + ("<span class='hn-badge default'>示意商品，名稱與條件待確認</span>" if not prod.get("verified") else ""))
    grid = "".join(f"<div class='f'><b>{ui.esc(k)}</b><span>{ui.term(v)}</span></div>" for k, v in fields.items())
    with st.container(border=True, key=f"plan_{'top_' if top else ''}{pid}"):
        is_loan = pid in LOAN_PRODUCTS
        left, right = st.columns([3, 2], gap="large") if is_loan else (st.container(), None)
        with left:
            st.markdown(f"<div class='hn-plan-head'><span class='ic'>{ui.icons.svg(prof.get('icon', 'bank'), 28)}</span>"
                        f"<span class='nm'>{ui.esc(name)}</span>{badges}</div>"
                        f"<div class='hn-plan-sum'>{ui.term(prod['summary'])}</div><div class='hn-plan-grid'>{grid}</div>"
                        f"<div class='hn-plan-why'><b>為什麼適合您：</b>{ui.term(reason)}</div>", unsafe_allow_html=True)
            label = {"預約中小企業顧問": "預約顧問了解此方案", "預約開戶／薪轉洽談": "預約開戶／薪轉洽談",
                     "預約理專或真人客服": "預約專人說明"}.get(prod["cta"], prod["cta"])
            if st.button(label, key=f"plan_cta_{pid}", type="primary" if top else "secondary"):
                ss.action = prod["cta"] if prod["cta"] in BOOKING_TYPES else None
                go(6)
        if right is not None:
            with right:
                t = plan_trial(result, pid)
                base = t["rows"][1][1]
                rows = "".join(
                    f"<tr class='{'cur' if i == 1 else ''}'><td>{fmt_pct(r, 2)}{'（試算）' if i == 1 else ''}</td>"
                    f"<td>{ui.esc(fmt_money(tr['monthly_payment']))}</td><td>{ui.esc(fmt_money(tr['total_interest']))}</td></tr>"
                    for i, (r, tr) in enumerate(t["rows"]))
                d = base["dscr"]
                st.markdown(
                    f"<div class='hn-plan-trial'><div class='h'>依您的條件試算</div>"
                    f"<div class='big'>{ui.esc(fmt_money(base['monthly_payment']))}<small style='font-size:15px'> / 月</small></div>"
                    f"<div class='sub'>借款 {ui.esc(fmt_money(base['capped_amount']))}｜{t['years']} 年｜{ui.term('本息平均攤還')}</div>"
                    f"<table><tr><th>年利率</th><th>每月還款</th><th>{ui.term('總利息')}</th></tr>{rows}</table>"
                    f"<div class='fine'>試算後 {ui.term('DSCR')} {ui.esc(fmt_ratio(d))}（銀行通常希望至少 1.25）。"
                    "利率為示意值，用來比較利率變動的影響；實際額度、利率與年限以華南銀行審核結果為準。</div></div>",
                    unsafe_allow_html=True)


def download_buttons(result: Dict[str, Any], report: Dict[str, Any], products: Dict[str, Dict[str, Any]],
                     key: str) -> None:
    name = (result["company"].get("name") or "報告").replace("/", "_")
    stamp = datetime.now().strftime("%Y%m%d")
    c1, c2, _ = st.columns([1, 1, 2])
    c1.download_button("下載報告（HTML）", data=to_html(result, report, products).encode("utf-8"),
                       file_name=f"財務建議報告_{name}_{stamp}.html", mime="text/html", key=f"dl_html_{key}",
                       use_container_width=True)
    c2.download_button("下載 Markdown", data=to_markdown(result, report, products).encode("utf-8"),
                       file_name=f"財務建議報告_{name}_{stamp}.md", mime="text/markdown", key=f"dl_md_{key}",
                       use_container_width=True)


# ---------------------------------------------------------------------------
# Step 6｜行動入口
# ---------------------------------------------------------------------------
ACTIONS = [
    # (行動 id, 圖示, 標題, 說明, 按鈕文字)
    ("trial", "calculator", "貸款試算", "調整金額、年限、利率，馬上看月付額與還款能力。", "開始試算"),
    ("預約中小企業顧問", "handshake", "預約企業金融顧問", "由顧問依這份報告，跟您討論融資規劃。", "預約顧問"),
    ("預約開戶／薪轉洽談", "building", "預約開戶／薪轉洽談", "企業開戶、薪資轉帳服務一次辦好。", "預約洽談"),
    ("預約理專或真人客服", "phone", "預約專人回電", "有任何問題，由專人回電說明。", "預約回電"),
]


def loan_trial_panel(result: Dict[str, Any]) -> None:
    kind, p = result["kind"], result["params"]
    base_amount = default_trial_amount(result)
    max_wan = int(max(base_amount * 2, 1_000_000) / 10_000)
    step_wan = 10 if max_wan > 300 else 1
    default_years = {"investment": p.get("loan_years"), "financing": p.get("years")}.get(kind) or 1
    default_rate = {"investment": p.get("loan_rate"), "financing": p.get("rate")}.get(kind) or DEFAULTS["rate_short"]
    with ui.panel("trial", "貸款試算", "calculator", "拖曳調整條件，結果由本系統財務引擎即時計算。"):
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
        st.markdown(f"<div class='warn medium' style='margin-top:12px'><div class='t'>{ui.icons.svg('info', 18)}"
                    "試算利率為示意值，不代表核貸條件</div><div class='muted'>實際額度、利率與年限，以華南銀行審核結果為準。</div></div>",
                    unsafe_allow_html=True)


def booking_panel(booking_type: str) -> None:
    ss = st.session_state
    if booking_type in ss.bookings:
        st.success(f"已為您預約「{booking_type}」，專人將於 1 個工作天內聯繫。預約編號：**{ss.bookings[booking_type]}**")
        return
    with st.form(f"form_{booking_type}", border=True):
        st.markdown(f"<div class='hn-panel-title'>{ui.icons.svg('phone', 24)}{ui.esc(booking_type)}</div>"
                    "<p class='hn-panel-desc'>聯絡資料只用於安排專人聯繫，不會提供給 AI。</p>", unsafe_allow_html=True)
        c1, c2 = st.columns(2)
        name = c1.text_input("聯絡人姓名", max_chars=30)
        phone = c2.text_input("聯絡電話", max_chars=20, placeholder="例如：0912345678 或 02-23456789")
        slot = st.selectbox("方便聯繫的時段", TIME_SLOTS)
        agree = st.checkbox(disclaimers.CONSENT_TEXT)
        st.caption(f"[個人資料告知事項]({disclaimers.PRIVACY_LINK})")
        submitted = st.form_submit_button("確認預約", type="primary")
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
    ui.headline_card(report["headline"], report["overall_light"])
    ui.heading_center("接下來，我們可以為您")
    cols = st.columns(4)
    for i, (col, (aid, icon, title, desc, cta)) in enumerate(zip(cols, ACTIONS)):
        with col:
            done = aid in ss.bookings
            selected = ss.action == aid
            if ui.selection_card(f"act{i}", icon, title + ("（已預約）" if done else ""), desc, selected, f"act_{aid}",
                                 label="查看預約" if done else cta, selected_label="收合", on_text="目前展開"):
                ss.action = None if selected else aid
                st.rerun()
    if ss.action == "trial":
        loan_trial_panel(result)
    elif ss.action in BOOKING_TYPES:
        booking_panel(ss.action)

    ui.section("下載報告")
    download_buttons(result, report, products_map(), key="r6")
    with st.container(key="hn_actions"):
        if ui.back_button("← 回到建議報告", "s6_back"):
            go(5)
    ui.notice_band("貼心提醒", [disclaimers.REPORT_FOOTER, "本服務不會要求您提供網銀帳號密碼，也不會主動推薦您一定要申請貸款。",
                                "預約後由專人主動聯繫；如有疑問，請洽華南銀行各營業單位。"])


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
@st.dialog("線上助理", width="small")
def assistant_dialog() -> None:
    """浮動線上助理：回答操作、名詞與算法問題。對話只存在這個瀏覽器分頁，不保存、不送出公司資料。"""
    ss = st.session_state
    step = ss.step
    st.markdown("<div class='hn-assist'><div class='hn-assist-head'>操作、名詞、算法都可以問我；"
                "涉及核貸或實際利率，請改按右下角「真人客服」。</div></div>", unsafe_allow_html=True)
    msgs = ss.setdefault("assist_msgs", [])
    if not msgs:
        msgs.append({"role": "assistant", "content": f"您好，我是線上助理。您目前在「{STEPS[step]}」，有哪裡不會操作嗎？"})
    with st.container(height=300):
        for m in msgs:
            with st.chat_message(m["role"]):
                st.markdown(m["content"])
    cols = st.columns(2)
    picked = None
    for i, qq in enumerate(assistant.QUICK_QUESTIONS):
        if cols[i % 2].button(qq, key=f"assist_q_{i}", use_container_width=True):
            picked = qq
    with st.form("assist_form", clear_on_submit=True, border=False):
        c1, c2 = st.columns([4, 1.3], vertical_alignment="bottom")
        typed = c1.text_input("輸入問題", placeholder="例如：利率要填多少？", label_visibility="collapsed", max_chars=200)
        sent = c2.form_submit_button("送出", type="primary", use_container_width=True)
    question = picked or ((typed or "").strip() if sent else "")
    if question:
        msgs.append({"role": "user", "content": question})
        with st.spinner("正在整理回答…"):
            text, _src = assistant.answer(question, step, STEPS[step])
        msgs.append({"role": "assistant", "content": text})
        st.rerun(scope="fragment")
    if st.button("改找真人客服", key="assist_to_human", use_container_width=True):
        ss.open_human = True
        st.rerun()


@st.dialog("真人客服", width="small")
def human_dialog() -> None:
    ss = st.session_state
    st.markdown("<div class='hn-human'><div class='hn-human-head'>由專人主動回電，說明實際利率、額度與申辦方式。</div></div>",
                unsafe_allow_html=True)
    if ss.get("result"):
        booking_panel("預約理專或真人客服")
    else:
        st.info("完成財務分析後，可以帶著報告預約專人回電，專人會先了解您的狀況，溝通更有效率。")
    contact = "".join(f"<li>{ui.esc(k)}：{ui.esc(v)}</li>" for k, v in ui.OFFICIAL_CONTACT[1:])
    st.markdown(f"<p class='small' style='margin:10px 0 4px'><b>需要立即協助，可洽華南銀行官方客服</b>（官網公開資訊）</p>"
                f"<ul class='small' style='margin:0;padding-left:18px'>{contact}</ul>", unsafe_allow_html=True)


def floating_tools() -> None:
    """右下角浮動工具列（版面仿官網側邊工具列）。按鈕皆為原生 st.button，點擊後開啟對話視窗。"""
    ss = st.session_state
    with st.container(key="hn_fab"):
        with st.container(key="fab_ai"):
            ai = st.button("線上助理", icon=":material/forum:", key="fab_ai_btn")
        with st.container(key="fab_human"):
            human = st.button("真人客服", icon=":material/support_agent:", key="fab_human_btn")
    if ai:
        assistant_dialog()
    elif human or ss.pop("open_human", False):
        human_dialog()
    # 預約成功提示（預約可能在對話視窗中完成，視窗關閉後用 toast 告知預約編號）
    seen = ss.get("_bookings_seen", 0)
    if len(ss.bookings) > seen:
        btype, bid = list(ss.bookings.items())[-1]
        st.toast(f"已為您預約「{btype}」，預約編號 {bid}", icon=":material/check_circle:")
    ss._bookings_seen = len(ss.bookings)


STEP_TITLES = {1: "公司基本資料", 2: "選擇諮詢項目", 3: "補充決策細節", 4: "財務分析中", 5: "財務分析建議報告",
               6: "金融服務與行動方案"}


def greeting() -> str:
    h = datetime.now().hour
    return "早安" if h < 11 else ("午安" if h < 18 else "晚安")


def wizard_page() -> None:
    init_state()
    ss = st.session_state
    step = ss.step
    ui.page_width("form" if step <= 3 else "wide")
    # 由網銀帶入的客戶跳過「公司背景」：顯示為「已帶入」，而不是假裝填寫完成
    skipped = [1] if ss.authorized and step > 1 else []
    nav = ui.step_nav_html(step, STEPS, skipped=skipped)
    if step == 0:
        ui.site_top(nav_html=nav, menu=sidebar,
                    hello={"hi": greeting(), "q": "今天想評估哪一項經營決策？我們幫您把數字算清楚。"})
    else:
        title = STEP_TITLES[step]
        if step == 3 and ss.category:
            title = f"{ss.category}｜補充決策細節"
        ui.site_top(title, crumbs=[STEP_TITLES[step]], nav_html=nav, menu=sidebar)
    if step != 4:
        floating_tools()
    {0: step0, 1: step1, 2: step2, 3: step3, 4: step4, 5: step5, 6: step6}[step]()
    if step not in (5, 6):
        st.markdown("<div style='height:48px'></div>", unsafe_allow_html=True)
    ui.site_footer()


# 客戶端與理專後台兩個頁面；導覽列隱藏，理專後台以網址 /advisor 開啟（Demo 模式側邊欄也有連結）
WIZARD_PAGE = st.Page(wizard_page, title=APP_NAME, icon="📊", default=True)
ADVISOR_PAGE = st.Page("pages/1_理專後台.py", title="理專後台", icon="📋", url_path="advisor")
st.navigation([WIZARD_PAGE, ADVISOR_PAGE], position="hidden").run()
