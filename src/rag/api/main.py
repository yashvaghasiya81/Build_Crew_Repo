"""FastAPI app: health check, login/logout, `POST /chat`, and the `current_user` dependency.

`create_app(access_service, assistant)` is used by tests with in-memory stores and fake
pipeline steps. With no argument (the Docker/uvicorn path) the real Postgres + Redis
wiring is built at startup from settings, after the data-policy check.
"""

import hmac
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import yaml
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, StrictStr

from rag.access import (
    LINK_CODE_TTL_SECONDS,
    AccessService,
    AuthError,
    LocalJWTProvider,
    RedisBotLinkStore,
    RedisLinkCodeStore,
    RedisRevocationStore,
    SqlUserGroupStore,
    User,
)
from rag.assistant import (
    ChatAssistant,
    ChatFailed,
    ChatResult,
    build_chat_assistant,
    responses,
)
from rag.shared import (
    RateLimitConfig,
    RateLimited,
    RateLimiter,
    app_tracing,
    configure_logging,
    enforce_data_policy,
    get_logger,
    get_settings,
    make_engine,
    metering,
)

_log = get_logger("rag.api")
DEFAULT_MAX_QUESTION_CHARS = 2000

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


class LinkCodeResponse(BaseModel):
    """A one-time code for the Telegram channel (spec 006 FR-002). Shown once.

    `telegram_link` opens the bot with the code already attached, so the user only taps it.
    """

    code: str
    expires_in: int
    telegram_link: str | None = None


class RedeemRequest(BaseModel):
    """The bot sends only the code; it never sends a user id or a chat id (spec 006)."""

    code: StrictStr


class RedeemResponse(TokenResponse):
    """A token plus the link token that renews it until the link ends (spec 006 FR-019)."""

    link_token: str
    link_expires_in: int


class LinkTokenRequest(BaseModel):
    """The bot sends only its link token; the user comes from the stored link (spec 006 FR-020)."""

    link_token: StrictStr


class MeResponse(BaseModel):
    id: str
    email: str
    groups: list[str]


class ChatRequest(BaseModel):
    """Only these fields are read; anything else in the body (a user id, groups) is
    ignored, because identity comes from the token alone (spec 003 FR-004)."""

    question: StrictStr
    session_id: uuid.UUID | None = None


_TOO_MANY_REQUESTS = HTTPException(
    status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=responses.RATE_LIMITED
)


def _build_rate_limiter() -> RateLimiter | None:
    settings = get_settings()
    config = RateLimitConfig.from_yaml(settings.rag_config)
    if not config.enabled:
        return None
    import redis

    return RateLimiter(redis.Redis.from_url(settings.redis_url, decode_responses=True), config)


class CitationOut(BaseModel):
    """A cited document (title and excerpt) or, on the data route, a cited table (its
    catalog description and an empty excerpt; never row values; spec 004 FR-004)."""

    kind: Literal["document", "table"] = "document"
    document_title: str
    excerpt: str


class ChatResponse(BaseModel):
    kind: Literal["answer", "follow_up", "no_answer", "refused", "withheld"]
    answer: str
    citations: list[CitationOut]
    route: Literal["vector", "sql", "both", "unclear", "refused"]
    follow_up: bool
    note: str | None

    @classmethod
    def of(cls, result: ChatResult) -> "ChatResponse":
        return cls(
            kind=result.kind,
            answer=result.answer,
            citations=[
                CitationOut(kind=c.kind, document_title=c.document_title, excerpt=c.excerpt)
                for c in result.citations
            ],
            route=result.route,
            follow_up=result.follow_up,
            note=result.note,
        )


# Fixed bodies: they never echo the input or name the failing step (FR-003, FR-006).
_INVALID_QUESTION = HTTPException(
    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=responses.INVALID_QUESTION
)
_GENERIC_ERROR = HTTPException(
    status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=responses.GENERIC_ERROR
)


