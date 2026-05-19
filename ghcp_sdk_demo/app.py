"""GitHub Copilot SDK デモ Web アプリケーション

FastAPI ベースの Web アプリケーション。
GitHub Copilot SDK の主要機能をブラウザ上でデモします。

認証モード:
- OAuth モード: GITHUB_OAUTH_CLIENT_ID が設定されている場合 → ユーザーごとの CopilotClient
- レガシーモード: 未設定の場合 → 環境変数の GITHUB_TOKEN で単一共有クライアント
"""

import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator, Optional

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from copilot import CopilotClient, SubprocessConfig

from ghcp_sdk_demo.auth import router as auth_router
from ghcp_sdk_demo.demos.chat import router as chat_router
from ghcp_sdk_demo.demos.codegen import router as codegen_router
from ghcp_sdk_demo.demos.tools import router as tools_router
from ghcp_sdk_demo.demos.mcp import router as mcp_router
from ghcp_sdk_demo.session_store import SessionStore
from ghcp_sdk_demo.client_manager import ClientManager

load_dotenv()

# ─── セッション & クライアント管理 ───

SESSION_SECRET = os.getenv("SESSION_SECRET_KEY", secrets.token_urlsafe(32))
session_store = SessionStore(SESSION_SECRET)

# OAuth モードの場合のみ ClientManager を使用
client_manager: Optional[ClientManager] = None

# レガシーモードの場合のみグローバルクライアントを使用
_legacy_client: Optional[CopilotClient] = None


def is_oauth_mode() -> bool:
    """OAuth モードかどうか"""
    return bool(
        os.getenv("GITHUB_OAUTH_CLIENT_ID")
        and os.getenv("GITHUB_OAUTH_CLIENT_SECRET")
    )


# headless モードでもデフォルトの GitHub MCP ツールを有効にする
COPILOT_CLI_ARGS: list[str] = []


def get_legacy_client() -> CopilotClient:
    """レガシーモードの共有 CopilotClient を取得"""
    if _legacy_client is None:
        raise RuntimeError("CopilotClient が初期化されていません")
    return _legacy_client


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """アプリのライフサイクル管理"""
    global _legacy_client, client_manager

    if is_oauth_mode():
        client_manager = ClientManager(cli_args=COPILOT_CLI_ARGS)
        await client_manager.start()
        print("✅ OAuth モード: ClientManager 起動完了")
    else:
        _legacy_client = CopilotClient(SubprocessConfig(cli_args=COPILOT_CLI_ARGS))
        await _legacy_client.start()
        print("✅ レガシーモード: Copilot SDK クライアント起動完了")

    yield

    if is_oauth_mode() and client_manager:
        await client_manager.stop()
        print("🛑 ClientManager 停止")
    elif _legacy_client:
        await _legacy_client.stop()
        print("🛑 Copilot SDK クライアント停止")


app = FastAPI(
    title="GitHub Copilot SDK Demo",
    description="GitHub Copilot SDK の機能をデモする Web アプリケーション",
    version="2.0.0",
    lifespan=lifespan,
)

# Auth router
app.include_router(auth_router)

# API routers
app.include_router(chat_router, prefix="/api")
app.include_router(codegen_router, prefix="/api")
app.include_router(tools_router, prefix="/api")
app.include_router(mcp_router, prefix="/api")

# 静的ファイル配信
static_dir = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.get("/")
async def index() -> FileResponse:
    """メインページを配信"""
    return FileResponse(str(static_dir / "index.html"))
