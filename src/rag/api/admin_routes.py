"""`/admin/*` routes (spec 017). Every route first requires a signed-in user whose role, loaded
from the database for this request, is admin (FR-001, FR-002); the acting tenant is that user's
tenant from the same row, never anything in the request."""

import uuid
from collections.abc import Callable
from dataclasses import asdict
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, Field, StrictBool, StrictStr

from rag.access import User
from rag.admin import (
    MAX_UPLOAD_BYTES,
    Actor,
    AdminError,
    AdminService,
    Conflict,
    Invalid,
    NotFound,
)

ADMINS_ONLY = "Admins only."


class UserOut(BaseModel):
    id: str
    email: str
    role: str
    disabled: bool
    groups: list[str]


class NewUser(BaseModel):
    email: StrictStr = Field(max_length=254)
    role: Literal["admin", "member"] = "member"


class UserChange(BaseModel):
    role: Literal["admin", "member"] | None = None
    disabled: StrictBool | None = None


class GroupOut(BaseModel):
    id: str
    name: str
    members: list[str]


class NewGroup(BaseModel):
    name: StrictStr = Field(max_length=200)


class DocumentOut(BaseModel):
    id: str
    kind: str
    title: str
    source: str
    status: str
    users: list[str]
    groups: list[str]
    reason: str | None
    updated_at: datetime | None


class UploadOut(BaseModel):
    id: str
    status: str


class WidgetOut(BaseModel):
    tenant: str
    widget_key: str
    allowed_origins: list[str]
    title: str
    color: str
    snippet: str


class WidgetChange(BaseModel):
    allowed_origins: list[StrictStr] = Field(max_length=50)
    title: StrictStr = Field(max_length=200)
    color: StrictStr = Field(max_length=20)


class UsageOut(BaseModel):
    day: date
    questions: int
    answered: int
    no_answer: int
    refused: int


class DashboardDayOut(BaseModel):
    day: date
    questions: int
    people: int
    answered: int
    no_answer: int
    refused: int
    failed: int
    typical_ms: int | None


class DashboardOut(BaseModel):
    questions: int
    people: int
    answered: int
    no_answer: int
    refused: int
    failed: int
    cached: int
    documents: int
    records: int
    both: int
    average_ms: int | None
    typical_ms: int | None
    slow_ms: int | None
    days: list[DashboardDayOut]


def _strs(values: Any) -> list[str]:
    return [str(v) for v in values]


def _fail(exc: AdminError) -> HTTPException:
    if isinstance(exc, NotFound):
        return HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    if isinstance(exc, Conflict):
        return HTTPException(status.HTTP_409_CONFLICT, str(exc))
    if isinstance(exc, Invalid):
        return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    return HTTPException(status.HTTP_400_BAD_REQUEST, "Request refused.")


