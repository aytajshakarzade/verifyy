# FAKTURA VERIFY — AI Invoice Processing Agent

> **İnteqrasiya olunmuş paket:** Bu layihə `AI_INVOICE_INTEGRATED` qovluğunun içindədirsə, saytı və agenti birlikdə başlatmaq üçün layihənin kökündəki `BASLAT.bat` faylından istifadə edin. Agentin öz qovluğundakı ayrıca başlatma qaydası yalnız agenti təcrid olunmuş rejimdə yoxlamaq üçündür.

Daxil olan PDF hesab-fakturaları avtomatik oxuyur, məlumatları çıxarır, yoxlayır və ERP-yə daxil edilməyə hazır **Excel/CSV** yaradır — əl ilə yazmağa ehtiyac qalmır.

```
PDF Upload → PDF/OCR Extraction → Data Structuring → Validation Engine → Results Dashboard → Excel/CSV Export
```

> **Sistem heç vaxt ödənişi təsdiqləmir və ERP-də mühasibat əməliyyatı aparmır.** Yalnız məlumatı çıxarır, yoxlayır və nəticə hazırlayır. Yekun qərar insana məxsusdur. Hər nəticədə `payment_decision: REQUIRES_HUMAN_AUTHORIZATION` var.

![Dashboard](docs/screenshots/03-faulty.png)

## Windows-da işə salma (təqdimat üçün)

1. **Python 3.10+** quraşdırın: <https://www.python.org/downloads/> — quraşdırma zamanı **“Add python.exe to PATH”** seçin.
2. Layihə qovluğunda **`BASLAT.bat`** faylına iki dəfə klikləyin.
   - İlk dəfə `.venv` yaradır və paketləri quraşdırır (internet lazımdır, 2–5 dəqiqə).
   - Sonra server `http://127.0.0.1:8000` ünvanında açılır və brauzer avtomatik açılır.
3. Dayandırmaq üçün qara pəncərəni bağlayın (və ya `Ctrl+C`).

Əl ilə (PowerShell):
```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m webapp
```

### OCR quraşdırılması (yalnız skan edilmiş PDF-lər üçün)

Mətn əsaslı PDF-lər OCR-suz işləyir. Skan edilmiş PDF-lər üçün:

