"""Three demo companies for the test websites: bakery, blog and travel (specs 015, 016, 018, 020).

    uv run python -m scripts.demo_tenants [--host 192.168.1.12]

Each gets, like Acme: a directory row with its own widget key and allowed websites, its own
database and logins (spec 020), three users (the first is the admin), two groups, a few documents,
leave records and a Keycloak realm file. Everything is synthetic and the script can be re-run: it
adds what is missing and never removes anything. The owner URL comes from MIGRATION_DATABASE_URL.

Afterwards, per company: `uv run python -m rag.ingestion sync --tenant <slug>`, and import
`keycloak/realms/<slug>.json` (a Keycloak restart imports realms it does not have yet).
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from dataclasses import dataclass

from sqlalchemy import Connection, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from rag.access import hash_password
from rag.shared.db import normalize_url
from rag.shared.db.provision import create, move
from scripts.gen_synthetic_data import (
    REPO_ROOT,
    Doc,
    GeneratorSettings,
    TenantData,
    _seed_tenant,
    write_files,
)

REALMS = REPO_ROOT / "keycloak" / "realms"


@dataclass(frozen=True)
class Demo:
    slug: str
    name: str
    tenant_id: str
    port: int
    title: str
    color: str
    # (name, groups); the first one is the company's admin.
    people: tuple[tuple[str, tuple[str, ...]], ...]
    groups: tuple[str, ...]
    # (path, group or None for everyone, text)
    docs: tuple[tuple[str, str | None, str], ...]
    leave: tuple[tuple[str, str, str, str, str], ...]

    def email(self, person: str) -> str:
        return f"{person}@{self.slug}.example"

    def data(self) -> TenantData:
        everyone = tuple(p for p, _ in self.people)
        return TenantData(
            self.tenant_id,
            REPO_ROOT / "data" / "tenants" / self.slug / "raw",
            REPO_ROOT / "data" / "processed" / f"canaries-{self.slug}.json",
            tuple((p, self.email(p), g) for p, g in self.people),
            self.groups,
            tuple(
                Doc(path, () if group else everyone, (group,) if group else (), body)
                for path, group, body in self.docs
            ),
            self.leave,
        )


DEMOS = (
    Demo(
        "bakery",
        "Sunny Bakery",
        "00000000-0000-0000-0000-000000000003",
        8101,
        "Sunny Bakery assistant",
        "#b45309",
        (("rosa", ("Kitchen", "Counter")), ("ben", ("Kitchen",)), ("mia", ("Counter",))),
        ("Kitchen", "Counter"),
        (
            (
                "people/leave-policy.md",
                None,
                (
                    "# Sunny Bakery leave policy (synthetic)\n\n"
                    "Every Sunny Bakery employee gets 16 working days of paid annual leave per year. "
                    "Up to 2 unused days may be carried into the next year.\n\n"
                    "Sick leave: up to 7 paid days per year. Call the shop before 05:30 on the first "
                    "day of absence, because baking starts at 06:00."
                ),
            ),
            (
                "shop/product-guide.md",
                None,
                (
                    "# Product guide (synthetic)\n\n"
                    "Sourdough loaf: keep it cut side down on a board. Slice and freeze what is left, "
                    "then toast it from frozen.\n\n"
                    "Chocolate cake: keep it covered and bring it back to room temperature before "
                    "eating.\n\n"
                    "Butter croissant: eat it the same day, after a few minutes in a warm oven.\n\n"
                    "The bakery is open from 07:00 to 18:00, Tuesday to Sunday. It is closed on Monday."
                ),
            ),
            (
                "kitchen/sourdough-recipe.md",
                "Kitchen",
                (
                    "# Sourdough recipe, kitchen only (synthetic)\n\n"
                    "For 10 loaves: 5 kg flour, 3.5 litres water, 1 kg starter and 100 g salt. The "
                    "dough rests for 14 hours at 5 degrees and bakes for 40 minutes at 240 degrees."
                ),
            ),
            (
                "counter/refund-guide.md",
                "Counter",
                (
                    "# Refund guide, counter only (synthetic)\n\n"
                    "Refund any item returned the same day with a receipt. Cake orders can be "
                    "cancelled free of charge up to 48 hours before pickup; after that keep 50 percent."
                ),
            ),
        ),
        (
            ("rosa", "annual", "2026-02-09", "2026-02-13", "5"),
            ("ben", "annual", "2026-08-03", "2026-08-11", "7"),
            ("mia", "sick", "2026-04-21", "2026-04-22", "2"),
        ),
    ),
    Demo(
        "blog",
        "Byte Notes",
        "00000000-0000-0000-0000-000000000004",
        8102,
        "Byte Notes assistant",
        "#4338ca",
        (("nina", ("Writers", "Editors")), ("omar", ("Writers",)), ("lena", ("Editors",))),
        ("Writers", "Editors"),
        (
            (
                "people/leave-policy.md",
                None,
                (
                    "# Byte Notes leave policy (synthetic)\n\n"
                    "Every Byte Notes team member gets 22 working days of paid annual leave per year. "
                    "Up to 4 unused days may be carried into the next year.\n\n"
                    "Sick leave: up to 10 paid days per year. Post in the team chat before 09:30."
                ),
            ),
            (
                "articles/article-summary.md",
                None,
                (
                    "# Published articles (synthetic)\n\n"
                    "Getting started with Python: install Python 3 from python.org and give every "
                    "project its own virtual environment with python3 -m venv .venv.\n\n"
                    "Five Git tips: stage part of a file with git add -p.\n\n"
                    "What is Docker? A way to package an app with everything it needs to run.\n\n"
                    "A new article is published every Wednesday at 10:00."
                ),
            ),
            (
                "writers/style-guide.md",
                "Writers",
                (
                    "# Writers style guide, writers only (synthetic)\n\n"
                    "Articles are 600 to 900 words long, with one code sample per section. Writers "
                    "are paid 120 euros per published article."
                ),
            ),
            (
                "editors/review-checklist.md",
                "Editors",
                (
                    "# Review checklist, editors only (synthetic)\n\n"
                    "Every draft is reviewed within 2 working days. Run each code sample, check every "
                    "link, and send a draft back if it needs more than 10 corrections."
                ),
            ),
        ),
        (
            ("nina", "annual", "2026-05-18", "2026-05-26", "7"),
            ("omar", "annual", "2026-07-20", "2026-07-31", "10"),
            ("lena", "sick", "2026-03-10", "2026-03-12", "3"),
        ),
    ),
    Demo(
        "travel",
        "Blue Sky Travel",
        "00000000-0000-0000-0000-000000000005",
        8103,
        "Blue Sky Travel assistant",
        "#0369a1",
        (("sara", ("Bookings", "Guides")), ("dev", ("Bookings",)), ("tara", ("Guides",))),
        ("Bookings", "Guides"),
        (
            (
                "people/leave-policy.md",
                None,
                (
                    "# Blue Sky Travel leave policy (synthetic)\n\n"
                    "Every Blue Sky Travel employee gets 24 working days of paid annual leave per "
                    "year. Up to 6 unused days may be carried into the next year. No leave is granted "
                    "from 15 December to 5 January, the peak season.\n\n"
                    "Sick leave: up to 9 paid days per year. Tell your manager before 08:30."
                ),
            ),
            (
                "trips/destination-guide.md",
                None,
                (
                    "# Destination guide (synthetic)\n\n"
                    "Goa: best from November to February. Baga and Calangute are lively, Palolem is "
                    "calmer.\n\n"
                    "Manali: March to June for mild days, December to February for snow. Solang "
                    "Valley has paragliding and skiing.\n\n"
                    "Dubai: best from November to March. See the Burj Khalifa and the desert dunes at "
                    "sunset."
                ),
            ),
            (
                "bookings/cancellation-rules.md",
                "Bookings",
                (
                    "# Cancellation rules, bookings team only (synthetic)\n\n"
                    "Customers get a full refund up to 30 days before departure and 50 percent up to "
                    "7 days before. Agents may give a discount of up to 8 percent without approval."
                ),
            ),
            (
                "guides/safety-guide.md",
                "Guides",
                (
                    "# Safety guide, guides only (synthetic)\n\n"
                    "One guide leads at most 12 travellers. Carry a first aid kit and the radio on "
                    "channel 6. Paragliding stops when the wind is above 25 km/h."
                ),
            ),
        ),
        (
            ("sara", "annual", "2026-03-23", "2026-03-31", "7"),
            ("dev", "annual", "2026-09-07", "2026-09-18", "10"),
            ("tara", "sick", "2026-06-02", "2026-06-05", "4"),
        ),
    ),
)


def write_realm(demo: Demo) -> None:
    """The company's Keycloak realm: Acme's demo realm with this company's name and users."""
    realm = json.loads((REALMS / "acme.json").read_text(encoding="utf-8"))
    realm["realm"] = demo.slug
    realm["displayName"] = f"{demo.name} (demo)"
    template = realm["users"][0]
    realm["users"] = []
    for person, _ in demo.people:
        user = copy.deepcopy(template)
        user.update(username=demo.email(person), email=demo.email(person), firstName=person.title())
        realm["users"].append(user)
    (REALMS / f"{demo.slug}.json").write_text(
        json.dumps(realm, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def add_tenant(directory: Connection, demo: Demo, hosts: list[str]) -> str | None:
    """Add the directory row if missing and allow the website. Returns its database, if any."""
    origins = [f"http://{h}:{demo.port}" for h in hosts]
    directory.execute(
        text(
            "INSERT INTO rag.tenants (id, slug, name, widget_title, widget_color) "
            "VALUES (:id, :slug, :name, :title, :color) ON CONFLICT (id) DO NOTHING"
        ),
        {
            "id": demo.tenant_id,
            "slug": demo.slug,
            "name": demo.name,
            "title": demo.title,
            "color": demo.color,
        },
    )
    for origin in origins:
        directory.execute(
            text(
                "UPDATE rag.tenants SET allowed_origins = array_append(allowed_origins, :o) "
                "WHERE id = :id AND NOT (:o = ANY(allowed_origins))"
            ),
            {"o": origin, "id": demo.tenant_id},
        )
    found = directory.execute(
        text("SELECT database_name FROM rag.tenants WHERE id = :id AND slug = :slug"),
        {"id": demo.tenant_id, "slug": demo.slug},
    ).scalar_one()
    return str(found) if found else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create the three demo companies.")
    parser.add_argument(
        "--host", action="append", default=[], help="also allow the websites at this address"
    )
    args = parser.parse_args(argv)
    settings = GeneratorSettings()
    if settings.data_mode != "synthetic":
        print("refusing: DATA_MODE is not 'synthetic'", file=sys.stderr)
        return 1
    owner_url = os.environ.get("MIGRATION_DATABASE_URL")
    if not owner_url:
        print("Set MIGRATION_DATABASE_URL to the owner role's URL of the directory database.")
        return 2
    owner = make_url(normalize_url(owner_url))
    directory = create_engine(owner, hide_parameters=True, poolclass=NullPool)
    password_hash = hash_password(settings.synthetic_user_password)
    for demo in DEMOS:
        tenant = demo.data()
        write_files(tenant.root, tenant.register, tenant)
        write_realm(demo)
        with directory.begin() as conn:
            database = add_tenant(conn, demo, ["localhost", *args.host])
        if database is None:
            database = create(owner_url, demo.slug)
            move(owner_url, demo.slug)  # no rows yet: this switches the company to its database
        own = create_engine(owner.set(database=database), hide_parameters=True, poolclass=NullPool)
        with own.begin() as conn:
            _seed_tenant(conn, tenant, password_hash)
            conn.execute(
                text("UPDATE rag.users SET role = 'admin' WHERE tenant_id = :t AND email = :e"),
                {"t": demo.tenant_id, "e": demo.email(demo.people[0][0])},
            )
            users = conn.execute(
                text("SELECT id FROM rag.users WHERE tenant_id = :t"), {"t": demo.tenant_id}
            ).scalars()
            ids = list(users)
        with directory.begin() as conn:
            for user_id in ids:
                conn.execute(
                    text(
                        "INSERT INTO rag.user_directory (user_id, tenant_id) VALUES (:u, :t) "
                        "ON CONFLICT (user_id) DO NOTHING"
                    ),
                    {"u": user_id, "t": demo.tenant_id},
                )
        print(f"{demo.slug}: {demo.name}, database {database}, {len(ids)} users")
    return 0


if __name__ == "__main__":
    sys.exit(main())
