"""報告下載：Markdown 與 HTML（單一檔案、內嵌樣式，可直接用瀏覽器開啟或列印成 PDF）。"""
from __future__ import annotations

import html
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from content import disclaimers
from content.formatting import fmt_metric, fmt_money, fmt_pct, fmt_ratio, metric_name

LIGHT_TEXT = {"green": "🟢 良好", "yellow": "🟡 注意", "red": "🔴 警示", "neutral": "⚪ 參考"}
SCN = [("optimistic", "樂觀"), ("base", "基準"), ("pessimistic", "悲觀")]
SRC = {"user": "您輸入", "default": "系統預設", "llm": "AI 推斷"}


def _assumption_value(a: Dict[str, Any], unit_of: Dict[str, Tuple[str, str]], key: str) -> str:
    qtype, unit = unit_of.get(key, ("", ""))
    v = a["value"]
    if qtype == "money":
        return fmt_money(v)
    if qtype == "percent":
        return fmt_pct(v)
    if isinstance(v, (int, float)):
        return f"{v:g} {unit}".strip()
    return str(v)


def _sections(result: Dict[str, Any], report: Dict[str, Any], products: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    from content.question_bank import QUESTION_BANK
    unit_of = {q["id"]: (q["type"], q["unit"]) for bank in QUESTION_BANK.values() for q in bank}
    explain = {e["metric_id"]: e["plain_text"] for e in report["metric_explanations"]}
    reasons = {r["product_id"]: r["reason"] for r in report["product_reasons"]}
    c = result["company"]
    metrics = [(metric_name(m), fmt_metric(m, result["base"]["metrics"].get(m)),
                LIGHT_TEXT[result["metric_lights"][m]], explain.get(m, "")) for m in result["main_metrics"]]
    scen_rows = [(metric_name(m), [fmt_metric(m, result["scenarios"][s]["metrics"].get(m)) for s, _ in SCN])
                 for m in result["main_metrics"]]
    cash = [(label, fmt_money(result["scenarios"][s]["cash"]["min_cash"]), result["scenarios"][s]["cash"]["min_month"])
            for s, label in SCN]
    return {
        "title": f"{c.get('name') or '貴公司'}｜{result['category']} 財務建議報告",
        "date": datetime.now().strftime("%Y/%m/%d %H:%M"),
        "company": [("產業", c["industry"]), ("公司型態", c["company_type"]), ("員工數", f"{c['employees']} 人"),
                    ("年營收", fmt_money(c["annual_revenue"])), ("營運年數", f"{c['years_operating']:g} 年"),
                    ("每月固定支出", fmt_money(c["monthly_fixed_cost"])), ("可動用現金", fmt_money(c["cash"]))],
        "headline": report["headline"],
        "light": LIGHT_TEXT[report["overall_light"]],
        "metrics": metrics,
        "scenarios": scen_rows,
        "scenario_notes": [(label, report["scenario_notes"][s]) for s, label in SCN],
        "cash": cash,
        "safety": fmt_money(result["base"]["cash"]["safety_level"]),
        "comparison": result.get("comparison"),
        "sensitivity": [(r["variable"], fmt_metric(result["sensitivity"]["target"], r["impact"]))
                        for r in result["sensitivity"]["rows"]],
        "sens_target": metric_name(result["sensitivity"]["target"]),
        "credibility": result["credibility"],
        "warnings": [(w["title"] + ("（AI 檢查）" if w.get("by") == "ai" else ""), w["explanation"]) for w in result["warnings"]],
        "strategies": [(s["title"], s["detail"]) for s in report["strategies"]],
        "products": [(products[p]["name"], reasons.get(p, ""), products[p]["cta"]) for p in result["products"]],
        "assumptions": [(a["label"], _assumption_value(a, unit_of, k), SRC[a["source"]]) for k, a in result["assumptions"].items()],
    }


def to_markdown(result: Dict[str, Any], report: Dict[str, Any], products: Dict[str, Dict[str, Any]],
                extra_sections: Optional[List[Dict[str, Any]]] = None) -> str:
    """extra_sections：Phase 3 深化模組（融資配置、取得方式、同業比較、金融服務）的內容，與畫面同一份計算結果。
    任一段標示 replaces_products=True 時，以該段的金融服務取代原本的產品清單，避免前後不一致。"""
    s = _sections(result, report, products)
    extra_sections = extra_sections or []
    replace_products = any(x.get("replaces_products") for x in extra_sections)
    out: List[str] = [f"# {s['title']}", "", f"產出時間：{s['date']}", "", "## 一句話結論", "",
                      f"**{s['headline']}**（{s['light']}）", "", "## 公司概況", ""]
    out += [f"- {k}：{v}" for k, v in s["company"]]
    out += ["", "## 關鍵指標", "", "| 指標 | 數值 | 燈號 | 解讀 |", "|---|---|---|---|"]
    out += [f"| {n} | {v} | {l} | {e} |" for n, v, l, e in s["metrics"]]
    out += ["", "## 三情境比較", "", "| 指標 | 樂觀 | 基準 | 悲觀 |", "|---|---|---|---|"]
    out += [f"| {n} | {' | '.join(vals)} |" for n, vals in s["scenarios"]]
    out += [""] + [f"- **{label}**：{note}" for label, note in s["scenario_notes"]]
    out += ["", f"## 未來 24 個月現金水位（安全水位 {s['safety']}）", ""]
    out += [f"- {label}情境最低現金：{v}（第 {m} 個月）" for label, v, m in s["cash"]]
    if s["comparison"]:
        cmp = s["comparison"]
        out += ["", "## 短期週轉 vs. 長期貸款", "", "| 項目 | 短期（1 年） | 長期（%g 年） |" % cmp["long"]["years"], "|---|---|---|",
                f"| 每月還款 | {fmt_money(cmp['short']['monthly_payment'])} | {fmt_money(cmp['long']['monthly_payment'])} |",
                f"| 總利息 | {fmt_money(cmp['short']['total_interest'])} | {fmt_money(cmp['long']['total_interest'])} |",
                f"| DSCR | {fmt_ratio(cmp['short']['dscr'])} | {fmt_ratio(cmp['long']['dscr'])} |", "", cmp["reason"]]
    out += ["", f"## 敏感度：各假設變動 ±20% 對{s['sens_target']}的影響", ""]
    out += [f"- {n}：最多變動 {v}" for n, v in s["sensitivity"]]
    cred = s["credibility"]
    out += ["", "## 主要風險與資料可信度", "", f"資料可信度：**{cred['score']} 分（{cred['level']}）**", ""]
    out += [f"- {n}" for n in cred["notes"]]
    out += [""] + ([f"- ⚠️ **{t}**：{e}" for t, e in s["warnings"]] or ["- 沒有發現明顯的風險警示"])
    out += ["", "## 建議的財務策略", ""] + [f"{i}. **{t}**：{d}" for i, (t, d) in enumerate(s["strategies"], 1)]
    if not replace_products:
        out += ["", "## 適合您的華南服務", ""] + [f"- **{n}**：{r}（下一步：{c}）" for n, r, c in s["products"]]
    for x in extra_sections:
        out += ["", f"## {x['title']}", ""]
        if x.get("head"):
            out += ["| " + " | ".join(x["head"]) + " |", "|" + "---|" * len(x["head"])]
            out += ["| " + " | ".join(str(c) for c in r) + " |" for r in x.get("rows", [])]
            out += [""]
        out += [f"- {line}" for line in x.get("lines", [])]
    out += ["", "## 本次使用的假設", "", "| 項目 | 數值 | 來源 |", "|---|---|---|"]
    out += [f"| {n} | {v} | {src} |" for n, v, src in s["assumptions"]]
    out += ["", "---", "", disclaimers.REPORT_FOOTER, "", disclaimers.PLACEHOLDER_NOTICE, "", disclaimers.ASSUMPTION_NOTICE, ""]
    return "\n".join(out)


_CSS = """
body{font-family:"Noto Sans TC","PingFang TC","Microsoft JhengHei",sans-serif;color:#191919;background:#f6f8f7;margin:0;padding:24px 16px;line-height:1.6}
main{max-width:860px;margin:0 auto}
h1{font-size:1.5rem;margin:0 0 4px}h2{font-size:1.1rem;margin:28px 0 10px;color:#0d5c4a}
.muted{color:#555b59;font-size:.9rem}
.card{background:#fff;border:1px solid #e3e8e6;border-radius:14px;padding:16px 18px;margin:10px 0}
.headline{border-left:8px solid #0d5c4a;font-size:1.15rem;font-weight:700}
.wrap{overflow-x:auto}
table{border-collapse:collapse;width:100%;background:#fff;font-size:.92rem}
th,td{border:1px solid #e3e8e6;padding:8px 10px;text-align:left;vertical-align:top}
th{background:#e8f2ef}
li{margin:4px 0}
.foot{font-size:.8rem;color:#555b59;border-top:1px solid #e3e8e6;margin-top:30px;padding-top:12px}
@media print{body{background:#fff}}
"""


def to_html(result: Dict[str, Any], report: Dict[str, Any], products: Dict[str, Dict[str, Any]],
            extra_sections: Optional[List[Dict[str, Any]]] = None) -> str:
    s = _sections(result, report, products)
    extra_sections = extra_sections or []
    replace_products = any(x.get("replaces_products") for x in extra_sections)
    e = html.escape

    def table(head: List[str], rows: List[List[str]]) -> str:
        th = "".join(f"<th>{e(h)}</th>" for h in head)
        trs = "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in r) + "</tr>" for r in rows)
        return f"<div class='wrap'><table><tr>{th}</tr>{trs}</table></div>"

    def ul(items: List[str]) -> str:
        return "<ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>"

    parts = [f"<h1>{e(s['title'])}</h1><div class='muted'>產出時間：{e(s['date'])}</div>",
             f"<div class='card headline'>{e(s['headline'])}　<span class='muted' style='white-space:nowrap'>{e(s['light'])}</span></div>",
             "<h2>公司概況</h2>", table(["項目", "內容"], [list(x) for x in s["company"]]),
             "<h2>關鍵指標</h2>", table(["指標", "數值", "燈號", "解讀"], [list(x) for x in s["metrics"]]),
             "<h2>三情境比較</h2>", table(["指標", "樂觀", "基準", "悲觀"], [[n] + v for n, v in s["scenarios"]]),
             ul([f"<b>{e(l)}</b>：{e(n)}" for l, n in s["scenario_notes"]]),
             f"<h2>未來 24 個月現金水位（安全水位 {e(s['safety'])}）</h2>",
             ul([f"{e(l)}情境最低現金：{e(v)}（第 {m} 個月）" for l, v, m in s["cash"]])]
    if s["comparison"]:
        cmp = s["comparison"]
        parts += ["<h2>短期週轉 vs. 長期貸款</h2>",
                  table(["項目", "短期（1 年）", f"長期（{cmp['long']['years']:g} 年）"], [
                      ["每月還款", fmt_money(cmp["short"]["monthly_payment"]), fmt_money(cmp["long"]["monthly_payment"])],
                      ["總利息", fmt_money(cmp["short"]["total_interest"]), fmt_money(cmp["long"]["total_interest"])],
                      ["DSCR", fmt_ratio(cmp["short"]["dscr"]), fmt_ratio(cmp["long"]["dscr"])]]),
                  f"<p>{e(cmp['reason'])}</p>"]
    cred = s["credibility"]
    parts += [f"<h2>敏感度：各假設變動 ±20% 對{e(s['sens_target'])}的影響</h2>",
              ul([f"{e(n)}：最多變動 {e(v)}" for n, v in s["sensitivity"]]),
              "<h2>主要風險與資料可信度</h2>",
              f"<div class='card'><b>資料可信度：{cred['score']} 分（{e(cred['level'])}）</b>{ul([e(n) for n in cred['notes']])}</div>",
              ul([f"⚠️ <b>{e(t)}</b>：{e(x)}" for t, x in s["warnings"]] or ["沒有發現明顯的風險警示"]),
              "<h2>建議的財務策略</h2>",
              "<ol>" + "".join(f"<li><b>{e(t)}</b>：{e(d)}</li>" for t, d in s["strategies"]) + "</ol>",
              *([] if replace_products else ["<h2>適合您的華南服務</h2>",
                                              ul([f"<b>{e(n)}</b>：{e(r)}（下一步：{e(c)}）" for n, r, c in s["products"]])]),
              *[part for x in extra_sections for part in (
                  f"<h2>{e(x['title'])}</h2>",
                  table(x["head"], x.get("rows", [])) if x.get("head") else "",
                  ul([e(str(line)) for line in x.get("lines", [])]) if x.get("lines") else "")],
              "<h2>本次使用的假設</h2>", table(["項目", "數值", "來源"], [list(x) for x in s["assumptions"]]),
              f"<div class='foot'>{e(disclaimers.REPORT_FOOTER)}<br>{e(disclaimers.PLACEHOLDER_NOTICE)}<br>"
              f"{e(disclaimers.ASSUMPTION_NOTICE)}</div>"]
    return (f"<!doctype html><html lang='zh-Hant'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width, initial-scale=1'><title>{e(s['title'])}</title>"
            f"<style>{_CSS}</style></head><body><main>{''.join(parts)}</main></body></html>")
