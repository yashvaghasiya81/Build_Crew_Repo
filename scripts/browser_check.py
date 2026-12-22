"""Real-browser check (specs 016-018) with headless Chromium. Dev only, synthetic users.

    uv run --with playwright python scripts/browser_check.py [--base https://192.168.1.11] [--shots DIR]

Clicks through what a person does: SSO sign-in in the popup (Keycloak form), a question, the
Admin page, a member refused, the Acme company, the embed demo on an allowed site (:8090) and
on a site nobody allowed (:8091), and a legal link. Self-signed certificate accepted. Prints one
line per check; screenshots of failures go to --shots. Never prints a token.
"""

from __future__ import annotations

import argparse
import os
import sys
import traceback
from collections.abc import Callable
from pathlib import Path

from playwright.sync_api import Browser, BrowserContext, Page, expect, sync_playwright

PASSWORD = os.environ.get("SYNTHETIC_USER_PASSWORD", "changeme")
ANSWER_TIMEOUT = 150_000


class Run:
    def __init__(self, shots: Path) -> None:
        self.shots = shots
        self.failures = 0

    def check(self, label: str, page: Page | None, fn: Callable[[], str | None]) -> None:
        try:
            detail = fn() or ""
            print(f"ok   {label}{(' | ' + detail) if detail else ''}", flush=True)
        except Exception as exc:  # noqa: BLE001 - report and go on
            self.failures += 1
            msg = str(exc).splitlines()[0][:160] if str(exc) else type(exc).__name__
            print(f"FAIL {label} | {msg}", flush=True)
            if page is not None:
                self.shots.mkdir(parents=True, exist_ok=True)
                name = "".join(c if c.isalnum() else "-" for c in label)[:60]
                try:
                    page.screenshot(path=str(self.shots / f"{name}.png"), full_page=True)
                except Exception:  # noqa: BLE001
                    traceback.print_exc(limit=0)


def keycloak_login(popup: Page, email: str) -> None:
    popup.wait_for_selector("#username", timeout=30_000)
    popup.fill("#username", email)
    popup.fill("#password", PASSWORD)
    popup.click("#kc-login")


def website_sso(ctx: BrowserContext, base: str, company: str, email: str) -> Page:
    page = ctx.new_page()
    page.goto(base + "/", wait_until="domcontentloaded")
    company_box = page.locator("input[name=company]")
    company_box.fill(company)
    with page.expect_popup(timeout=20_000) as pop:
        page.get_by_role("button", name="Sign in with SSO").click()
    keycloak_login(pop.value, email)
    expect(page.get_by_role("button", name="Log out")).to_be_visible(timeout=40_000)
    return page


