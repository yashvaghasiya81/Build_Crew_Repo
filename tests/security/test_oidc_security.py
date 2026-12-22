"""SSO exchange security (spec 016): only a valid ID token of the tenant's own issuer, for our
client, with the right nonce, for a user of that tenant, gets an app token; every failure is the
same 401; claims other than the identity are ignored.

A locally generated RSA key stands in for each realm's signing key, so no Keycloak is needed.
"""

import base64
import hashlib
import hmac
import json
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from rag.access import (
    AccessService,
    InMemoryRevocationStore,
    LocalJWTProvider,
    OidcVerifier,
    SqlUserGroupStore,
)
from rag.api.main import create_app
from rag.shared import CUBEGLE_TENANT_ID
from tests.conftest import CHAT_JWT_SECRET

ACME = uuid.UUID("00000000-0000-0000-0000-000000000002")
PUBLIC = "https://idp.test/kc"
CUBEGLE_ISS = f"{PUBLIC}/realms/cubegle"
ACME_ISS = f"{PUBLIC}/realms/acme"
CLIENT = "build-crew"
NONCE = "n-0123456789"


def _key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


KEYS = {CUBEGLE_ISS: _key(), ACME_ISS: _key()}
OTHER_KEY = _key()


def _resolver(issuer: str, token: str) -> Any:
    if issuer not in KEYS:
        raise LookupError(issuer)
    return KEYS[issuer].public_key()


def _token(
    issuer: str = CUBEGLE_ISS,
    *,
    sub: str | None = None,
    email: str | None = None,
    verified: bool = True,
    key: rsa.RSAPrivateKey | None = None,
    **overrides: Any,
) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": issuer,
        "aud": CLIENT,
        "azp": CLIENT,
        "sub": sub or str(uuid.uuid4()),
        "iat": now,
        "exp": now + 300,
        "nonce": NONCE,
        "email": email,
        "email_verified": verified,
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key or KEYS[issuer], algorithm="RS256")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _hs256_forgery(claims: dict[str, Any], secret: bytes) -> str:
    """An HS256 token keyed with the realm's PUBLIC key: the classic algorithm-confusion
    attack. Built by hand, as PyJWT refuses to make one."""
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = _b64(json.dumps(claims).encode())
    signature = hmac.new(secret, f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64(signature)}"


@dataclass
class Sso:
    client: TestClient
    cubegle_user: uuid.UUID
    acme_user: uuid.UUID
    email: str  # exists in BOTH tenants
    only_cubegle: str
    hr_group: uuid.UUID

    def exchange(self, token: str, tenant: str = "cubegle", nonce: str = NONCE) -> Any:
        return self.client.post(
            "/auth/oidc/exchange", json={"id_token": token, "tenant": tenant, "nonce": nonce}
        )

    def me(self, response: Any) -> dict[str, Any]:
        token = response.json()["access_token"]
        got = self.client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert got.status_code == 200
        return dict(got.json())


@pytest.fixture
def sso(owner_engine: Engine) -> Iterator[Sso]:
    tag = uuid.uuid4().hex[:8]
    email, only = f"pat-{tag}@example.com", f"cubie-{tag}@example.com"
    with owner_engine.begin() as conn:

        def user(tenant: uuid.UUID, address: str) -> uuid.UUID:
            uid = uuid.uuid4()
            conn.execute(
                text("INSERT INTO users (id, tenant_id, email) VALUES (:i, :t, :e)"),
                {"i": uid, "t": tenant, "e": address},
            )
            return uid

        cubegle_user, acme_user = user(CUBEGLE_TENANT_ID, email), user(ACME, email)
        user(CUBEGLE_TENANT_ID, only)
        hr = uuid.uuid4()
        conn.execute(
            text("INSERT INTO groups (id, tenant_id, name) VALUES (:g, :t, :n)"),
            {"g": hr, "t": CUBEGLE_TENANT_ID, "n": f"HR-{tag}"},
        )
    provider = LocalJWTProvider(
        CHAT_JWT_SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore()
    )
    verifier = OidcVerifier(CLIENT, PUBLIC, "http://unused", key_resolver=_resolver)
    access = AccessService(provider, SqlUserGroupStore(owner_engine), oidc=verifier)
    yield Sso(TestClient(create_app(access)), cubegle_user, acme_user, email, only, hr)
    with owner_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM users WHERE email IN (:a, :b)"), {"a": email, "b": only}
        )
        conn.execute(text("DELETE FROM groups WHERE id = :g"), {"g": hr})


