"""FastAPI 依存関係

循環インポートを回避するため、app.py とは別モジュールに配置。
"""

import logging

from fastapi import Request
from fastapi import HTTPException

from copilot import CopilotClient

logger = logging.getLogger(__name__)


async def get_user_client(request: Request) -> CopilotClient:
    """リクエストからユーザーの CopilotClient を取得する依存関係

    - OAuth モード: セッションから暗号化トークンを復号し、ユーザー固有のクライアントを返す
    - レガシーモード: 共有クライアントを返す
    """
    from ghcp_sdk_demo.app import (
        is_oauth_mode,
        get_legacy_client,
        session_store,
        client_manager,
    )

    if not is_oauth_mode():
        return get_legacy_client()

    signed_id = request.cookies.get(session_store.COOKIE_NAME)
    if not signed_id:
        raise HTTPException(status_code=401, detail="認証が必要です")

    session = session_store.get(signed_id)
    if not session:
        raise HTTPException(status_code=401, detail="セッションが無効です")

    if client_manager is None:
        raise HTTPException(status_code=500, detail="ClientManager が初期化されていません")

    # 暗号化トークンを復号（復号失敗 = セッション無効）
    try:
        github_token = session.get_token()
    except Exception:
        logger.warning("Token decryption failed for user %d", session.user_id)
        raise HTTPException(status_code=401, detail="セッショントークンが無効です")

    try:
        client = await client_manager.get_or_create(
            user_id=session.user_id,
            github_token=github_token,
        )
        # user_id をリクエストの state に保存（release 用）
        request.state.copilot_user_id = session.user_id
        return client
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))


async def release_user_client(request: Request) -> None:
    """リクエスト完了後にクライアントのアクティブセッション数をデクリメント"""
    from ghcp_sdk_demo.app import is_oauth_mode, client_manager

    if not is_oauth_mode() or client_manager is None:
        return

    user_id = getattr(request.state, "copilot_user_id", None)
    if user_id is not None:
        await client_manager.release(user_id)
