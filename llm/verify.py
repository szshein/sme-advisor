"""LLM 輸出的數字檢查（第 6.5 節）。

規則：文字中出現的每個數字，都必須能在計算結果 JSON 中找到對應值；
允許四捨五入（依文字顯示的小數位數）與單位換算（元→萬、億；比例→%）。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Set

from engine.common import DEFAULTS

# 一定允許的數字：情境設定、門檻、常見期間等系統常數
_CONSTANTS = {
    8, 20, 1.25, 1.2, 1.0, 60, 100, 15, 5, 10, 6, 3, 12, 24, 0.5, 50, 1.5, 2, 7, 4, 1, 0, 30, 36, 3.0, 3.5,
}
_SMALL_INT_LIMIT = 36   # 0–36 的整數（月份、年數、人數、序號）視為一般用語
_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def collect_numbers(obj: Any, out: Set[float] = None) -> Set[float]:
    """遞迴收集 JSON 結構中的所有數字。"""
    if out is None:
        out = set()
    if isinstance(obj, bool):
        return out
    if isinstance(obj, (int, float)):
        out.add(float(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            collect_numbers(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            collect_numbers(v, out)
    elif isinstance(obj, str):
        for token in _NUM_RE.findall(obj):
            try:
                out.add(float(token.replace(",", "")))
            except ValueError:
                pass
    return out


class Allowed:
    """合法數字，依單位分組：元（原值）、萬、億、%；沒有單位的數字可對應任何一組。"""

    def __init__(self, raw: Set[float]) -> None:
        consts = {float(c) for c in _CONSTANTS}
        absr = {abs(v) for v in raw}
        self.groups: Dict[str, List[float]] = {
            "元": sorted(absr | consts),
            "萬": sorted({v / 1e4 for v in absr} | consts),
            "億": sorted({v / 1e8 for v in absr} | consts),
            "%": sorted({v * 100 for v in absr} | absr | consts),  # 比例（0.193 → 19.3%）或本來就是百分比的數字
        }
        self.groups["倍"] = self.groups["元"]
        self.any = sorted(set().union(*self.groups.values()))

    def candidates(self, unit: str) -> List[float]:
        return self.groups.get(unit, self.any)


def build_allowed(*sources: Any) -> Allowed:
    """收集來源中的所有數字（含系統預設值），建立依單位分組的合法數字表。"""
    raw: Set[float] = set()
    for s in sources:
        collect_numbers(s, raw)
    raw |= {float(v) for v in DEFAULTS.values()}
    return Allowed(raw)


def numbers_in(text: str) -> List[str]:
    return _NUM_RE.findall(text or "")


_UNIT_AFTER = re.compile(r"\s*(萬|億|元|%|％|倍)")


def _matches(token: str, allowed: Allowed, unit: str = "") -> bool:
    value = float(token.replace(",", ""))
    decimals = len(token.split(".")[1]) if "." in token else 0
    # 小整數（月份、年數、序號）視為一般用語；但後面接金額或比例單位時（例如「9 億元」）仍要檢查
    if decimals == 0 and value <= _SMALL_INT_LIMIT and not unit:
        return True
    tol = 0.5 * 10 ** (-decimals) + 1e-9
    return any(abs(value - a) <= tol for a in allowed.candidates(unit))


def unverified_numbers(text: str, allowed: Allowed) -> List[str]:
    """回傳文字中找不到依據的數字（空清單代表通過）。數字會依後面的單位（萬、億、元、%）比對對應的數值。"""
    out = []
    for m in _NUM_RE.finditer(text or ""):
        u = _UNIT_AFTER.match(text, m.end())
        unit = {"％": "%"}.get(u.group(1), u.group(1)) if u else ""
        if not _matches(m.group(0), allowed, unit):
            out.append(m.group(0))
    return out


def text_ok(text: str, allowed: Allowed) -> bool:
    return bool(text) and not unverified_numbers(text, allowed)
