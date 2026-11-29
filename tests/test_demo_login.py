"""展示版網銀登入：只接受三組展示帳號，且三組都對得上 demo 案例。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from content.demo_login import authenticate  # noqa: E402

ACCOUNTS = {a["account_id"]: a for a in json.loads((ROOT / "data" / "mock_accounts.json").read_text(encoding="utf-8"))["accounts"]}
PERSONAS = json.loads((ROOT / "data" / "demo_personas.json").read_text(encoding="utf-8"))["personas"]


def test_three_demo_accounts_log_in():
    for user, acc_id in [("demo-machine", "MOCK-001"), ("demo-studio", "MOCK-002"), ("DEMO-NOODLE ", "MOCK-003")]:
        assert authenticate(user, "demo1234", ACCOUNTS)["account_id"] == acc_id   # 帳號不分大小寫、忽略前後空白


def test_wrong_credentials_rejected():
    assert authenticate("demo-machine", "wrong", ACCOUNTS) is None
    assert authenticate("someone-real", "demo1234", ACCOUNTS) is None
    assert authenticate("", "", ACCOUNTS) is None


def test_every_persona_has_matching_account():
    """登入後帶入的資料必須和 demo 案例一致，demo 快取才對得上。"""
    for p in PERSONAS:
        a, c = ACCOUNTS[p["account_id"]], p["company"]
        assert p["is_customer"] is True
        assert (a["company_name"], a["industry"], a["company_type"], a["employees"], a["years_operating"]) == \
            (c["name"], c["industry"], c["company_type"], c["employees"], c["years_operating"])
        assert (a["annual_inflow"], a["monthly_avg_expense"], a["cash"], bool(a["existing_loan"])) == \
            (c["revenue_exact"], c["monthly_fixed_cost"], c["cash"], c["has_loan"])