1. Tesseract OCR-u quraşdırın (Windows üçün UB Mannheim build: <https://github.com/UB-Mannheim/tesseract/wiki>).
2. Quraşdırma zamanı **Additional language data** bölməsində **Azerbaijani**, **Russian** seçin (English standart gəlir).
3. Standart yol `C:\Program Files\Tesseract-OCR\tesseract.exe` avtomatik tapılır. Başqa yerdədirsə: `set TESSERACT_CMD=D:\...\tesseract.exe`.

Tesseract yoxdursa, `BASLAT.bat` pip ilə **RapidOCR** ehtiyat variantını quraşdırmağa cəhd edir. O, latın hərflərini və rəqəmləri oxuyur, lakin kiril və “ə” hərfini etibarlı oxumur. Aktiv OCR və dil paketləri interfeysin yuxarısında göstərilir.

## Demo ssenarisi (5 dəqiqə)

| Addım | Nə etməli | Nə görünür |
|---|---|---|
| 1 | `BASLAT.bat` → brauzer açılır | Dashboard, yükləmə sahəsi, OCR və vergi qaydalarının statusu |
| 2 | **Düzgün** hesab-faktura: “Düzgün hesab-faktura (EN)” → **PDF-i endir**, sonra faylı yükləmə sahəsinə sürükləyin | Mərhələlər → **“Problem tapılmadı”**, 3 məhsul sətri, ƏDV və yekun məbləğ |
| 3 | **Excel yüklə** və **CSV yüklə (ERP)** | 4 vərəqli Excel: Invoice Information, Product Details, VAT & Totals, Validation Results |
| 4 | **Səhvli** hesab-faktura: “Bir neçə səhvli hesab-faktura” | **“Problemlər tapıldı”**: sətir hesablaması (465,00 vs 455,00), icazəsiz ƏDV dərəcəsi, PO-dan yüksək qiymət, PO-da olmayan məhsul, dəyişmiş bank hesabı, tarix səhvi |
| 5 | Azərbaycan dilində 2 səhifəlik nümunə | 26 sətir, kodlar, endirimlər, iki səhifədən oxunur |
| 6 | Skan edilmiş nümunə (OCR) | “OCR ilə oxundu”; aşağı etibarlı sahələr “Yoxlanmalıdır” kimi işarələnir, uydurulmur |
| 7 | Eyni düzgün faylı ikinci dəfə yükləyin | **“Ehtimal olunan təkrar hesab-faktura”** |
| 8 | “Demo məlumatlarını sıfırla” | Tarixçə ilkin vəziyyətə qayıdır |

**Real emal və statik demo fərqi:** heç bir nəticə əvvəlcədən hazırlanmayıb. “Emal et” düyməsi də sintetik PDF-i serverdə real oxuma/OCR → strukturlaşdırma → yoxlama prosesindən keçirir. “Sintetik” olan yalnız test sənədlərinin özü və `XX-TEST` vergi qaydalarıdır (interfeysdə sarı nişanla göstərilir). Öz PDF-lərinizi eyni şəkildə yükləyə bilərsiniz.

## Nə işləyir (sınaqdan keçib)

| Funksiya | Vəziyyət |
|---|---|
| Mətn əsaslı PDF oxuma, çoxsəhifəli, AZ/EN/RU etiketlər | İşləyir; 12 sintetik PDF-də sahə-sahə fixture-lərlə müqayisə olunur |
| Skan edilmiş PDF üçün OCR (Tesseract → RapidOCR) | İşləyir; aşağı OCR etibarlılığı “yoxlanmalıdır” statusu verir |
| Məhsul sətirlərinin cədvəldən ayrılması (sütun başlıqlarına görə) | İşləyir |
| Hər dəyər üçün mənbə səhifə + sətir + sübut mətni | İşləyir |
| Riyazi, ƏDV, PO, təkrar, qeyri-adi məbləğ və məlumat boşluğu yoxlamaları | Python maliyyə yoxlama mühərriki; qaydalar və nəticələr mənbə sübutları ilə saxlanılır |
| Müstəqil fact-check | Hər nəticədə avtomatik |
| Excel (4 vərəq, rəqəm formatları) və ERP CSV | İşləyir |
| Veb interfeys (drag & drop, status, nəticələr, export, responsive) | İşləyir |

### Məhdudiyyətlər (dürüst)

- Çıxarma **qayda əsaslıdır** (etiket lüğəti + cədvəl başlığı), LLM istifadə etmir. Standart olmayan dizaynlarda bəzi sahələr “tapılmadı” ola bilər — sistem onları uydurmur, istifadəçiyə göstərir.
- Məhsul sətirlərində ƏDV dərəcəsi çap olunmayıbsa, sistem onları sətirlərə təxminən paylamır. ƏDV xülasəsində dərəcə, baza və məbləğ varsa, həmin xülasə ayrıca yoxlanılır; məlumat natamamdırsa, yoxlama aparılmır və boşluq göstərilir.
- `XX-TEST` vergi qaydaları **sintetikdir**. Real istifadə üçün `config/tax-rules.json`-a təsdiqlənmiş dərəcələr əlavə edilməlidir (`status: "confirmed"`).
- PO-lar `data/purchase-orders/*.json` reyestrindən PO nömrəsinə görə tapılır (demo: PO-7781). ERP inteqrasiyası yoxdur.
- Nəticələr yaddaşda saxlanılır (server yenidən başladılanda dashboard sıfırlanır); təkrar yoxlaması üçün metadata `data/invoice-history.json`-da qalır.

## Real fakturalar üçün təhlükəsiz standartlar

Proqram standart olaraq `FAKTURA_DEMO=0` və yurisdiksiya təyin edilmədən başlayır. Bu rejimdə sənəddə yazılan məbləğlər, sətir hesablamaları, ara cəm, ƏDV məbləği və yekun cəm uzlaşdırılır; lakin ölkənin hüquqi vergi dərəcəsinin düzgünlüyü iddia edilmir. Sintetik `XX-TEST` dərəcələri real mühasibat sənədlərinə avtomatik tətbiq edilmir.

## Konfiqurasiya (mühit dəyişənləri, hamısı istəyə bağlı)

| Dəyişən | Standart | Mənası |
|---|---|---|
| `FAKTURA_PORT` / `FAKTURA_HOST` | `8000` / `127.0.0.1` | Server ünvanı (yalnız bu kompüterdən əlçatan) |
| `FAKTURA_MAX_UPLOAD_MB` | `10` | Maksimum PDF ölçüsü |
| `FAKTURA_MAX_PAGES` | `30` | Maksimum səhifə sayı |
| `FAKTURA_DEMO` | `0` | Demo nümunələri və sintetik `XX-TEST` qaydaları; real yüklənmiş fakturalar üçün standart olaraq söndürülüb |
| `FAKTURA_JURISDICTION` | boş / təyin edilməyib | Yalnız təsdiqlənmiş yurisdiksiya açarı verildikdə hüquqi ƏDV dərəcəsi yoxlanılır |
| `FAKTURA_OCR_ENGINE` | `auto` | `tesseract`, `rapidocr`, `none` |
| `FAKTURA_OCR_LANGS` | `aze+rus+eng` | Tesseract dilləri (quraşdırılmış olanlar istifadə olunur) |
| `FAKTURA_OCR_MIN_CONF` | `0.70` | Bundan aşağı OCR etibarlılığı → “yoxlanmalıdır” |
| `FAKTURA_OCR_TIMEOUT_SECONDS` | `15` | Hər OCR səhifəsi üçün vaxt limiti (3–60 saniyə) |

## Təhlükəsizlik

- Yalnız `.pdf`; məzmun `%PDF-` ilə başlamalıdır; ölçü və səhifə limiti; boş/zədəli/şifrəli fayllar aydın mesajla rədd edilir.
- Yüklənən fayl təsadüfi adla müvəqqəti qovluğa yazılır və emaldan dərhal sonra silinir.
- Loglarda yalnız iş ID-si, mərhələ, müddət və say — fayl adları, VÖEN, məbləğlər, bank hesabları yoxdur (testlə yoxlanılır).
- Bank hesabları interfeysdə, Excel/CSV və tarixçədə yalnız maskalı (`****1234`) və ya barmaq izi kimi.
- Excel/CSV-də formula injection (`=`, `+`, `-`, `@`) zərərsizləşdirilir.
- CSP, `X-Frame-Options: DENY`, `nosniff`; frontend sənəd mətnini yalnız `textContent` ilə göstərir.

## Testlər

```bash
python -m pytest -q            # Windows: scripts\run-tests.bat
python scripts/demo-check.py   # düzgün + səhvli + skan PDF → docs/examples/*.xlsx, *.csv, demo-results.md
python scripts/run-scenarios.py
```

## Arxitektura

```
webapp/            FastAPI API + statik UI (HTML/CSS/JS, build tələb etmir)
faktura_core/
  extraction/      PDF oxuma, OCR, AZ/EN/RU etiketləri, cədvəl parser → invoice.schema.json
  processing.py    mərhələli emal, PO reyestri, metadata tarixçəsi
  presenter.py     nəticənin sadə Azərbaycan dilində təqdimatı
  export.py        Excel + ERP CSV
  validator / comparator / risk / factcheck / report   (mövcud mühərrik, dəyişdirilməyib)
schemas/           JSON Schema müqavilələri (dəyişdirilməyib)
.cursor/, AGENTS.md, context/, memory/   agent rolları və qaydalar (Cursor)
```

API: `POST /api/jobs` (PDF), `GET /api/jobs/{id}`, `GET /api/jobs/{id}/export.xlsx|.csv`, interaktiv sənədlər `http://127.0.0.1:8000/api/docs`.

CLI: `python -m faktura_core extract --pdf x.pdf --document-id D1 --out invoice.json`, sonra `verify`, `factcheck`, `report` (bax `AGENTS.md`).

Ətraflı: `docs/implementation-report.md`, `docs/architecture.md`, `docs/future-integration.md`.
