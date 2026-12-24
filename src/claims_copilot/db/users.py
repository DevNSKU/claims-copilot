"""Users and their API keys. Only the hash of a key is saved, never the key."""

import secrets
from hashlib import sha256
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from claims_copilot.db.tables import ApiKeyRow, UserRow
from claims_copilot.domain.models import User, UserRole


def hash_key(key: str) -> str:
    """A key is long and random, so a fast hash is enough. A password would need a slow one."""
    return sha256(key.encode()).hexdigest()


class UserStore(Protocol):
    def by_key(self, key: str) -> User | None: ...


class PostgresUserStore:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def by_key(self, key: str) -> User | None:
        active = (
            select(UserRow)
            .join(ApiKeyRow, ApiKeyRow.user_id == UserRow.id)
            .where(
                ApiKeyRow.key_hash == hash_key(key),
                ApiKeyRow.revoked_at.is_(None),
                UserRow.disabled_at.is_(None),
            )
        )
        with self._sessions() as session:
            row = session.scalar(active)
            if row is None:
                return None
            return User(
                id=row.id,
                username=row.username,
                display_name=row.display_name,
                role=UserRole(row.role),
            )

    def add_missing(self, username: str, display_name: str, role: UserRole) -> UUID:
        """The user's id. A user who is already there is kept."""
        with self._sessions.begin() as session:
            values = {"username": username, "display_name": display_name, "role": role.value}
            session.execute(insert(UserRow).values(id=uuid4(), **values).on_conflict_do_nothing())
            return session.scalars(select(UserRow.id).where(UserRow.username == username)).one()

    def add_key(self, user_id: UUID, key: str | None = None) -> str:
        """Save a key for the user and return it. This is the only time it can be seen."""
        key = key or f"ck_{secrets.token_urlsafe(32)}"
        with self._sessions.begin() as session:
            session.execute(
                insert(ApiKeyRow)
                .values(id=uuid4(), user_id=user_id, key_hash=hash_key(key))
                .on_conflict_do_nothing()
            )
        return key