@pytest.mark.spec("016", "FR-003")
def test_valid_token_gets_app_token(sso: Sso) -> None:
    sub = str(uuid.uuid4())
    first = sso.exchange(_token(sub=sub, email=sso.email))
    assert first.status_code == 200
    assert sso.me(first)["id"] == str(sso.cubegle_user)
    # Linked now: the same subject works again, even with no email in the token.
    again = sso.exchange(_token(sub=sub, email=None, verified=False))
    assert again.status_code == 200
    assert sso.me(again)["id"] == str(sso.cubegle_user)


@pytest.mark.spec("016", "FR-004")
def test_bad_tokens_get_identical_401(sso: Sso) -> None:
    good = {"email": sso.email}
    now = int(time.time())
    public_pem = KEYS[CUBEGLE_ISS].public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    unsigned_header = jwt.encode({"sub": "x"}, "", algorithm="none")
    claims = {"iss": CUBEGLE_ISS, "aud": CLIENT, "sub": "s", "iat": now, "exp": now + 300,
              "nonce": NONCE, "email_verified": True, **good}  # fmt: skip
    bad = {
        # Signed with the right realm key, but naming another issuer.
        "other issuer": jwt.encode(
            {**claims, "iss": "https://evil.test/realms/cubegle"}, KEYS[CUBEGLE_ISS], "RS256"
        ),
        "bad signature": _token(key=OTHER_KEY, **good),
        "expired": _token(iat=now - 3600, exp=now - 600, **good),
        "wrong audience": _token(aud="someone-else", azp="someone-else", **good),
        "wrong azp": _token(azp="someone-else", **good),
        "no nonce": _token(nonce=None, **good),
        "wrong nonce": _token(nonce="other", **good),
        "alg none": unsigned_header,
        "hs256 with public key": _hs256_forgery(claims, public_pem),
        "garbage": "not.a.jwt",
    }
    reference = sso.exchange(_token(**good), tenant="no-such-company")
    assert reference.status_code == 401
    for name, token in bad.items():
        r = sso.exchange(token)
        assert r.status_code == 401, name
        assert r.content == reference.content, name
    # Valid token, but the nonce sent by the page differs.
    r = sso.exchange(_token(**good), nonce="tampered")
    assert (r.status_code, r.content) == (401, reference.content)


@pytest.mark.spec("016", "FR-005")
def test_unknown_subject_and_unverified_email_refused(sso: Sso, owner_engine: Engine) -> None:
    reference = sso.exchange("not.a.jwt")
    unknown = sso.exchange(_token(email=f"nobody-{uuid.uuid4().hex[:6]}@example.com"))
    no_email = sso.exchange(_token(email=None))
    unverified = sso.exchange(_token(email=sso.only_cubegle, verified=False))
    for r in (unknown, no_email, unverified):
        assert (r.status_code, r.content) == (401, reference.content)
    # A user already linked to one subject is never re-linked to another.
    assert sso.exchange(_token(sub="first-subject", email=sso.only_cubegle)).status_code == 200
    takeover = sso.exchange(_token(sub="second-subject", email=sso.only_cubegle))
    assert (takeover.status_code, takeover.content) == (401, reference.content)
    with owner_engine.connect() as conn:
        linked = conn.execute(
            text("SELECT oidc_subject FROM users WHERE email = :e"), {"e": sso.only_cubegle}
        ).scalar_one()
    assert linked == "first-subject"


@pytest.mark.spec("016", "FR-006")
def test_forged_group_claims_give_nothing(sso: Sso) -> None:
    forged = _token(
        email=sso.email,
        groups=[str(sso.hr_group)],
        realm_access={"roles": ["admin"]},
        tenant_id=str(ACME),
        role="admin",
    )
    r = sso.exchange(forged)
    assert r.status_code == 200
    me = sso.me(r)
    assert me["groups"] == []
    assert me["tenant_id"] == str(CUBEGLE_TENANT_ID)
    # The app token itself carries none of those claims.
    claims = jwt.decode(r.json()["access_token"], options={"verify_signature": False})
    assert set(claims) == {"sub", "jti", "iat", "exp"}


@pytest.mark.spec("016", "FR-007")
def test_acme_token_cannot_become_cubegle_user(sso: Sso) -> None:
    reference = sso.exchange("not.a.jwt")
    acme_token = _token(ACME_ISS, email=sso.email)
    as_cubegle = sso.exchange(acme_token, tenant="cubegle")
    assert (as_cubegle.status_code, as_cubegle.content) == (401, reference.content)
    as_acme = sso.exchange(acme_token, tenant="acme")
    assert as_acme.status_code == 200
    me = sso.me(as_acme)
    assert me["id"] == str(sso.acme_user)
    assert me["tenant_id"] == str(ACME)
