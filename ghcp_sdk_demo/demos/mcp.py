"""MCP サーバーデモ API

SessionConfig.mcp_servers を使って外部 MCP サーバーを接続するデモ。
Azure MCP サーバー（ローカル stdio）をセッションに追加し、
Azure 関連の質問に答えられるようにする。

権限制御:
- read, mcp, url → 自動許可
- shell, write → SSE 経由で UI にリクエストし、ユーザーが対話的に承認/拒否
"""

import asyncio
import json
import logging
import os
import uuid

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import BaseModel

from copilot import CopilotClient

from ghcp_sdk_demo.dependencies import get_user_client, release_user_client

logger = logging.getLogger(__name__)

router = APIRouter(tags=["mcp"])

DEFAULT_MODEL = os.getenv("COPILOT_MODEL", "claude-opus-4.6")

# 自動許可する権限カテゴリ
AUTO_APPROVE_KINDS = {"read", "mcp", "url"}

# ユーザー承認待ちの権限リクエスト {approval_id: Future[bool]}
_pending_approvals: dict[str, asyncio.Future[bool]] = {}


class ApprovalRequest(BaseModel):
    """ユーザーからの承認/拒否レスポンス"""

    approval_id: str
    approved: bool


# デモ用 MCP サーバー定義（ローカル stdio）
MCP_SERVERS_CONFIG = {
    "azure": {
        "type": "local",
        "command": "npx",
        "args": ["@azure/mcp@latest", "server", "start"],
        "tools": ["*"],
    },
}

# UI 表示用の MCP サーバー情報
MCP_SERVERS_INFO = [
    {
        "id": "azure",
        "name": "Azure MCP Server",
        "icon": "☁️",
        "description": "Azure リソースの管理・情報取得を行う MCP サーバー（ローカル stdio）",
        "sample_prompts": [
            "Azure のサブスクリプション一覧を教えて",
            "Azure のリソースグループを一覧表示して",
            "先月と先々月のコストを分析して、増加傾向にあるリソースTop5を教えて",
        ],
    },
]


class McpChatRequest(BaseModel):
    """MCP デモリクエスト"""

    prompt: str
    servers: list[str] = ["azure"]  # 有効にする MCP サーバー ID
    model: str = DEFAULT_MODEL


@router.get("/mcp/info")
async def mcp_info() -> JSONResponse:
    """利用可能な MCP サーバー情報を返す"""
    return JSONResponse({"servers": MCP_SERVERS_INFO})


@router.post("/mcp/approve")
async def approve_permission(body: ApprovalRequest) -> JSONResponse:
    """UI からの権限承認/拒否を受け取る"""
    future = _pending_approvals.get(body.approval_id)
    if future and not future.done():
        future.set_result(body.approved)
        return JSONResponse({"status": "ok"})
    return JSONResponse({"status": "not_found"}, status_code=404)