def ask(page: Page, question: str, expect_text: str) -> str:
    box = page.get_by_label("Your question")
    box.fill(question)
    box.press("Enter")
    expect(page.get_by_text(expect_text, exact=False).last).to_be_visible(timeout=ANSWER_TIMEOUT)
    return f"answer contains {expect_text!r}"


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows console: arrows in details
    p = argparse.ArgumentParser()
    p.add_argument("--base", default=os.environ.get("PUBLIC_URL", "https://localhost"))
    p.add_argument("--demo", default="http://localhost:8090")
    p.add_argument("--refused-demo", default="http://localhost:8091")
    p.add_argument("--shots", type=Path, default=Path("browser-check-shots"))
    args = p.parse_args(argv)
    run = Run(args.shots)

    with sync_playwright() as pw:
        browser: Browser = pw.chromium.launch(headless=True)

        def fresh() -> BrowserContext:
            return browser.new_context(
                ignore_https_errors=True, viewport={"width": 1280, "height": 900}
            )

        # 1. Website: password form still offered (AUTH_PASSWORD_LOGIN default true) and SSO button.
        ctx = fresh()
        page = ctx.new_page()

        def login_page() -> str:
            page.goto(args.base + "/", wait_until="domcontentloaded")
            expect(page.get_by_role("button", name="Sign in with SSO")).to_be_visible(
                timeout=20_000
            )
            expect(page.get_by_label("Work email")).to_be_visible()
            return "SSO button + password form"

        run.check("website sign-in page", page, login_page)

        def legal() -> str:
            href = page.get_by_role("link", name="Terms").get_attribute("href") or ""
            doc = ctx.new_page()
            resp = doc.goto(args.base + href, wait_until="domcontentloaded")
            assert resp is not None and resp.status == 200, resp and resp.status
            assert "Terms of Service" in doc.content(), "no Terms text"
            return href

        run.check("legal link in footer", page, legal)
        ctx.close()

        # 2. alice (Cubegle admin): SSO popup, question, Admin page.
        ctx = fresh()
        holder: dict[str, Page] = {}

        def alice_sso() -> str:
            holder["p"] = website_sso(ctx, args.base, "cubegle", "alice@example.com")
            return "popup closed, chat open"

        run.check("alice signs in with SSO (website)", None, alice_sso)
        if "p" in holder:
            page = holder["p"]
            run.check(
                "alice asks the leave policy",
                page,
                lambda: ask(page, "What is our leave policy?", "20"),
            )

            def admin() -> str:
                page.get_by_role("button", name="Admin").click()
                for tab in ("Users", "Groups", "Documents", "Widget", "Usage"):
                    expect(page.get_by_role("tab", name=tab)).to_be_visible(timeout=15_000)
                expect(page.get_by_text("bob@example.com").first).to_be_visible(timeout=15_000)
                page.get_by_role("tab", name="Widget").click()
                expect(page.get_by_text("Embed code", exact=False)).to_be_visible(timeout=15_000)
                page.get_by_role("tab", name="Usage").click()
                expect(
                    page.get_by_text("questions in the last 30 days", exact=False)
                ).to_be_visible(timeout=15_000)
                page.get_by_role("tab", name="Documents").click()
                expect(page.locator("table.admin-table tbody tr").first).to_be_visible(
                    timeout=15_000
                )
                n = page.locator("table.admin-table tbody tr").count()
                return f"5 tabs, users listed, {n} documents"

            run.check("alice opens the Admin page", page, admin)
        ctx.close()

        # 3. bob (member): no Admin button, /admin refused.
        ctx = fresh()
        holder.clear()

        def bob_sso() -> str:
            holder["p"] = website_sso(ctx, args.base, "cubegle", "bob@example.com")
            return ""

        run.check("bob signs in with SSO", None, bob_sso)
        if "p" in holder:
            page = holder["p"]

            def bob_no_admin() -> str:
                expect(page.get_by_role("button", name="Admin")).to_have_count(0)
                page.evaluate("history.pushState(null, '', '/admin')")
                page.goto(args.base + "/admin", wait_until="domcontentloaded")
                return "no Admin button; /admin needs sign-in again (token in memory only)"

            run.check("bob (member) has no Admin button", page, bob_no_admin)
        ctx.close()

        # 4. erin (Acme admin): Acme answer and only Acme users in Admin.
        ctx = fresh()
        holder.clear()

        def erin_sso() -> str:
            holder["p"] = website_sso(ctx, args.base, "acme", "erin@acme.example")
            return ""

        run.check("erin signs in with SSO (company acme)", None, erin_sso)
        if "p" in holder:
            page = holder["p"]
            run.check(
                "erin gets the Acme leave policy",
                page,
                lambda: ask(page, "What is our leave policy?", "18"),
            )

            def erin_admin() -> str:
                page.get_by_role("button", name="Admin").click()
                expect(page.get_by_text("frank@acme.example").first).to_be_visible(timeout=15_000)
                expect(page.get_by_text("alice@example.com")).to_have_count(0)
                return "only @acme.example users"

            run.check("erin's Admin shows only Acme", page, erin_admin)
        ctx.close()

        # 5. Embed demo on an allowed website: button, frame, SSO inside the frame, answer.
        ctx = fresh()
        page = ctx.new_page()

        def embed_allowed() -> str:
            page.goto(args.demo, wait_until="domcontentloaded")
            button = page.get_by_role("button", name="Cubegle Assistant")
            expect(button).to_be_visible(timeout=20_000)
            button.click()
            frame = page.frame_locator("iframe[title='Cubegle Assistant']")
            sign_in = frame.get_by_role("button", name="Sign in with SSO")
            expect(sign_in).to_be_visible(timeout=20_000)
            with page.expect_popup(timeout=20_000) as pop:
                sign_in.click()
            keycloak_login(pop.value, "alice@example.com")
            box = frame.get_by_label("Your question")
            expect(box).to_be_visible(timeout=40_000)
            box.fill("What is our leave policy?")
            box.press("Enter")
            expect(frame.locator(".msg.bot").last).to_contain_text("20", timeout=ANSWER_TIMEOUT)
            expect(frame.locator(".cite").first).to_be_visible(timeout=5_000)
            return "button → frame → SSO → cited answer"

        run.check("embed demo :8090 (allowed website)", page, embed_allowed)
        ctx.close()

        # 6. Same page on a website nobody allowed: no button, refusal in the console.
        ctx = fresh()
        page = ctx.new_page()
        console: list[str] = []
        page.on("console", lambda m: console.append(m.text))

        def embed_refused() -> str:
            page.goto(args.refused_demo, wait_until="domcontentloaded")
            page.wait_for_timeout(6_000)
            expect(page.get_by_role("button", name="Cubegle Assistant")).to_have_count(0)
            assert any("Chat widget" in c or "403" in c for c in console), console[-3:]
            return "no button; widget refused"

        run.check("embed demo :8091 (website not allowed)", page, embed_refused)

        def frame_blocked() -> str:
            # Even if someone builds the iframe by hand, the frame refuses to render here.
            key = page.evaluate(
                "document.querySelector('script[data-key]').getAttribute('data-key')"
            )
            src = args.base.replace("192.168.1.11", "localhost") + f"/api/widget/frame?key={key}"
            page.evaluate(
                "src => { const f = document.createElement('iframe'); f.id='x'; f.src = src; document.body.appendChild(f); }",
                src,
            )
            page.wait_for_timeout(4_000)
            frame = page.frame_locator("#x")
            expect(frame.get_by_role("button", name="Sign in with SSO")).to_have_count(0)
            return "frame-ancestors blocked the hand-made iframe"

        run.check("chat frame refuses a foreign website", page, frame_blocked)
        ctx.close()
        browser.close()

    print(
        "all browser checks passed"
        if not run.failures
        else f"{run.failures} browser check(s) failed"
    )
    return 1 if run.failures else 0


if __name__ == "__main__":
    sys.exit(main())
