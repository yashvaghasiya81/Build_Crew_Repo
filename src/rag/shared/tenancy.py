"""Tenancy constants (spec 015). Any module may import these.

The tenant of a request is never read from a token or a request body: `access` loads it from
the user's database row on every request, and the RLS policies derive it from `app.user_id`.
"""

import re
import uuid

# The first customer, Cubegle. Every row that existed before migration 0009 belongs to it, and
# it is the default tenant for password login and for the existing ingestion folder.
CUBEGLE_TENANT_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
CUBEGLE_SLUG = "cubegle"

_SLUG = re.compile(r"^[a-z0-9-]{2,40}$")


def is_valid_slug(slug: str) -> bool:
    """A tenant slug: 2 to 40 lowercase letters, digits or hyphens (same CHECK as the table)."""
    return bool(_SLUG.match(slug))
