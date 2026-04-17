"""GitHub OAuth 認証ルート

GitHub OAuth App を使ったログイン・コールバック・ログアウト・認証状態取得。
Copilot サブスクリプション確認を含む。
"""

import logging
import os
import secrets
import time
from typing import Optional

import httpx
from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse, JSONResponse

from ghcp_sdk_demo.session_store import SessionData

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

GITHUB_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_USER_URL = "https://api.github.com/user"
GITHUB_COPILOT_TOKEN_URL = "https://api.github.com/copilot_internal/v2/token"

# CSRF 防止用 state を保存（in-memory）
_pending_states: dict[str, float] = {}


def _get_client_id() -> str:
    return os.getenv("GITHUB_OAUTH_CLIENT_ID", "")


def _get_client_secret() -> str:
    return os.getenv("GITHUB_OAUTH_CLIENT_SECRET", "")


def is_oauth_configured() -> bool:
    """OAuth が設定されているか"""
    return bool(_get_client_id() and _get_client_secret())


async def check_copilot_access(access_token: str) -> bool:
    """Copilot サブスクリプションの有無を確認

    /copilot_internal/v2/token は内部 API のため、OAuth トークンでは
    正しく応答しない場合がある。失敗時は true を返し、実際の利用時に
    エラーがあればそこで検出する。
    """
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                GITHUB_COPILOT_TOKEN_URL,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                    "User-Agent": "ghcp-sdk-demo/2.0",
                },
                timeout=5.0,
            )
            if response.status_code == 200:
                return True
            # 401/403 は未契約の可能性が高いが、このエンドポイントは
            # OAuth App トークンでは正しく動作しないことがあるため、
            # 明確な拒否（401）のみ false とする
            if response.status_code == 401:
                return False
            # それ以外（403, 404, 500 等）は判定不能 → 楽観的に true
            return True
    except Exception:
        # ネットワークエラー等 → 判定不能、楽観的に true
        return True


@router.get("/login")
async def login(request: Request) -> Response:
    """GitHub OAuth 認証ページにリダイレクト"""
    if not is_oauth_configured():
        return JSONResponse(
            {"error": "OAuth is not configured"}, status_code=500
        )

    # CSRF 防止用 state を生成
    state = secrets.token_urlsafe(32)
    _pending_states[state] = time.time()

    # 古い state をクリーンアップ（10 分以上前のもの）
    now = time.time()
    expired = [k for k, v in _pending_states.items() if now - v > 600]
    for k in expired:
        _pending_states.pop(k, None)

    params = {
        "client_id": _get_client_id(),
        "scope": "read:user",
        "state": state,
    }
    url = f"{GITHUB_AUTHORIZE_URL}?{'&'.join(f'{k}={v}' for k, v in params.items())}"
    return RedirectResponse(url=url, status_code=302)


@router.get("/callback")
async def callback(
    request: Request,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
) -> Response:
    """GitHub OAuth コールバック"""
    from ghcp_sdk_demo.app import session_store

    if error:
        return RedirectResponse(url="/?auth_error=denied", status_code=302)

    if not code or not state:
        return RedirectResponse(url="/?auth_error=missing_params", status_code=302)

    # state 検証（CSRF 防止）
    if state not in _pending_states:
        return RedirectResponse(url="/?auth_error=invalid_state", status_code=302)
    _pending_states.pop(state)

    # code → access_token 交換
    async with httpx.AsyncClient() as http_client:
        token_response = await http_client.post(
            GITHUB_TOKEN_URL,
            data={
                "client_id": _get_client_id(),
                "client_secret": _get_client_secret(),
                "code": code,
            },
            headers={"Accept": "application/json"},
        )

        if token_response.status_code != 200:
            return RedirectResponse(
                url="/?auth_error=token_exchange_failed", status_code=302
            )

        token_data = token_response.json()
        access_token = token_data.get("access_token")
        if not access_token:
            error_desc = token_data.get("error_description", "unknown error")
            return RedirectResponse(
                url=f"/?auth_error={error_desc}", status_code=302
            )

        # ユーザー情報取得
        user_response = await http_client.get(
            GITHUB_USER_URL,
            headers={"Authorization": f"Bearer {access_token}"},
        )

        if user_response.status_code != 200:
            return RedirectResponse(
                url="/?auth_error=user_fetch_failed", status_code=302
            )

        user_data = user_response.json()

    # Copilot サブスクリプション確認
    has_copilot = await check_copilot_access(access_token)
    logger.info(
        "User %s copilot access: %s", user_data.get("login"), has_copilot
    )

    # セッション作成（トークンは暗号化して保存）
    session_data = SessionData.create_with_token(
        github_token=access_token,
        user_id=user_data["id"],
        user_login=user_data["login"],
        user_avatar_url=user_data.get("avatar_url", ""),
        has_copilot=has_copilot,
    )

    signed_id = session_store.create(session_data)

    response = RedirectResponse(url="/", status_code=302)
    response.set_cookie(
        key=session_store.COOKIE_NAME,
        value=signed_id,
        httponly=True,
        samesite="lax",
        max_age=session_store.MAX_AGE,
        path="/",
    )
    return response


@router.post("/logout")
async def logout(request: Request) -> Response:
    """ログアウト: セッション破棄 + クライアント停止"""
    from ghcp_sdk_demo.app import session_store, client_manager

    signed_id = request.cookies.get(session_store.COOKIE_NAME)
    if signed_id:
        user_id = session_store.delete(signed_id)
        if user_id is not None and client_manager is not None:
            await client_manager.remove(user_id)

    response = RedirectResponse(url="/", status_code=302)
    response.delete_cookie(key=session_store.COOKIE_NAME, path="/")
    return response


@router.get("/status")
async def auth_status(request: Request) -> JSONResponse:
    """認証状態を返す"""
    from ghcp_sdk_demo.app import session_store, is_oauth_mode

    if not is_oauth_mode():
        return JSONResponse({
            "authenticated": True,
            "mode": "legacy",
            "user": None,
        })

    signed_id = request.cookies.get(session_store.COOKIE_NAME)
    if not signed_id:
        return JSONResponse({
            "authenticated": False,
            "mode": "oauth",
        })

    session = session_store.get(signed_id)
    if not session:
        return JSONResponse({
            "authenticated": False,
            "mode": "oauth",
        })

    return JSONResponse({
        "authenticated": True,
        "mode": "oauth",
        "user": {
            "login": session.user_login,
            "avatar_url": session.user_avatar_url,
        },
        "has_copilot": session.has_copilot,
    })
