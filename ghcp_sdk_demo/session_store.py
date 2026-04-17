"""サーバー側セッションストア

GitHub OAuth トークンを暗号化してサーバー側で保管し、
クライアントには署名付きセッション ID のみを Cookie で渡す。
"""

import secrets
import time
from dataclasses import dataclass, field
from typing import Optional

from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

from ghcp_sdk_demo.crypto import encrypt_token, decrypt_token


@dataclass
class SessionData:
    """セッションに保存するデータ"""

    encrypted_token: str  # AES-256-GCM で暗号化された GitHub トークン
    user_id: int
    user_login: str
    user_avatar_url: str
    has_copilot: bool = True
    created_at: float = field(default_factory=time.time)
    last_used_at: float = field(default_factory=time.time)

    def touch(self) -> None:
        self.last_used_at = time.time()

    def get_token(self) -> str:
        """暗号化トークンを復号して返す"""
        return decrypt_token(self.encrypted_token)

    @staticmethod
    def create_with_token(
        github_token: str,
        user_id: int,
        user_login: str,
        user_avatar_url: str,
        has_copilot: bool = True,
    ) -> "SessionData":
        """平文トークンから暗号化して SessionData を作成"""
        return SessionData(
            encrypted_token=encrypt_token(github_token),
            user_id=user_id,
            user_login=user_login,
            user_avatar_url=user_avatar_url,
            has_copilot=has_copilot,
        )


class SessionStore:
    """サーバー側 in-memory セッション管理"""

    COOKIE_NAME = "session_id"
    MAX_AGE = 60 * 60 * 24  # 24 hours

    def __init__(self, secret_key: str) -> None:
        self._serializer = URLSafeTimedSerializer(secret_key)
        self._sessions: dict[str, SessionData] = {}

    def create(self, data: SessionData) -> str:
        """新しいセッションを作成し、署名付きセッション ID を返す"""
        raw_id = secrets.token_urlsafe(32)
        self._sessions[raw_id] = data
        return self._serializer.dumps(raw_id)

    def get(self, signed_id: str) -> Optional[SessionData]:
        """署名付きセッション ID からセッションデータを取得"""
        try:
            raw_id = self._serializer.loads(signed_id, max_age=self.MAX_AGE)
        except (BadSignature, SignatureExpired):
            return None

        session = self._sessions.get(raw_id)
        if session is not None:
            session.touch()
        return session

    def delete(self, signed_id: str) -> Optional[int]:
        """セッションを削除し、ユーザー ID を返す"""
        try:
            raw_id = self._serializer.loads(signed_id, max_age=self.MAX_AGE)
        except (BadSignature, SignatureExpired):
            return None

        session = self._sessions.pop(raw_id, None)
        return session.user_id if session else None

    def get_user_id_for_cleanup(self, signed_id: str) -> Optional[int]:
        """セッション ID からユーザー ID を取得（削除せず）"""
        try:
            raw_id = self._serializer.loads(signed_id, max_age=self.MAX_AGE)
        except (BadSignature, SignatureExpired):
            return None
        session = self._sessions.get(raw_id)
        return session.user_id if session else None

    def cleanup_expired(self) -> list[int]:
        """期限切れセッションを削除し、影響するユーザー ID のリストを返す"""
        now = time.time()
        expired_keys = [
            k
            for k, v in self._sessions.items()
            if now - v.created_at > self.MAX_AGE
        ]
        user_ids = []
        for key in expired_keys:
            session = self._sessions.pop(key, None)
            if session:
                user_ids.append(session.user_id)
        return user_ids
