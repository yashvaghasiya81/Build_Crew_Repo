"""Verifies an OIDC ID token from a tenant's identity provider (spec 016 FR-003 – FR-007).

The token only proves "this person signed in at this issuer". Checked, in one `jwt.decode`:
the RS256 signature against the issuer's published keys (no other algorithm is accepted, so
`alg: none` and HS256-with-the-public-key tricks fail), `iss` equal to the tenant's issuer, `aud`
containing our client id, `exp` and `iat` (30 s leeway), `sub` present; then the nonce the
sign-in page generated, and `azp` (if present) equal to our client id.

Only `sub`, `email` and `email_verified` are kept. Groups, roles, tenant or any other claim are
never read: the app's own token and the database decide everything after sign-in.

Signing keys: for the bundled Keycloak (issuer under `public_base`), from the same realm's
certs endpoint under `internal_base` over the Docker network; for any other issuer, from its
discovery document. Keys are cached per URL by `PyJWKClient`.
"""

import hmac
from collections.abc import Callable
from typing import Any

import httpx
import jwt

from rag.access.base import AuthError, OidcIdentity

ALGORITHMS = ["RS256"]
_REQUIRED = ["iss", "aud", "exp", "iat", "sub"]

# (issuer, raw token) -> the public key that should have signed it.
KeyResolver = Callable[[str, str], Any]


class OidcVerifier:
    def __init__(
        self,
        client_id: str,
        public_base: str,
        internal_base: str,
        *,
        key_resolver: KeyResolver | None = None,
        leeway: int = 30,
    ) -> None:
        self._client_id = client_id
        self._public = public_base.rstrip("/")
        self._internal = internal_base.rstrip("/")
        self._resolve = key_resolver or self._fetch_key
        self._leeway = leeway
        self._clients: dict[str, jwt.PyJWKClient] = {}

    @property
    def client_id(self) -> str:
        return self._client_id

    def issuer_for(self, slug: str, configured: str | None) -> str:
        """The tenant's configured issuer, else its realm in the bundled Keycloak."""
        return configured or f"{self._public}/realms/{slug}"

    def endpoints(self, issuer: str) -> dict[str, str]:
        """Public browser endpoints of a Keycloak-style issuer (bundled or compatible)."""
        return {
            "authorization_endpoint": f"{issuer}/protocol/openid-connect/auth",
            "token_endpoint": f"{issuer}/protocol/openid-connect/token",
        }

    def _jwks_url(self, issuer: str) -> str:
        if issuer.startswith(self._public + "/"):
            return self._internal + issuer[len(self._public) :] + "/protocol/openid-connect/certs"
        discovery = httpx.get(f"{issuer}/.well-known/openid-configuration", timeout=5.0)
        discovery.raise_for_status()
        return str(discovery.json()["jwks_uri"])

    def _fetch_key(self, issuer: str, token: str) -> Any:
        url = self._jwks_url(issuer)
        client = self._clients.get(url)
        if client is None:
            client = jwt.PyJWKClient(url, cache_keys=True, lifespan=300, timeout=5)
            self._clients[url] = client
        return client.get_signing_key_from_jwt(token).key

    def verify(self, id_token: str, issuer: str, nonce: str) -> OidcIdentity:
        """The identity in a valid token; `AuthError` (no detail) for anything else."""
        try:
            key = self._resolve(issuer, id_token)
            claims = jwt.decode(
                id_token,
                key,
                algorithms=ALGORITHMS,
                audience=self._client_id,
                issuer=issuer,
                leeway=self._leeway,
                options={"require": _REQUIRED},
            )
        except Exception as exc:  # every failure is the same refusal
            raise AuthError("invalid id token") from exc
        token_nonce = claims.get("nonce")
        if (
            not nonce
            or not isinstance(token_nonce, str)
            or not hmac.compare_digest(token_nonce.encode(), nonce.encode())
        ):
            raise AuthError("invalid id token")
        azp = claims.get("azp")
        if azp is not None and azp != self._client_id:
            raise AuthError("invalid id token")
        subject = claims.get("sub")
        if not isinstance(subject, str) or not 0 < len(subject) <= 255:
            raise AuthError("invalid id token")
        email = claims.get("email")
        return OidcIdentity(
            subject=subject,
            email=email.strip().lower() if isinstance(email, str) and email.strip() else None,
            email_verified=claims.get("email_verified") is True,
        )