def load_max_question_chars(rag_config: Path) -> int:
    with rag_config.open(encoding="utf-8") as f:
        config = yaml.safe_load(f) or {}
    return int((config.get("chat") or {}).get("max_question_chars", DEFAULT_MAX_QUESTION_CHARS))


def _build_access_service() -> AccessService:
    settings = get_settings()
    enforce_data_policy(settings.data_mode, settings.models_config)
    provider = LocalJWTProvider(
        settings.jwt_secret.get_secret_value(),
        ttl_minutes=settings.jwt_ttl_minutes,
        revocations=RedisRevocationStore.from_url(settings.redis_url),
    )
    return AccessService(
        provider,
        SqlUserGroupStore(make_engine(settings.database_url)),
        link_codes=RedisLinkCodeStore.from_url(settings.redis_url),
        link_key=settings.jwt_secret.get_secret_value().encode("utf-8"),
        bot_links=RedisBotLinkStore.from_url(settings.redis_url),
        bot_link_ttl_seconds=settings.telegram_link_hours * 3600,
    )


def _build_assistant() -> ChatAssistant:
    """The production chat pipeline. Raises (so the API refuses to start) if a task in
    `configs/models.yaml` has no model id (spec 003 FR-041, spec 004 FR-081)."""
    return build_chat_assistant(get_settings())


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


