"""Phase 3 報告頁的深化模組（只負責畫面；所有數字來自 engine/ 與 content/advisory.py）。

製造業融資：推薦資金配置 → 方案比較 → 互動融資敏感度 → 資料解鎖 → 同業 Benchmark → 華南金融服務。
一人公司取得資產：四種方案比較 → 成本 → 營收與現金流 → 交叉點與敏感度 → 推薦 → 華南金融服務或暫不申請。

Session state：本模組的 key 一律以 p3_ 開頭；拉桿 key 附上 analysis_no，重新分析後回到原本規劃。
每個 render 函式回傳 export sections（與畫面同一份計算結果），供 HTML／Markdown 下載使用。
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional

import plotly.graph_objects as go
import streamlit as st

from content import advisory, advisory_chat, advisory_explain
from content import field_spec as spec
from content.formatting import fmt_money, fmt_pct, fmt_ratio
from engine import benchmark, services
from engine.capacity import HEALTH_LABELS, health_light
from ui import components as ui

LIGHT_BY_STATUS = {True: "green", False: "red"}
SRC_TEXT = {"known": "您提供", "estimated": "估計", "assumed": "系統假設", "missing": "缺少資料", "mock": "示意資料"}


def _ver() -> str:
    ss = st.session_state
    return f"{ss.get('analysis_no', 0)}_{ss.get('p3_reset', 0)}"


def _table(head: List[str], rows: List[List[str]], cls: str = "") -> str:
    th = "".join(f"<th>{ui.esc(h)}</th>" for h in head)
    trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<div style='overflow-x:auto'><table class='hn-table {cls}'><tr>{th}</tr>{trs}</table></div>"


def _decision(title: str, body: str, light: str, bullets: Optional[List[str]] = None) -> None:
    """決策結論卡：先給結論，再給細節。light：green／yellow／red／neutral。"""
    sev = {"green": "low", "yellow": "medium", "red": "high"}.get(light, "low")
    icon = {"green": "check-circle", "yellow": "alert-circle", "red": "alert"}.get(light, "info")
    items = "".join(f"<li>{ui.term(b)}</li>" for b in (bullets or []))
    st.markdown(f"<div class='warn {sev} p3-decision'><div class='t'>{ui.icons.svg(icon, 18)}{ui.esc(title)}</div>"
                f"<div class='muted'>{ui.term(body)}</div>" + (f"<ul class='p3-list'>{items}</ul>" if items else "") + "</div>",
                unsafe_allow_html=True)


def _money(v: Optional[float]) -> str:
    return "—" if v is None else fmt_money(v)


def _pct(v: Optional[float], d: int = 1) -> str:
    return "—" if v is None else fmt_pct(v, d)


def _chips(items: List[str], kind: str) -> str:
    return "".join(f"<span class='p3-chip {kind}'>{ui.esc(spec.label(i) if i in spec.FIELDS else LABELS.get(i, i))}</span>"
                   for i in items) or "<span class='muted'>—</span>"


def _render_report_chat(kind: str, payload: Dict[str, Any], literacy: str, fp: str) -> None:
    """目前報告專用對話；以 fingerprint 隔離狀態，不加入報告匯出。"""
    ss = st.session_state
    messages_key = f"p3_chat_messages_{fp}"
    open_key = f"p3_chat_open_{fp}"
    welcome = {"role": "assistant", "content": advisory_chat.WELCOME, "source": "welcome"}
    messages = ss.setdefault(messages_key, [welcome])
    is_open = bool(ss.get(open_key, False))

    st.markdown("<div class='p3-chat-title'>針對這份建議繼續提問</div>", unsafe_allow_html=True)
    if not is_open:
        if st.button("繼續詢問這份建議", key=f"p3_chat_expand_{fp}", type="secondary"):
            ss[open_key] = True
            st.rerun()
        return

    with st.container(border=True, key=f"p3_report_chat_{kind}_{fp}"):
        top, close_col = st.columns([5, 1], vertical_alignment="center")
        top.markdown("<div class='p3-chat-intro'>可以詢問推薦理由、方案差異、主要風險與下一步；"
                     "若要改變條件，請使用互動試算重新分析。</div>", unsafe_allow_html=True)
        if close_col.button("收合", key=f"p3_chat_collapse_{fp}", use_container_width=True):
            ss[open_key] = False
            st.rerun()
        st.markdown(f"<div class='p3-chat-privacy'>{ui.icons.svg('info', 15)}"
                    f"{ui.esc(advisory_chat.PRIVACY_NOTICE)}</div>", unsafe_allow_html=True)

        with st.container(height=360, border=True, key=f"p3_chat_messages_box_{fp}"):
            for message in messages:
                with st.chat_message(message["role"]):
                    st.markdown(message["content"])
                    source = message.get("source")
                    if message["role"] == "assistant" and source and source.startswith("rule_"):
                        st.caption("目前使用規則式回答，內容仍以本次財務引擎結果為準。")

        with st.form(f"p3_chat_form_{fp}", clear_on_submit=True, border=False):
            input_col, send_col = st.columns([5, 1.2], vertical_alignment="bottom")
            typed = input_col.text_input(
                "輸入針對這份報告的問題", placeholder="例如：為什麼這個方案比較適合？",
                max_chars=advisory_chat.MAX_QUESTION_CHARS, key=f"p3_chat_input_{fp}")
            sent = send_col.form_submit_button("送出", type="primary", use_container_width=True)

        question = (typed or "").strip() if sent else ""
        if question:
            # 問題事件只在按鈕／表單送出的該次 rerun 成立；回答完成後立即 rerun，避免重複呼叫。
            history = list(messages[-advisory_chat.MAX_HISTORY_MESSAGES:])
            messages.append({"role": "user", "content": question})
            with st.spinner("正在整理回答……"):
                answer, source = advisory_chat.answer(kind, payload, literacy, history, question)
            messages.append({"role": "assistant", "content": answer, "source": source})
            ss[messages_key] = messages
            st.rerun()

        if st.button("清除對話", key=f"p3_chat_clear_{fp}", type="secondary"):
            ss[messages_key] = [welcome]
            st.rerun()


def render_personalized_explanation(kind: str, data: Dict[str, Any], literacy: str) -> List[Dict[str, Any]]:
    """按鈕觸發的 C4 白話解釋；未按不呼叫，失敗或數字未通過驗證就顯示規則式文字。"""
    payload = (advisory_explain.financing_payload(data) if kind == "financing"
               else advisory_explain.acquisition_payload(data))
    fp = advisory.fingerprint(kind, payload, literacy)
    state_key = f"p3_ai_result_{fp}"
    label = "用 AI 白話解讀這份融資建議" if kind == "financing" else "用 AI 白話解讀取得方案"
    with st.container(border=True, key=f"p3_ai_{kind}"):
        st.markdown(f"<div class='p3-ai-h'>{ui.icons.svg('info', 16)}<b>AI 個人化解釋</b>"
                    "<span class='small'>依您選擇的財務熟悉程度改寫；AI 只負責說明，所有數字仍來自引擎結果。</span></div>",
                    unsafe_allow_html=True)
        if st.button(label, key=f"p3_ai_run_{kind}_{fp}", type="secondary"):
            with st.spinner("正在整理白話說明…"):
                text, source = advisory_explain.explain(kind, payload, literacy)
                st.session_state[state_key] = {"text": text, "source": source}
        saved = st.session_state.get(state_key)
        if not saved:
            st.caption("只有按下按鈕時才會呼叫 AI；沒有設定金鑰時會立即顯示規則式說明。")
            return []
        st.markdown(saved["text"])
        if saved["source"] == "ai":
            st.caption("AI 只做白話改寫；輸出中的數字已逐一和引擎結果核對。")
        else:
            reason = {"rule_no_key": "未設定 AI", "rule_unverified": "AI 文字的數字未通過核對"}.get(
                saved["source"], "AI 暫時無法使用")
            st.caption(f"目前顯示規則式說明（{reason}），財務結論與數字不受影響。")
        _render_report_chat(kind, payload, literacy, fp)
    return [{"title": "AI 個人化解釋", "lines": [saved["text"],
             "AI 只負責白話解釋；所有數字由財務引擎計算並驗證。"]}]


LABELS = {"funding_uses": "資金用途金額（資本支出／常態與暫時周轉金）", "cash_balance": "可動用現金",
          "monthly_debt_service": "既有每月還款", "fs_history_3y": "近三年營收（2023、2024）",
          "recovery_months": "暫時周轉金回收月數"}


# ===========================================================================
# 製造業融資決策
# ===========================================================================
PLAN_KEY_ROWS = ("配置比例（自有／短／長）", "第 1 個月新增還款", "完整期間總利息", "DSCR（最低年度）", "最低現金（月份）",
                 "悲觀情境", "結果")


def plan_cells(p: Dict[str, Any]) -> Dict[str, str]:
    mr = p.get("maturity_risk")
    pess = p.get("pessimistic") or {}
    return {
        "自有資金": _money(p["own"]), "短期借款": _money(p["short"]), "長期借款": _money(p["long"]),
        "配置比例（自有／短／長）": " / ".join(f"{p['ratio'][k]:.0%}" for k in ("own", "short", "long")) if p["invest"] else "—",
        "短期利率／期間": f"{_pct(p['short_rate'], 2)}／{p['short_months']} 個月" if p["short"] > 0 else "—",
        "長期利率／期間": f"{_pct(p['long_rate'], 2)}／{p['long_years']:g} 年" if p["long"] > 0 else "—",
        "還款方式": "、".join(x for x in (p.get("short_repayment") and f"短期：{p['short_repayment']}",
                                     p.get("long_repayment") and f"長期：{p['long_repayment']}") if x) or "—",
        "第 1 個月新增還款": _money(p["monthly_payment_first"]),
        "首年還本付息": _money(p["first_year_debt_service"]),
        "完整期間總利息": _money(p["total_interest"]),
        "既有＋新增每月還款": _money(p["total_monthly_debt_first"]),
        "DSCR（最低年度）": fmt_ratio(p["dscr"]) if p["dscr"] is not None else "無還款",
        "最低現金（月份）": f"{_money(p['min_cash'])}（第 {p['min_month']} 個月）",
        "低於安全水位": "是" if p["below_safety"] else "否",
        "短期到期風險": ("需注意" if mr and not mr["ok"] else ("無" if not mr else "可支應")),
        "悲觀情境": ("仍可行" if pess.get("feasible") else "不可行") if pess else "—",
        "結果": "符合限制" if p["feasible"] else "不適用：" + "；".join(p["not_ok_reasons"]),
    }


def render_financing(result: Dict[str, Any], advice: Dict[str, Any]) -> List[Dict[str, Any]]:
    """推薦資金配置＋方案比較。回傳 export sections。"""
    rec, status = advice["recommended"], advice["status"]
    inp = advice["inputs"]
    ui.section("推薦資金配置", f"總資金需求 {fmt_money(inp['need'])}＝資本支出 {fmt_money(inp['capex'])}＋常態周轉金 "
                              f"{fmt_money(inp['permanent_wc'])}＋暫時周轉金 {fmt_money(inp['temporary_wc'])}。")
    export_lines: List[str] = []
    if status == "none":
        _decision("目前不建議新增融資", "依目前假設，沒有任何融資配置能同時維持現金安全水位與償債能力。", "red",
                  advice["direction"])
        export_lines += ["目前不建議新增融資。"] + advice["direction"]
    else:
        text = (f"自有資金 {fmt_money(rec['own'])}、短期借款 {fmt_money(rec['short'])}"
                + (f"（{rec['short_months']} 個月，{rec['short_repayment']}）" if rec["short"] > 0 else "")
                + f"、長期借款 {fmt_money(rec['long'])}" + (f"（{rec['long_years']:g} 年）" if rec["long"] > 0 else "") + "。")
        if status == "conditional":
            _decision("條件式建議（資料不足，先看方向）", "以下配置使用了系統假設，補充資料後才是精確配置：" + text, "yellow",
                      advice["direction"])
        else:
            pess = rec.get("pessimistic") or {}
            bullets = list(rec.get("reasons", []))
            if pess and not pess.get("feasible"):
                bullets.append("悲觀情境（營收 −20%、成本 +10%、延後 6 個月、利率 +1%）下此配置不符合限制，"
                               "建議預留周轉額度或分階段投資。")
            _decision("建議的資金配置", text, "yellow" if pess and not pess.get("feasible") else "green", bullets)
        fig = go.Figure()
        for k, name, color in (("own", "自有資金", "#9AA5AE"), ("short", "短期借款", "#B69A60"), ("long", "長期借款", "#42515B")):
            fig.add_bar(y=["推薦配置"], x=[rec[k] / 10_000], name=name, orientation="h", marker_color=color,
                        text=[f"{rec[k] / 10_000:,.0f} 萬"], textposition="inside")
        fig.update_layout(barmode="stack", height=150, margin=dict(l=10, r=10, t=10, b=10), xaxis_title="萬元",
                          legend=dict(orientation="h", y=-0.5), plot_bgcolor="#fff", paper_bgcolor="#fff",
                          font=dict(family="Noto Sans TC, sans-serif"))
        st.plotly_chart(fig, use_container_width=True, config=ui.CHART_CONFIG)
        export_lines.append(("條件式建議：" if status == "conditional" else "建議配置：") + text)
        export_lines += rec.get("reasons", [])
    src = [f"既有營業現金流：{advice['ocf_text']}"] + advice["assumptions"] + advice["notes"]
    st.caption("資料來源與假設：" + "；".join(src) + "。DSCR 門檻 1.0／1.25 為系統示意值，不代表華南銀行核貸標準。")

    ui.section("融資方案比較", "同一份月度現金流下比較；兩筆借款的還款已合併，既有營業現金流與既有債務只計一次。")
    plans = advice["plans"] + ([dict(rec, label="推薦配置")] if rec else [])
    cells = [plan_cells(p) for p in plans]
    keys = list(cells[0])
    head = ["項目"] + [p["label"] for p in plans]
    rows = [[ui.esc(k)] + [ui.esc(c[k]) for c in cells] for k in keys]
    # 先看決策重點，完整明細（利率、還款方式、首年還本付息等）收在展開區
    key_rows = [r for k, r in zip(keys, rows) if k in PLAN_KEY_ROWS]
    st.markdown(_table(head, key_rows, "p3-plan-table"), unsafe_allow_html=True)
    with st.expander(f"查看完整比較（共 {len(keys)} 項：利率、期間、還款方式、首年還本付息…）", icon=":material/table_view:"):
        st.markdown(_table(head, rows, "p3-plan-table"), unsafe_allow_html=True)
    fig = go.Figure()
    fig.add_bar(x=[p["label"] for p in plans], y=[p["min_cash"] / 10_000 for p in plans], name="最低現金（萬元）",
                marker_color=["#18794E" if p["feasible"] else "#B42318" for p in plans])
    fig.add_hline(y=inp["safety"] / 10_000, line_dash="dash", line_color="#A15C00",
                  annotation_text=f"安全水位 {inp['safety'] / 10_000:,.0f} 萬", annotation_position="top left")
    fig.update_layout(height=300, margin=dict(l=10, r=10, t=30, b=10), yaxis_title="最低現金（萬元）",
                      title=dict(text="各方案未來最低現金（綠＝符合限制、紅＝不適用）", font=dict(size=14)),
                      plot_bgcolor="#fff", paper_bgcolor="#fff", font=dict(family="Noto Sans TC, sans-serif"))
    st.plotly_chart(fig, use_container_width=True, config=ui.CHART_CONFIG)
    return [{"title": "推薦資金配置", "lines": export_lines + ["資料來源與假設：" + "；".join(src)]},
            {"title": "融資方案比較", "head": head, "rows": [[k] + [c[k] for c in cells] for k in keys],
             "lines": ["DSCR 門檻為系統示意值，不代表華南銀行核貸標準。"]}]


def render_financing_whatif(result: Dict[str, Any], extra: Dict[str, Any], l3: Dict[str, Any],
                            advice: Dict[str, Any]) -> None:
    """互動融資敏感度：調整結構與營運假設，即時重算並反推理論承受能力。"""
    inp = advice["inputs"]
    rec = advice["recommended"] or {"own": 0.0, "short": 0.0, "long": inp["need"]}
    v = _ver()
    k = lambda n: f"p3_fw_{n}_{v}"  # noqa: E731
    ui.section("互動融資敏感度", "拖曳拉桿調整資金結構與營運假設；數字由同一套融資引擎即時重算。")
    with st.container(border=True, key="p3_fin_whatif"):
        c1, c2 = st.columns(2)
        to_wan = lambda x: int(round(x / 10_000))  # noqa: E731
        with c1:
            st.markdown("**資金結構**")
            own_max = to_wan(min(inp["cash"], inp["need"]))
            own = st.slider("自有資金（萬元）", 0, max(own_max, 1), min(to_wan(rec["own"]), own_max), key=k("own")) * 10_000
            borrow = max(inp["need"] - own, 1.0)
            share0 = int(round(rec["short"] / borrow * 100)) if inp["need"] > own else 0
            share = st.slider("借款中短期的比例（%）", 0, 100, min(share0, 100), step=5, key=k("share"),
                              help="短期借款最多支應暫時周轉金；超過的部分仍以長期借款計算（期限匹配）。") / 100
            # 初始值＝推薦配置，讓試算從推薦方案出發（與上方表格、金融服務卡片一致）
            ly0 = rec.get("long_years") or inp["long_years"]
            sm0 = rec.get("short_months") or inp["short_months"]
            long_years = st.slider("長期借款年限（年）", 1, 10, int(min(max(round(ly0), 1), 10)), key=k("ly"))
            short_months = st.slider("短期借款期間（月）", 1, 12, int(sm0), key=k("sm"))
            short_rate = st.slider("短期利率（%）", 0.0, 10.0, float(round(inp["short_rate"] * 100, 2)), 0.05, key=k("sr")) / 100
            long_rate = st.slider("長期利率（%）", 0.0, 10.0, float(round(inp["long_rate"] * 100, 2)), 0.05, key=k("lr")) / 100
        with c2:
            st.markdown("**營運假設**")
            rev = st.slider("預期新增年營收（萬元）", 0, max(to_wan(inp["delta_revenue"]) * 2, 100),
                            to_wan(inp["delta_revenue"]), key=k("rev")) * 10_000
            gm = st.slider("新增營收毛利率（%）", 1, 95, int(round(inp["gross_margin"] * 100)), key=k("gm")) / 100
            delay = st.slider("營收延後幾個月實現", 0, 12, 0, key=k("delay"))
            fixed = st.slider("新增年固定營運成本（萬元）", 0, max(to_wan(inp["delta_fixed"]) * 3, 100),
                              to_wan(inp["delta_fixed"]), key=k("fixed")) * 10_000
        ov = {"short_rate": short_rate, "long_rate": long_rate, "long_years": float(long_years), "short_months": short_months,
              "delta_revenue": rev, "gross_margin": gm, "delta_fixed": fixed}
        out = advisory.custom_plan(result, extra, l3, own=own, short_share=share, overrides=ov, delay_months=delay)
        p = out["plan"]
        cols = st.columns(5)
        for col, (name, val) in zip(cols, (("第 1 個月新增還款", _money(p["monthly_payment_first"])),
                                            ("完整期間總利息", _money(p["total_interest"])),
                                            ("DSCR（最低年度）", fmt_ratio(p["dscr"]) if p["dscr"] is not None else "無還款"),
                                            ("最低現金", _money(p["min_cash"])),
                                            ("資金缺口", _money(p["shortfall"]) if p["shortfall"] > 0 else "無"))):
            col.markdown(f"<div class='kpi'><div class='l'>{ui.esc(name)}</div><div class='n p3-n'>{ui.esc(val)}</div></div>",
                         unsafe_allow_html=True)
        if p["feasible"]:
            st.markdown(f"整體：{ui.light_badge('green')} 符合現金安全水位、償債能力與期限匹配限制。", unsafe_allow_html=True)
        else:
            st.markdown(f"整體：{ui.light_badge('red')} " + ui.esc("；".join(p["not_ok_reasons"])), unsafe_allow_html=True)
        r = p.get("reverse")
        if r:
            lines = []
            if r.get("max_borrowing") is not None:
                lines.append(f"可負擔的最高新增借款：約 {fmt_money(r['max_borrowing'])}（維持目前長短期比例）")
            if r.get("max_rate_add") is None:
                lines.append("目前結構已不符合限制，無法反推可承受利率。")
            else:
                cap = "（已達試算上限 20%）" if r.get("rate_capped") else ""
                lines.append(f"其他條件不變，利率最多可再上升約 {r['max_rate_add']:.2%}{cap}")
            lines.append("最低需要的自有資金：" + (fmt_money(r["min_own_funds"]) if r.get("min_own_funds") is not None
                                                   else "在可動用範圍內找不到可行的自有資金"))
            lines.append("目前結構下至少需要的新增年營收：" + (fmt_money(r["min_revenue"]) if r.get("min_revenue") is not None
                                                          else "提高營收仍無法符合限制"))
            st.markdown("**反推結果**\n\n" + "\n".join(f"- {x}" for x in lines))
            st.caption(r["note"])
        if st.button("回到推薦配置", key=k("reset"), icon=":material/restart_alt:"):
            st.session_state.p3_reset = st.session_state.get("p3_reset", 0) + 1
            st.rerun()


# ---------------------------------------------------------------------------
# 漸進式揭露（製造業融資）
# ---------------------------------------------------------------------------
def _field_input(fid: str, key: str) -> Any:
    meta = spec.FIELDS.get(fid, {})
    label = meta.get("q") or spec.label(fid)
    t = meta.get("type", "money")
    if t == "percent":
        v = st.number_input(label + "（%）", min_value=0.0, max_value=100.0, value=None, step=0.5, key=key,
                            placeholder="請輸入百分比")
        return None if v is None else v / 100
    if t in ("int",):
        v = st.number_input(label + (f"（{meta.get('unit')}）" if meta.get("unit") else ""), min_value=0,
                            max_value=int(meta.get("max", 10**10)), value=None, step=1, key=key, placeholder="請輸入")
        return v
    v = st.number_input(label + "（元）", min_value=None if meta.get("allow_negative") else 0, value=None, step=10_000,
                        format="%d", key=key, placeholder="請輸入金額")
    return v


def _card_result(card: Dict[str, Any]) -> str:
    r = card.get("result")
    cid = card["id"]
    if r is None:
        return ""
    if cid == "mix":
        rec = r.get("recommended")
        return "已計算，內容見「資金配置建議」的推薦資金配置。" if rec else "已計算：目前沒有符合限制的融資配置。"
    if cid == "wc_gap":
        return (f"營運資金需求 {fmt_money(r['nwc'])}；可用現金（扣安全水位）{fmt_money(r['spare_cash'])}；"
                f"營運資金缺口 {fmt_money(r['gap'])}。{r['note']}")
    if cid == "ccc":
        if r.get("ccc") is None:
            return r["method"]
        return (f"現金轉換週期 {r['ccc']:.0f} 天（收款 {r['dso']:.0f} 天＋存貨 {r['dio']:.0f} 天 − 付款 {r['dpo']:.0f} 天）；"
                f"{r['method']}。" + ("；".join(r["proxies"]) if r["proxies"] else ""))
    if cid == "debt":
        return (f"推薦配置第 1 年 DSCR {fmt_ratio(r['dscr'])}：可供償債現金流 {fmt_money(r['cfads'])}"
                f"（營業利益＋折舊 {fmt_money(r['existing_cfads'])}＋新增營收 EBITDA {fmt_money(r['incremental_ebitda'])}）"
                f" ÷ 既有＋新增還本付息 {fmt_money(r['debt_service'])}（自償性短期借款本金不計入，到期還本另由現金水位檢查）。")
    if cid == "health":
        parts = []
        for mid, m in r.items():
            if mid not in HEALTH_LABELS:
                continue
            name, _, unit = HEALTH_LABELS[mid]
            if m["value"] is None:
                parts.append(f"{name}：{'不適用' if m['status'] == 'na' else '資料不足'}")
            else:
                val = f"{m['value']:.0%}" if unit == "%" else f"{m['value']:.2f} 倍"
                parts.append(f"{name}：{val}（{ {'green': '良好', 'yellow': '注意', 'red': '警示'}.get(health_light(mid, m['value']), '參考') }）")
        return "；".join(parts)
    if cid == "expansion":
        return (f"新增產出 {r['new_output']:,.0f} 單位／年，推算新增營收 {fmt_money(r['incremental_revenue'])}，"
                f"邊際貢獻 {fmt_money(r['contribution'])}。{r['note']}")
    if cid == "trend":
        return "已解鎖，內容見「同業比較」。" if r.get("available") else r["text"]
    return ""


def _detail_lines(card: Dict[str, Any]) -> List[str]:
    """把已解鎖分析的主要計算拆成可閱讀的明細；不在 UI 重新計算數字。"""
    r, cid = card.get("result") or {}, card["id"]
    if cid == "mix":
        rec = r.get("recommended") or {}
        if not rec:
            return ["目前沒有同時符合現金安全水位與償債限制的配置。"]
        return [f"建議自有資金：{fmt_money(rec.get('own', 0))}",
                f"建議短期資金：{fmt_money(rec.get('short', 0))}",
                f"建議長期資金：{fmt_money(rec.get('long', 0))}",
                f"第一年 DSCR：{fmt_ratio(rec.get('dscr'))}",
                f"最低現金水位：{fmt_money(rec.get('min_cash', 0))}"]
    if cid == "wc_gap":
        return [f"營運資金需求：{fmt_money(r.get('nwc', 0))}", f"可用現金（扣除安全水位）：{fmt_money(r.get('spare_cash', 0))}",
                f"未使用短期額度：{fmt_money(r.get('unused_credit', 0))}", f"營運資金缺口：{fmt_money(r.get('gap', 0))}", r.get("note", "")]
    if cid == "ccc":
        if r.get("ccc") is None:
            return [r.get("method", "目前資料不足，無法計算。")]
        return [f"應收帳款天數：{r.get('dso', 0):.0f} 天", f"存貨天數：{r.get('dio', 0):.0f} 天",
                f"應付帳款天數：{r.get('dpo', 0):.0f} 天", f"現金轉換週期：{r.get('ccc', 0):.0f} 天",
                r.get("method", "")] + list(r.get("proxies") or [])
    if cid == "debt":
        return [f"可供償債現金流：{fmt_money(r.get('cfads', 0))}", f"既有營運現金流：{fmt_money(r.get('existing_cfads', 0))}",
                f"新增營收 EBITDA：{fmt_money(r.get('incremental_ebitda', 0))}",
                f"既有與新增還本付息：{fmt_money(r.get('debt_service', 0))}", f"DSCR：{fmt_ratio(r.get('dscr'))}"]
    if cid == "health":
        lines = []
        for mid, metric in r.items():
            if mid not in HEALTH_LABELS:
                continue
            name, _, unit = HEALTH_LABELS[mid]
            value = metric.get("value")
            shown = "資料不足／不適用" if value is None else (f"{value:.0%}" if unit == "%" else f"{value:.2f} 倍")
            lines.append(f"{name}：{shown}")
        return lines
    if cid == "expansion":
        return [f"預估新增產出：{r.get('new_output', 0):,.0f} 單位／年", f"推算新增營收：{fmt_money(r.get('incremental_revenue', 0))}",
                f"邊際貢獻：{fmt_money(r.get('contribution', 0))}", r.get("note", "")]
    if cid == "trend":
        if not r.get("available"):
            return [r.get("text", "目前無法產生同業比較。")]
        proj = r.get("projection") or {}
        hist = proj.get("history") or {}
        years = "、".join(f"{y} 年 {fmt_money(v)}" for y, v in sorted(hist.items()))
        gain = (proj.get("gain") or {}).get("2028")
        gain_pct = (proj.get("gain_pct") or {}).get("2028")
        lines = [f"已取得的營收歷史：{years}。" if years else "已取得多年度營收資料。"]
        if gain is not None:
            lines.append(f"2028 年執行決策的基準情境比維持現況多 {fmt_money(gain)}營收"
                         + (f"（{gain_pct:.1%}）" if gain_pct is not None else "") + "。")
        lines.append(f"已比較 {len(r.get('position_now') or [])} 項財務指標的模擬同業百分位。")
        return lines
    return [_card_result(card)]


@st.dialog("進階分析詳情", width="large")
def analysis_detail_dialog(card: Dict[str, Any]) -> None:
    """桌面版置中、手機版由 Streamlit 自動使用接近全螢幕的詳情視窗。"""
    st.markdown("<div class='p3-analysis-dialog'></div>", unsafe_allow_html=True)
    st.subheader(card["name"])
    st.markdown(_card_result(card))
    st.divider()
    st.markdown("**計算明細**")
    for line in _detail_lines(card):
        if line:
            st.markdown(f"- {line}")
    have = [spec.label(f) if f in spec.FIELDS else LABELS.get(f, f) for f in card.get("have", [])]
    if have:
        st.caption("本項分析使用的客戶資料：" + "、".join(have) + "。")
    st.info("這是依本次輸入與示意情境產生的決策分析，不代表銀行核貸結果；實際條件仍以最後簽訂之合約為準。")


def render_disclosure(cards: List[Dict[str, Any]], on_save: Callable[[Dict[str, Any]], None],
                      upload_panel: Optional[Callable[[], None]] = None) -> List[Dict[str, Any]]:
    """第一部分：目前可提供的分析；第二部分：補充資料後可解鎖的進階分析（每張卡片獨立）。"""
    ss = st.session_state
    done = [c for c in cards if c["complete"]]
    todo = [c for c in cards if not c["complete"]]
    ui.section("目前可提供的分析", f"資料已足夠、已經計算的進階分析（{len(done)}／{len(cards)} 項）。")
    if done:
        # 主畫面只保留關鍵摘要；每一項的計算明細放進懸浮視窗，避免報告頁過長。
        ordered = sorted(done, key=lambda c: c["id"] in ("mix", "trend"))
        cols = st.columns(2)
        for i, c in enumerate(ordered):
            with cols[i % 2], st.container(border=True, key=f"p3_done_{c['id']}"):
                st.markdown(f"<div class='p3-done'>{ui.icons.svg('check-circle', 16)}<b>{ui.esc(c['name'])}</b>"
                            f"<div class='muted'>{ui.term(_card_result(c))}</div></div>", unsafe_allow_html=True)
                if st.button("查看詳細分析", key=f"p3_detail_{c['id']}", use_container_width=True):
                    analysis_detail_dialog(c)
    else:
        st.caption("目前還沒有可以計算的進階分析；補充下方資料後即可解鎖。")
    ui.section("補充資料後可解鎖的進階分析", "每一項分析需要的資料不同，可以只補充您手邊有的。未提供的資料不會被當成 0。")
    if upload_panel is not None:
        if st.toggle("有財報嗎？上傳後自動帶入進階資料", key="p3_show_upload"):
            with st.container(border=True, key="p3_upload"):
                upload_panel()
    declined = ss.setdefault("p3_declined", set())
    cols = st.columns(2)
    for i, c in enumerate(todo):
        with cols[i % 2], st.container(border=True, key=f"p3_card_{c['id']}"):
            pct = int(round(c["completeness"] * 100))
            st.markdown(
                f"<div class='p3-card-h'><b>{ui.esc(c['name'])}</b><span class='p3-pct'>資料完整度 {pct}%</span></div>"
                f"<div class='hn-bar'><i style='width:{pct}%'></i></div>"
                f"<div class='p3-row'><span class='small'>已取得：</span>{_chips(c['have'], 'have')}</div>"
                f"<div class='p3-row'><span class='small'>尚缺少：</span>{_chips(c['missing'], 'miss')}</div>"
                f"<div class='small' style='margin:6px 0'>補充的價值：{ui.esc(c['value'])}</div>", unsafe_allow_html=True)
            if c["id"] in declined:
                st.caption("您已選擇暫時不提供；其他分析不受影響。")
                if st.button("改為補充資料", key=f"p3_undecline_{c['id']}"):
                    declined.discard(c["id"])
                    st.rerun()
                continue
            st.markdown("<div class='p3-blur' aria-hidden='true'><i></i><i></i><i></i><span>補充資料後顯示分析結果</span></div>",
                        unsafe_allow_html=True)
            b1, b2 = st.columns(2)
            if b1.button("補充資料", key=f"p3_open_{c['id']}", type="primary", use_container_width=True):
                ss.p3_open = None if ss.get("p3_open") == c["id"] else c["id"]
                st.rerun()
            if b2.button("暫時不提供", key=f"p3_decline_{c['id']}", use_container_width=True):
                declined.add(c["id"])
                ss.p3_open = None
                st.rerun()
            if ss.get("p3_open") == c["id"]:
                with st.form(f"p3_form_{c['id']}", border=False):
                    vals: Dict[str, Any] = {}
                    for fid in c["missing"]:
                        if fid == "fs_history_3y":
                            history = st.session_state.get("l3", {}).get("fs_history_3y", {}) or {}
                            a, b = st.columns(2)
                            vals["fs_history_3y"] = {
                                "2023": a.number_input("2023 年營收（元）", min_value=1, value=_positive_history_value(history, "2023"), step=100_000, format="%d",
                                                       key=f"p3_in_{c['id']}_h23", placeholder="請輸入大於 0 的營收"),
                                "2024": b.number_input("2024 年營收（元）", min_value=1, value=_positive_history_value(history, "2024"), step=100_000, format="%d",
                                                       key=f"p3_in_{c['id']}_h24", placeholder="請輸入大於 0 的營收")}
                        elif fid == "funding_uses":
                            st.caption("資金用途金額請回到「財務數據」頁修改。")
                        elif fid in spec.FIELDS or fid in ("recovery_months",):
                            vals[fid] = _field_input(fid, f"p3_in_{c['id']}_{fid}")
                    for fid in c.get("optional", []):
                        if fid in spec.FIELDS and fid not in c["have"]:
                            vals[fid] = _field_input(fid, f"p3_in_{c['id']}_{fid}")
                    saved = st.form_submit_button("儲存並重新計算", type="primary")
                if saved:
                    on_save(vals)
    export = [{"title": "進階分析資料完整度",
               "head": ["分析", "資料完整度", "尚缺少"],
               "rows": [[c["name"], f"{c['completeness']:.0%}",
                         "、".join(spec.label(f) if f in spec.FIELDS else LABELS.get(f, f) for f in c["missing"]) or "—"]
                        for c in cards],
               "lines": [f"{c['name']}：{_card_result(c)}" for c in done]}]
    return export


# ---------------------------------------------------------------------------
# 同業 Benchmark
# ---------------------------------------------------------------------------
def _positive_history_value(history: Dict[str, Any], year: str) -> Optional[int]:
    """舊工作階段可能留有 0／負數／非有限值；表單以空白呈現，讓使用者可以修正。"""
    value = history.get(year)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value)) and value > 0:
        return int(value)
    return None


def benchmark_supplement_form(on_save: Callable[[Dict[str, Any]], None]) -> None:
    """直接在同業比較分頁補資料，避免切換分頁後使用者看不到表單。"""
    history = st.session_state.get("l3", {}).get("fs_history_3y", {}) or {}
    with st.container(border=True, key="p3_benchmark_history_box"):
        st.markdown("#### 補充近三年營收")
        st.caption("請提供 2023、2024 年營收；2025 年會使用目前公司資料。營收必須大於 0，缺值不會當成 0。")
        with st.form("p3_benchmark_history_form"):
            a, b = st.columns(2)
            y23 = a.number_input("2023 年營收（元）", min_value=1, value=_positive_history_value(history, "2023"), step=100_000,
                                 format="%d", key="p3_benchmark_h23", placeholder="請輸入大於 0 的營收")
            y24 = b.number_input("2024 年營收（元）", min_value=1, value=_positive_history_value(history, "2024"), step=100_000,
                                 format="%d", key="p3_benchmark_h24", placeholder="請輸入大於 0 的營收")
            saved = st.form_submit_button("儲存並產生同業比較", type="primary", use_container_width=True)
        if saved:
            if y23 is None or y24 is None:
                st.error("請完整填寫 2023、2024 年營收。")
            else:
                on_save({"fs_history_3y": {"2023": y23, "2024": y24}})
        if st.button("收合", key="p3_benchmark_close"):
            st.session_state.p3_benchmark_open = False
            st.rerun()


def render_benchmark(trend_card: Dict[str, Any], on_save: Callable[[Dict[str, Any]], None]) -> List[Dict[str, Any]]:
    ui.section("同業比較（合成示意資料）", benchmark.DISCLAIMER)
    trend = trend_card.get("result") if trend_card else None
    if not trend:
        missing = "、".join(spec.label(f) if f in spec.FIELDS else LABELS.get(f, f)
                           for f in (trend_card or {}).get("missing", ["fs_history_3y"]))
        st.info(f"同業比較尚未產生。請先補充：{missing}。2025 年營收會使用目前公司資料，不會把缺值當成 0。")
        if st.button("補充近三年營收", key="p3_benchmark_supply", type="primary"):
            st.session_state.p3_benchmark_open = True
        if st.session_state.get("p3_benchmark_open"):
            benchmark_supplement_form(on_save)
        return [{"title": "同業比較", "lines": ["尚未提供 2023、2024 年營收，未進行同業比較。", benchmark.DISCLAIMER]}]
    if not trend.get("available"):
        st.info(trend["text"])
        return [{"title": "同業比較", "lines": [trend["text"], benchmark.DISCLAIMER]}]
    proj, peers = trend["projection"], trend["peers"]
    hist = proj["history"]
    base_year = sorted(hist)[0]
    base = hist[base_year]

    # 圖一只回答「過去表現相對同業如何」，避免把預測情境混進歷史資料。
    history_years = [y for y in ("2023", "2024", "2025") if y in hist]
    history_fig = go.Figure()
    history_fig.add_scatter(x=history_years, y=[peers[y]["p75"] for y in history_years],
                            line=dict(width=0), showlegend=False, hoverinfo="skip")
    history_fig.add_scatter(x=history_years, y=[peers[y]["p25"] for y in history_years], fill="tonexty",
                            fillcolor="rgba(154,165,174,.25)", line=dict(width=0), name="模擬同業 P25–P75")
    history_fig.add_scatter(x=history_years, y=[peers[y]["p50"] for y in history_years], name="模擬同業中位數",
                            line=dict(color="#9AA5AE", dash="dot", width=2))
    history_fig.add_scatter(x=history_years, y=[hist[y] / base * 100 for y in history_years], name="貴公司（實際）",
                            line=dict(color="#212529", width=3), mode="lines+markers")
    history_fig.update_layout(height=340, margin=dict(l=10, r=10, t=50, b=10),
                              yaxis_title=f"營收指數（{base_year} = 100）",
                              title=dict(text="歷史營收：貴公司 vs. 模擬同業", font=dict(size=15)),
                              legend=dict(orientation="h", y=-0.2), plot_bgcolor="#fff", paper_bgcolor="#fff",
                              font=dict(family="Noto Sans TC, sans-serif"))
    st.plotly_chart(history_fig, use_container_width=True, config=ui.CHART_CONFIG)
    st.caption("這張圖只使用實際歷史營收；灰色區間代表模擬同業 P25–P75。")

    # 圖二只回答「做決策與不做決策，未來差多少」；樂觀與悲觀改畫成範圍，減少線條干擾。
    future_years = ["2025", "2026", "2027", "2028"]
    status_quo = {"2025": hist["2025"], **proj["status_quo"]}
    invest_base = {"2025": hist["2025"], **{y: proj["invest"][y]["base"] for y in proj["invest"]}}
    invest_low = {"2025": hist["2025"], **{y: proj["invest"][y]["pessimistic"] for y in proj["invest"]}}
    invest_high = {"2025": hist["2025"], **{y: proj["invest"][y]["optimistic"] for y in proj["invest"]}}
    future_fig = go.Figure()
    future_fig.add_scatter(x=future_years, y=[invest_high[y] / base * 100 for y in future_years],
                           line=dict(width=0), showlegend=False, hoverinfo="skip")
    future_fig.add_scatter(x=future_years, y=[invest_low[y] / base * 100 for y in future_years], fill="tonexty",
                           fillcolor="rgba(179,0,14,.12)", line=dict(width=0), name="執行決策可能範圍（悲觀–樂觀）")
    future_fig.add_scatter(x=future_years, y=[status_quo[y] / base * 100 for y in future_years], name="維持現況",
                           line=dict(color="#42515B", dash="dash", width=2), mode="lines+markers")
    future_fig.add_scatter(x=future_years, y=[invest_base[y] / base * 100 for y in future_years], name="執行決策（基準）",
                           line=dict(color="#B3000E", width=3), mode="lines+markers")
    future_fig.add_scatter(x=future_years, y=[peers[y]["p50"] for y in future_years], name="模擬同業中位數",
                           line=dict(color="#9AA5AE", dash="dot", width=2))
    future_fig.update_layout(height=340, margin=dict(l=10, r=10, t=50, b=10),
                             yaxis_title=f"營收指數（{base_year} = 100）",
                             title=dict(text="未來營收：執行決策 vs. 維持現況", font=dict(size=15)),
                             legend=dict(orientation="h", y=-0.2), plot_bgcolor="#fff", paper_bgcolor="#fff",
                             font=dict(family="Noto Sans TC, sans-serif"))
    st.plotly_chart(future_fig, use_container_width=True, config=ui.CHART_CONFIG)
    st.caption("紅色區間是悲觀至樂觀情境；紅色實線是基準情境。預測不是保證結果。")

    gain = proj["gain"]["2028"]
    st.markdown(f"<div class='p3-done'>{ui.icons.svg('chart', 16)}<b>2028 年預期改善</b><div class='muted'>"
                f"執行投資（基準）比維持現況多 {fmt_money(gain)} 營收（{_pct(proj['gain_pct']['2028'])}）。"
                f"營收成長來自「設備／產能 → 新增訂單與產出」，不是融資金額本身。</div></div>", unsafe_allow_html=True)
    if proj.get("consistency"):
        st.caption(proj["consistency"]["text"])
    rows, export_rows = [], []
    after = {r["metric"]: r for r in trend["position_after"]}
    for r in trend["position_now"]:
        a = after[r["metric"]]
        fmt = (lambda x: "—" if x is None else (f"{x:.0f} 天" if r["unit"] == "天" else
                                               (f"{x:.2f} 倍" if r["unit"] == "倍" else f"{x:.1%}")))
        rank = "—" if r["rank"] is None else f"P{r['rank']:.0f}"
        rows.append([ui.esc(r["name"]), ui.esc(fmt(r["value"])), ui.esc(rank),
                     f"{ui.light_badge(r['light'])} {ui.esc(r['text'])}",
                     ui.esc(f"{fmt(r['p25'])}／{fmt(r['p50'])}／{fmt(r['p75'])}"),
                     ui.esc(fmt(a["value"]) if a["value"] != r["value"] else "—")])
        export_rows.append([r["name"], fmt(r["value"]), rank, r["text"], f"{fmt(r['p25'])}／{fmt(r['p50'])}／{fmt(r['p75'])}",
                            fmt(a["value"]) if a["value"] != r["value"] else "—"])
    head = ["指標", "目前", "原始百分位", "風險解讀", "同業 P25／P50／P75", "執行推薦配置後"]
    lights = [r["light"] for r in trend["position_now"]]
    good, warn = lights.count("green"), sum(x in ("yellow", "red") for x in lights)

    # 圖三把不同單位的財務指標統一換成百分位，方便快速看出相對位置；風險方向仍以顏色與下表為準。
    ranked = [r for r in trend["position_now"] if r.get("rank") is not None]
    if ranked:
        rank_colors = {"green": "#18794E", "yellow": "#D69E2E", "red": "#B42318"}
        rank_fig = go.Figure(go.Bar(
            x=[r["rank"] for r in ranked], y=[r["name"] for r in ranked], orientation="h",
            marker_color=[rank_colors.get(r["light"], "#9AA5AE") for r in ranked],
            text=[f"P{r['rank']:.0f}" for r in ranked], textposition="outside",
            hovertemplate="%{y}：P%{x:.0f}<extra></extra>",
        ))
        for x, label in ((25, "P25"), (50, "P50"), (75, "P75")):
            rank_fig.add_vline(x=x, line_width=1, line_dash="dot", line_color="#9AA5AE",
                               annotation_text=label, annotation_position="top")
        rank_fig.update_layout(height=max(360, 34 * len(ranked) + 110), margin=dict(l=10, r=45, t=55, b=20),
                               xaxis=dict(title="模擬同業原始百分位", range=[0, 105]),
                               yaxis=dict(autorange="reversed"),
                               title=dict(text="財務指標：貴公司在模擬同業中的位置", font=dict(size=15)),
                               plot_bgcolor="#fff", paper_bgcolor="#fff", showlegend=False,
                               font=dict(family="Noto Sans TC, sans-serif"))
        st.plotly_chart(rank_fig, use_container_width=True, config=ui.CHART_CONFIG)
        st.caption("百分位代表有多少比例的模擬同業低於貴公司。負債比率、現金轉換週期等指標不是越高越好，請搭配顏色與下方風險解讀。")

    if trend["worse"]:
        st.markdown(f"<div class='warn medium'><div class='t'>{ui.icons.svg('alert', 18)}可能惡化的項目</div>"
                    f"<div class='muted'>{ui.esc('、'.join(trend['worse']))}：投資後營收可能上升，但償債或流動性指標會變差。</div></div>",
                    unsafe_allow_html=True)
    with st.expander(f"查看 {len(rows)} 項指標與同業百分位（{good} 項良好、{warn} 項需注意）",
                     icon=":material/leaderboard:"):
        st.markdown(_table(head, rows), unsafe_allow_html=True)
        st.caption("原始百分位：在模擬同業中有多少比例低於貴公司；負債比率、現金轉換週期越高風險越高，因此風險解讀與百分位方向相反。")
    return [{"title": "同業比較（合成示意資料）", "head": head, "rows": export_rows,
             "lines": [f"2028 年執行投資（基準）比維持現況多 {fmt_money(gain)} 營收。"]
                      + ([f"可能惡化：{'、'.join(trend['worse'])}"] if trend["worse"] else []) + [benchmark.DISCLAIMER]}]


# ===========================================================================
# 華南金融服務（Level 3）
# ===========================================================================
def service_export_lines(match: Dict[str, Any]) -> List[str]:
    """產生不受畫面目前查看方案影響的匯出內容。"""
    lines = [match["headline"]] + match.get("advice", [])
    if match.get("plans"):
        for plan in match["plans"]:
            role = "系統建議方案" if plan["is_system_recommendation"] else "替代方案"
            if not plan["available"] and plan["key"] == "no_alternative":
                lines.append(f"{role}：目前沒有其他可行方案。{plan['summary_reason']}")
                continue
            service_name = f"；對應服務：{plan['service_name']}（{plan['provider']}）" if plan.get("service_name") else ""
            lines.append(
                f"{role}：{plan['label']}{service_name}。初期資金支出 {_money(plan.get('upfront'))}、"
                f"每月現金支出 {_money(plan.get('monthly_payment'))}、折現總成本 {_money(plan.get('pv_cost'))}、"
                f"最低現金水位 {_money(plan.get('min_cash'))}（{plan['cash_status']['text']}）。{plan['summary_reason']}")
            if plan.get("official_url"):
                lines.append(f"{role}官方來源：{plan['official_url']}（{plan['source_verified_date']} 查證）")
    else:
        for card in match["cards"]:
            lines.append(f"{card['display_name']}（{card['provider']}）：{card['why']} 示意金額 {_money(card.get('amount'))}、"
                         f"示意利率 {_pct(card.get('rate'), 2) if card.get('rate') is not None else '—'}、"
                         f"期間 {card.get('term') or '—'}；官方頁面 {card['official_url']}"
                         f"（{card['source_verified_date']} 查證）")
    lines.append(services.ILLUSTRATIVE)
    return lines


def _render_service_summary(plan: Dict[str, Any], selected: bool, state_key: str) -> None:
    state = "selected" if selected else "unselected"
    with st.container(border=True, key=f"p3_svc_summary_{state}_{plan['key']}"):
        role = (f"<span class='p3-svc-badge recommended'>{ui.icons.svg('check', 13)}系統建議</span>"
                if plan["is_system_recommendation"] else "<span class='p3-svc-badge alternative'>替代方案</span>")
        current = "<span class='p3-svc-current'>目前查看</span>" if selected else ""
        status = plan["cash_status"]
        metrics = [
            ("初期資金支出", _money(plan.get("upfront"))),
            ("每月現金支出", _money(plan.get("monthly_payment"))),
            ("折現總成本", _money(plan.get("pv_cost"))),
            ("最低現金水位", _money(plan.get("min_cash"))),
        ]
        metric_html = "".join(f"<div class='p3-svc-metric'><span>{ui.esc(k)}</span><b>{ui.esc(v)}</b></div>" for k, v in metrics)
        st.markdown(
            f"<div class='p3-svc-summary-head'><div>{role}{current}</div><h3>{ui.esc(plan['label'])}</h3></div>"
            f"<div class='p3-svc-metrics'>{metric_html}</div>"
            f"<div class='p3-svc-cash {ui.esc(status['level'])}'>{ui.esc(status['text'])}</div>"
            f"<p class='p3-svc-reason'>{ui.esc(plan['summary_reason'])}</p>", unsafe_allow_html=True)
        if selected:
            st.caption(f"目前查看：{plan['label']}")
        elif plan["available"]:
            if st.button(f"查看這個方案：{plan['label']}", key=f"p3_svc_select_{plan['key']}",
                         type="secondary", use_container_width=True):
                st.session_state[state_key] = plan["key"]
                st.rerun()
        else:
            st.caption("此摘要沒有可切換的完整方案，也不提供預約按鈕。")


def _render_service_detail(plan: Dict[str, Any], on_book: Callable[[str], None]) -> None:
    with st.container(border=True, key=f"p3_svc_detail_{plan['key']}"):
        service_name = plan.get("service_name") or plan["label"]
        provider = plan.get("provider") or "—"
        why_label = "為什麼適合" if plan["is_system_recommendation"] else "為什麼本次未優先建議"
        st.markdown(
            f"<div class='p3-svc-detail-label'>目前查看的完整方案</div>"
            f"<div class='hn-plan-head'><span class='ic'>{ui.icons.svg('bank', 26)}</span>"
            f"<span class='nm'>{ui.esc(plan['label'])}</span>"
            f"<span class='hn-badge registry'>{ui.esc(provider)}</span></div>"
            f"<div class='p3-svc-service-name'>{ui.esc(service_name)}</div>"
            f"<div class='hn-plan-why'><b>{why_label}：</b>{ui.term(plan['why'])}</div>"
            f"<div class='small' style='margin-top:6px'><b>對應資金用途：</b>{ui.esc(plan.get('use') or '—')}</div>"
            + (f"<div class='small' style='margin-top:6px'><a href='{ui.esc(plan['official_url'])}' target='_blank' rel='noopener'>"
               f"官方頁面 {ui.icons.svg('external', 13)}</a></div>" if plan.get("official_url") else ""),
            unsafe_allow_html=True)

        info = "".join(f"<li>{ui.esc(x)}</li>" for x in plan.get("official_information", []))
        if info or plan.get("confirm") or plan.get("eligibility_notes"):
            source_title = (f"官網資訊與申請前需確認（{plan['source_verified_date']} 查證）"
                            if plan.get("source_verified_date") else "方案資訊與執行前確認")
            with st.expander(source_title, icon=":material/fact_check:"):
                confirm = "、".join(plan.get("confirm", [])) or "—"
                st.markdown((f"<ul class='small p3-list'>{info}</ul>" if info else "")
                            + f"<div class='small'><b>執行前需確認：</b>{ui.esc(confirm)}；"
                              f"{ui.esc(plan.get('eligibility_notes') or '')}</div>", unsafe_allow_html=True)

        rows = [("依本次分析的資金需求", _money(plan.get("need"))),
                ("初期資金支出", _money(plan.get("upfront"))),
                ("示意融資金額", _money(plan.get("amount"))),
                ("示意利率", _pct(plan.get("rate"), 2) if plan.get("rate") is not None else "—"),
                ("示意期間", plan.get("term") or "—"),
                ("每月現金支出", _money(plan.get("monthly_payment"))),
                ("折現總成本", _money(plan.get("pv_cost"))),
                ("最低現金水位", _money(plan.get("min_cash"))),
                ("現金狀態", plan["cash_status"]["text"]),
                ("對現金流的影響", plan.get("cashflow") or "—")]
        st.markdown("<div class='hn-plan-trial p3-svc-trial'><div class='h'>依本次分析的完整示意試算</div><table>"
                    + "".join(f"<tr><td>{ui.esc(k)}</td><td>{ui.esc(v)}</td></tr>" for k, v in rows)
                    + f"</table><div class='fine'>{ui.esc(plan['illustrative_note'])}</div></div>", unsafe_allow_html=True)
        if plan.get("can_book"):
            if st.button("帶著目前查看的方案預約顧問", key=f"p3_book_{plan['product_id']}", type="primary",
                         use_container_width=True):
                on_book(f"方案：{plan['label']}／{service_name}")
        else:
            st.caption("此方案不是可申請的金融服務，因此不提供方案預約按鈕。")


def _render_acquisition_service_comparison(match: Dict[str, Any], on_book: Callable[[str], None]) -> None:
    state_key = f"p3_svc_selected_{_ver()}"
    selectable = {p["key"] for p in match["plans"] if p["available"]}
    default = match["recommended_key"]
    selected = st.session_state.get(state_key)
    if selected not in selectable | {default}:
        selected = default
        st.session_state[state_key] = selected
    with st.container(key="p3_svc_summaries"):
        columns = st.columns(2, gap="medium")
        for column, plan in zip(columns, match["plans"]):
            with column:
                _render_service_summary(plan, plan["key"] == selected, state_key)
    current = next(p for p in match["plans"] if p["key"] == selected)
    _render_service_detail(current, on_book)


def _render_legacy_service_cards(match: Dict[str, Any], on_book: Callable[[str], None]) -> None:
    for c in match["cards"]:
        with st.container(border=True, key=f"p3_svc_{c['product_id']}"):
            left, right = st.columns([3, 2], gap="large")
            info = "".join(f"<li>{ui.esc(x)}</li>" for x in c["official_information"])
            left.markdown(
                f"<div class='hn-plan-head'><span class='ic'>{ui.icons.svg('bank', 26)}</span><span class='nm'>{ui.esc(c['display_name'])}</span>"
                f"<span class='hn-badge registry'>{ui.esc(c['provider'])}</span></div>"
                f"<div class='hn-plan-why'><b>為什麼適合：</b>{ui.term(c['why'])}</div>"
                f"<div class='small' style='margin-top:6px'><b>對應資金用途：</b>{ui.esc(c['use'])}</div>"
                + (f"<div class='small'><b>搭配方式：</b>{ui.esc(c['pairing'])}</div>" if c.get("pairing") else "")
                + f"<div class='small' style='margin-top:6px'><a href='{ui.esc(c['official_url'])}' target='_blank' rel='noopener'>"
                f"華南銀行官方頁面 {ui.icons.svg('external', 13)}</a></div>", unsafe_allow_html=True)
            with left.expander(f"官網資訊與申請前需確認（{c['source_verified_date']} 查證）", icon=":material/fact_check:"):
                st.markdown(f"<ul class='small p3-list'>{info}</ul>"
                            f"<div class='small'><b>需進一步向銀行確認：</b>{ui.esc('、'.join(c['confirm']))}；"
                            f"{ui.esc(c['eligibility_notes'])}</div>", unsafe_allow_html=True)
            rows = [("依本次分析的資金需求", _money(c.get("need"))), ("建議自備款", _money(c.get("own_suggest"))),
                    ("示意融資金額", _money(c.get("amount"))),
                    ("示意利率", _pct(c.get("rate"), 2) if c.get("rate") is not None else "—"),
                    ("示意期間", c.get("term") or "—"), ("試算每月還款", _money(c.get("monthly_payment"))),
                    ("對現金流的影響", c.get("cashflow") or "—")]
            right.markdown("<div class='hn-plan-trial'><div class='h'>依本次分析的示意試算</div><table>"
                           + "".join(f"<tr><td>{ui.esc(k)}</td><td>{ui.esc(v)}</td></tr>" for k, v in rows)
                           + f"</table><div class='fine'>{ui.esc(c['illustrative_note'])}</div></div>", unsafe_allow_html=True)
            if right.button("帶著這個方案預約顧問", key=f"p3_book_{c['product_id']}", use_container_width=True):
                on_book(f"方案：{c['display_name']}")
    if not match["cards"]:
        if st.button("仍想和顧問討論（自主選擇）", key="p3_book_free"):
            on_book("自主諮詢華南金融服務")


def render_services(match: Dict[str, Any], on_book: Callable[[str], None]) -> List[Dict[str, Any]]:
    ui.heading_center("華南金融服務匹配")
    light = {"finance": "green", "cash": "green", "lease": "green", "defer": "yellow", "no_new_finance": "red"}[match["stance"]]
    _decision(match["headline"], "依本次財務引擎的計算結果挑選；切換查看不會改變系統原始建議。", light, match.get("advice"))
    if match.get("plans"):
        _render_acquisition_service_comparison(match, on_book)
    else:
        _render_legacy_service_cards(match, on_book)
    return [{"title": "華南金融服務匹配", "lines": service_export_lines(match), "replaces_products": True}]


# ===========================================================================
# 一人公司取得資產
# ===========================================================================
OPT_ROWS = [
    ("初期資金支出", "upfront", "m"), ("每月現金支出（付款）", "monthly_payment", "m"), ("累計成本", "cumulative_cost", "m"),
    ("折現總成本", "pv_cost", "m"), ("增量營收（評估期間）", "incremental_revenue", "m"),
    ("增量營運成本", "incremental_cost", "m"), ("累計增量淨現金流", "net_cash_cumulative", "m"),
    ("專案淨現值（不含融資）", "project_npv", "m"), ("企業資金淨現值（含融資）", "equity_npv", "m"),
    ("回本月份", "payback_month", "mo"), ("損益兩平所需月營收", "breakeven_monthly_revenue", "m"),
    ("最低現金（月份）", "min_cash", "cash"), ("現金低於安全水位的月數", "shortfall_months", "n"),
    ("資產所有權", "ownership", "t"), ("與最低成本方案的差額", "cost_vs_best", "m"),
]


ACQ_KEY_ROWS = ("初期資金支出", "每月現金支出（付款）", "折現總成本", "與最低成本方案的差額", "專案淨現值（不含融資）",
                "回本月份", "最低現金（月份）", "悲觀情境下現金是否足夠")


def _opt_cell(o: Dict[str, Any], key: str, kind: str) -> str:
    if not o.get("complete", True) and key not in ("ownership",):
        return "補充租金及租期後可比較" if o.get("missing_inputs") else "無法完整比較"
    v = o.get(key)
    if kind == "m":
        return _money(v)
    if kind == "mo":
        return "—" if v is None else f"第 {v} 個月"
    if kind == "cash":
        return f"{_money(o.get('min_cash'))}（第 {o.get('min_month')} 個月）"
    if kind == "n":
        return f"{len(v)} 個月" if v else "0"
    return str(v or "—")


def render_acquisition(result: Dict[str, Any], d: Dict[str, Any], *, title_prefix: str = "") -> List[Dict[str, Any]]:
    """四種取得方案比較＋成本＋現金流（不含互動拉桿）。"""
    opts = d["options"]
    rec = d["recommend"]
    label = {o["key"]: o["label"] for o in opts}
    light = "yellow" if rec == "defer" else "green"
    ui.section(f"{title_prefix}推薦決策", "依現金安全水位、淨現值與折現成本判斷。")
    _decision(f"建議：{label[rec]}", d["reason"], light,
              [f"最佳成本方案：{label.get(d['best_cost'], '—')}；最佳流動性方案：{label.get(d['best_liquidity'], '—')}。"]
              + [f"{x}" for x in d.get("assumed", [])])
    ui.section(f"{title_prefix}四種取得方式比較", f"評估期間 {d['months']} 個月、折現率 {d['discount_rate']:.0%}、稅前模型（未計算節稅效益）。")
    if not title_prefix:
        st.caption("口徑說明：上方「關鍵指標」的淨現值沿用原分析模型（稅後、固定評估年數）；本區只比較取得方式，"
                   "以資產使用期間計算稅前現金流，兩者口徑不同，數字不能直接相加或互相比較。")
    head = ["項目"] + [o["label"] + ("（建議）" if o["key"] == rec else "") for o in opts]
    rows = [[ui.esc(n)] + [ui.esc(_opt_cell(o, k, kind)) for o in opts] for n, k, kind in OPT_ROWS]
    rows.append([ui.esc("適用條件")] + [ui.esc(o["suits"]) for o in opts])
    rows.append([ui.esc("主要風險")] + [ui.esc(o["risk"]) for o in opts])
    pess = d.get("pessimistic", {})
    rows.append([ui.esc("悲觀情境下現金是否足夠")] + [ui.esc("—" if o["key"] not in pess or pess[o["key"]]["below_safety"] is None
                                                       else ("會低於安全水位" if pess[o["key"]]["below_safety"] else "仍足夠")) for o in opts])
    names = [n for n, _, _ in OPT_ROWS] + ["適用條件", "主要風險", "悲觀情境下現金是否足夠"]
    key_rows = [r for n, r in zip(names, rows) if n in ACQ_KEY_ROWS]
    st.markdown(_table(head, key_rows, "p3-plan-table"), unsafe_allow_html=True)
    if d.get("defer_note") is None:
        defer = next(o for o in opts if o["key"] == "defer")
        if defer.get("opportunity_cost") is not None:
            st.caption(f"・暫緩投資的取得成本為 0，但會放棄淨現值約 {fmt_money(defer['opportunity_cost'])} 的投資效益（機會成本），"
                       "換得保留現金的彈性；成本為 0 不代表一定是最佳方案。")
    with st.expander(f"查看完整比較（共 {len(rows)} 項：累計成本、增量營收與成本、適用條件、主要風險…）",
                     icon=":material/table_view:"):
        st.markdown(_table(head, rows, "p3-plan-table"), unsafe_allow_html=True)
        for o in opts:
            for n in o.get("notes", []):
                st.caption(f"・{o['label']}：{n}")

    cost_col, cash_col = st.columns(2, gap="large")
    with cost_col:
        ui.section(f"{title_prefix}初期成本與總成本", "")
        comp = [o for o in opts if o.get("complete")]
        fig = go.Figure()
        fig.add_bar(x=[o["label"] for o in comp], y=[o["upfront"] / 10_000 for o in comp], name="初期資金支出", marker_color="#9AA5AE")
        fig.add_bar(x=[o["label"] for o in comp], y=[(o["pv_cost"] or 0) / 10_000 for o in comp], name="折現總成本",
                    marker_color=["#B3000E" if o["key"] == rec else "#42515B" for o in comp])
        fig.update_layout(barmode="group", height=300, margin=dict(l=10, r=10, t=10, b=10), yaxis_title="萬元",
                          legend=dict(orientation="h", y=-0.2), plot_bgcolor="#fff", paper_bgcolor="#fff",
                          font=dict(family="Noto Sans TC, sans-serif"))
        st.plotly_chart(fig, use_container_width=True, config=ui.CHART_CONFIG)
    with cash_col:
        ui.section(f"{title_prefix}未來營收與現金流", "各方案在評估期間的現金水位（含既有營運與增量營收）。")
        fig = go.Figure()
        colors = {"cash": "#42515B", "loan": "#B3000E", "lease": "#B69A60", "defer": "#9AA5AE"}
        for o in comp:
            fig.add_scatter(y=[v / 10_000 for v in o["cash_path"]], x=list(range(len(o["cash_path"]))), name=o["label"],
                            line=dict(color=colors[o["key"]], width=3 if o["key"] == rec else 1.5))
        fig.add_hline(y=d["safety_level"] / 10_000, line_dash="dash", line_color="#A15C00",
                      annotation_text="安全水位", annotation_position="bottom right")
        fig.update_layout(height=320, margin=dict(l=10, r=10, t=10, b=10), xaxis_title="月份", yaxis_title="現金（萬元）",
                          legend=dict(orientation="h", y=-0.25), plot_bgcolor="#fff", paper_bgcolor="#fff",
                          font=dict(family="Noto Sans TC, sans-serif"))
        st.plotly_chart(fig, use_container_width=True, config=ui.CHART_CONFIG)
    return [{"title": f"{title_prefix}取得方式比較（{d['months']} 個月、稅前）",
             "head": ["項目"] + [o["label"] for o in opts],
             "rows": [[n] + [_opt_cell(o, k, kind) for o in opts] for n, k, kind in OPT_ROWS],
             "lines": [f"建議：{label[rec]}。{d['reason']}"] + d.get("assumed", [])}]


def render_acquisition_whatif(result: Dict[str, Any], extra: Dict[str, Any], d0: Dict[str, Any]) -> Dict[str, Any]:
    """租購敏感度：調整後即時重算四種方案，並顯示交叉點、最高可接受租金、最低營收與悲觀情境。回傳重算結果。"""
    kw = d0["inputs"]
    v = _ver()
    k = lambda n: f"p3_aw_{n}_{v}"  # noqa: E731
    ui.section("租購敏感度與成本交叉點", "調整條件後，四種方案即時重算（由財務引擎計算，不由 AI 產生）。")
    with st.container(border=True, key="p3_acq_whatif"):
        c1, c2, c3 = st.columns(3)
        price0 = kw["price"]
        with c1:
            price = st.number_input("購買金額（元）", min_value=1_000, value=int(price0), step=10_000, key=k("price"))
            down = st.number_input("自備款（元）", min_value=0, max_value=int(price), value=int(min(price - kw["loan_amount"], price)),
                                   step=10_000, key=k("down"))
            rate = st.slider("貸款利率（%）", 0.0, 10.0, float(round(kw["loan_rate"] * 100, 2)), 0.05, key=k("rate")) / 100
            years = st.slider("貸款期間（年）", 1, 30, int(max(1, round(kw["loan_years"]))), key=k("years"))
        with c2:
            rent0 = (kw["lease"] or {}).get("monthly") or 0
            rent = st.number_input("每月租金（元）", min_value=0, value=int(rent0), step=500, key=k("rent"),
                                   help="填 0 代表不比較租賃。")
            life = st.slider("使用期間（月）", 12, 240, int(kw["months"]), step=6, key=k("life"))
            salvage = st.number_input("期末殘值（元）", min_value=0, value=int(kw["salvage"] or 0), step=10_000, key=k("salvage"))
            maint = st.number_input("年維護成本（元）", min_value=0, value=int(kw["maintenance_annual"]), step=1_000, key=k("maint"))
        with c3:
            rev = st.number_input("預計新增月營收（元）", min_value=0, value=int(kw["monthly_revenue"]), step=1_000, key=k("rev"))
            cost = st.number_input("新增月營運成本（元）", min_value=0, value=int(kw["monthly_extra_cost"]), step=500, key=k("cost"))
            ramp = st.slider("第一年營收達成率（起量速度，%）", 10, 100, int(round(kw["ramp_first_year"] * 100)), 5, key=k("ramp")) / 100
        ov = {"price": float(price), "loan_amount": float(max(price - down, 0)), "loan_rate": rate, "loan_years": float(years),
              "life_years": life / 12, "salvage": float(salvage), "maintenance_annual": float(maint),
              "delta_revenue": rev * 12.0, "delta_fixed": cost * 12.0, "ramp_first_year": ramp}
        if rent > 0:
            ov.update(monthly_rent=float(rent), lease_months=(kw["lease"] or {}).get("months") or life)
        else:
            ov.update(monthly_rent=None, lease_months=None)
        d = advisory.acquisition_advice(result, extra, ov)
        label = {o["key"]: o["label"] for o in d["options"]}
        lines = [f"建議：{label[d['recommend']]}。{d['reason']}"]
        lv = d.get("lease_vs_buy")
        if lv:
            cm = lv["crossover_month"]
            lines.append("購買至少要使用 " + (f"{cm} 個月" if cm else "超過試算範圍") + " 才比租賃便宜（租購成本交叉點）。")
            lines.append(f"使用滿 {life} 個月時，最高可接受月租金約 {fmt_money(lv['max_monthly_rent'])}。")
        be = [o for o in d["options"] if o.get("breakeven_monthly_revenue")]
        if be:
            lo = min(be, key=lambda o: o["breakeven_monthly_revenue"])
            lines.append(f"最低需要的月營收：約 {fmt_money(lo['breakeven_monthly_revenue'])}（{lo['label']}，淨現值為 0 的營收）。")
        pess = d["pessimistic"].get(d["recommend"])
        if pess and d["recommend"] != "defer":
            lines.append("悲觀情境（營收 −20%、延後 6 個月、利率 +1%）下，建議方案的現金"
                         + ("會低於安全水位，需預留周轉金。" if pess["below_safety"] else "仍高於安全水位。"))
        st.markdown("\n".join(f"- {x}" for x in lines))
        if lv:
            fig = go.Figure()
            fig.add_scatter(x=[c["month"] for c in lv["curve"]], y=[c["buy"] / 10_000 for c in lv["curve"]], name="購買（折現成本）",
                            line=dict(color="#42515B"))
            fig.add_scatter(x=[c["month"] for c in lv["curve"]], y=[c["lease"] / 10_000 for c in lv["curve"]], name="租賃（折現成本）",
                            line=dict(color="#B69A60"))
            if lv["crossover_month"]:
                fig.add_vline(x=lv["crossover_month"], line_dash="dot", line_color="#B3000E",
                              annotation_text=f"交叉點：第 {lv['crossover_month']} 個月")
            fig.update_layout(height=280, margin=dict(l=10, r=10, t=10, b=10), xaxis_title="使用月數", yaxis_title="萬元",
                              legend=dict(orientation="h", y=-0.3), plot_bgcolor="#fff", paper_bgcolor="#fff",
                              font=dict(family="Noto Sans TC, sans-serif"))
            st.plotly_chart(fig, use_container_width=True, config=ui.CHART_CONFIG)
        if st.button("回到原本條件", key=k("reset"), icon=":material/restart_alt:"):
            st.session_state.p3_reset = st.session_state.get("p3_reset", 0) + 1
            st.rerun()
    d["whatif_lines"] = lines
    return d


def render_premises(result: Dict[str, Any], extra: Dict[str, Any]) -> List[Dict[str, Any]]:
    """營業場所／廠房：土地與建物分開輸入；資料不足時只提供條件式試算。"""
    ss = st.session_state
    prem = ss.setdefault("p3_premises", {})
    with st.form("p3_premises_form", border=True):
        st.markdown("**營業場所／廠房條件**（與設備模型不同：土地不折舊、建物依耐用年限遞減，不假設增值）")
        c1, c2, c3 = st.columns(3)
        fields = [("land_price", "土地價格（元）", c1), ("building_price", "建物價格（元）", c1), ("fees", "交易費用（元）", c1),
                  ("loan_amount", "貸款金額（元）", c2), ("loan_years", "貸款期間（年）", c2), ("maintenance_annual", "年修繕維護（元）", c2),
                  ("monthly_rent", "每月租金（元）", c3), ("deposit", "押金（元）", c3), ("residual", "期末資產價值（元，選填）", c3)]
        vals = {}
        for key, lbl, col in fields:
            vals[key] = col.number_input(lbl, min_value=0, value=prem.get(key), step=1 if key == "loan_years" else 10_000,
                                         key=f"p3_prem_{key}", placeholder="請輸入")
        a, b = st.columns(2)
        vals["escalation"] = a.number_input("租金每年調整率（%）", min_value=0.0, max_value=20.0,
                                            value=float(prem.get("escalation") or 0.0) * 100, step=0.5, key="p3_prem_esc") / 100
        vals["months"] = b.number_input("評估期間（月）", min_value=12, max_value=480, value=int(prem.get("months") or 120), step=12,
                                        key="p3_prem_months")
        if st.form_submit_button("試算營業場所方案", type="primary"):
            ss.p3_premises = {k: v for k, v in vals.items() if v is not None}
            st.rerun()
    d = advisory.premises_advice(result, extra, ss.p3_premises)
    if not d["available"]:
        need = {"land_price": "土地價格", "building_price": "建物價格", "monthly_rent": "每月租金"}
        st.caption("補充「" + "、".join(need[m] for m in d["missing"]) + "」後，才能比較購買與租用營業場所。")
        return [{"title": "營業場所租購比較", "lines": ["資料不足，尚未試算。"]}]
    if d.get("conditional"):
        st.markdown(f"<div class='warn medium'><div class='t'>{ui.icons.svg('info', 18)}條件式試算</div>"
                    "<div class='muted'>缺少不動產估值或修繕資料，以下結果使用系統假設，只能作為方向參考，不做確定性推薦。</div></div>",
                    unsafe_allow_html=True)
    return render_acquisition(result, d, title_prefix="營業場所：")
