"""Lightweight contract checks for the browser controls (no browser dependency)."""
from html.parser import HTMLParser
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Controls(HTMLParser):
    def __init__(self):
        super().__init__()
        self.buttons = []

    def handle_starttag(self, tag, attrs):
        if tag == "button":
            self.buttons.append(dict(attrs))


class UIContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        parser = Controls()
        parser.feed(cls.html)
        cls.buttons = parser.buttons

    def test_every_button_has_an_action_route(self):
        self.assertGreaterEqual(len(self.buttons), 30)
        for button in self.buttons:
            routed = (
                "data-page" in button
                or "data-sample" in button
                or "data-close-dialog" in button
                or "data-auth" in button
                or "data-toggle-password" in button
                or "data-sort" in button  # register column sorting (wired via querySelectorAll('[data-sort]'))
                or (button.get("id") and f"$('{button['id']}')" in self.js)
            )
            self.assertTrue(routed, f"Button has no action mapping: {button}")

    def test_public_landing_auth_and_dashboard_flow_exist(self):
        self.assertIn('id="landingPage"', self.html)
        self.assertIn('id="authScreen"', self.html)
        self.assertIn('id="appShell" class="app-shell" hidden', self.html)
        self.assertIn('id="loginForm"', self.html)
        self.assertIn('id="registerForm"', self.html)
        self.assertIn("'/auth/session'", self.js)
        self.assertIn("api('/auth/register'", self.js)
        self.assertIn("api('/auth/login'", self.js)
        self.assertNotIn("api('/auth/demo'", self.js)
        self.assertIn("api('/auth/logout'", self.js)

    def test_main_pages_have_navigation_targets(self):
        for page in ("overview", "documents", "newCheck", "reports", "settings", "help"):
            self.assertIn(f'data-page="{page}"', self.html)
            self.assertIn(f"{page}:", self.js)

    def test_sample_and_export_actions_are_wired(self):
        for sample in ("01_yoxlama.pdf", "02_tesdiqli.pdf", "03_20_setir.pdf"):
            self.assertIn(f'data-sample="{sample}"', self.html)
        for control in ("approve", "xlsx", "csv", "sourceBtn", "drop", "upload", "dupAck"):
            self.assertIn(f"$('{control}')", self.js)
        self.assertIn('data-sample="04_edv.pdf"', self.html)

    def test_approval_is_requested_from_server(self):
        # Approval must come from /approve; export may only be enabled by the server-confirmed state.
        self.assertIn("api('/approve'", self.js)
        self.assertIn("api('/export'", self.js)
        self.assertIn("approved=!!check.approved", self.js)
        self.assertNotIn("approved=!approved", self.js)

    def test_review_screen_shows_financial_summary(self):
        for el in ("summaryFields", "financeFigures", "reconSteps", "duplicateBox", "kStatus", "kCalc", "kDiff",
                   "loadingOverlay", "recheckState"):
            self.assertIn(f'id="{el}"', self.html)
        # Every product column is rendered from one contract and missing values get an explicit indicator.
        self.assertIn("function normalizeDoc", self.js)
        self.assertIn("'Oxunmadı'", self.js)

    def test_search_preserves_full_query_when_opening_registry(self):
        self.assertIn("showPage('documents',{preserveSearch:true,query:q})", self.js)
        self.assertIn("$('documentSearch').value=preservedQuery", self.js)


    def test_product_values_rendered_as_visible_text(self):
        # Regression: product name/unit/qty/price/amount appeared empty in the browser while the
        # recalculated column (plain cell text) was visible. Values are now rendered as cell text,
        # with an input only while editing, and an explicit "Oxunmadı" for genuinely missing values.
        self.assertIn("function productCell", self.js)
        self.assertIn("view.textContent=v||'Oxunmadı'", self.js)
        self.assertIn("for(const [key,title] of Object.entries(columns))tr.append(productCell(i,key,title,row));", self.js)
        self.assertIn('id="rawRows"', self.html)


if __name__ == "__main__":
    unittest.main()
