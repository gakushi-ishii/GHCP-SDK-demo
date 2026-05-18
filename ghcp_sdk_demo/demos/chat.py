"""チャットデモ API

GitHub Copilot SDK のストリーミングチャット機能をデモします。
SSE (Server-Sent Events) でリアルタイムにレスポンスを配信します。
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

router = APIRouter(tags=["chat"])

DEFAULT_MODEL = os.getenv("COPILOT_MODEL", "claude-opus-4.6")


class ChatRequest(BaseModel):
    """チャットリクエスト"""

    prompt: str
    model: str = DEFAULT_MODEL


@router.post("/chat")
async def chat(
    body: ChatRequest,
    request: Request,
    client: CopilotClient = Depends(get_user_client),
) -> StreamingResponse:
    """ストリーミングチャット。SSE でトークンごとに配信。"""

    async def event_stream():
        try:
            session = await client.create_session(
                model=body.model,
                streaming=True,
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
