"""Browser end-to-end tests (Playwright + Chromium). Skipped automatically when no browser is available.

Covers: landing, register, e-mail verification, setup wizard skip, product tour, dashboard, invoice creation
wizard from an Excel file (mapping -> validation -> preview -> approval -> export), PDF verification, every
navigation entry, theme switching, and responsive layouts at 360/390/768/1024/1440 px.
"""
from __future__ import annotations

import email
import os
import re
import socket
import threading
import time
from email import policy
from pathlib import Path

import pytest

from conftest import AGENT_PDFS, make_settings, xlsx_bytes

pw = pytest.importorskip("playwright.sync_api")
CHROME = os.environ.get("FV_CHROME") or next((p for p in ("/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser") if Path(p).exists()), None)
SHOTS = Path(os.environ.get("FV_SHOTS", "")) if os.environ.get("FV_SHOTS") else None
PASSWORD = "Faktura-UI-2026!"
VIEWPORTS = [(320, 640), (360, 760), (390, 844), (768, 1024), (1024, 768), (1440, 900), (1920, 1080)]
NAV = ["dashboard", "create", "verify", "invoices", "company", "exports", "agents", "reports", "chat", "settings", "help"]


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    import uvicorn
    from faktura_saas.main import create_app
    tmp = tmp_path_factory.mktemp("ui")
    port = _free_port()
    s = make_settings(tmp)
    s.base_url = f"http://127.0.0.1:{port}"
    app = create_app(s, start_worker=True)
    cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    srv = uvicorn.Server(cfg)
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.1)
    yield {"url": s.base_url, "outbox": s.outbox_dir, "tmp": tmp}
    srv.should_exit = True
    t.join(timeout=10)


def token(outbox: Path, addr: str, kind: str) -> str:
    safe = re.sub(r"[^a-zA-Z0-9]+", "_", addr)
    for f in sorted(outbox.glob(f"*_{safe}.eml"), reverse=True):
        body = email.message_from_bytes(f.read_bytes(), policy=policy.default).get_content()
        m = re.search(rf"#/{kind}\?token=([A-Za-z0-9_\-]+)", body)
        if m:
            return m.group(1)
    raise AssertionError("no token")


@pytest.fixture(scope="module")
def browser():
    if not CHROME:
        pytest.skip("Chromium/Chrome tapılmadı")
    with pw.sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME)
        yield b
        b.close()


def shot(page, name):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOTS / f"{name}.png"))


def no_horizontal_overflow(page):
    return page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1")


def offscreen_buttons(page):
    return page.evaluate("""() => [...document.querySelectorAll('button, a.btn')].filter(b => {
        const r = b.getBoundingClientRect(); const st = getComputedStyle(b);
        if (!r.width || st.visibility === 'hidden' || b.closest('[hidden]') || b.closest('.drawer:not(.open)') || b.closest('.sidebar:not(.open)') || b.closest('.table-wrap') || b.closest('.steps') || b.closest('.tabs')) return false;
        return r.right > window.innerWidth + 1 || r.left < -1; }).map(b => b.textContent.trim()).slice(0, 5)""")


@pytest.fixture(scope="module")
def session(server, browser):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "favicon" not in m.text and "401" not in m.text and "402" not in m.text and "409" not in m.text and "403" not in m.text else None)
    page.goto(server["url"] + "/")
    page.wait_for_selector("text=Pulsuz başla")
    shot(page, "01_landing_1440")
    page.goto(server["url"] + "/#/register")
    page.fill("input[name=name]", "Aysel Məmmədova")
    page.fill("input[name=email]", "ui@example.com")
    page.fill("input[name=password]", PASSWORD)
    page.fill("input[name=company]", "Xəzər Sənaye MMC")
    page.click("button[type=submit]")
    page.wait_for_selector("text=İş sahənizi hazırlayaq")
    shot(page, "02_setup")
    yield {"page": page, "ctx": ctx, "errors": errors, "url": server["url"]}
    ctx.close()


def test_setup_wizard_then_tour(session):
    page, url = session["page"], session["url"]
    page.goto(url + "/#/setup")
    page.wait_for_selector("text=Ad və soyad")
    page.click("text=Yadda saxla və davam et")
    page.wait_for_selector("input[name=company_name]")
    page.click("text=Yadda saxla və davam et")
    page.wait_for_selector("input[name=tax_id]")
    page.fill("input[name=tax_id]", "1234567891")
    page.fill("input[name=legal_name]", "Xəzər Sənaye MMC")
    page.click("text=Yadda saxla və davam et")
    page.wait_for_selector("text=Logo yükləyin")
    page.click("text=Sonraya saxla")
    try:
        page.wait_for_selector("text=Xoş gəlmisiniz")
    except Exception:
        page.screenshot(path="/tmp/debug_setup.png")
        print("ERRS", session["errors"], "TOASTS", page.inner_text("#toasts"), page.url)
        raise
    # product tour on first login
    page.wait_for_selector(".tour-card", timeout=5000)
    shot(page, "03_tour")
    assert page.locator(".tour-card").inner_text().startswith("1 / 6")
    for _ in range(5):
        page.click(".tour-card >> text=Növbəti")
    page.click(".tour-card >> text=Bitir")
    page.wait_for_selector(".tour-card", state="detached")
    shot(page, "04_dashboard")


