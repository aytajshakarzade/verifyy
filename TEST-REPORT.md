# Test hesabatı

Tarix: 2026-12-02 · Mühit: Linux, Python 3.13, PostgreSQL 16.15, SQLite 3, Google Chrome (Playwright 1.63), Tesseract 5.

## Yekun

| Dəst | Əmr | Nəticə |
|---|---|---|
| faktura_core (agent) | `cd agent && python -m pytest -q` | **205 keçdi** |
| Köhnə sayt + agent inteqrasiyası | `python scripts/run-integration-tests.py` | **69 test, OK** (18 skip — əvvəldən legacy kimi qeyd olunmuş testlər; dəyişdirilməyib) |
| SaaS — SQLite (backend + brauzer) | `python -m pytest tests_saas -q` | **61 keçdi** |
| SaaS — PostgreSQL 16 (backend + brauzer) | `FV_TEST_DATABASE_URL=postgresql+psycopg://... python -m pytest tests_saas -q` | **61 keçdi** |

Keçməyən test yoxdur. Gizlədilmiş və ya söndürülmüş SaaS testi yoxdur.

## SaaS testləri — əhatə

**Authentication (`test_auth.py`, 11):** qeydiyyat + avtomatik iş sahəsi; e-poçt təsdiqinə qədər yazma əməliyyatlarının bloklanması; SMTP olmadan «göndərilmədi» cavabı (saxta uğur yox); təkrar e-poçt, zəif şifrə, yanlış e-poçt; giriş/çıxış; 5 uğursuz cəhddən sonra kilid; şifrə bərpası (tək istifadəlik token, bütün sessiyaların bağlanması, hesab mövcudluğunun gizlədilməsi); CSRF (token, Origin, X-Requested-With); **demo girişinin olmaması**; tema/tur seçiminin saxlanması; **iş sahəsi izolyasiyası** (başqa iş sahəsinin fakturası 404); rollar və dəvətlər (Free planında yer limiti, Viewer yaza bilmir); audit jurnalı.

**Invoice Creation (`test_invoice_creation.py`, 12):** Excel yüklənməsi və avtomatik mapping (az başlıqlar); CSV (`;`, vergül onluq, `1 000,00`); məhsul bazasından doldurma; məbləğlərin dəqiq hesablanması (endirim, faiz endirimi, vergisiz sətir, ƏDV) və **faktura_core ilə müstəqil yoxlamanın uyğunluğu**; çatışmayan məcburi məlumat üçün sual, naməlum vergi koduna dərəcə uydurulmaması; birmənalı olmayan rəqəm (`1,234`); redaktə → yeni versiya, yenidən hesablama, təsdiqin ləğvi, köhnə hash ilə təsdiqin rəddi; sətir əlavə/silmə; PDF önizləmə; təsdiq; PDF/Excel/CSV/XML ixracı (XSD yoxlaması); formula injection neytrallaşdırılması; təkrar nömrə; mənbəsiz vergi qaydası xəbərdarlığı; qüvvədə olmayan qayda; Free plan limiti (backend 402); ERP hədəflərinin Free-də kilidi və konfiqurasiyasız SAP/1C-nin rəddi; makrolu/yanlış faylların rəddi.

**Invoice Verification & data (`test_verification_and_data.py`, 14):** tək PDF (orijinalın bayt-bayt saxlanması); səhv ƏDV-nin aşkarı və təsdiqin bloklanması; ixracın təsdiqsiz qorunması; insan düzəlişi → yeni versiya, köhnə hash rəddi; **toplu emal**: 4 düzgün + 1 zədəli PDF + 1 PDF olmayan fayl → zədəli fayl yalnız özü uğursuz, retry; **150 PDF paketi** Pro-da qəbul və tam emal, Free-də 402, 151 fayl rəddi; Duplicate Guard təkrar faylları işarələyir; istifadə yalnız uğurlu emalda sayılır; OCR plan qapısı; master data idxalı (mapping, fayldaxili dublikat, bazada dublikat, boş sahələr, səhv sətir, təkrar idxalda keçmə); təchizatçı bazasının Go-da açılması; loqo yoxlaması (SVG/HTML rədd); PO müqayisəsi Go planında; agent statuslarının yalnız real hadisələrdən gəlməsi; dashboard/hesabat/axtarışın real DB-dən gəlməsi; JavaScript ehtiva edən PDF-in rəddi.

