# Arxitektura

## Komponentlər

| Qat | Texnologiya | Qeyd |
|---|---|---|
| Frontend | Vanilla ES modulları (`faktura_saas/web/js`), build addımı yoxdur | Hash router, SVG qrafiklər, Lucide üslublu ikonlar, Light/Night/System tema |
| API | FastAPI (`faktura_saas/main.py`, `routers/`) | JSON, cookie sessiya, CSRF, rate limit, təhlükəsizlik başlıqları (CSP, HSTS, nosniff) |
| Domen xidmətləri | `services/` | invoice_engine, invoice_service, verify_worker, exporters, pdf_render, billing, chat, plans |
| Maliyyə mühərriki | `agent/faktura_core` | Decimal arifmetika, PDF/OCR oxuma, InvoiceValidator, risk, PO müqayisə, fact-check — **yeganə hesablama mənbəyi** |
| DB | SQLAlchemy 2 + Alembic; PostgreSQL (prod), SQLite (lokal) | Bütün biznes cədvəllərində `workspace_id` |
| Fon emalı | `agent_jobs` cədvəli + worker thread-ləri / ayrıca worker prosesi | Redis tələb olunmur |
| Fayllar | `Storage` (iş sahəsinə bölünmüş şəxsi qovluq) | Orijinal PDF read-only (0440), açar yolu doğrulanır |

## Əsas entity-lər

User, Workspace, Membership (rol), Invitation, AuthSession, AuthToken, LoginAttempt, Company, Customer, Supplier, Product, UnitOfMeasure, TaxCode (mənbə/versiya/tarix), BankAccount, LedgerAccount, ErpCodeMapping, PurchaseOrder, MasterDataImport, Invoice, InvoiceVersion, InvoiceLine, InvoiceValidation, Approval, VerificationBatch, AgentJob, AgentEvent, ExportJob, ExportTemplate, ERPConfiguration, Subscription, PaymentRecord, WebhookEvent, UsageRecord, ChatConversation, ChatMessage, Notification, AuditLog.

## Faktura yaratma axını

```text
Excel/CSV ─▶ /api/create/parse (sheets.read_table: zip-bomb/makro yoxlaması, başlıq aşkarı)
          ─▶ /api/create/map   (mapping təsdiqi → sətirlər, məhsul/müştəri bazası ilə doldurma)
          ─▶ POST/PUT /api/invoices
               └ normalize_doc → InvoiceVersion (doc, SHA-256)
               └ validate_created: Data Mapping → Financial Validator (Decimal, faktura_core.decimal_math)
                                   → Tax Validator (yalnız şirkətin TaxCode cədvəli) → Duplicate Guard
                                   → ERP Mapping (hədəf formatın məcburi sahələri) → müstəqil faktura_core yoxlaması
                                   → Invoice Generator
          ─▶ /preview.pdf (QARALAMA su nişanı)  ─▶ /approve (doc_hash + təsdiq)  ─▶ /export
```

Redaktə həmişə yeni versiya yaradır, hesablamanı yenidən aparır və aktiv təsdiqləri `revoked` edir.

## PDF yoxlama axını

```text
/api/verify/upload (≤150, plan limiti, %PDF yoxlaması, JavaScript/Launch rədd) → orijinal read-only saxlanılır
  → Invoice(processing) + AgentJob(queued)  [hər fayl ayrıca]
worker: claim (SKIP LOCKED) → Document Reader/OCR (faktura_core.read_pdf) → Data Extraction (InvoiceParser + sxem)
        → verify_invoice + fact_check (iş sahəsinin tarixçəsi, PO) → Report Generator (build_view)
        → InvoiceVersion + InvoiceValidation; xəta → yalnız həmin job `failed`, retry mümkündür
```

## Təhlükəsizlik

- Şifrə: Argon2id. Sessiya: təsadüfi token, DB-də yalnız SHA-256; cookie `HttpOnly; SameSite=Lax; Secure` (prod).
- CSRF: sessiyaya bağlı token (`X-CSRF-Token`) + Origin yoxlaması; anonim POST-lar üçün `X-Requested-With`.
- Rate limit: qeydiyyat, giriş (IP + DB-də e-poçt üzrə uğursuz cəhdlər), bərpa, chatbot, yükləmələr.
- Avtorizasiya: hər endpoint `require(role)`; hər sorğu `workspace_id` ilə filtrlənir; başqa iş sahəsinin id-si 404 qaytarır.
- Fayllar: PDF magic, aktiv məzmun rəddi, xlsx makro/zip-bomb rəddi, loqo PIL ilə yenidən kodlaşdırılır, CSV/XLSX-də formula injection neytrallaşdırılır, XML `resolve_entities=False`.
- Audit: giriş, qeydiyyat, təsdiq, ixrac, plan dəyişikliyi, rol dəyişikliyi və s. `audit_logs` cədvəlində.

## Köhnə sistemlə fərqlər

| Köhnə (website/) | Yeni (faktura_saas/) |
|---|---|
| stdlib HTTP server, yalnız localhost | FastAPI, istənilən host, HTTPS hazır |
| Yaddaşda sessiyalar, demo giriş | DB-də sessiyalar, demo yoxdur |
| SQLite, PBKDF2 | PostgreSQL/SQLite + Alembic, Argon2id |
| PDF yaddaşda (6 saat) | Şəxsi yaddaşda daimi, read-only orijinal |
| Agent ayrıca HTTP xidmət | faktura_core prosesdaxili, fon növbəsi ilə |
| Yalnız yoxlama | Yaratma + yoxlama + ERP + billing + chatbot |
