"""介面元件（Design System 第 3 層）：品牌 Header、Stepper、按鈕、選擇卡、標籤、指標卡片與圖表。

所有輸出 HTML 的函式都會對文字呼叫 esc()；圖示只來自 ui/icons.py 的固定路徑。
按鈕一律使用原生 st.button，外觀以 st.container(key=...) 產生的 .st-key-* class 套用（見 style.css）。
"""
from __future__ import annotations

import base64
import html
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import plotly.graph_objects as go
import streamlit as st

from content.formatting import fmt_metric, metric_name
from ui import glossary, icons

ASSETS = Path(__file__).parent / "assets"
PRODUCT_NAME = "中小企業 AI 財務決策助理"
PROTOTYPE_NOTE = "本網頁為 2026 臺大×華南金融科技黑客松展示原型，所有帳戶與財務資料皆為虛構，非華南銀行官方服務。"
TEAM = "安啦沒問題"

# 圖表配色：基準＝官網深灰藍、樂觀＝綠、悲觀＝紅（依實體指定，不依排名）
SCENARIO_COLORS = {"optimistic": "#18794E", "base": "#42515B", "pessimistic": "#B42318"}
SCENARIO_LABELS = {"optimistic": "樂觀", "base": "基準", "pessimistic": "悲觀"}
INK, INK2, GRID, AXIS = "#212529", "#565656", "#E9ECEF", "#CED4DA"
LIGHT_LABELS = {"green": "良好", "yellow": "注意", "red": "警示", "neutral": "參考"}
FONT = "Noto Sans TC, PingFang TC, Microsoft JhengHei, sans-serif"
CHART_CONFIG = {"displayModeBar": False, "responsive": True}


def esc(text: Any) -> str:
    return html.escape(str(text))


def load_css() -> None:
    css = (Path(__file__).parent / "style.css").read_text(encoding="utf-8")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


@lru_cache(maxsize=4)
def _logo_data_uri(name: str) -> Optional[str]:
    path = ASSETS / name
    if not path.exists():
        return None
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def _brand_html(subtitle: str = "") -> str:
    logo = _logo_data_uri("logo-hncb.png")
    mark = (f'<img src="{logo}" alt="華南銀行">' if logo
            else '<span style="font-weight:700;color:var(--brand-red);font-size:22px">華南銀行</span>')
    sub = f"<small>{esc(subtitle)}</small>" if subtitle else "<small>企業金融｜黑客松展示版</small>"
    return f'<div class="hn-brand">{mark}<span class="sep"></span><div class="name">{esc(PRODUCT_NAME)}{sub}</div></div>'


def step_nav_html(current: int, labels: List[str], skipped: Iterable[int] = (), skipped_note: str = "已帶入") -> str:
    """官網式白色膠囊選單列，當作流程步驟：已完成打勾、目前步驟紅字底線、略過的步驟標示「已帶入」。
    手機版改成「步驟 x／n：名稱」＋進度條。"""
    skipped = set(skipped)
    items = []
    for i, label in enumerate(labels):
        if i == current:
            cls, mark = "now", f'<span class="no">{i + 1}</span>'
        elif i in skipped:
            cls, mark = "skipped", icons.svg("check", 15)
        elif i < current:
            cls, mark = "done", icons.svg("check", 15)
        else:
            cls, mark = "", f'<span class="no">{i + 1}</span>'
        note = f"<small>（{esc(skipped_note)}）</small>" if i in skipped and i != current else ""
        aria = ' aria-current="step"' if i == current else ""
        items.append(f'<div class="it {cls}"{aria}>{mark}{esc(label)}{note}</div>')
    pct = round((current + 1) / len(labels) * 100)
    mobile = (f'<div class="hn-nav-m"><div class="lbl">步驟 {current + 1}／{len(labels)}：<b>{esc(labels[current])}</b></div>'
              f'<div class="track"><div class="fill" style="width:{pct}%"></div></div></div>')
    return f'<nav class="hn-nav" aria-label="流程進度">{"".join(items)}</nav>{mobile}'