def test_create_invoice_wizard_end_to_end(session, server):
    page, url = session["page"], session["url"]
    # tax rule with its source, via the Company data page
    page.goto(url + "/#/company/tax_codes")
    page.click("text=Əlavə et")
    page.fill(".modal input[name=code]", "EDV18")
    page.fill(".modal input[name=rate]", "18%")
    page.fill(".modal input[name=source]", "Vergi Məcəlləsi, maddə 173")
    page.fill(".modal input[name=effective_from]", "2001-01-01")
    page.click(".modal >> text=Yadda saxla")
    try:
        page.wait_for_selector("td:has-text('EDV18')", timeout=8000)
    except Exception:
        page.screenshot(path="/tmp/debug_tax.png"); print("TOASTS", page.inner_text("#toasts"))
        raise
    page.goto(url + "/#/create")
    page.wait_for_selector("text=Excel (.xlsx) və ya CSV faylını")
    f = server["tmp"] / "lines.xlsx"
    f.write_bytes(xlsx_bytes([["Məhsul adı", "Miqdar", "Vahid", "Qiymət", "Vergi kodu", "Alıcı"],
                              ["Polad boru DN50", 4, "ədəd", 12.5, "EDV18", "Abşeron Tikinti ASC"],
                              ["Montaj xidməti", 1.5, "saat", 40, "EDV18", "Abşeron Tikinti ASC"]]))
    page.set_input_files("input[type=file]", str(f))
    page.wait_for_selector("text=Sütun uyğunlaşdırması")
    shot(page, "05_create_mapping")
    page.click("text=Sətirləri faktura cədvəlinə gətir")
    page.wait_for_selector("text=Faktura sətirləri (2)")
    page.click(".wizard-foot >> text=Davam et")
    page.wait_for_selector("text=Alıcı")
    assert page.input_value("section:has(h3:text('Alıcı')) input >> nth=0") == "Abşeron Tikinti ASC"
    page.fill("input[placeholder=AZN]", "AZN")
    page.click(".wizard-foot >> text=Davam et")
    page.wait_for_selector("text=Hazırlanan fakturanı harada istifadə etmək istəyirsiniz?")
    page.click(".choice:has-text('Excel')")
    page.click("text=AI yoxlamasını başlat")
    try:
        page.wait_for_selector("text=Fakturanı yarat və önizlə", timeout=15000)
    except Exception:
        page.screenshot(path="/tmp/debug_validation.png", full_page=True)
        raise
    shot(page, "06_create_validation")
    assert "129,80" in page.inner_text("main")  # (4 x 12.50 + 1.5 x 40) x 1.18, computed by the backend
    page.click("text=Fakturanı yarat və önizlə")
    page.wait_for_selector("iframe.pdf-frame")
    page.wait_for_function("() => document.querySelector('iframe.pdf-frame').src.startsWith('blob:')", timeout=15000)
    page.click(".choice:has-text('Korporativ')")
    shot(page, "07_create_preview")
    page.click("text=Təsdiq mərhələsinə keç")
    page.wait_for_selector("text=Fakturanı tam yoxladım")
    page.click("text=Fakturanı təsdiqlə")
    page.wait_for_selector("text=Təsdiq qutusunu işarələyin")  # approval needs explicit confirmation
    page.check("label.check input[type=checkbox]")
    page.click("text=Fakturanı təsdiqlə")
    page.wait_for_selector("text=Seçilmiş formatlara ixrac et")
    page.click("text=Seçilmiş formatlara ixrac et")
    try:
        page.wait_for_selector(".list-item.panel button:has-text('Yüklə') >> nth=0", timeout=15000)
    except Exception:
        page.screenshot(path="/tmp/debug_export.png", full_page=True)
        print("TOASTS", page.inner_text("#toasts"))
        raise
    try:
        with page.expect_download(timeout=10000) as dl:
            page.click(".list-item.panel button:has-text('Yüklə') >> nth=0")
    except Exception:
        print("ERRS", session["errors"], page.evaluate("() => [...document.querySelectorAll('main .list-item')].map(x => x.innerText)"))
        raise
    assert dl.value.suggested_filename.endswith((".pdf", ".xlsx"))
    shot(page, "08_create_export")
    page.click("text=Fakturanı aç")
    page.wait_for_selector("text=İxrac edildi")


