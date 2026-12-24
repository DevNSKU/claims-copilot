"""Users and their API keys. Only the hash of a key is saved, never the key."""

import secrets
from hashlib import sha256
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from claims_copilot.db.tables import ApiKeyRow, AuditEventRow, UserRow
from claims_copilot.domain.models import (
    ActorKind,
    AuditEvent,
    ManagedUser,
    User,
    UserCreate,
    UserRole,
)


class UserChangeError(Exception):
    """An admin asked for a change to a user that is not allowed."""


def hash_key(key: str) -> str:
    """A key is long and random, so a fast hash is enough. A password would need a slow one."""
    return sha256(key.encode()).hexdigest()


class UserStore(Protocol):
    def by_key(self, key: str) -> User | None: ...


def new_key() -> str:
    return f"ck_{secrets.token_urlsafe(32)}"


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
        key = key or new_key()
        with self._sessions.begin() as session:
            session.execute(
                insert(ApiKeyRow)
                .values(id=uuid4(), user_id=user_id, key_hash=hash_key(key))
                .on_conflict_do_nothing()
            )
        return key

    def all(self) -> list[ManagedUser]:
        with self._sessions() as session:
            return [
                ManagedUser(
                    id=row.id,
                    username=row.username,
                    display_name=row.display_name,
                    role=UserRole(row.role),
                    active=row.disabled_at is None,
                )
                for row in session.scalars(select(UserRow).order_by(UserRow.created_at, UserRow.id))
            ]

    def add(self, new: UserCreate, admin_id: UUID) -> str:
        """Add a user and return the key. This is the only time it can be seen."""
        with self._sessions.begin() as session:
            self._lock(session, admin_id)
            user_id = session.scalar(
                insert(UserRow)
                .values(id=uuid4(), **new.model_dump(mode="json"))
                .on_conflict_do_nothing()
                .returning(UserRow.id)
            )
            if user_id is None:
                raise UserChangeError(f"The username {new.username} is already taken.")
            key = self._replace_key(session, user_id)
            after = {"username": new.username, "role": new.role.value}
            self._save_event(session, admin_id, "user_added", None, after)
        return key

    def change_role(self, user_id: UUID, role: UserRole, admin_id: UUID) -> None:
        with self._sessions.begin() as session:
            user = self._lock(session, admin_id, user_id)
            if user.role == role:
                return
            before = {"username": user.username, "role": user.role}
            user.role = role.value
            after = {"username": user.username, "role": role.value}
            self._save_event(session, admin_id, "role_changed", before, after)

    def replace_key(self, user_id: UUID, admin_id: UUID) -> tuple[str, str]:
        """The user's name and new key. The old keys stop working."""
        with self._sessions.begin() as session:
            user = self._lock(session, admin_id, user_id)
            if user.disabled_at is not None:
                raise UserChangeError(f"{user.display_name} is turned off. Turn them on first.")
            key = self._replace_key(session, user_id)
            self._save_event(session, admin_id, "key_replaced", None, {"username": user.username})
            return user.display_name, key

    def set_active(self, user_id: UUID, active: bool, admin_id: UUID) -> None:
        with self._sessions.begin() as session:
            user = self._lock(session, admin_id, user_id)
            if (user.disabled_at is None) == active:
                return
            user.disabled_at = None if active else func.now()
            action = "user_turned_on" if active else "user_turned_off"
            self._save_event(session, admin_id, action, None, {"username": user.username})

    def recent_changes(self, limit: int = 10) -> list[AuditEvent]:
        events = (
            select(AuditEventRow, UserRow.username)
            .join(UserRow, UserRow.id == AuditEventRow.actor_user_id)
            .where(AuditEventRow.claim_id.is_(None))
            .order_by(AuditEventRow.id.desc())
            .limit(limit)
        )
        with self._sessions() as session:
            return [
                AuditEvent(
                    actor_kind=ActorKind(row.actor_kind),
                    actor_user_id=row.actor_user_id,
                    actor_name=username,
                    action=row.action,
                    before=row.before,
                    after=row.after,
                    at=row.at,
                )
                for row, username in session.execute(events)
            ]

    def _lock(self, session: Session, admin_id: UUID, user_id: UUID | None = None) -> UserRow:
        """Lock both people and return the user to change.

        The admin is checked again under the lock. Otherwise two admins who turn each other off at
        the same moment would leave nobody to manage users.
        """
        ids = [admin_id] if user_id is None else [admin_id, user_id]
        rows = select(UserRow).where(UserRow.id.in_(ids)).order_by(UserRow.id).with_for_update()
        found = {row.id: row for row in session.scalars(rows)}
        admin = found.get(admin_id)
        if admin is None or admin.role != UserRole.ADMIN or admin.disabled_at is not None:
            raise UserChangeError("You are no longer an admin.")
        if user_id is None:
            return admin
        if user_id == admin_id:
            raise UserChangeError("You cannot change your own account. Ask another admin.")
        if user_id not in found:
            raise UserChangeError("This user was not found.")
        return found[user_id]

    def _replace_key(self, session: Session, user_id: UUID) -> str:
        key = new_key()
        session.execute(
            update(ApiKeyRow)
            .where(ApiKeyRow.user_id == user_id, ApiKeyRow.revoked_at.is_(None))
            .values(revoked_at=func.now())
        )
        session.add(ApiKeyRow(id=uuid4(), user_id=user_id, key_hash=hash_key(key)))
        return key

    def _save_event(
        self,
        session: Session,
        admin_id: UUID,
        action: str,
        before: dict[str, str] | None,
        after: dict[str, str],
    ) -> None:
        session.add(
            AuditEventRow(
                actor_kind=ActorKind.USER.value,
                actor_user_id=admin_id,
                action=action,
                before=before,
                after=after,
            )
        )