def site_top(title: str = "", crumbs: Iterable[str] = (), nav_html: str = "", menu=None, hello: Optional[Dict[str, Any]] = None,
             subtitle: str = "") -> None:
    """頁面頂部（官網結構）：灰藍頂部帶內含 標誌列 → 白色膠囊選單列 → 置中紅色標題＋麵包屑。
    menu：右上角要放的原生元件（例如展示工具 popover），以函式傳入。
    hello：首頁問候區 {"hi": "午安", "q": "...", "pills": [...]}，取代置中標題。"""
    with st.container(key="hn_top"):
        if menu is not None:
            c1, c2 = st.columns([5, 1.4], vertical_alignment="center")
            c1.markdown(_brand_html(subtitle), unsafe_allow_html=True)
            with c2:
                menu()
        else:
            st.markdown(_brand_html(subtitle), unsafe_allow_html=True)
        if nav_html:
            st.markdown(nav_html, unsafe_allow_html=True)
        if hello:
            pills = "".join(f'<span class="hn-pill-tag">{esc(p)}</span>' for p in hello.get("pills", []))
            st.markdown(f'<div class="hn-hello"><p class="hi">{esc(hello["hi"])}</p><p class="q">{esc(hello["q"])}</p>'
                        f'<div class="pills">{pills}</div><div class="proto">{icons.svg("info", 14)} {esc(PROTOTYPE_NOTE)}</div></div>',
                        unsafe_allow_html=True)
        elif title:
            parts = [f'{icons.svg("registry", 16)}<span>{esc(PRODUCT_NAME)}</span>']
            crumbs = list(crumbs)
            for i, c in enumerate(crumbs):
                cls = "cur" if i == len(crumbs) - 1 else ""
                parts.append(f'<span class="gt">＞</span><span class="{cls}">{esc(c)}</span>')
            st.markdown(f'<div class="hn-banner"><h1>{esc(title)}</h1><div class="rule"></div>'
                        f'<div class="hn-crumbs">{"".join(parts)}</div></div>', unsafe_allow_html=True)


OFFICIAL_CONTACT = [  # 取自華南銀行官網頁尾（公開資訊，2026-12-01）
    ("地址", "台北市信義區松仁路123號"),
    ("客戶服務專線", "(02)2181-0101"),
    ("免付費專線", "0800-487888（限市話）"),
]
OFFICIAL_SOCIAL = [
    ("#1877F2", "f", "華南銀行 小n幸福便利店", "https://www.facebook.com/hncb008"),
    ("#D62976", "IG", "華南銀行 小n生活館", "https://instagram.com/huananbank"),
    ("#06C755", "L", "華南銀行 LINE 官方帳號", "https://liff.line.me/1645278921-kWRPP32q/?accountId=huananbank"),
    ("#FF0000", "▶", "華南銀行 財不是你想的那樣", "https://youtube.com/@hncb008"),
]
OFFICIAL_LEGAL = [
    ("網站隱私權保護聲明", "https://www.hncb.com.tw/wps/portal/HNCB/footer/privacy"),
    ("資訊安全聲明", "https://www.hncb.com.tw/wps/portal/HNCB/footer/info_security"),
    ("免責聲明", "https://www.hncb.com.tw/wps/portal/HNCB/footer/disclaimer"),
    ("防制洗錢及打擊資恐專區", "https://www.hncb.com.tw/wps/portal/HNCB/footer/prevent_laundering"),
    ("機器人客服小華", "https://csrtweb.hncb.com.tw/Webhook/?eservice=Bank"),
]


def _ext(label: str, url: str, cls: str = "") -> str:
    return (f'<a class="{cls}" href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(label)}'
            f'<span class="ext">{icons.svg("external", 13)}</span></a>')


def site_footer(extra: Iterable[str] = ()) -> None:
    """官網式頁尾（三欄＋法規連結列）。聯絡資訊與連結皆指向華南銀行官方公開管道；
    不放存款保險、ISO 認證、無障礙標章與「©華南銀行」，因為本原型並未取得這些認證，也不是華南官方網站。"""
    logo = _logo_data_uri("logo-hncb-inverse.png")
    mark = f'<img src="{logo}" alt="華南銀行" class="hn-foot-logo">' if logo else ""
    contact = "".join(f"<p>{esc(k)}：{esc(v)}</p>" for k, v in OFFICIAL_CONTACT)
    social = "".join(f'<li><span class="sico" style="background:{c}">{esc(t)}</span>{_ext(label, url)}</li>'
                     for c, t, label, url in OFFICIAL_SOCIAL)
    legal = "".join(_ext(label, url) for label, url in OFFICIAL_LEGAL)
    notes = "".join(f"<p class='fine'>{esc(t)}</p>" for t in extra)
    with st.container(key="hn_footer"):
        st.markdown(
            f'<div class="hn-foot"><div class="c1">{mark}<b>{esc(PRODUCT_NAME)}</b>'
            f'<p>{esc(PROTOTYPE_NOTE)}</p><p>團隊：{esc(TEAM)}｜所有數字由程式依標準財務公式計算，AI 只負責白話解釋。</p>{notes}</div>'
            f'<div class="c2"><b>華南銀行官方聯絡資訊</b>{contact}<p class="fine">以上為華南銀行官網公開資訊，本原型不提供電話服務。</p></div>'
            f'<div class="c3"><b>華南銀行官方社群</b><ul class="hn-social">{social}</ul></div></div>'
            f'<div class="hn-foot-legal">{legal}</div>'
            f'<div class="hn-foot-bar">© 2026 {esc(TEAM)}｜臺大×華南金融科技黑客松作品｜華南銀行標誌之商標權屬華南商業銀行</div>'
            f'<div class="hn-redline"></div>',
            unsafe_allow_html=True)