def test_pdf_verification_ui(session):
    page, url = session["page"], session["url"]
    page.goto(url + "/#/verify")
    page.wait_for_selector("text=PDF fakturanı buraya atın")
    page.set_input_files("input[type=file]", str(AGENT_PDFS / "syn-003-wrong-vat.pdf"))
    page.wait_for_selector("text=Paket tamamlandı", timeout=60000)
    shot(page, "09_verify_batch")
    page.click("text=Nəticəni aç")
    page.wait_for_selector("text=Çıxarılmış məlumatlar")
    assert "Problemlər tapıldı" in page.inner_text("main")
    shot(page, "10_verify_result")


def test_every_navigation_entry_renders_without_errors(session):
    page, url = session["page"], session["url"]
    for key in NAV:
        page.goto(f"{url}/#/{key}")
        page.wait_for_selector(".page-head h1", timeout=10000)
        assert page.locator(f".nav a[data-key='{key}']").get_attribute("class").find("active") >= 0
        shot(page, f"nav_{key}")
    for sec in ["profile", "company", "workspace", "appearance", "ai", "billing", "notifications", "security", "data", "tour"]:
        page.goto(f"{url}/#/settings/{sec}")
        page.wait_for_selector(".settings-nav a.on")
        page.wait_for_selector("section.panel")
    for tab in ["templates", "erp"]:
        page.goto(f"{url}/#/exports/{tab}")
        page.wait_for_selector(".lock-card")  # Pro features are locked and say which plan is required
    real = [e for e in session["errors"] if "Failed to load resource" not in e]
    assert not real, real


def test_theme_switch_persists(session):
    page, url = session["page"], session["url"]
    page.goto(url + "/#/settings/appearance")
    page.click("text=Night Mode")
    page.wait_for_function("() => document.documentElement.dataset.theme === 'night'")
    bg = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
    assert bg != "rgb(0, 0, 0)"
    page.reload()
    page.wait_for_selector(".settings-nav")
    assert page.evaluate("() => document.documentElement.dataset.theme") == "night"
    page.goto(url + "/#/dashboard")
    page.wait_for_selector(".stats")
    shot(page, "11_dashboard_night")
    page.goto(url + "/#/settings/appearance")
    page.click("text=Light Mode")
    page.wait_for_function("() => document.documentElement.dataset.theme === 'light'")


def test_chatbot_reports_missing_configuration(session):
    page, url = session["page"], session["url"]
    page.goto(url + "/#/dashboard")
    page.click(".chat-fab")
    page.wait_for_selector("text=AI chatbot konfiqurasiya edilməyib")
    page.keyboard.press("Escape")


@pytest.mark.parametrize("vw,vh", VIEWPORTS)
def test_responsive_layouts(session, browser, vw, vh):
    url = session["url"]
    ctx = browser.new_context(viewport={"width": vw, "height": vh}, storage_state=session["ctx"].storage_state())
    page = ctx.new_page()
    for key in [*NAV, "settings/billing"]:
        page.goto(f"{url}/#/{key}")
        page.wait_for_selector(".page-head h1", timeout=10000)
        page.wait_for_timeout(300)
        assert no_horizontal_overflow(page), f"{key} @ {vw}px overflows horizontally"
        assert not offscreen_buttons(page), f"{key} @ {vw}px: {offscreen_buttons(page)}"
        # fixed top bar must not cover the page title
        top = page.evaluate("() => document.querySelector('.page-head').getBoundingClientRect().top")
        bar = page.evaluate("() => document.querySelector('.topbar').getBoundingClientRect().bottom")
        assert top >= bar, f"{key} @ {vw}px: header covered"
        shot(page, f"r_{vw}_{key.replace('/', '_')}")
    if vw <= 760:
        assert page.locator(".bottom-nav").is_visible()
        page.click(".hamburger")
        page.wait_for_selector(".sidebar.open")
        page.click(".sidebar.open >> text=AI Agent Mərkəzi")
        page.wait_for_selector("text=AI Agent Mərkəzi")
    # landing at this width
    anon = browser.new_context(viewport={"width": vw, "height": vh})
    lp = anon.new_page()
    lp.goto(url + "/")
    lp.wait_for_selector("text=Pulsuz başla")
    assert no_horizontal_overflow(lp), f"landing @ {vw}px overflows"
    shot(lp, f"r_{vw}_landing")
    anon.close()
    ctx.close()


def test_logout_and_login_again(session):
    page, url = session["page"], session["url"]
    page.goto(url + "/#/dashboard")
    page.click(".topbar .avatar")
    page.click("text=Çıxış")
    page.wait_for_selector("text=Pulsuz başla")
    page.goto(url + "/#/login")
    page.fill("input[name=email]", "ui@example.com")
    page.fill("input[name=password]", "wrong-password-1")
    page.click("button[type=submit]")
    page.wait_for_selector("text=E-poçt və ya şifrə yanlışdır")
    page.fill("input[name=password]", PASSWORD)
    page.click("button[type=submit]")
    page.wait_for_selector("text=Xoş gəlmisiniz")