def create_app(
    access_service: AccessService | None = None,
    assistant: ChatAssistant | None = None,
    max_question_chars: int | None = None,
    widget_origin: str | None = None,
    bot_secret: str | None = None,
    bot_username: str | None = None,
    rate_limiter: RateLimiter | None = None,
) -> FastAPI:
    app_tracing.setup()  # off unless APP_TRACING=1; never stops the app

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if access_service is None:
            configure_logging()
            app.state.access_service = _build_access_service()
            app.state.assistant = _build_assistant()
            app.state.rate_limiter = _build_rate_limiter()
            secret = get_settings().telegram_bot_secret
            app.state.bot_secret = secret.get_secret_value() if secret else None
            app.state.bot_username = get_settings().telegram_bot_username
        yield

    app = FastAPI(title="Build_Crew RAG Assistant", lifespan=lifespan)
    # Only the configured frontend origins (website and widget host) may call the API from a
    # browser (spec 003 FR-050). The token travels in the Authorization header, so no cookies
    # or credentials mode.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=parse_origins(widget_origin or _widget_origin()),
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
        allow_credentials=False,
    )
    if access_service is not None:
        app.state.access_service = access_service
        app.state.assistant = assistant
        app.state.rate_limiter = rate_limiter
    app.state.bot_secret = bot_secret
    app.state.bot_username = bot_username
    limit = max_question_chars or load_max_question_chars(get_settings_rag_config())

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> Response:
        # /chat gets one fixed body (FR-003); other routes keep FastAPI's default.
        if request.url.path == "/chat":
            return JSONResponse(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                content={"detail": responses.INVALID_QUESTION},
            )
        return await request_validation_exception_handler(request, exc)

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

    @app.post("/auth/link-code", status_code=status.HTTP_201_CREATED)
    def create_link_code(user: CurrentUser, service: Service, request: Request) -> LinkCodeResponse:
        # The user comes from the token's `sub` only (spec 006 FR-002, invariant 1).
        try:
            code = service.create_link_code(user.id)
        except AuthError:
            raise _UNAUTHORIZED from None
        username: str | None = request.app.state.bot_username
        # Telegram passes the code to the bot as /start <code>, so the user only taps the link.
        link = f"https://t.me/{username}?start={code}" if username else None
        return LinkCodeResponse(code=code, expires_in=LINK_CODE_TTL_SECONDS, telegram_link=link)

    def require_bot_secret(request: Request, x_bot_secret: str | None) -> None:
        # Only the bot may call the /auth/telegram/* routes (spec 006 FR-004, FR-020). Fails
        # closed: if no secret is configured, nothing matches. Every failure is the same 401.
        expected: str | None = request.app.state.bot_secret
        if (
            not expected
            or not x_bot_secret
            or not hmac.compare_digest(x_bot_secret.encode("utf-8"), expected.encode("utf-8"))
        ):
            raise _UNAUTHORIZED

    BotSecret = Annotated[str | None, Header(alias="X-Bot-Secret")]

    @app.post("/auth/telegram/redeem")
    def redeem_telegram_code(
        body: RedeemRequest, service: Service, request: Request, x_bot_secret: BotSecret = None
    ) -> RedeemResponse:
        require_bot_secret(request, x_bot_secret)
        try:
            grant = service.redeem_link_code(body.code)
        except AuthError:
            raise _UNAUTHORIZED from None
        return RedeemResponse(
            access_token=grant.access_token,
            expires_in=grant.expires_in,
            link_token=grant.link_token,
            link_expires_in=grant.link_expires_in,
        )

    @app.post("/auth/telegram/refresh")
    def refresh_telegram_link(
        body: LinkTokenRequest, service: Service, request: Request, x_bot_secret: BotSecret = None
    ) -> TokenResponse:
        # A new 15-minute token while the link lives (FR-019); it never extends the link.
        require_bot_secret(request, x_bot_secret)
        try:
            issued = service.refresh_bot_link(body.link_token)
        except AuthError:
            raise _UNAUTHORIZED from None
        return TokenResponse(access_token=issued.access_token, expires_in=issued.expires_in)

    @app.post("/auth/telegram/unlink", status_code=status.HTTP_204_NO_CONTENT)
    def unlink_telegram(
        body: LinkTokenRequest, service: Service, request: Request, x_bot_secret: BotSecret = None
    ) -> Response:
        # /logout in the bot (FR-010). An unknown token also gets 204: nothing to tell apart.
        require_bot_secret(request, x_bot_secret)
        try:
            service.unlink_bot(body.link_token)
        except AuthError:
            raise _UNAUTHORIZED from None
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.post("/chat")
    def chat(body: ChatRequest, user: CurrentUser, request: Request) -> ChatResponse:
        # `user` comes from the token's `sub` with groups loaded from the DB (FR-004);
        # an invalid token has already been answered with 401 by the dependency (FR-002).
        if not body.question.strip() or len(body.question) > limit:
            raise _INVALID_QUESTION
        chat_assistant: ChatAssistant | None = request.app.state.assistant
        if chat_assistant is None:
            raise _GENERIC_ERROR
        limiter: RateLimiter | None = getattr(request.app.state, "rate_limiter", None)
        if limiter is not None:
            try:
                limiter.check(user.id)
            except RateLimited:
                # One fixed body for either limit; the reason stays server-side.
                raise _TOO_MANY_REQUESTS from None
        with metering() as meter:
            try:
                result = chat_assistant.chat(user, body.question, body.session_id)
            except ChatFailed:
                raise _GENERIC_ERROR from None
            finally:
                if limiter is not None:
                    limiter.add_tokens(user.id, meter.total)
        return ChatResponse.of(result)

    return app


DEFAULT_WIDGET_ORIGINS = "http://localhost:5173,http://localhost:5174"


def _widget_origin() -> str:
    """`WIDGET_ORIGIN` from the environment, else the two Vite dev servers (tests run
    without a full `.env`, so this does not load the whole settings)."""
    import os

    return os.environ.get("WIDGET_ORIGIN", DEFAULT_WIDGET_ORIGINS)


def parse_origins(value: str) -> list[str]:
    """Comma-separated origins → list. A wildcard is refused: CORS stays an explicit allow-list."""
    origins = [o.strip().rstrip("/") for o in value.split(",") if o.strip()]
    if not origins or any("*" in o for o in origins):
        raise ValueError("WIDGET_ORIGIN must list explicit origins, comma-separated, with no '*'")
    return origins


def get_settings_rag_config() -> Path:
    """The rag_config path without requiring the full settings (tests run without .env)."""
    from rag.shared.settings import REPO_ROOT

    return REPO_ROOT / "configs" / "rag_config.yaml"


app = create_app()