def notice_band(title: str, items: Iterable[str]) -> None:
    """官網式灰色提醒帶（例如「華南銀行提醒您」），用於免責與重要提醒。"""
    lis = "".join(f"<li>{esc(t)}</li>" for t in items)
    with st.container(key="hn_notice"):
        st.markdown(f'<div class="hn-notice"><h4>{esc(title)}</h4><ul>{lis}</ul></div>', unsafe_allow_html=True)


def page_width(kind: str = "wide") -> None:
    """依頁型設定內容最大寬度：form＝1000px，wide＝1180px（與官網內容寬度相近）。"""
    width = "var(--w-form)" if kind == "form" else "var(--w-wide)"
    st.markdown(f'<style>[data-testid="stMainBlockContainer"]{{max-width:{width};}}</style>', unsafe_allow_html=True)


def heading_center(title: str) -> None:
    """官網首頁式置中紅色區塊標題（例如「即時匯率」）。"""
    st.markdown(f'<div class="hn-h-center">{esc(title)}</div>', unsafe_allow_html=True)


def panel(key: str, title: str = "", icon: str = "", desc: str = ""):
    """白色卡片區塊（官網貸款頁式：紅色線條圖示＋粗體標題）。用法：with ui.panel("login", "企業網銀", "bank"): ..."""
    box = st.container(border=True, key=f"panel_{key}")
    if title:
        box.markdown(f'<div class="hn-panel-title">{icons.svg(icon, 24) if icon else ""}{esc(title)}</div>'
                     + (f'<p class="hn-panel-desc">{esc(desc)}</p>' if desc else ""), unsafe_allow_html=True)
    return box


# ---------------------------------------------------------------------------
# 按鈕與選擇卡（皆為原生 st.button，只透過 container key 換外觀）
# ---------------------------------------------------------------------------
def ai_button(label: str, key: str, **kwargs: Any) -> bool:
    """交給 AI 處理的操作：紅框白底膠囊（與一般按鈕區分，但不使用花俏的 AI 配色）。"""
    with st.container(key=f"ai_{key}"):
        return st.button(label, key=key, **kwargs)


def cta_button(label: str, key: str, **kwargs: Any) -> bool:
    """主要 CTA（50px 紅底白字膠囊）。"""
    kwargs.setdefault("type", "primary")
    with st.container(key=f"cta_{key}"):
        return st.button(label, key=key, **kwargs)


def back_button(label: str, key: str, **kwargs: Any) -> bool:
    """返回／次要文字按鈕。"""
    with st.container(key=f"back_{key}"):
        return st.button(label, key=key, **kwargs)


def selection_card(card_id: str, icon: str, title: str, desc: str, selected: bool, button_key: str,
                   label: str = "選擇", selected_label: str = "已選擇", on_text: str = "") -> bool:
    """選擇卡（官網服務圖示風格）：置中紅色線條圖示＋粗體標題＋說明＋膠囊按鈕；選中時紅框。回傳按鈕是否被按下。
    card_id 只能用英數字（會成為 CSS class）；button_key 沿用既有的 widget key。"""
    state = "on_" if selected else ""
    with st.container(border=True, key=f"sel_{state}{card_id}"):
        on = f'<div class="on">{icons.svg("check-circle", 15)}{esc(on_text or "已選擇")}</div>' if selected else ""
        st.markdown(f'<div class="hn-sel"><div class="ic">{icons.svg(icon, 46)}</div><div class="t">{esc(title)}</div>'
                    f'{on}<div class="d">{esc(desc)}</div></div>', unsafe_allow_html=True)
        return st.button(selected_label if selected else label, key=button_key,
                         type="primary" if selected else "secondary", use_container_width=True)


