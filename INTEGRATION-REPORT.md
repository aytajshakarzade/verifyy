# AI Invoice — yenilənmiş inteqrasiya və QA hesabatı

## Yekun

`faktura-verify-agent` və `FAKTURA_VERIFY_v4` vahid lokal tətbiq kimi birləşdirilib. Veb sayt istifadəçi interfeysi, istifadəçi hesabları, iş sahələri, faktura baxışı, düzəliş, təsdiq və ixracı idarə edir. PDF-in oxunması, məlumatların strukturlaşdırılması, maliyyə yoxlamaları və Excel/CSV ixracı Python agent tərəfindən aparılır.

Bu versiyada hesablamaların müstəqil yenidən yoxlanması, Azərbaycan dilində başlıq tanınması, ƏDV xülasəsi və böyük/səs-küylü OCR səhifələri üzrə əlavə düzəlişlər edilib.

## Əsas düzəlişlər

1. **Ara cəm və yekun məbləğin müstəqil uzlaşdırılması.** Çap olunmuş ara cəm səhvdirsə, grand total yoxlaması həmin səhv ara cəmi təkrar istifadə etmir; məhsul sətirlərinin hesablanmış cəmindən başlayır. 256,00 AZN sətir cəmi, 250,00 AZN ara cəm və 295,00 AZN yekun olan testdə ara cəm fərqi 6,00 AZN, yekun fərqi 39,00 AZN kimi göstərilir.
2. **Azərbaycan dilində faktura nömrəsi.** `Sənəd nömrəsi: FV-TEST-103` formatında etiket dəyərə qarışmır; nəticə `FV-TEST-103` olur.
3. **ƏDV xülasəsinin çıxarılması.** `ƏDV (18%): 24,14` sətri, ayrıca çap olunmuş ƏDV-siz ara cəm mövcuddursa, 18% dərəcə, ara cəm bazası və 24,14 AZN ƏDV kimi strukturlaşdırılır. Sətir-səviyyəli ƏDV dərəcəsi çap olunmayıbsa, sistem hər məhsul sətrində onu tələb etmir.
4. **ƏDV dərəcəsinin siyasət yoxlaması.** Dərəcələr həm məhsul sətirlərindən, həm də xülasə ƏDV bölməsindən yoxlanır; eyni dərəcə iki yerdə göstərildikdə təkrar xəbərdarlıq yaradılmır.
5. **Müstəqil fakt-yoxlayıcı.** Yeni `sum_subtract` və `direct` hesablama əməliyyatları da ikinci hesablayıcı tərəfindən yenidən hesablanır və JSON sxemində təsvir olunur.
6. **OCR vaxt limiti.** Hər səhifə üçün Tesseract OCR vaxt limiti var (`FAKTURA_OCR_TIMEOUT_SECONDS`, standart 15 saniyə; 3–60 saniyə aralığında). Oxunmayan səhifə üçün sistem rəqəm uydurmur.
7. **Təhlükəsiz vergi standartı.** Proqram standart olaraq demo rejimində başlamır və `XX-TEST` sintetik vergi dərəcəsini real fakturaya tətbiq etmir. Yurisdiksiya və təsdiqlənmiş qaydalar yoxdursa, hüquqi ƏDV dərəcəsi “yoxlanılmayıb” kimi göstərilir.
8. **İnterfeys üçün maliyyə cəmləri.** Məhsul sətirlərinin sənəddə yazılan cəmi və miqdar × vahid qiymət əsasında ayrıca hesablanan cəmi fərqli sahələrdə göstərilir.

## Test nəticələri

- Agent testləri: `cd agent && python -m pytest -q` — **205 passed**.
- Sayt + agent inteqrasiya testləri: `python scripts/run-integration-tests.py` — **69 test: 51 passed, 18 skipped**. Buraxılan 18 test köhnə, ayrıca sayt mühərrikinə aid server testləridir; yeni agent inteqrasiyasının workflow və server testləri işlədilib.
- Sintetik PDF ssenariləri: `python agent/scripts/run-scenarios.py` — **13/13 MATCH**.
- Saytın dörd nümunə PDF-i agentin real PDF emalından keçirilib. 4 nümunənin hamısında PDF mətn qatı oxunub; 20 sətirli ikisəhifəli sənəddə 20 məhsul sətri çıxarılıb.
- `04_edv.pdf` üzrə ayrıca yoxlama: 134,10 AZN ara cəm; 18% ƏDV dərəcəsi; 24,14 AZN ƏDV; 158,24 AZN yekun. Ara cəm, ƏDV məbləği, ƏDV cəmi və yekun uzlaşdırması keçib. Hüquqi dərəcə yoxlaması yurisdiksiya verilmədiyinə görə qəsdən `NOT_PERFORMED` qalıb.
- Bu iş mühitində Tesseract və `aze`, `rus`, `eng` dil paketləri mövcud idi. OCR testləri tam agent test dəstinə daxildir.

