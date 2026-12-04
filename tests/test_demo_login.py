"""展示版網銀登入與 Demo 帳戶、Persona 資料一致性。"""
import copy
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from content.demo_login import authenticate  # noqa: E402

ACCOUNTS = {a["account_id"]: a for a in json.loads((ROOT / "data" / "mock_accounts.json").read_text(encoding="utf-8"))["accounts"]}
PERSONAS = json.loads((ROOT / "data" / "demo_personas.json").read_text(encoding="utf-8"))["personas"]
BISTRO_OLD_BALANCES = [500474, 564729, 421803, 428878, 432752, 350606, 359781, 393795, 368530, 304874, 322828, 329583]
BISTRO_BALANCE_INCREASE = 1_270_417
BISTRO_EXPECTED_BALANCES = [
    1770891, 1835146, 1692220, 1699295, 1703169, 1621023,
    1630198, 1664212, 1638947, 1575291, 1593245, 1600000,
]
OTHER_PERSONA_DIGESTS = {
    "metal_expansion_full": "5eb904bcd51435e9c220b4562a7a52c94bf3a06bb3422ddd5988f627ce5a6e01",
    "metal_expansion_partial": "5be629eb22beff5d5d3fae3fc869cd83cd195a062d8d58b6ef75bebadd12a6e2",
    "video_equipment_l3": "68025670ee47ffaca2ceac7f56b5069e0c35cfdf0a8fc6581a2354d4279e516a",
    "video_equipment_l1": "9c16312b5d3194b343c4e4b2fabc59d8216e0fc579b5b61534d77e37cb9e5c9d",
}
OTHER_ACCOUNT_DIGESTS = {
    "MOCK-001": "f6abee21f68340079fff5c4778c5032ddf52a5a686279f3037dc915dda2eba1a",
    "MOCK-002": "00e366069b31a1593bdf8757a6da0afa52e91e9eefcb0371caddbb996011f705",
}


def _digest(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def test_three_demo_accounts_log_in():
    for user, acc_id in [("demo-machine", "MOCK-001"), ("demo-studio", "MOCK-002"), ("DEMO-NOODLE ", "MOCK-003")]:
        assert authenticate(user, "demo1234", ACCOUNTS)["account_id"] == acc_id   # 帳號不分大小寫、忽略前後空白


def test_wrong_credentials_rejected():
    assert authenticate("demo-machine", "wrong", ACCOUNTS) is None
    assert authenticate("someone-real", "demo1234", ACCOUNTS) is None
    assert authenticate("", "", ACCOUNTS) is None


def test_customer_personas_have_matching_accounts():
    """客戶 Persona 必須對應帳戶；非客戶案例刻意沒有 account_id。"""
    for p in PERSONAS:
        if not p["is_customer"]:
            assert "account_id" not in p
            continue
        a, c = ACCOUNTS[p["account_id"]], p["company"]
        assert (a["company_name"], a["industry"], a["company_type"], a["employees"], a["years_operating"]) == \
            (c["name"], c["industry"], c["company_type"], c["employees"], c["years_operating"])
        assert (a["annual_inflow"], a["monthly_avg_expense"], a["cash"], bool(a["existing_loan"])) == \
            (c["revenue_exact"], c["monthly_fixed_cost"], c["cash"], c["has_loan"])


def test_bistro_cash_and_monthly_balances_are_updated_consistently():
    account = ACCOUNTS["MOCK-003"]
    persona = next(p for p in PERSONAS if p["id"] == "bistro_hiring")
    assert account["cash"] == persona["company"]["cash"] == 1_600_000
    assert authenticate("demo-noodle", "demo1234", ACCOUNTS)["cash"] == 1_600_000
    assert len(account["balance_12m"]) == 12
    assert account["balance_12m"] == BISTRO_EXPECTED_BALANCES
    assert account["balance_12m"][-1] == account["cash"]
    assert all(new == old + BISTRO_BALANCE_INCREASE
               for old, new in zip(BISTRO_OLD_BALANCES, account["balance_12m"]))


def test_only_bistro_cash_and_balance_history_changed():
    """鎖定本次範圍：其他 Demo 完整內容及台式小館的非現金欄位不得跟著改動。"""
    assert {p["id"]: _digest(p) for p in PERSONAS if p["id"] != "bistro_hiring"} == OTHER_PERSONA_DIGESTS
    assert {k: _digest(v) for k, v in ACCOUNTS.items() if k != "MOCK-003"} == OTHER_ACCOUNT_DIGESTS

    persona = copy.deepcopy(next(p for p in PERSONAS if p["id"] == "bistro_hiring"))
    persona["company"].pop("cash")
    account = copy.deepcopy(ACCOUNTS["MOCK-003"])
    account.pop("cash")
    account.pop("balance_12m")
    assert _digest(persona) == "38bad5fd8369f7ef02debc7ac5156d48a59f30e9310b31059228fc83a6fa1cfc"
    assert _digest(account) == "469cb6a2dbbb38a38c6a579b48807270a9802e4ed62ed91420922e698432da8b"


def test_bistro_ai_cache_has_no_stale_cash_content():
    raw = (ROOT / "data" / "demo_cache" / "bistro_hiring.json").read_text(encoding="utf-8")
    cache = json.loads(raw)
    assert "_invalidated" not in cache and "report" in cache
    assert all(old not in raw for old in ("329583", "329,583", "現金水位偏低", "short_term_working_capital"))
