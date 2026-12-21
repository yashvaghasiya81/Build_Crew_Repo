"""Link codes for the Telegram channel (spec 006): a random, short, one-time code and its keyed hash.

A code is 8 characters from a 32-symbol set without `0 O 1 I` (no look-alikes on a phone), drawn
with `secrets`. Only `hash_code(code, key)` is stored, so a leaked store cannot be used to recover
a code without the application's key.
"""

import hashlib
import hmac
import secrets

CODE_LENGTH = 8
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 32 symbols, no 0 O 1 I
LINK_CODE_TTL_SECONDS = 300
BOT_LINK_TTL_SECONDS = 24 * 3600  # spec 006 FR-019: fixed from the redeem, never extended


def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def hash_code(code: str, key: bytes) -> str:
    """HMAC-SHA256 of the normalised code. Case and surrounding spaces do not matter to the user."""
    normalised = code.strip().upper().encode("utf-8")
    return hmac.new(key, normalised, hashlib.sha256).hexdigest()


def new_link_token() -> str:
    """A link token for the bot (spec 006 FR-019): 256 random bits. Only the bot ever sees it."""
    return secrets.token_urlsafe(32)


def hash_link_token(token: str, key: bytes) -> str:
    """HMAC-SHA256 of a link token. Case-sensitive, and kept apart from code hashes by a prefix."""
    return hmac.new(key, b"bot-link:" + token.encode("utf-8"), hashlib.sha256).hexdigest()
