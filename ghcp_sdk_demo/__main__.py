"""エントリーポイント: python -m ghcp_sdk_demo で Web サーバーを起動"""

import sys

import uvicorn


def main() -> None:
    """uvicorn で FastAPI アプリを起動"""
    # Windows の cp932 等の非 UTF-8 コンソールでも絵文字を出力できるようにする
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    uvicorn.run(
        "ghcp_sdk_demo.app:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
    )


if __name__ == "__main__":
    main()
