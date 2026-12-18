"""Auth security invariants, checked through the real HTTP API.

Runs with the in-memory stores only: no Postgres or Redis needed.

- A missing, malformed, expired, revoked or wrongly signed token gets 401.
- Every 401 looks the same, so a caller cannot tell which check failed.
- Groups claims inside a token are ignored; groups come from the store.
- A group removed from the store takes effect on the very next request.
"""

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient

from rag.access import (
    AccessService,
    InMemoryRevocationStore,
    InMemoryUserGroupStore,
    LocalJWTProvider,
    hash_password,
)
from rag.api.main import create_app

SECRET = "s" * 32
OTHER_SECRET = "o" * 32
PASSWORD = "correct horse battery staple"
ALICE = uuid.UUID("00000000-0000-0000-0000-00000000a11c")
HR = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
FINANCE = uuid.UUID("00000000-0000-0000-0000-0000000000f1")


@pytest.fixture
def store() -> InMemoryUserGroupStore:
    s = InMemoryUserGroupStore()
    s.add_user(ALICE, "alice@example.com", hash_password(PASSWORD))
    s.add_to_group(ALICE, HR)
    return s


@pytest.fixture
def provider() -> LocalJWTProvider:
    return LocalJWTProvider(SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore())


@pytest.fixture
def client(store: InMemoryUserGroupStore, provider: LocalJWTProvider) -> TestClient:
    return TestClient(create_app(AccessService(provider, store)))


