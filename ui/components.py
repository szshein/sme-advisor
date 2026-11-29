"""介面元件：步驟進度條、燈號、指標卡片與圖表。"""
from __future__ import annotations

import html
from pathlib import Path
from typing import Any, Dict, List

import plotly.graph_objects as go
import streamlit as st

from content.formatting import fmt_metric, metric_name

# 圖表配色（情境為固定的類別色，依實體指定，不依排名）
SCENARIO_COLORS = {"optimistic": "#00b894", "base": "#257de0", "pessimistic": "#f47230"}
SCENARIO_LABELS = {"optimistic": "樂觀", "base": "基準", "pessimistic": "悲觀"}
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
LIGHT_LABELS = {"green": "良好", "yellow": "注意", "red": "警示", "neutral": "參考"}
FONT = "Noto Sans TC, PingFang TC, Microsoft JhengHei, sans-serif"
CHART_CONFIG = {"displayModeBar": False, "responsive": True}


def esc(text: Any) -> str:
    return html.escape(str(text))


def load_css() -> None:
    css = (Path(__file__).parent / "style.css").read_text(encoding="utf-8")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def stepper(current: int, labels: List[str]) -> None:
    parts = []
    for i, label in enumerate(labels):
        cls = "done" if i < current else ("now" if i == current else "")
        parts.append(f'<div class="s {cls}"><div class="bar"></div>{esc(label)}</div>')
    st.markdown(f'<div class="stepper">{"".join(parts)}</div>', unsafe_allow_html=True)


def light_badge(light: str, label: str = "") -> str:
    return f'<span class="light {light}"><span class="dot"></span>{esc(label or LIGHT_LABELS.get(light, ""))}</span>'


def headline_html(text: str, light: str, cursor: bool = False) -> str:
    caret = '<span class="caret">▍</span>' if cursor else ""
    return (f'<div class="headline {light}"><div><div class="label">一句話結論 {light_badge(light)}</div>'
            f'<div class="text">{esc(text)}{caret}</div></div></div>')


def headline_card(text: str, light: str) -> None:
    st.markdown(headline_html(text, light), unsafe_allow_html=True)


def strategies_html(items: List[Dict[str, str]], cursor: bool = False) -> str:
    rows = "".join(
        f"<div class='strategy'><div class='n'>{i}</div><div><div class='t'>{esc(s['title'])}</div>"
        f"<div class='d'>{esc(s['detail'])}</div></div></div>" for i, s in enumerate(items, 1))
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
    st.markdown(
        f'<div class="metric"><div class="name"><span>{esc(metric_name(metric_id))}</span>{light_badge(light)}</div>'
        f'<div class="value">{esc(fmt_metric(metric_id, value))}</div>'
        f'<div class="plain">{esc(plain)}</div></div>',
        unsafe_allow_html=True,
    )


def section(title: str) -> None:
    st.markdown(f'<div class="section-title">{esc(title)}</div>', unsafe_allow_html=True)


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
            text=[fmt_metric(mid, raw)], textposition="outside", textfont=dict(color=INK, size=12),
            hovertemplate=f"{label}｜{esc(metric_name(mid))}：{esc(fmt_metric(mid, raw))}<extra></extra>",
            cliponaxis=False, constraintext="none",
        ))
    if mid == "dscr":
        fig.add_hline(y=1.0, line=dict(color=INK2, width=1, dash="dot"),
                      annotation_text="1.0", annotation_position="right", annotation_font=dict(color=INK2, size=11))
    fig = _layout(fig, height=290)
    fig.update_layout(title=dict(text=f"{metric_name(mid)}（{_axis_unit(mid)}）", x=0, font=dict(size=14, color=INK)),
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
        fig.add_trace(go.Scatter(
            x=[mi], y=[ys[mi]], mode="markers+text", showlegend=False,
            marker=dict(size=10, color=SCENARIO_COLORS[s], line=dict(color="#ffffff", width=2)),
            text=[f"最低 {ys[mi]:,.0f} 萬"], textposition="bottom center", textfont=dict(color=INK, size=12),
            hovertemplate=f"{SCENARIO_LABELS[s]}最低點｜第 {mi} 個月：{ys[mi]:,.0f} 萬元<extra></extra>",
        ))
    fig.add_hline(y=safety, line=dict(color="#dc3c3d", width=1.5, dash="dash"),
                  annotation_text=f"安全水位 {safety:,.0f} 萬", annotation_position="top right",
                  annotation_font=dict(color=INK, size=12))
    fig = _layout(fig, height=360)
    fig.update_xaxes(title_text="月份", dtick=3)
    fig.update_yaxes(title_text="萬元", tickformat=",.0f")
    fig.update_layout(hovermode="x unified")
    return fig


def tornado_chart(result: Dict[str, Any]) -> go.Figure:
    """敏感度龍捲風圖：各假設 ±20% 對目標指標的影響（相對基準值的變動）。"""
    sens = result["sensitivity"]
    target = sens["target"]
    rows = list(reversed(sens["rows"]))  # 影響最大的放在最上面
    unit = _axis_unit(target)
    names = [r["variable"] for r in rows]
    fig = go.Figure()
    for key, label, color in (("low_delta", "假設 −20%", SCENARIO_COLORS["pessimistic"]),
                              ("high_delta", "假設 +20%", SCENARIO_COLORS["base"])):
        vals = [_plot_value(target, r[key]) for r in rows]
        fig.add_trace(go.Bar(
            y=names, x=vals, orientation="h", name=label,
            marker=dict(color=color, cornerradius=4),
            customdata=[fmt_metric(target, r[key.replace("delta", "value")]) for r in rows],
            hovertemplate="%{y}｜" + label + "：變動 %{x:+,.2f} " + unit + "（變為 %{customdata}）<extra></extra>",
        ))
    fig = _layout(fig, height=110 + 52 * len(rows))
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
    fig.add_hline(y=safety_level / 10_000, line=dict(color="#dc3c3d", width=1.5, dash="dash"),
                  annotation_text=f"安全水位 {safety_level / 10_000:,.0f} 萬", annotation_position="bottom right",
                  annotation_font=dict(color=INK, size=12))
    fig = _layout(fig, height=280)
    fig.update_yaxes(title_text="萬元", tickformat=",.0f")
    return fig