# ---------------------------------------------------------------------------
# 標籤
# ---------------------------------------------------------------------------
SOURCE_BADGES = {
    # kind: (圖示, 預設文字)
    "account": ("link", "帳戶資料"),
    "registry": ("registry", "商工登記"),
    "fs": ("file", "財報"),
    "manual": ("pencil", "手動輸入"),
    "user": ("pencil", "您輸入"),
    "default": ("info", "系統預設"),
    "llm": ("sparkle", "AI 推斷"),
    "ai": ("sparkle", "AI"),
    "demo": ("info", "展示資料"),
}


def source_badge(kind: str, text: str = "") -> str:
    """Data Source Badge（HTML 字串）。kind 不在清單內時以「手動輸入」樣式顯示。"""
    icon, default = SOURCE_BADGES.get(kind, SOURCE_BADGES["manual"])
    cls = kind if kind in SOURCE_BADGES else "manual"
    return f'<span class="hn-badge {cls}">{icons.svg(icon, 13)}{esc(text or default)}</span>'


LIGHT_ICONS = {"green": "check-circle", "yellow": "alert-circle", "red": "alert", "neutral": "info"}


def light_badge(light: str, label: str = "") -> str:
    """狀態膠囊：圖示＋文字（不只靠顏色區分）。"""
    light = light if light in LIGHT_ICONS else "neutral"
    return (f'<span class="light {light}">{icons.svg(LIGHT_ICONS[light], 14)}'
            f'{esc(label or LIGHT_LABELS.get(light, ""))}</span>')


def headline_html(text: str, light: str, cursor: bool = False) -> str:
    caret = '<span class="caret">▍</span>' if cursor else ""
    body = esc(text) if cursor else glossary.annotate(text)  # 逐字動畫中先不標示術語
    light = light if light in LIGHT_ICONS else "neutral"
    return (f'<div class="headline {light}"><div><div class="label">一句話結論 {light_badge(light)}</div>'
            f'<div class="text">{body}{caret}</div></div></div>')


def headline_card(text: str, light: str) -> None:
    st.markdown(headline_html(text, light), unsafe_allow_html=True)


def strategies_html(items: List[Dict[str, str]], cursor: bool = False) -> str:
    fmt = esc if cursor else glossary.annotate
    rows = "".join(
        f"<div class='strategy'><div class='n'>{i}</div><div><div class='t'>{fmt(s['title'])}</div>"
        f"<div class='d'>{fmt(s['detail'])}</div></div></div>" for i, s in enumerate(items, 1))
    caret = '<span class="caret">▍</span>' if cursor else ""
    return f"<div class='card'>{rows}{caret}</div>"


def type_out(placeholder, render, text_parts: List[str], speed: float = 0.012) -> None:
    """逐字顯示（串流效果）。render(已顯示的文字們, 是否顯示游標) → HTML。"""
    import time
    total = sum(len(t) for t in text_parts)
    shown = 0
    step = max(1, total // 120)  # 整段約 120 格動畫，避免太慢
    while shown < total:
        shown = min(total, shown + step)
        remain, parts = shown, []
        for t in text_parts:
            parts.append(t[:max(0, remain)])
            remain -= len(t)
        placeholder.markdown(render(parts, True), unsafe_allow_html=True)
        time.sleep(speed)
    placeholder.markdown(render(text_parts, False), unsafe_allow_html=True)


def metric_card(metric_id: str, value: Any, light: str, plain: str) -> None:
    seen: set = set()
    st.markdown(
        f'<div class="metric"><div class="name"><span>{glossary.annotate(metric_name(metric_id), seen)}</span>{light_badge(light)}</div>'
        f'<div class="value">{esc(fmt_metric(metric_id, value))}</div>'
        f'<div class="plain">{glossary.annotate(plain, seen)}</div></div>',
        unsafe_allow_html=True,
    )


def term(text: Any) -> str:
    """轉義並為專有名詞加上底線與說明（給 app.py 的 HTML 片段使用）。"""
    return glossary.annotate(text)


def section(title: str, sub: str = "") -> None:
    """區塊標題：左側紅色短直線（官網清單標記），可加一行說明。"""
    st.markdown(f'<div class="section-title">{esc(title)}</div>' + (f'<p class="hn-sub">{esc(sub)}</p>' if sub else ""),
                unsafe_allow_html=True)


def chart_note(text: str) -> None:
    """圖表下方的資料來源／假設說明。"""
    st.markdown(f'<div class="hn-chart-note">{esc(text)}</div>', unsafe_allow_html=True)


def _layout(fig: go.Figure, height: int = 340) -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=10, r=10, t=40, b=10),
        paper_bgcolor="#ffffff", plot_bgcolor="#ffffff",
        font=dict(family=FONT, color=INK2, size=13),
        legend=dict(orientation="h", yanchor="bottom", y=1.04, xanchor="left", x=0, font=dict(color=INK)),
        hoverlabel=dict(bgcolor="#ffffff", font=dict(family=FONT, color=INK)),
    )
    fig.update_xaxes(showgrid=False, linecolor=AXIS, tickfont=dict(color=INK2))
    fig.update_yaxes(gridcolor=GRID, zerolinecolor=AXIS, tickfont=dict(color=INK2))
    return fig


