"""コード生成デモ API

GitHub Copilot SDK を使って自然言語の説明からコードを生成します。
system_message オプションでコード生成に特化した指示を設定します。
"""

import asyncio
import json
import os

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from copilot import CopilotClient

from ghcp_sdk_demo.demos.permissions import auto_approve_permission
from ghcp_sdk_demo.dependencies import get_user_client, release_user_client

router = APIRouter(tags=["codegen"])

DEFAULT_MODEL = os.getenv("COPILOT_MODEL", "claude-opus-4.6")

CODEGEN_SYSTEM_MESSAGE = {
    "content": (
        "あなたは優秀なプログラマーです。"
        "ユーザーの説明に基づいて、クリーンで動作するコードの例を提示してください。"
        "コード例の提示のみを行い、ファイルの作成や実装は絶対に行わないでください。"
        "コードブロックとして出力し、必要に応じてコメントを付けてください。"
        "言語はユーザーが指定した言語を使用してください。"
    )
}


class CodegenRequest(BaseModel):
    """コード生成リクエスト"""

    description: str
    language: str = "python"
    model: str = DEFAULT_MODEL


@router.post("/codegen")
async def codegen(
    body: CodegenRequest,
    request: Request,
    client: CopilotClient = Depends(get_user_client),
) -> StreamingResponse:
    """コード生成。自然言語の説明からコードを生成して SSE で配信。"""
    prompt = f"言語: {body.language}\n\n{body.description}"

    async def event_stream():
        try:
            session = await client.create_session(
                model=body.model,
                streaming=True,
                system_message=CODEGEN_SYSTEM_MESSAGE,
                on_permission_request=auto_approve_permission,
            )
            done = asyncio.Event()
            chunks: asyncio.Queue[str | None] = asyncio.Queue()

            def on_event(event):
                etype = event.type.value
                if etype == "assistant.message_delta":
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
            await session.send({"prompt": prompt})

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
