"""展示版企業網銀登入：只接受 data/mock_accounts.json 裡的三組公開展示帳號。

刻意的設計：
- 不連結任何真實網銀，不儲存、不記錄使用者輸入的帳號密碼（驗證完即丟棄）。
- 畫面會直接列出展示帳號並提醒「請勿輸入真實網銀帳密」，避免有人誤輸入真實帳密。
- 正式上線時，由華南把這裡換成真正的企業網銀登入（OAuth／SSO），不再自行處理密碼。
"""
from __future__ import annotations

import hmac
from typing import Any, Dict, Optional


def authenticate(username: str, password: str, accounts: Dict[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """帳密正確回傳該虛構帳戶，否則回傳 None（不透露是帳號還是密碼錯）。"""
    username = (username or "").strip().lower()
    for acc in accounts.values():
        same_user = hmac.compare_digest(username.encode("utf-8"), str(acc.get("username", "")).lower().encode("utf-8"))
        same_pw = hmac.compare_digest((password or "").encode("utf-8"), str(acc.get("password", "")).encode("utf-8"))
        if same_user and same_pw:
            return acc
    return None
