"""FastAPI app: health check, login/logout, and the `current_user` dependency.

`create_app(access_service)` is used by tests with in-memory stores. With no argument
(the Docker/uvicorn path) the real Postgres + Redis wiring is built at startup from
settings, after the data-policy check.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from rag.access import (
    AccessService,
    AuthError,
    LocalJWTProvider,
    RedisRevocationStore,
    SqlUserGroupStore,
    User,
)
from rag.shared import configure_logging, enforce_data_policy, get_settings, make_engine

_bearer = HTTPBearer(auto_error=False)

# Every auth failure returns exactly this, so a caller cannot tell which check failed.
_UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Not authenticated",
    headers={"WWW-Authenticate": "Bearer"},
)


class LoginRequest(BaseModel):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class MeResponse(BaseModel):
    id: str
    email: str
    groups: list[str]


def _build_access_service() -> AccessService:
    settings = get_settings()
    enforce_data_policy(settings.data_mode, settings.models_config)
    provider = LocalJWTProvider(
        settings.jwt_secret.get_secret_value(),
        ttl_minutes=settings.jwt_ttl_minutes,
        revocations=RedisRevocationStore.from_url(settings.redis_url),
    )
    return AccessService(provider, SqlUserGroupStore(make_engine(settings.database_url)))


def get_access_service(request: Request) -> AccessService:
    service: AccessService = request.app.state.access_service
    return service


Service = Annotated[AccessService, Depends(get_access_service)]
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]


def bearer_token(credentials: Credentials) -> str:
    if credentials is None or not credentials.credentials:
        raise _UNAUTHORIZED
    return credentials.credentials


Token = Annotated[str, Depends(bearer_token)]


def current_user(token: Token, service: Service) -> User:
    """FastAPI dependency: the authenticated caller, with groups fresh from the store."""
    try:
        return service.current_user(token)
    except AuthError:
        raise _UNAUTHORIZED from None


CurrentUser = Annotated[User, Depends(current_user)]


def create_app(access_service: AccessService | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if access_service is None:
            configure_logging()
            app.state.access_service = _build_access_service()
        yield

    app = FastAPI(title="Build_Crew RAG Assistant", lifespan=lifespan)
    if access_service is not None:
        app.state.access_service = access_service

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/auth/login")
    def login(body: LoginRequest, service: Service) -> TokenResponse:
        try:
            issued = service.login(body.email, body.password)
        except AuthError:
            raise _UNAUTHORIZED from None
        return TokenResponse(access_token=issued.access_token, expires_in=issued.expires_in)

    @app.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
    def logout(token: Token, service: Service) -> Response:
        try:
            service.logout(token)
        except AuthError:
            raise _UNAUTHORIZED from None
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.get("/auth/me")
    def me(user: CurrentUser) -> MeResponse:
        return MeResponse(
            id=str(user.id), email=user.email, groups=sorted(str(g) for g in user.groups)
        )

    return app


app = create_app()
