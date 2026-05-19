"""デモ用の権限ハンドラ。

`github-copilot-sdk` 0.3 以降、`CopilotClient.create_session()` は
`on_permission_request` を必須キーワード引数として要求します。
ツール／MCP を使わないデモでも必ず指定する必要があるため、
すべてのリクエストを自動承認する単純なハンドラを共有モジュールとして提供します。
"""

from typing import Any

from copilot.session import PermissionRequestResult


def auto_approve_permission(
    request: Any, invocation: dict[str, str] | None = None
) -> PermissionRequestResult:
    """すべての権限リクエストを自動承認する。

    デモアプリ用途のみ。本番では用途別に絞ったハンドラを用意してください。
    """
    return PermissionRequestResult(kind="approve-once")