## Nümunə PDF-lər üzrə nəticə

| Sənəd | Çıxarılan sətirlər | Nəticə | Aşkarlanan məsələ |
|---|---:|---|---|
| `01_yoxlama.pdf` | 4 | `ISSUES_FOUND` | Bir məhsul sətrinin hesablaması səhvdir; təchizatçı VÖEN-i yoxdur |
| `02_tesdiqli.pdf` | 4 | `INCOMPLETE` | Təchizatçı VÖEN-i yoxdur; məbləğ uyğunsuzluğu tapılmayıb |
| `03_20_setir.pdf` | 20 | `INCOMPLETE` | Təchizatçı VÖEN-i yoxdur; 20 məhsul sətri oxunub |
| `04_edv.pdf` | 4 | `NEEDS_HUMAN_REVIEW` | ƏDV hesablamaları uyğundur; təchizatçı VÖEN-i yoxdur və yurisdiksiya verilmədiyi üçün hüquqi ƏDV dərəcəsi yoxlanılmayıb |

## Məhdudiyyətlər və istehsala buraxılışdan əvvəl tələb olunanlar

1. **Məlumat çıxarılması qayda əsaslıdır, universal deyil.** Standart olmayan faktura şablonlarında OCR və ya sahə tanınması səhv edə bilər. Sistem etibarsız sahələri insan yoxlamasına yönləndirməlidir; buna baxmayaraq real təchizatçıların müxtəlif formatları ilə geniş pilot test vacibdir.
2. **Azərbaycan vergi qanunvericiliyi üçün təsdiqlənmiş qayda bazası qoşulmayıb.** Buna görə sistem sənəddə çap olunmuş ƏDV-ni riyazi olaraq yoxlaya bilər, lakin həmin dərəcənin konkret tarixdə və əməliyyat növündə hüquqi düzgünlüyünü iddia etmir. Rəsmi mənbələr və vergi mütəxəssisi tərəfindən təsdiqlənmiş, tarix aralıqları olan konfiqurasiya tələb olunur.
3. **PO/ERP inteqrasiyası məhduddur.** PO müqayisəsi yalnız agentin yerli `data/purchase-orders/` qovluğunda mövcud olan sifarişlə aparılır; ERP ilə canlı inteqrasiya yoxdur.
4. **İnteqrasiya lokal prototipdir.** Agent job-ları yaddaşda saxlanılır; agent prosesi yenidən başladıqda emal sessiyaları itə bilər. İstehsal mühitində davamlı job növbəsi, daimi verilənlər bazası, monitorinq, backup, məlumat saxlama və silmə siyasəti tamamlanmalıdır.
5. **Windows mühitində yoxlama aparılmayıb.** `BASLAT.bat` hazırlanıb, lakin bu yoxlama Linux mühitində aparılıb. İstifadəçinin Windows kompüterində Tesseract quraşdırılması, dil paketləri, Python və port konfiqurasiyası ayrıca sınaqdan keçirilməlidir.
6. **İctimai internetə açıq istehsal xidməti deyil.** TLS, istehsal səviyyəli sessiya və parol siyasəti, rate limiting, CSRF və digər deployment təhlükəsizlik nəzarətləri, müşahidəolunma və bərpa prosedurları ayrıca tamamlanmalıdır.
7. **İnsan təsdiqi saxlanılır.** Agent özbaşına ödəniş qərarı vermir. Düzəlişdən sonra yenidən yoxlama tələb olunur; təsdiq edilmiş versiyaya aid olmayan fayl ixrac edilməməlidir.

## Arxitektura

```text
Browser
  -> Website (127.0.0.1:8000)
      -> Website backend
          -> Agent API (127.0.0.1:8001, server-to-server token)
              -> PDF text extraction / OCR
              -> Structured invoice fields + evidence
              -> Decimal-based validation
              -> Independent fact-check
              -> Revalidation after human edits
              -> Approved XLSX / CSV export
```

Brauzer agent API-sinə birbaşa qoşulmur. İnteqrasiya rejimində agentin ümumi faktura tarixçəsi söndürülür; təkrar sənəd yoxlaması saytın iş sahəsinə bağlı qeydiyyatı ilə idarə olunur.