def _login(client: TestClient) -> str:
    resp = client.post("/auth/login", json={"email": "alice@example.com", "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    token: str = resp.json()["access_token"]
    return token


def _me(client: TestClient, token: str) -> tuple[int, dict[str, object]]:
    resp = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    body: dict[str, object] = resp.json()
    return resp.status_code, body


def _claims(**overrides: object) -> dict[str, object]:
    now = datetime.now(UTC)
    claims: dict[str, object] = {
        "sub": str(ALICE),
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": now + timedelta(minutes=15),
    }
    claims.update(overrides)
    return claims


@pytest.mark.spec("001", "FR-012")
def test_valid_token_is_accepted(client: TestClient) -> None:
    status, body = _me(client, _login(client))
    assert status == 200
    assert body["id"] == str(ALICE)


@pytest.mark.spec("001", "FR-013")
def test_missing_token_is_401(client: TestClient) -> None:
    resp = client.get("/auth/me")
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "header",
    ["Bearer not-a-jwt", "Bearer a.b.c", "Bearer ", "Basic dXNlcjpwYXNz", "Bearer"],
)
@pytest.mark.spec("001", "FR-013")
def test_malformed_token_is_401(client: TestClient, header: str) -> None:
    resp = client.get("/auth/me", headers={"Authorization": header})
    assert resp.status_code == 401


@pytest.mark.spec("001", "FR-013")
def test_expired_token_is_401(client: TestClient) -> None:
    past = datetime.now(UTC) - timedelta(minutes=30)
    token = jwt.encode(_claims(iat=past, exp=past + timedelta(minutes=15)), SECRET, "HS256")
    assert _me(client, token)[0] == 401


@pytest.mark.spec("001", "FR-013")
def test_wrongly_signed_token_is_401(client: TestClient) -> None:
    token = jwt.encode(_claims(), OTHER_SECRET, "HS256")
    assert _me(client, token)[0] == 401


@pytest.mark.spec("001", "FR-013")
def test_unsigned_alg_none_token_is_401(client: TestClient) -> None:
    token = jwt.encode(_claims(), None, algorithm="none")  # type: ignore[arg-type]
    assert _me(client, token)[0] == 401


@pytest.mark.parametrize("missing", ["sub", "jti", "exp", "iat"])
@pytest.mark.spec("001", "FR-013")
def test_token_missing_a_required_claim_is_401(client: TestClient, missing: str) -> None:
    claims = _claims()
    del claims[missing]
    assert _me(client, jwt.encode(claims, SECRET, "HS256"))[0] == 401


@pytest.mark.spec("001", "FR-013")
def test_token_with_non_uuid_sub_is_401(client: TestClient) -> None:
    assert _me(client, jwt.encode(_claims(sub="alice"), SECRET, "HS256"))[0] == 401


@pytest.mark.spec("001", "FR-013")
def test_token_for_unknown_user_is_401(client: TestClient) -> None:
    token = jwt.encode(_claims(sub=str(uuid.uuid4())), SECRET, "HS256")
    assert _me(client, token)[0] == 401


@pytest.mark.spec("001", "FR-014")
def test_revoked_token_is_401_after_logout(client: TestClient) -> None:
    token = _login(client)
    headers = {"Authorization": f"Bearer {token}"}
    assert client.post("/auth/logout", headers=headers).status_code == 204
    assert _me(client, token)[0] == 401


@pytest.mark.spec("001", "FR-014")
def test_logout_revokes_only_that_token(client: TestClient) -> None:
    first, second = _login(client), _login(client)
    client.post("/auth/logout", headers={"Authorization": f"Bearer {first}"})
    assert _me(client, first)[0] == 401
    assert _me(client, second)[0] == 200


@pytest.mark.spec("001", "FR-015")
def test_all_401s_look_identical(client: TestClient) -> None:
    """No response may reveal *why* a token was rejected."""
    past = datetime.now(UTC) - timedelta(hours=1)
    revoked = _login(client)
    client.post("/auth/logout", headers={"Authorization": f"Bearer {revoked}"})
    bad = [
        "garbage",
        jwt.encode(_claims(iat=past, exp=past + timedelta(minutes=1)), SECRET, "HS256"),
        jwt.encode(_claims(), OTHER_SECRET, "HS256"),
        jwt.encode(_claims(sub=str(uuid.uuid4())), SECRET, "HS256"),
        revoked,
    ]
    bodies = {str(_me(client, t)[1]) for t in bad}
    assert len(bodies) == 1


@pytest.mark.spec("001", "FR-011")
def test_fake_groups_claim_is_ignored(client: TestClient) -> None:
    claims = _claims(groups=[str(FINANCE)], roles=["admin"], group_ids=[str(FINANCE)])
    status, body = _me(client, jwt.encode(claims, SECRET, "HS256"))
    assert status == 200
    assert body["groups"] == [str(HR)]


@pytest.mark.spec("001", "FR-012")
def test_issued_token_carries_no_groups(client: TestClient) -> None:
    payload = jwt.decode(_login(client), SECRET, algorithms=["HS256"])
    assert set(payload) == {"sub", "jti", "iat", "exp"}


@pytest.mark.spec("001", "FR-011")
def test_removed_group_takes_effect_on_next_request(
    client: TestClient, store: InMemoryUserGroupStore
) -> None:
    token = _login(client)
    assert _me(client, token)[1]["groups"] == [str(HR)]
    store.remove_from_group(ALICE, HR)
    assert _me(client, token)[1]["groups"] == []


@pytest.mark.spec("001", "FR-011")
def test_added_group_takes_effect_on_next_request(
    client: TestClient, store: InMemoryUserGroupStore
) -> None:
    token = _login(client)
    store.add_to_group(ALICE, FINANCE)
    assert sorted(_me(client, token)[1]["groups"]) == sorted([str(HR), str(FINANCE)])  # type: ignore[type-var]


@pytest.mark.spec("001", "FR-013")
def test_deleted_user_token_is_401_on_next_request(
    client: TestClient, store: InMemoryUserGroupStore
) -> None:
    token = _login(client)
    store.delete_user(ALICE)
    assert _me(client, token)[0] == 401


@pytest.mark.spec("001", "FR-015")
def test_wrong_password_and_unknown_email_look_identical(client: TestClient) -> None:
    wrong = client.post("/auth/login", json={"email": "alice@example.com", "password": "nope"})
    unknown = client.post("/auth/login", json={"email": "eve@example.com", "password": "nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