def _plot_value(metric_id: str, value: float) -> float:
    """畫圖用的數值：金額換成萬元、比例換成 %。"""
    if metric_id in ("npv", "monthly_cost", "breakeven_revenue", "one_year_net",
                     "monthly_payment", "total_interest", "min_cash"):
        return value / 10_000
    if metric_id == "irr":
        return value * 100
    return value


def _axis_unit(metric_id: str) -> str:
    if metric_id in ("irr",):
        return "%"
    if metric_id in ("dscr",):
        return "倍"
    if metric_id in ("payback",):
        return "年"
    if metric_id in ("runway_months",):
        return "個月"
    return "萬元"


def _plot_label(metric_id: str, raw: Optional[float]) -> str:
    """圖上的數字標籤：同一張圖固定一種單位（金額一律「萬元」），避免「−915,593 元」和「134.7 萬元」混用。"""
    if raw is None:
        return fmt_metric(metric_id, raw)
    if _axis_unit(metric_id) == "萬元":
        v = raw / 10_000
        return f"{'−' if v < 0 else ''}{abs(v):,.1f} 萬元"
    return fmt_metric(metric_id, raw)


def scenario_metrics(result: Dict[str, Any]) -> List[str]:
    """三情境都算得出數值的主要指標（例如回收期在悲觀情境無法回收時就不畫）。"""
    metrics = [m for m in result["main_metrics"]
               if all(result["scenarios"][s]["metrics"].get(m) is not None for s in SCENARIO_LABELS)]
    return metrics or result["main_metrics"][:1]


def scenario_chart(result: Dict[str, Any], mid: str) -> go.Figure:
    """單一指標的三情境比較（每個指標一張小圖，同一張圖只有一種單位；手機上會自動上下排列）。"""
    fig = go.Figure()
    vals = []
    for s, label in SCENARIO_LABELS.items():
        raw = result["scenarios"][s]["metrics"].get(mid)
        y = _plot_value(mid, raw) if raw is not None else 0
        vals.append(y)
        fig.add_trace(go.Bar(
            x=[label], y=[y], name=label, marker=dict(color=SCENARIO_COLORS[s], cornerradius=4),
            showlegend=False,  # X 軸已直接標示情境名稱，不另放圖例
            text=[_plot_label(mid, raw)], textposition="outside", textfont=dict(color=INK, size=12),
            hovertemplate=f"{label}｜{esc(metric_name(mid))}：{esc(_plot_label(mid, raw))}<extra></extra>",
            cliponaxis=False, constraintext="none",
        ))
    if mid == "dscr":
        fig.add_hline(y=1.0, line=dict(color=INK2, width=1, dash="dot"),
                      annotation_text="1.0", annotation_position="right", annotation_font=dict(color=INK2, size=11))
    fig = _layout(fig, height=290)
    fig.update_layout(title=dict(text=f"{metric_name(mid)}（單位：{_axis_unit(mid)}）", x=0, font=dict(size=15, color=INK)),
                      bargap=0.35, margin=dict(l=10, r=10, t=50, b=10))
    lo, hi = min(vals + [0]), max(vals + [0])
    pad = (hi - lo) * 0.2 or 1
    fig.update_yaxes(range=[lo - (pad if lo < 0 else 0), hi + pad])
    return fig


