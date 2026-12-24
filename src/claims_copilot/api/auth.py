"""Who is asking, and are they allowed to change things."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from claims_copilot.db.users import UserStore
from claims_copilot.domain.models import User, UserRole

bearer = HTTPBearer(auto_error=False, description="Your API key.")


def get_user_store(request: Request) -> UserStore:
    store: UserStore = request.app.state.user_store
    return store


def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    users: Annotated[UserStore, Depends(get_user_store)],
) -> User:
    user = None if credentials is None else users.by_key(credentials.credentials)
    if user is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Send a valid API key: Authorization: Bearer <key>.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


SignedIn = Annotated[User, Depends(current_user)]


def current_adjuster(user: SignedIn) -> User:
    if user.role != UserRole.ADJUSTER:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an adjuster can do this.")
    return user


Adjuster = Annotated[User, Depends(current_adjuster)]
