# FAKTURA VERIFY — AI faktura platforması (SaaS)

FAKTURA VERIFY şirkətlərin iki işini avtomatlaşdırır:

1. **Faktura yarat** — Excel/CSV və ya əl ilə daxil edilən məlumatdan, şirkət bazası (müştərilər, məhsullar, vergi kodları) ilə uyğunlaşdırılmış faktura hazırlanır.
2. **Fakturanı yoxla** — PDF fakturalar (Pro planında 150-yə qədər toplu) oxunur, hesablamalar, ƏDV, təkrarlar və risk siqnalları yoxlanılır.

İş prinsipi: **məlumat yüklənir → AI agentləri yoxlayır → faktura hazırlanır → insan təsdiqləyir → seçilmiş formata ixrac olunur.**
Təsdiq sənəd versiyasının SHA-256 hash-inə bağlanır; sonrakı istənilən dəyişiklik təsdiqi ləğv edir. Təsdiqlənməmiş sənəd ixrac edilmir.

## Tez başlanğıc (Windows)

1. Python 3.10+ quraşdırın.
2. `BASLAT.bat` faylını iki dəfə klikləyin (ilk dəfə paketlər quraşdırılır — internet lazımdır).
3. Brauzerdə `http://127.0.0.1:8000` açılır → **Pulsuz başla** ilə hesab yaradın.

Ətraflı: [SETUP.md](SETUP.md). Production: [DEPLOYMENT.md](DEPLOYMENT.md).

## Layihə strukturu

```text
faktura_saas/          Yeni SaaS tətbiqi (FastAPI): auth, iş sahələri, faktura yaratma/yoxlama, ixrac, billing, chatbot
  routers/             API endpoint-ləri
  services/            invoice_engine (hesablama), verify_worker (fon emalı), exporters, pdf_render, billing, chat, plans
  web/                 Frontend (modul JS, build tələb etmir), styles.css, şriftlər
  config/plans.json    Free / Go / Pro limitləri (konfiqurasiya)
migrations/            Alembic miqrasiyaları (PostgreSQL və SQLite)
agent/faktura_core/    Deterministik maliyyə mühərriki (PDF/OCR oxuma, Decimal hesablama, yoxlama, risk) — dəyişdirilmədən istifadə olunur
tests_saas/            Backend, PostgreSQL və brauzer (Playwright) testləri
website/               Köhnə lokal sayt (demo girişi silinib; artıq işə salınmır, testləri saxlanılıb)
```

## Nə tam işləyir, nə üçün xarici hesab lazımdır

| Funksiya | Vəziyyət |
|---|---|
| Qeydiyyat, giriş, çıxış, e-poçt təsdiqi, şifrə bərpası, rollar, dəvətlər, iş sahəsi izolyasiyası | İşləyir. Məktublar üçün **SMTP** lazımdır; SMTP yoxdursa məktub `data/outbox/` qovluğuna yazılır və UI bunu açıq bildirir |
| Excel/CSV → faktura (mapping, şirkət bazası, hesablama, yoxlama, önizləmə, redaktə, versiyalar, təsdiq) | İşləyir |
| PDF, Excel, CSV, XML (XSD ilə) ixracı | İşləyir |
| Custom Template, SAP, 1C fayl ixracı | İşləyir — **müştərinin öz** konfiqurasiyası və spesifikasiyası əsasında (universal format yoxdur) |
| ERP-yə birbaşa göndərmə | **Aktiv deyil.** Fayl hazırlanır, «göndərilməyi gözləyir» statusunda qalır |
| PDF yoxlama, 150 PDF toplu emal, retry, Duplicate Guard, PO müqayisəsi | İşləyir. Skan PDF üçün **Tesseract** (aze/rus/eng) serverdə quraşdırılmalıdır |
| AI Agent Mərkəzi, dashboard, hesabatlar | İşləyir; rəqəmlər real DB-dən |
| Groq chatbot | Kod hazırdır və test olunub (mock). **GROQ_API_KEY** olmadan «konfiqurasiya edilməyib» göstərilir |
| Stripe billing (checkout, portal, plan dəyişmə, ləğv, webhook imza yoxlaması) | Kod hazırdır və test olunub (mock). **Stripe hesabı və açarlar** olmadan ödəniş yaradılmır. Stripe-ın Azərbaycanda merchant dəstəyi yoxlanmalıdır — bax [BILLING-SETUP.md](BILLING-SETUP.md) |
| Plan qiymətləri | Kodda yoxdur; `.env`-də `PLAN_PRICE_*` ilə təyin edilir |
| Rəsmi e-qaimə (vergi orqanı sistemi) | **Aktiv deyil.** Yaradılan PDF kommersiya hesab-fakturasıdır |

## Testlər

```bash
python -m pytest tests_saas -q                       # backend + UI (Playwright varsa)
FV_TEST_DATABASE_URL=postgresql+psycopg://... python -m pytest tests_saas -q --ignore=tests_saas/test_ui_e2e.py
cd agent && python -m pytest -q                       # faktura_core
python scripts/run-integration-tests.py               # köhnə sayt + agent inteqrasiyası
```

Son nəticələr: [TEST-REPORT.md](TEST-REPORT.md).

## Sənədlər

[SETUP.md](SETUP.md) · [DEPLOYMENT.md](DEPLOYMENT.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [AI-AGENTS.md](AI-AGENTS.md) · [BILLING-SETUP.md](BILLING-SETUP.md) · [ERP-INTEGRATION.md](ERP-INTEGRATION.md) · [TEST-REPORT.md](TEST-REPORT.md)
