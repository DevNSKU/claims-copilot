"""The pages for admins: who can use the app, and what it runs with."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Request, Response
from pydantic import ValidationError

from claims_copilot.api.review import Assessments
from claims_copilot.config import Settings
from claims_copilot.db.users import PostgresUserStore, UserChangeError
from claims_copilot.domain.models import User, UserCreate, UserRole
from claims_copilot.web.pages import PageAdmin, go_to, plain, same_site, templates

router = APIRouter(include_in_schema=False, dependencies=[Depends(same_site)])


def get_users(request: Request) -> PostgresUserStore:
    store: PostgresUserStore = request.app.state.user_store
    return store


Users = Annotated[PostgresUserStore, Depends(get_users)]


def users_page(
    request: Request,
    users: PostgresUserStore,
    admin: User,
    error: str | None = None,
    typed: dict[str, str] | None = None,
) -> Response:
    context = {
        "user": admin,
        "users": users.all(),
        "changes": users.recent_changes(),
        "roles": list(UserRole),
        "typed": typed or {},
        "error": error,
    }
    return templates.TemplateResponse(
        request, "users.html", context, status_code=422 if error else 200
    )


def key_page(request: Request, admin: User, name: str, key: str, replaced: bool) -> Response:
    context = {"user": admin, "name": name, "key": key, "replaced": replaced}
    headers = {"Cache-Control": "no-store"}
    return templates.TemplateResponse(request, "new_key.html", context, headers=headers)


@router.get("/users")
def show_users(request: Request, users: Users, admin: PageAdmin) -> Response:
    return users_page(request, users, admin)


@router.post("/users")
def add_user(
    request: Request,
    users: Users,
    admin: PageAdmin,
    username: Annotated[str, Form()] = "",
    display_name: Annotated[str, Form()] = "",
    role: Annotated[str, Form()] = "",
) -> Response:
    typed = {"username": username.strip(), "display_name": display_name.strip(), "role": role}
    try:
        new = UserCreate.model_validate(typed)
        key = users.add(new, admin.id)
    except ValidationError as error:
        return users_page(request, users, admin, plain(error), typed)
    except UserChangeError as error:
        return users_page(request, users, admin, str(error), typed)
    return key_page(request, admin, new.display_name, key, replaced=False)


@router.post("/users/{user_id}/role")
def change_role(
    request: Request,
    user_id: UUID,
    users: Users,
    admin: PageAdmin,
    role: Annotated[UserRole, Form()],
) -> Response:
    try:
        users.change_role(user_id, role, admin.id)
    except UserChangeError as error:
        return users_page(request, users, admin, str(error))
    return go_to("/users")


@router.post("/users/{user_id}/key")
def replace_key(request: Request, user_id: UUID, users: Users, admin: PageAdmin) -> Response:
    try:
        name, key = users.replace_key(user_id, admin.id)
    except UserChangeError as error:
        return users_page(request, users, admin, str(error))
    return key_page(request, admin, name, key, replaced=True)


@router.post("/users/{user_id}/active")
def set_active(
    request: Request, user_id: UUID, users: Users, admin: PageAdmin, active: Annotated[bool, Form()]
) -> Response:
    try:
        users.set_active(user_id, active, admin.id)
    except UserChangeError as error:
        return users_page(request, users, admin, str(error))
    return go_to("/users")


def reader_name(settings: Settings) -> str:
    if settings.llm_provider == "claude":
        return f"Claude, {settings.claude_model} (paid)"
    if settings.llm_provider == "bedrock":
        return f"Claude on AWS Bedrock, {settings.bedrock_model} (paid)"
    if settings.llm_provider == "ollama":
        return f"Local model with Ollama, {settings.ollama_model} (free)"
    return "Demo reader (free)"


@router.get("/settings")
def show_settings(request: Request, assessments: Assessments, admin: PageAdmin) -> Response:
    """Only chosen values go to the page, never the settings object, because it holds secrets."""
    state = request.app.state
    context = {
        "user": admin,
        "reader": reader_name(state.settings),
        "search": "Words and meaning" if state.clause_search.uses_meaning else "Words only",
        "cost": assessments.cost_this_month(),
    }
    return templates.TemplateResponse(request, "settings.html", context)
