"""統一編號查詢：檢查碼、民國日期、產業判斷，以及公司／行號／查無／斷線四種情況（不連網）。"""
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from content import company_registry as reg  # noqa: E402


@pytest.mark.parametrize("tax_id,ok", [
    ("22099131", True),    # 台積電（公開資訊）
    ("04595257", True),    # 第 7 碼為 7 的特殊規則
    ("12345678", False), ("2209913", False), ("2209913a", False), ("", False),
])
def test_valid_tax_id(tax_id, ok):
    assert reg.valid_tax_id(tax_id) is ok


def test_roc_dates_and_years():
    assert reg.roc_to_date("0760221") == date(1987, 2, 21)
    assert reg.roc_to_date("1151126") == date(2026, 11, 26)
    assert reg.roc_to_date("") is None and reg.roc_to_date("abc") is None
    assert reg.years_since(date(1987, 2, 21), today=date(2026, 11, 29)) == 39
    assert reg.years_since(date(2020, 12, 1), today=date(2026, 11, 29)) == 5   # 還沒滿 6 年


@pytest.mark.parametrize("items,industry", [
    ([("ZZ99999", "除許可業務外…"), ("CB01010", "機械設備製造業")], "金屬製品／機械零件製造"),
    ([("F501060", "餐館業")], "餐飲"),
    ([("I301010", "資訊軟體服務業")], "資訊軟體服務"),
    ([("F203010", "食品什貨、飲料零售業")], "零售"),
    ([("I401010", "一般廣告服務業")], "設計與行銷服務"),
    ([("H701010", "住宅及大樓開發租售業")], None),
])
def test_guess_industry(items, industry):
    assert reg.guess_industry(items)[0] == industry


def _fake_api(responses):
    def fake(api, flt):
        return responses.get(api, [])
    return fake


def test_lookup_company(monkeypatch):
    monkeypatch.setattr(reg, "_get", _fake_api({
        reg.API_TYPE: [{"exist": "Y", "TYPE": "公司"}, {"exist": "N", "TYPE": "商業"}],
        reg.API_COMPANY: [{"Company_Name": "精準機械股份有限公司", "Company_Status_Desc": "核准設立",
                           "Company_Setup_Date": "1030115", "Capital_Stock_Amount": 20000000,
                           "Company_Location": "臺中市", "Responsible_Name": "王大明"}],
        reg.API_COMPANY_ITEMS: [{"Cmp_Business": [{"Business_Item": "CB01010", "Business_Item_Desc": "機械設備製造業"}]}],
    }))
    r = reg.lookup("22099131")
    assert r["kind"] == "公司" and r["organization"] == "股份有限公司"
    assert r["industry_guess"] == "金屬製品／機械零件製造" and r["is_manufacturer"] is True
    assert r["setup_date"] == date(2014, 1, 15) and r["active"] is True


def test_lookup_sole_proprietorship_closed(monkeypatch):
    monkeypatch.setattr(reg, "_get", _fake_api({
        reg.API_TYPE: [{"exist": "N", "TYPE": "公司"}, {"exist": "Y", "TYPE": "商業"}],
        reg.API_BUSINESS_ITEMS: [{"Business_Name": "阿明小吃店", "Business_Current_Status_Desc": "歇業／撤銷",
                                  "Agency": "376570000A", "Business_Address": "臺北市",
                                  "Cmp_Business": [{"Business_Item": "F501060", "Business_Item_Desc": "餐館業"}]}],
        reg.API_BUSINESS: [{"Business_Setup_Approve_Date": "0980301", "Business_Register_Funds": 50000,
                            "Business_Organization_Type_Desc": "獨資"}],
    }))
    r = reg.lookup("22099131")
    assert r["kind"] == "商業" and r["organization"] == "獨資" and r["industry_guess"] == "餐飲"
    assert r["active"] is False                 # 歇業的行號要提醒使用者


def test_lookup_not_found_and_bad_format(monkeypatch):
    monkeypatch.setattr(reg, "_get", _fake_api({reg.API_TYPE: [{"exist": "N", "TYPE": "公司"}]}))
    with pytest.raises(reg.RegistryError, match="查無"):
        reg.lookup("22099131")
    with pytest.raises(reg.RegistryError, match="格式"):
        reg.lookup("12345678")


def test_network_error_is_friendly(monkeypatch):
    def boom(*a, **k):
        raise OSError("timed out")
    monkeypatch.setattr(reg.urllib.request, "urlopen", boom)
    with pytest.raises(reg.RegistryError, match="暫時無法連線"):
        reg.lookup("22099131")
