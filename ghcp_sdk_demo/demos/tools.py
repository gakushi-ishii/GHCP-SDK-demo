"""カスタムツールデモ API

GitHub Copilot SDK の @define_tool 機能をデモします。
LLM がカスタムツール（Function Calling）を呼び出す様子をリアルタイムに可視化します。
"""

import asyncio
import json
import os
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from copilot import CopilotClient, define_tool

from ghcp_sdk_demo.demos.permissions import auto_approve_permission
from ghcp_sdk_demo.dependencies import get_user_client, release_user_client

router = APIRouter(tags=["tools"])

DEFAULT_MODEL = os.getenv("COPILOT_MODEL", "claude-opus-4.6")


# ─── カスタムツール定義 ───


class GetCurrentTimeParams(BaseModel):
    """現在時刻を取得するツールのパラメータ"""

    timezone_name: str = Field(
        default="UTC", description="タイムゾーン名（例: UTC, Asia/Tokyo）"
    )


@define_tool(description="現在の日時を取得します")
async def get_current_time(params: GetCurrentTimeParams) -> str:
    """現在の日時を返す"""
    now = datetime.now(timezone.utc)
    return f"現在の UTC 日時: {now.strftime('%Y-%m-%d %H:%M:%S %Z')}"


class CalculateParams(BaseModel):
    """計算ツールのパラメータ"""

    expression: str = Field(description="計算式（例: 2 + 3 * 4）")


@define_tool(description="数式を計算します。四則演算をサポートします。")
async def calculate(params: CalculateParams) -> str:
    """安全に数式を評価する"""
    allowed = set("0123456789+-*/.() ")
    if not all(c in allowed for c in params.expression):
        return "エラー: 無効な文字が含まれています。数値と演算子のみ使用できます。"
    try:
        result = eval(params.expression)  # noqa: S307
        return f"{params.expression} = {result}"
    except Exception as e:
        return f"計算エラー: {e}"


class FetchWeatherParams(BaseModel):
    """天気取得ツールのパラメータ"""

    city: str = Field(description="都市名（例: 東京, New York）")


@define_tool(description="指定された都市の現在の天気情報を取得します")
async def fetch_weather(params: FetchWeatherParams) -> str:
    """Open-Meteo API から実際の天気データを取得する"""
    import httpx

    # WMO 天気コードの日本語マッピング
    wmo_codes = {
        0: "快晴 ☀️", 1: "晴れ 🌤️", 2: "一部曇り ⛅", 3: "曇り ☁️",
        45: "霧 🌫️", 48: "着氷性の霧 🌫️",
        51: "小雨 🌦️", 53: "雨 🌧️", 55: "強い雨 🌧️",
        61: "小雨 🌦️", 63: "雨 🌧️", 65: "大雨 🌧️",
        71: "小雪 🌨️", 73: "雪 ❄️", 75: "大雪 ❄️",
        80: "にわか雨 🌦️", 81: "にわか雨 🌧️", 82: "激しいにわか雨 🌧️",
        95: "雷雨 ⛈️", 96: "雹を伴う雷雨 ⛈️", 99: "激しい雹を伴う雷雨 ⛈️",
    }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            # 1. 都市名 → 座標（ジオコーディング）
            geo_resp = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": params.city, "count": 1, "language": "ja"},
            )
            geo_data = geo_resp.json()
            results = geo_data.get("results")
            if not results:
                return f"「{params.city}」が見つかりませんでした。"

            location = results[0]
            lat = location["latitude"]
            lon = location["longitude"]
            place_name = location.get("name", params.city)
            country = location.get("country", "")

            # 2. 現在の天気を取得
            weather_resp = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
                    "timezone": "auto",
                },
            )
            weather_data = weather_resp.json()
            current = weather_data.get("current", {})

            temp = current.get("temperature_2m", "N/A")
            humidity = current.get("relative_humidity_2m", "N/A")
            weather_code = current.get("weather_code", 0)
            wind = current.get("wind_speed_10m", "N/A")
            condition = wmo_codes.get(weather_code, f"コード {weather_code}")

            return (
                f"{place_name}（{country}）の天気: {condition}, "
                f"気温 {temp}°C, 湿度 {humidity}%, 風速 {wind} km/h"
            )
    except Exception as e:
        return f"天気情報の取得に失敗しました: {e}"


TOOLS_LIST = [get_current_time, calculate, fetch_weather]

# ツール情報（フロントエンド表示用）
TOOLS_INFO = [
    {
        "name": "get_current_time",
        "icon": "🕐",
        "description": "現在の日時を取得します",
        "sample_prompt": "今何時？",
        "params": [
            {"name": "timezone_name", "type": "string", "default": "UTC", "description": "タイムゾーン名（例: UTC, Asia/Tokyo）"}
        ],
    },
    {
        "name": "calculate",
        "icon": "🧮",
        "description": "数式を計算します。四則演算をサポートします。",
        "sample_prompt": "123 * 456 + 789 を計算して",
        "params": [
            {"name": "expression", "type": "string", "description": "計算式（例: 2 + 3 * 4）"}
        ],
    },
    {
        "name": "fetch_weather",
        "icon": "🌤️",
        "description": "指定された都市の現在の天気情報を取得します（Open-Meteo API）",
        "sample_prompt": "東京の天気を教えて",
        "params": [
            {"name": "city", "type": "string", "description": "都市名（例: 東京, New York）"}
        ],
    },
]


# ─── API エンドポイント ───


class ToolsRequest(BaseModel):
    """ツールデモリクエスト"""

    prompt: str
    model: str = DEFAULT_MODEL


@router.get("/tools/info")
async def tools_info():
    """利用可能なツール情報を返す"""
    return TOOLS_INFO


@router.post("/tools")
async def tools_demo(
    body: ToolsRequest,
    request: Request,
    client: CopilotClient = Depends(get_user_client),
) -> StreamingResponse:
    """カスタムツール付きチャット。ツール呼び出しの過程も SSE で可視化。"""

    async def event_stream():
        try:
            session = await client.create_session(
                model=body.model,
                streaming=True,
                tools=TOOLS_LIST,
                system_message={
                    "content": (
                        "あなたはアシスタントです。"
                        "必要に応じてツールを使って正確な情報を提供してください。"
                        "ツールの結果を自然な日本語で説明してください。"
                    )
                },
                on_permission_request=auto_approve_permission,
            )
            done = asyncio.Event()
            chunks: asyncio.Queue[str | None] = asyncio.Queue()

            def on_event(event):
                etype = event.type.value
                if etype == "tool.execution_start":
                    tool_name = getattr(event.data, "tool_name", "unknown")
                    mcp_server = getattr(event.data, "mcp_server_name", None)
                    mcp_tool = getattr(event.data, "mcp_tool_name", None)
                    payload = {"type": "tool_start", "tool": tool_name}
                    if mcp_server:
                        payload["mcp_server"] = mcp_server
                    if mcp_tool:
                        payload["mcp_tool"] = mcp_tool
                    chunks.put_nowait(f"data: {json.dumps(payload)}\n\n")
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