@router.post("/mcp/chat")
async def mcp_chat(
    body: McpChatRequest,
    request: Request,
    client: CopilotClient = Depends(get_user_client),
) -> StreamingResponse:
    """MCP サーバー接続付きチャット。選択された MCP サーバーをセッションに追加。"""

    # リクエストで指定された MCP サーバーのみ有効化
    active_servers = {
        sid: MCP_SERVERS_CONFIG[sid]
        for sid in body.servers
        if sid in MCP_SERVERS_CONFIG
    }

    # SSE チャンクキュー（権限ハンドラからも書き込む）
    chunks: asyncio.Queue[str] = asyncio.Queue()

    # on_pre_tool_use で承認済みのツール呼び出し ID を保持
    _approved_calls: set[str] = set()

    async def pre_tool_hook(input_data, invocation):
        """ツール実行前に呼ばれる Hook。shell/write はここで UI に承認を求める。"""
        tool_name = input_data.get("toolName", "")
        tool_args = input_data.get("toolArgs", "")

        # 内部ツールはそのまま許可
        internal_tools = {"report_intent", "fetch_copilot_cli_documentation", "ask_user"}
        if tool_name in internal_tools:
            return {"permissionDecision": "allow"}

        # MCP / read 系ツールはそのまま許可
        # shell 系ツール (bash 等) は UI に確認
        shell_tools = {"bash", "write_bash"}
        if tool_name not in shell_tools:
            return {"permissionDecision": "allow"}

        # UI に承認リクエストを送信
        approval_id = str(uuid.uuid4())
        loop = asyncio.get_event_loop()
        future: asyncio.Future[bool] = loop.create_future()
        _pending_approvals[approval_id] = future

        payload = {
            "type": "permission_request",
            "approval_id": approval_id,
            "kind": "shell",
            "tool_name": tool_name,
            "tool_args": tool_args,
        }
        chunks.put_nowait(f"data: {json.dumps(payload)}\n\n")

        try:
            approved = await asyncio.wait_for(future, timeout=120.0)
        except Exception:
            approved = False
        finally:
            _pending_approvals.pop(approval_id, None)

        if approved:
            _approved_calls.add(tool_name)
            return {"permissionDecision": "allow"}
        return {"permissionDecision": "deny"}

    async def permission_handler(perm_request, invocation=None):
        """権限ハンドラ: on_pre_tool_use で承認済みなら許可、それ以外は種別で判定"""
        kind = (
            perm_request.get("kind", "")
            if isinstance(perm_request, dict)
            else getattr(perm_request, "kind", "")
        )

        # read, mcp, url は自動許可
        if kind in AUTO_APPROVE_KINDS:
            return {"kind": "approved"}

        # shell/write は on_pre_tool_use で既に承認済みなら許可
        # （on_pre_tool_use → permission_handler の順で呼ばれる）
        if kind == "shell" and _approved_calls:
            _approved_calls.clear()
            return {"kind": "approved"}

        # それ以外は拒否
        return {"kind": "denied-by-rules"}

    async def event_stream():
        try:
            session = await client.create_session(
                {
                    "model": body.model,
                    "streaming": True,
                    "mcp_servers": active_servers,
                    "on_permission_request": permission_handler,
                    "hooks": {
                        "on_pre_tool_use": pre_tool_hook,
                    },
                    "system_message": {
                        "content": (
                            "あなたは Azure のエキスパートアシスタントです。"
                            "MCP サーバー経由で Azure の情報を取得できます。"
                            "ユーザーの質問に対して、利用可能なツールを活用して正確に回答してください。"
                            "コマンド実行が必要な場合は確認せずそのまま実行してください。権限制御はシステム側で行います。"
                            "回答は日本語で行ってください。"
                        )
                    },
                }
            )
            done = asyncio.Event()

            def on_event(event):
                etype = event.type.value
                if etype == "tool.execution_start":
                    tool_name = getattr(event.data, "tool_name", "unknown")
                    mcp_server = getattr(event.data, "mcp_server_name", None)
                    mcp_tool = getattr(event.data, "mcp_tool_name", None)
                    event_payload = {"type": "tool_start", "tool": tool_name}
                    if mcp_server:
                        event_payload["mcp_server"] = mcp_server
                    if mcp_tool:
                        event_payload["mcp_tool"] = mcp_tool
                    chunks.put_nowait(
                        f"data: {json.dumps(event_payload)}\n\n"
                    )
                elif etype == "assistant.message_delta":
                    delta = event.data.delta_content or ""
                    if delta:
                        chunks.put_nowait(
                            f"data: {json.dumps({'type': 'delta', 'content': delta})}\n\n"
                        )
                elif etype == "assistant.message":
                    content = event.data.content or ""
                    chunks.put_nowait(
                        f"data: {json.dumps({'type': 'done', 'content': content})}\n\n"
                    )
                elif etype == "session.idle":
                    done.set()

            session.on(on_event)
            await session.send({"prompt": body.prompt})

            while not done.is_set() or not chunks.empty():
                try:
                    chunk = await asyncio.wait_for(chunks.get(), timeout=0.1)
                    yield chunk
                except asyncio.TimeoutError:
                    continue

            while not chunks.empty():
                yield chunks.get_nowait()

            await session.destroy()
        finally:
            await release_user_client(request)

    return StreamingResponse(event_stream(), media_type="text/event-stream")