def build_admin_router(
    current_user: Callable[..., User], public_url: Callable[[], str]
) -> APIRouter:
    def require_admin(user: Annotated[User, Depends(current_user)]) -> Actor:
        # The role is from the DB row loaded by current_user for THIS request (invariant 1).
        if not user.is_admin:
            raise HTTPException(status.HTTP_403_FORBIDDEN, ADMINS_ONLY)
        return Actor(id=user.id, tenant_id=user.tenant_id)

    def admin_service(request: Request) -> AdminService:
        service: AdminService | None = getattr(request.app.state, "admin_service", None)
        if service is None:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Admin is not available.")
        return service

    # Order matters: the admin check runs before anything else is touched.
    AdminActor = Annotated[Actor, Depends(require_admin)]
    Svc = Annotated[AdminService, Depends(admin_service)]
    router = APIRouter(prefix="/admin", tags=["admin"])

    def user_out(u: Any) -> UserOut:
        return UserOut(
            id=str(u.id), email=u.email, role=u.role, disabled=u.disabled, groups=_strs(u.groups)
        )

    def widget_out(w: Any) -> WidgetOut:
        base = public_url().rstrip("/")
        snippet = f'<script src="{base}/widget.js" data-key="{w.widget_key}" async></script>'
        return WidgetOut(
            tenant=w.tenant,
            widget_key=w.widget_key,
            allowed_origins=list(w.allowed_origins),
            title=w.title,
            color=w.color,
            snippet=snippet,
        )

    @router.get("/users")
    def list_users(actor: AdminActor, svc: Svc) -> list[UserOut]:
        return [user_out(u) for u in svc.list_users(actor)]

    @router.post("/users", status_code=status.HTTP_201_CREATED)
    def add_user(body: NewUser, actor: AdminActor, svc: Svc) -> UserOut:
        try:
            return user_out(svc.add_user(actor, body.email, body.role))
        except AdminError as exc:
            raise _fail(exc) from None

    @router.patch("/users/{user_id}")
    def update_user(user_id: uuid.UUID, body: UserChange, actor: AdminActor, svc: Svc) -> UserOut:
        try:
            return user_out(svc.update_user(actor, user_id, body.role, body.disabled))
        except AdminError as exc:
            raise _fail(exc) from None

    @router.get("/groups")
    def list_groups(actor: AdminActor, svc: Svc) -> list[GroupOut]:
        return [
            GroupOut(id=str(g.id), name=g.name, members=_strs(g.members))
            for g in svc.list_groups(actor)
        ]

    @router.post("/groups", status_code=status.HTTP_201_CREATED)
    def create_group(body: NewGroup, actor: AdminActor, svc: Svc) -> GroupOut:
        try:
            g = svc.create_group(actor, body.name)
        except AdminError as exc:
            raise _fail(exc) from None
        return GroupOut(id=str(g.id), name=g.name, members=_strs(g.members))

    @router.delete("/groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_group(group_id: uuid.UUID, actor: AdminActor, svc: Svc) -> Response:
        try:
            svc.delete_group(actor, group_id)
        except AdminError as exc:
            raise _fail(exc) from None
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.put("/groups/{group_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
    def add_member(
        group_id: uuid.UUID, user_id: uuid.UUID, actor: AdminActor, svc: Svc
    ) -> Response:
        try:
            svc.set_member(actor, group_id, user_id, member=True)
        except AdminError as exc:
            raise _fail(exc) from None
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.delete("/groups/{group_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
    def remove_member(
        group_id: uuid.UUID, user_id: uuid.UUID, actor: AdminActor, svc: Svc
    ) -> Response:
        try:
            svc.set_member(actor, group_id, user_id, member=False)
        except AdminError as exc:
            raise _fail(exc) from None
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.get("/documents")
    def list_documents(actor: AdminActor, svc: Svc) -> list[DocumentOut]:
        return [
            DocumentOut(
                id=str(d.id),
                kind=d.kind,
                title=d.title,
                source=d.source,
                status=d.status,
                users=_strs(d.users),
                groups=_strs(d.groups),
                reason=d.reason,
                updated_at=d.updated_at,
            )
            for d in svc.list_documents(actor)
        ]

    @router.post("/documents", status_code=status.HTTP_202_ACCEPTED)
    async def upload_document(
        request: Request,
        actor: AdminActor,
        svc: Svc,
        file: Annotated[UploadFile, File()],
        users: Annotated[list[uuid.UUID] | None, Form()] = None,
        groups: Annotated[list[uuid.UUID] | None, Form()] = None,
    ) -> UploadOut:
        content = await file.read(MAX_UPLOAD_BYTES + 1)
        try:
            upload_id = svc.upload(
                actor, file.filename or "", content, tuple(users or ()), tuple(groups or ())
            )
        except AdminError as exc:
            raise _fail(exc) from None
        # Spec 019 FR-001: start ingesting now; never fails the upload.
        jobs = getattr(request.app.state, "upload_jobs", None)
        if jobs is not None:
            await jobs.notify(actor.tenant_id)
        return UploadOut(id=str(upload_id), status="pending")

    @router.delete("/documents/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_document(item_id: uuid.UUID, actor: AdminActor, svc: Svc) -> Response:
        try:
            svc.delete_document(actor, item_id)
        except AdminError as exc:
            raise _fail(exc) from None
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.get("/widget")
    def get_widget(actor: AdminActor, svc: Svc) -> WidgetOut:
        return widget_out(svc.get_widget(actor))

    @router.put("/widget")
    def update_widget(body: WidgetChange, actor: AdminActor, svc: Svc) -> WidgetOut:
        try:
            return widget_out(
                svc.update_widget(actor, body.allowed_origins, body.title, body.color)
            )
        except AdminError as exc:
            raise _fail(exc) from None

    @router.get("/usage")
    def usage(actor: AdminActor, svc: Svc, days: int = 30) -> list[UsageOut]:
        try:
            rows = svc.usage(actor, days)
        except AdminError as exc:
            raise _fail(exc) from None
        return [
            UsageOut(
                day=r.day,
                questions=r.questions,
                answered=r.answered,
                no_answer=r.no_answer,
                refused=r.refused,
            )
            for r in rows
        ]

    @router.get("/dashboard")
    def dashboard(actor: AdminActor, svc: Svc, days: int = 30) -> DashboardOut:
        try:
            return DashboardOut.model_validate(asdict(svc.dashboard(actor, days)))
        except AdminError as exc:
            raise _fail(exc) from None

    return router
