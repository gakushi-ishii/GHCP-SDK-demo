"""ユーザーごとの CopilotClient 管理

各ユーザーの OAuth トークンで個別の CopilotClient を起動・管理する。
CopilotClient はサブプロセスを起動するため、リソース管理が重要。
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Optional

from copilot import CopilotClient, SubprocessConfig

logger = logging.getLogger(__name__)

MAX_CLIENTS = 20
IDLE_TIMEOUT_SECONDS = 600  # 10 minutes


@dataclass
class ManagedClient:
    """管理対象のクライアント"""

    client: CopilotClient
    user_id: int
    github_token: str
    created_at: float = field(default_factory=time.time)
    last_used_at: float = field(default_factory=time.time)
    active_sessions: int = 0

    def touch(self) -> None:
        self.last_used_at = time.time()


class ClientManager:
    """ユーザーごとの CopilotClient プール管理"""

    def __init__(
        self,
        max_clients: int = MAX_CLIENTS,
        idle_timeout: int = IDLE_TIMEOUT_SECONDS,
        cli_args: list[str] | None = None,
    ) -> None:
        self._clients: dict[int, ManagedClient] = {}
        self._locks: dict[int, asyncio.Lock] = {}
        self._global_lock = asyncio.Lock()
        self._max_clients = max_clients
        self._idle_timeout = idle_timeout
        self._cli_args = cli_args or []
        self._cleanup_task: Optional[asyncio.Task[None]] = None

    async def start(self) -> None:
        """定期クリーンアップタスクを開始"""
        self._cleanup_task = asyncio.create_task(self._periodic_cleanup())

    async def stop(self) -> None:
        """全クライアントを停止しクリーンアップ"""
        if self._cleanup_task:
            self._cleanup_task.cancel()
            try:
                await self._cleanup_task
            except asyncio.CancelledError:
                pass

        for user_id in list(self._clients.keys()):
            await self._remove_client(user_id)
        self._locks.clear()

    async def get_or_create(
        self, user_id: int, github_token: str
    ) -> CopilotClient:
        """ユーザーのクライアントを取得または作成"""
        lock = await self._get_user_lock(user_id)

        async with lock:
            managed = self._clients.get(user_id)

            # トークンが変わった場合は再作成
            if managed and managed.github_token != github_token:
                logger.info("Token changed for user %d, recreating client", user_id)
                await self._remove_client(user_id)
                managed = None

            if managed:
                managed.touch()
                managed.active_sessions += 1
                return managed.client

            # キャパシティチェック
            if len(self._clients) >= self._max_clients:
                evicted = await self._evict_idle_client()
                if not evicted:
                    raise RuntimeError(
                        "サーバーの同時接続上限に達しました。しばらく待ってから再試行してください。"
                    )

            client = CopilotClient(
                SubprocessConfig(
                    github_token=github_token,
                    use_logged_in_user=False,
                    cli_args=self._cli_args,
                )
            )
            await client.start()
            logger.info("Created CopilotClient for user %d", user_id)

            managed = ManagedClient(
                client=client,
                user_id=user_id,
                github_token=github_token,
            )
            managed.active_sessions = 1
            self._clients[user_id] = managed
            return client

    async def release(self, user_id: int) -> None:
        """リクエスト完了後にアクティブセッション数をデクリメント"""
        managed = self._clients.get(user_id)
        if managed:
            managed.active_sessions = max(0, managed.active_sessions - 1)
            managed.touch()

    async def remove(self, user_id: int) -> None:
        """ユーザーのクライアントを停止・削除"""
        lock = await self._get_user_lock(user_id)
        async with lock:
            await self._remove_client(user_id)

    async def _remove_client(self, user_id: int) -> None:
        """内部: クライアントを停止・削除（ロック不要な内部メソッド）"""
        managed = self._clients.pop(user_id, None)
        if managed:
            try:
                await managed.client.stop()
                logger.info("Stopped CopilotClient for user %d", user_id)
            except Exception as e:
                logger.warning(
                    "Error stopping client for user %d: %s", user_id, e
                )

    async def _get_user_lock(self, user_id: int) -> asyncio.Lock:
        """ユーザーごとの asyncio.Lock を取得"""
        async with self._global_lock:
            if user_id not in self._locks:
                self._locks[user_id] = asyncio.Lock()
            return self._locks[user_id]

    async def _evict_idle_client(self) -> bool:
        """最もアイドル時間の長いクライアントを1つ削除"""
        candidates = [
            m
            for m in self._clients.values()
            if m.active_sessions == 0
        ]
        if not candidates:
            return False

        oldest = min(candidates, key=lambda m: m.last_used_at)
        await self._remove_client(oldest.user_id)
        return True

    async def _periodic_cleanup(self) -> None:
        """定期的にアイドルクライアントをクリーンアップ"""
        while True:
            try:
                await asyncio.sleep(60)
                now = time.time()
                idle_users = [
                    uid
                    for uid, m in self._clients.items()
                    if m.active_sessions == 0
                    and now - m.last_used_at > self._idle_timeout
                ]
                for uid in idle_users:
                    await self.remove(uid)
                    logger.info("Cleaned up idle client for user %d", uid)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("Cleanup error: %s", e)