def cash_chart(result: Dict[str, Any]) -> go.Figure:
    """未來 24 個月期末現金：基準 vs 悲觀，標出最低點與安全水位。"""
    fig = go.Figure()
    safety = result["base"]["cash"]["safety_level"] / 10_000
    for s in ("base", "pessimistic"):
        cash = result["scenarios"][s]["cash"]
        ys = [v / 10_000 for v in [cash["start"]] + cash["balances"]]
        xs = list(range(len(ys)))
        fig.add_trace(go.Scatter(
            x=xs, y=ys, mode="lines", name=f"{SCENARIO_LABELS[s]}情境",
            line=dict(color=SCENARIO_COLORS[s], width=2.5),
            hovertemplate=f"{SCENARIO_LABELS[s]}｜第 %{{x}} 個月：%{{y:,.0f}} 萬元<extra></extra>",
        ))
        mi = cash["min_month"]
        if mi == 0:  # 最低點就是目前現金：不另外標示「最低」
            continue
        fig.add_trace(go.Scatter(
            x=[mi], y=[ys[mi]], mode="markers+text", showlegend=False,
            marker=dict(size=10, color=SCENARIO_COLORS[s], line=dict(color="#ffffff", width=2)),
            text=[f"最低 {ys[mi]:,.0f} 萬"], textposition="bottom center", textfont=dict(color=INK, size=12),
            hovertemplate=f"{SCENARIO_LABELS[s]}最低點｜第 {mi} 個月：{ys[mi]:,.0f} 萬元<extra></extra>",
        ))
    fig.add_hline(y=safety, line=dict(color="#A15C00", width=1.5, dash="dash"),
                  annotation_text=f"安全水位 {safety:,.0f} 萬元（3 個月固定支出）", annotation_position="top right",
                  annotation_font=dict(color=INK, size=12))
    fig.add_hline(y=0, line=dict(color=INK2, width=1))  # 零值基準線
    fig = _layout(fig, height=360)
    fig.update_xaxes(title_text="月份（第 0 個月＝目前）", dtick=3)
    fig.update_yaxes(title_text="期末現金（萬元）", tickformat=",.0f", rangemode="tozero")
    fig.update_layout(hovermode="x unified")
    return fig


def tornado_chart(result: Dict[str, Any]) -> go.Figure:
    """敏感度龍捲風圖：各假設 ±20% 對目標指標的影響（相對基準值的變動）。"""
    sens = result["sensitivity"]
    target = sens["target"]
    rows = [r for r in reversed(sens["rows"]) if r.get("impact") != 0]  # 影響最大的放在最上面；沒有影響的不畫
    unit = _axis_unit(target)
    names = [r["variable"] for r in rows]
    fig = go.Figure()
    for key, label, color in (("low_delta", "假設值下降 20%", "#9AA5AE"),
                              ("high_delta", "假設值上升 20%", SCENARIO_COLORS["base"])):
        vals = [_plot_value(target, r[key]) for r in rows]
        fig.add_trace(go.Bar(
            y=names, x=vals, orientation="h", name=label,
            marker=dict(color=color, cornerradius=4),
            customdata=[fmt_metric(target, r[key.replace("delta", "value")]) for r in rows],
            hovertemplate="%{y}｜" + label + "：變動 %{x:+,.2f} " + unit + "（變為 %{customdata}）<extra></extra>",
        ))
    fig = _layout(fig, height=110 + 52 * max(len(rows), 1))
    fig.update_layout(barmode="overlay", bargap=0.4)
    fig.update_xaxes(title_text=f"{metric_name(target)}變動（{unit}）", zeroline=True, zerolinecolor=INK2,
                     showgrid=True, gridcolor=GRID)
    fig.update_yaxes(showgrid=False)
    return fig


def balance_chart(balances: List[float], safety_level: float) -> go.Figure:
    """強化版：近 12 個月月末存款餘額（授權帳戶資料），單一序列不需圖例。"""
    ys = [v / 10_000 for v in balances]
    xs = [f"{len(ys) - 1 - i} 個月前" if i < len(ys) - 1 else "本月" for i in range(len(ys))]
    fig = go.Figure(go.Scatter(
        x=xs, y=ys, mode="lines+markers", line=dict(color=SCENARIO_COLORS["base"], width=2.5),
        marker=dict(size=8, color=SCENARIO_COLORS["base"], line=dict(color="#ffffff", width=2)),
        hovertemplate="%{x}：%{y:,.0f} 萬元<extra></extra>", showlegend=False,
    ))
    fig.add_hline(y=safety_level / 10_000, line=dict(color="#A15C00", width=1.5, dash="dash"),
                  annotation_text=f"安全水位 {safety_level / 10_000:,.0f} 萬元", annotation_position="bottom right",
                  annotation_font=dict(color=INK, size=12))
    fig = _layout(fig, height=280)
    fig.update_yaxes(title_text="月末存款（萬元）", tickformat=",.0f")
    return fig