**ERP, Billing, Chatbot (`test_erp_billing_chat.py`, 11):** Custom template aşkarı, mapping, sabit dəyər, önizləmə, ixrac; SAP konfiqurasiyası (versiya/spesifikasiya məcburi), məcburi sahə boşdursa xəta, ERP kod xəritəsi əlavə edildikdən sonra keçid, `_SAP.csv` ixracı; 1C API üsulu → `pending_posting` (birbaşa göndərmə yoxdur), credentials sahəsinə açarın özünün yazılmasının rəddi; ixrac tarixçəsi və retry; yoxlanılmış PDF-in təsdiqdən sonra ixracı; billing konfiqurasiya edilmədikdə 503 və qiymət uydurulmaması; **Stripe** (HTTP mock): checkout, redirect-in planı dəyişməməsi, yanlış imza/köhnə timestamp rəddi, webhook ilə aktivləşmə, idempotentlik, live/test qarışığının rəddi, uğursuz ödəniş → `past_due`, portal, ləğv, plan dəyişmə, silinmə → Free; live açar test rejimində xəta; **Groq chatbot** (HTTP mock): konfiqurasiya yoxdursa 503, razılıq tələbi, backend alətlərindən gələn yekunun cavabda olması, təsdiq/ixrac alətinin olmaması, söhbət tarixçəsi, mesaj limiti (402).

**UI (`test_ui_e2e.py`, 13 — real Chrome):** landing; qeydiyyat; e-poçt təsdiqi; setup wizard (saxlama + «sonraya saxla»); **məhsul turu** (6 addım, Next/Finish); vergi kodunun UI ilə əlavəsi; **faktura yaratma sihirbazı** Excel faylı ilə: mapping → sətirlər → alıcının avtomatik tapılması → formatlar → AI yoxlama (129,80 AZN yekun) → PDF önizləmə + şablon seçimi → təsdiq (qutu işarələnmədən rədd) → ixrac və faylın yüklənməsi; PDF yoxlama UI-si; bütün 11 menyu bəndi və 10 tənzimləmə bölməsi konsol xətasız açılır; Pro funksiyaları kilid kartı ilə; Night Mode (saf qara deyil) və yenidən yükləmədən sonra saxlanması; chatbot «konfiqurasiya edilməyib» vəziyyəti; çıxış və yanlış/düzgün şifrə ilə giriş; **responsiv**: 360, 390, 768, 1024, 1440, 1920 px — horizontal daşma yoxdur, düymələr ekrandan kənarda deyil, sabit navbar başlığı örtmür, mobil alt naviqasiya və hamburger menyu işləyir, landing hər ölçüdə daşmır.

## Test zamanı tapılıb düzəldilən problemlər

1. **DB commit cavabdan sonra baş verirdi** (FastAPI yield-dependency standart davranışı): müştəri yeni yazılmış məlumatı görməyə bilərdi, commit xətası istifadəçiyə görünməzdi. `Depends(get_db, scope="function")` ilə commit artıq cavabdan əvvəldir.
2. Modal pəncərə 30 ms sonra fokusu birinci sahəyə çəkirdi (yazılan mətn başqa sahəyə düşə bilərdi) — fokus sinxron edildi.
3. `await`-dən sonra `event.currentTarget` null olurdu (düymələrin «busy» vəziyyəti) — düzəldildi.
4. Azərbaycan başlıqlarının (ə, ı) sütun tanınmasında transliterasiya xətası; müştəri/təchizatçı sütunları üçün ayrıca sinonimlər.
5. Bloklanmış ixrac cəhdi tarixçəyə yazılmırdı; ikiqat UTF-8 BOM; landing-də 360 px daşma; mobil `.wrap` padding-i.

## Yoxlanılmayanlar (açıq qeyd)

- **Real Groq, Stripe və SMTP** çağırışları test edilməyib — açarlar yoxdur. Hər üç inteqrasiya HTTP səviyyəsində mock ilə test olunub; real açarla ilk işə salmada sınaq tövsiyə olunur.
- **Docker image** bu mühitdə qurulmayıb (Docker yoxdur). `Dockerfile` və `docker-compose.yml` nümunədir.
- **Windows-da `BASLAT.bat`** burada işə salınmayıb (Linux mühiti); `run.py` launcher-i Linux-da yoxlanılıb.
- **OCR** keyfiyyəti Tesseract dil paketlərindən asılıdır; bu mühitdə `aze` paketi yox idi, skan PDF testi plan qapısını və xətasız emalı yoxlayır, tanınma dəqiqliyini yox.
- Brauzerdaxili PDF görüntüləyicisi headless Chrome-da render olunmur (iframe-in blob ilə yükləndiyi yoxlanılır, PDF baytları backend testlərində yoxlanılır).
- SAP/1C üçün real sistemə import edilmə yoxlanılmayıb — format müştərinin spesifikasiyasından qurulur.
