# FAKTURA VERIFY — İstifadəçi interfeysi

> Bu qovluq inteqrasiya olunmuş məhsulun veb hissəsidir. Birləşdirilmiş tətbiqi layihənin kök qovluğundakı `BASLAT.bat` ilə başladın. PDF oxunması, məlumat çıxarılması, maliyyə yoxlaması və fayl ixracı kök qovluqdakı `agent/` komponenti tərəfindən icra olunur. Saytın özündən ayrıca `app.py` başladılması tam inteqrasiya olunmuş rejim deyil.

# FAKTURA VERIFY — Intelligent Invoice Verification

FAKTURA VERIFY mətnli PDF hesab-fakturanı strukturlaşdırılmış cədvələ çevirir, hər məhsul sətrini və faktura yekununu yenidən hesablayır, nəticəni üç aydın statusla izah edir və yalnız tam uyğun sənədin insan tərəfindən təsdiqinə icazə verir. Təsdiq serverdə sənədin konkret versiyasına bağlanır; bundan sonra ERP üçün Excel və ya CSV ixrac olunur.

## İşə salmaq

Windows-da ZIP-i çıxarın və `BASLAT.bat` faylını iki dəfə açın. Alternativ:

```powershell
py -3.12 app.py
```

Python 3.11 və ya daha yeni versiya və müasir brauzer (Chrome, Edge, Firefox) lazımdır. PDF və Excel kitabxanaları `vendor/` qovluğundadır — lokal iş üçün `pip install`, internet və API açarı tələb olunmur. Tətbiq yalnız `127.0.0.1` ünvanında boş port seçir. Brauzer açılmasa, terminalda göstərilən ünvanı brauzerə daxil edin. Bağlamaq üçün terminalda `Ctrl+C`.

## Versiya 3.0 — nə dəyişdi

| Problem (əvvəlki versiya) | Həll |
| --- | --- |
| ƏDV ümumi “xəbərdarlıq” sayılırdı, yekuna daxil edilmirdi; ƏDV-li düzgün faktura (134,10 + 24,14 = 158,24) rədd olunurdu. Ara cəm/ƏDV sətrindən sonra gələn “Yekun” ümumiyyətlə oxunmurdu. | Tam maliyyə tutuşdurması: **Ara cəm − Endirim + ƏDV + Əlavə xərclər = Yekun**, hamısı `Decimal` ilə. ƏDV, ƏDV dərəcəsi, endirim, çatdırılma və digər xərclər ayrıca tanınır. |
| `Cəmi:`, `ƏDV:` kimi yekun sətirləri “tam oxunmayan məhsul sətri” sayılırdı. | Yekun hissəsi lüğət + quruluş əsasında tanınır və **heç vaxt məhsul sətri olmur**. Tanınmayan yekun sətri (məs. `Avans`) operatorun təsnifatına verilir. |
| Sətirlər mətnin 2+ boşluqla bölünməsi və sütun sayının bərabərliyi ilə qurulurdu: sağa düzülmüş rəqəmlər, `№` sütunu, iki sətrə bölünmüş ad, çoxsəhifəli cədvəl, minlik ayırıcılar və ingiliscə başlıqlar sınırdı. | Sütunlar başlıq hüceyrələrinin **simvol mövqeyinə** görə xəritələnir; `№/#` indeks sütunu, iki sətirlik başlıq, bükülmüş məhsul adı, səhifədən səhifəyə davam edən cədvəl, `1.250,00` / `1,250.00` / `1 250,00` dəstəklənir. Bir boşluqla yapışmış iki rəqəm (`12 4,50`) artıq səssizcə `124,50` oxunmur — yoxlamaya göndərilir. |
| Status ikili idi (`ready` / deyil). | Üç status: **VERIFIED** (Təsdiqə hazırdır), **NEEDS_REVIEW** (Yoxlama tələb olunur), **DISCREPANCY** (Uyğunsuzluq) — hər biri izah, addım-addım tutuşdurma və sahə səviyyəsində qeydlərlə. |
| İxrac brauzerdəki `confirmed: true` bayrağına güvənirdi. | `/approve` serverdə yalnız VERIFIED sənədi təsdiqləyir və təsdiqi sənədin redaktə edilə bilən hissəsinin **SHA-256 heşinə** bağlayır. İstənilən sonrakı düzəliş təsdiqi ləğv edir; `/export` yalnız təsdiqlənmiş versiyanı qəbul edir. Düzəliş varsa, səbəb məcburidir. |
| Duplicate Guard yalnız “planlaşdırılır” idi. | **Duplicate Guard işləyir** (aşağıya bax): iş sahəsinə bağlı, SQLite-da daimi. |
| Tarixçə brauzerin `localStorage`-ında idi; bir istifadəçinin yükləmələri başqasının sessiyalarını sıxışdırıb silə bilirdi. | Yoxlama jurnalı lokal SQLite bazasında iş sahəsinə görə saxlanılır; sənəd sessiyaları sahibə görə limitlənir və 6 saatdan sonra bitir; hər demo girişi ayrıca qum qutusudur; uğursuz girişlər məhdudlaşdırılır. |
| İxracda maliyyə nəticəsi yox idi. | CSV hər sətirdə ara cəm, endirim, ƏDV, dərəcə, əlavə xərclər, yekun, yenidən hesablanan yekun, status, təsdiqləyən və vaxtı daşıyır. Excel-də tutuşdurma addımları, ilkin/təsdiqlənən dəyərlər və operator qeydi var. |

## Yoxlama statusları

- **VERIFIED — Təsdiqə hazırdır.** Bütün məcburi sahələr var, hər sətirdə `miqdar × qiymət = məbləğ`, sətirlərin cəmi göstərilən ara cəmə bərabərdir və yekun zənciri uyğundur. Yalnız bu statusda təsdiq aktiv olur.
- **NEEDS_REVIEW — Yoxlama tələb olunur.** Nəsə çatışmır, oxunmayıb və ya qeyri-müəyyəndir: boş/oxunmayan sahə, tanınmayan cədvəl sətri, ƏDV göstərilib amma qiymətə daxil olub-olmadığı yazılmayıb, ƏDV dərəcəsi var amma məbləğ yoxdur, ƏDV dərəcə ilə uyğun gəlmir, təsnif edilməmiş yekun sətri, əvvəl təsdiqlənmiş faktura təkrar gəlib. Sistem çatışmayanı **uydurmur** və heç bir vergi dərəcəsini özündən tətbiq etmir.
- **DISCREPANCY — Uyğunsuzluq.** Təsdiqlənmiş riyazi fərq var: sətir hesabı, sətirlər → ara cəm və ya ara cəm → yekun.

### Tutuşdurma qaydası

1. **Sətirlər:** `Miqdar × Vahid qiyməti` iki rəqəmə (`ROUND_HALF_UP`) yuvarlaqlaşdırılır və sənəddəki sətir məbləği ilə müqayisə olunur.
2. **Sətirlər → ara cəm:** göstərilibsə, `Σ sətir məbləği = Ara cəm`. Göstərilməyibsə, sətirlərin cəmi əsas götürülür (bu, panelde “Məlumat” kimi açıq yazılır).
3. **Ara cəm → yekun:** `Ara cəm − Endirim + ƏDV + Əlavə xərclər = Yekun`.
   - Sənəd “o cümlədən ƏDV / ƏDV daxil / including VAT” deyirsə, ƏDV qiymətə daxildir və yekuna əlavə edilmir.
   - ƏDV göstərilib, rejim yazılmayıb: `ara cəm + ƏDV = yekun` uyğundursa — VERIFIED; yalnız `ara cəm = yekun` uyğundursa — NEEDS_REVIEW (operator “ƏDV rejimi”ni seçir); heç biri deyilsə — DISCREPANCY.
4. **ƏDV dərəcəsi (yalnız yoxlama):** dərəcə və məbləğ çap olunubsa, vergi bazası (ara cəm − endirim, və ya + əlavə xərclər) ilə uyğunluq ±0,01 dəqiqliklə yoxlanır. Uyğunsuzluq NEEDS_REVIEW verir; ƏDV məbləği heç vaxt dərəcədən hesablanıb doldurulmur.

**Yenidən hesablanan yekun** sənəddəki sətir məbləğlərindən asılı olmayaraq `Σ(miqdar × qiymət) − endirim + ƏDV (çap olunmuş) + əlavə xərclər` kimi hesablanır; **Fərq** = yenidən hesablanan − sənədin yekunu.

## Duplicate Guard

Hər emal olunan PDF iş sahəsinin jurnalına yazılır (PDF-in özü yox, yalnız SHA-256 barmaq izi və başlıq sahələri). Uyğunluq meyarları (yalnız eyni iş sahəsi daxilində):

1. **Eyni fayl** — eyni SHA-256.
2. **Eyni nömrə** — eyni təchizatçı + faktura nömrəsi; böyük/kiçik hərf, boşluq, durğu işarələri və `MMC/LLC/ASC…` kimi hüquqi şəkilçilər nəzərə alınmır (`HF-026` = `hf 026`, amma `HF-026` ≠ `HF-026-R1`).
3. **Eyni məbləğ** — eyni təchizatçı + tarix + yekun, fərqli nömrə (zəif siqnal, yalnız xəbərdarlıq).

Əvvəlki qeyd yalnız yoxlanılıbsa — məlumat xarakterli xəbərdarlıq. Əvvəlki qeyd **təsdiqlənib və ya ixrac edilibsə** — status NEEDS_REVIEW olur; təsdiq üçün operator “bu təkrar ödəniş deyil” qutusunu işarələməli və səbəb yazmalıdır (səbəb ixrac faylına düşür). Jurnalı silmək Duplicate Guard-ın yaddaşını da silir. Qeydiyyatlı hesabın jurnalı server yenidən başladıqda qalır; hər demo girişi ayrıca qum qutusudur və 24 saatdan sonra təmizlənir.

## Təsdiq və ixrac axını

1. `/extract` — PDF oxunur, orijinal çıxarış serverdə sənəd sessiyasında saxlanılır, jurnal qeydi yaradılır.
2. Hər redaktədən sonra (260 ms gecikmə ilə) `/check` sənədi serverdə **müstəqil** yenidən yoxlayır. Brauzerin “hazırdır” iddiası nəzərə alınmır.
3. `/approve` yalnız VERIFIED sənədi təsdiqləyir. İlkin çıxarışdan fərqli sənəd üçün səbəb məcburidir. Təsdiq sənədin heşinə bağlanır; düymə yenidən klikləndikdə təsdiq ləğv olunur.
4. Hər hansı düzəliş təsdiqi həm brauzerdə, həm serverdə ləğv edir.
5. `/export` yalnız sənəd hələ də VERIFIED olduqda və təsdiqlənmiş versiya ilə eyni olduqda fayl verir.

## Versiya 4.0 — iş sahəsinin yeni dizaynı

Daxil olduqdan sonrakı bütün tətbiq (icmal, fakturalar, yeni yoxlama, yoxlama paneli, hesabatlar, tənzimləmələr, kömək mərkəzi) yeni dizayn sistemi ilə yenidən qurulub. Backend, maliyyə mühərriki və təsdiq qaydaları dəyişməyib. Landing və giriş səhifələri əvvəlki görünüşdə saxlanılıb.

**Dizayn sistemi — `web/app.css`** (yalnız `.fv` daxilində işləyir, köhnə `style.css` ilə toqquşmur)
- Tokenlər: tipoqrafiya şkalası (11–28 px), çəkilər, 4 px addımlı boşluqlar, radiuslar (4–10 px), kölgələr, səth rəngləri, semantik rənglər, fokus halqası.
- Şrift: Inter Variable (`web/fonts/`, OFL lisenziyası) — ə, ı, İ, ş, ç, ğ, ö, ü və ₼ işarəsi daxil; internet tələb etmir.
- Açıq mövzu: yumşaq ağımtıl fon, ağ səthlər, tünd göy-qara yan menyu. Tünd mövzu: ayrıca seçilmiş tünd göy səthlər və sakit aksentlər (sadə inversiya deyil).
- Status rəngləri (yaşıl / kəhrəba / qırmızı) hər iki mövzu üçün rəng korluğu yoxlamasından keçirilib və həmişə ikon + yazı ilə göstərilir.
- Komponentlər: düymələr (primary / secondary / ghost / danger), sahələr, select, cədvəl, kart, status nişanı, KPI, boş vəziyyət, skeleton, dialoq, açılan menyu, bildiriş (toast), tooltip, mərhələ göstəricisi.

**Ekranlar**
- *Yan menyu:* İŞ SAHƏSİ / İDARƏETMƏ qrupları, yığıla bilir (tooltip-lərlə, seçim yadda qalır), mobil ekranda çəkmə menyu, iş sahəsi və profil bölməsi, bildiriş zəngi (diqqət tələb edən sənədlərin sayı).
- *İcmal:* 5 KPI (emal olunan, təsdiqə hazır, yoxlama tələb edən, uyğunsuzluq + cəmi fərq, emal olunan məbləğ), “Diqqət tələb edənlər” (uyğunsuzluq, ehtimal olunan təkrar, yoxlama gözləyən — klikləyəndə sənəd açılır), status bölgüsü, son 14 günün emal və uyğunsuzluq dinamikası, aylıq məbləğ. Qrafiklər yalnız real jurnaldan qurulur; məlumat yoxdursa boş vəziyyət göstərilir.
- *Fakturalar:* axtarış, status / təsdiq / tarix / məbləğ filtrləri, sütunlara görə sıralama, səhifələmə, siyahını CSV kimi ixrac.
- *Yeni yoxlama:* sürüşdürüb atma, PDF və ölçü yoxlaması, real yükləmə faizi, beş mərhələ (yalnız server cavabından sonra tamamlanır, real rəqəmlərlə), xəta və “Yenidən cəhd et”.
- *Yoxlama paneli:* başlıq (nömrə, təchizatçı, tarix, status, orijinal PDF), xülasə zolağı, status izahı, Duplicate Guard cədvəli, maliyyə tutuşdurması (sənəddəki və yenidən hesablanan dəyərlər yan-yana, fərq sütunu), 9 sütunlu məhsul cədvəli (Fərq ayrıca sütun; ↑↓ və Enter ilə klaviatura idarəsi), sağda sabit təsdiq paneli (hazırdır / bağlıdır / təsdiqlənib — kim və nə vaxt / düzəlişdən sonra ləğv edilib).
- *Hesabatlar:* dövr filtri, KPI-lar, gündəlik dinamika, status bölgüsü, uyğunsuzluqlar və təchizatçılar cədvəli, CSV ixracı.
- *Tənzimləmələr:* iş sahəsi, profil, görünüş, dil, yoxlama, ixrac (əsas format), məxfilik, məlumatların idarəsi. İşləməyən parametr “Mövcud deyil” kimi açıq işarələnib.
- *Kömək mərkəzi:* 8 mövzu — başlanğıc, yükləmə, nəticələr, ƏDV, uyğunsuzluq, təkrar faktura, təsdiq, ixrac.

**Backend əlavələri (mühərrikə toxunmadan):** jurnalda faktura tarixi və son yenilənmə vaxtı; `/reopen` — server yaddaşında hələ olan sənədi yenidən açır (PDF diskdə saxlanmadığı üçün server yenidən başladıqdan sonra fayl yenidən seçilməlidir); şrift faylları üçün statik marşrutlar.

## Versiya 3.1 — məhsul cədvəlinin görünməsi

Sahə hesabatı: rəqəmlər düzgün hesablanırdı (Hesablanan sütunu görünürdü), amma məhsul adı, vahid, miqdar, qiymət və PDF məbləği xanaları boş görünürdü. Server cavabında bu dəyərlər var idi (testlərlə təsdiqlənib); görünməyən yalnız `<input>` daxilindəki dəyərlər idi, adi xana mətni (Hesablanan) isə görünürdü. Buna görə məhsul dəyərləri artıq Hesablanan sütunu ilə eyni üsulla — adi xana mətni kimi göstərilir; xanaya kliklədikdə redaktə sahəsi açılır. Oxunmayan dəyər “Oxunmadı” kimi göstərilir. “PDF-dən çıxarılan mətn və məlumat” bölməsində serverdən brauzerə gələn sətirlər JSON kimi görünür ki, problem yenidən görünsə, verilənlər qatını dərhal yoxlamaq olsun.

## Saytın axını və bölmələr

Landing page → `İş sahəsi yarat` / `Daxil ol` / `Yoxlamanı demo ilə sına` → dashboard. Hesablar `data/accounts.sqlite3` faylında, şifrələr PBKDF2-HMAC-SHA256 ilə saxlanılır; cookie `HttpOnly`, `SameSite=Strict`, sessiya 12 saat (server yenidən başladıqda yenidən giriş lazımdır). 5 uğursuz girişdən sonra həmin e-poçt üçün giriş bir neçə dəqiqəlik bağlanır.

- **İcmal / Fakturalar / Hesabatlar** — iş sahəsinin serverdəki jurnalından: status filtri (Uyğunsuzluq, Yoxlama tələb olunur, Təsdiqə hazırdır, Təsdiqlənib, İxrac edilib), axtarış, statistika.
- **Yoxlama paneli** — nəticə, sənəd yekunu, yenidən hesablanan yekun və fərq; status izahı; Duplicate Guard paneli; sənəd sahələri; **Maliyyə tutuşdurması** (redaktə edilə bilən ara cəm, endirim, ƏDV, dərəcə, ƏDV rejimi, əlavə xərclər, yekun + addım-addım nəticə); məhsul cədvəli (oxunmayan sahə qırıq çərçivə və “Oxunmadı” yazısı ilə, fərqli sətir narıncı); PDF mətni; təsdiq və ixrac.
- Açıq və tünd mövzu, mobil görünüş (cədvəl öz kartında üfüqi sürüşür), yükləmə və yenidən hesablama göstəriciləri, ekran oxuyucuları üçün `aria-live`, `aria-invalid` və cədvəl başlıqları.

## Münsiflər üçün 2–3 dəqiqəlik demo

1. Landing page-də `Yoxlamanı demo ilə sına` — HF-026 avtomatik açılır.
2. Birinci sətir: `12 × 4,50 = 54,00`, PDF-də `45,00` → **Uyğunsuzluq**, fərq `9,00 AZN`; təsdiq və ixrac bağlıdır.
3. `ƏDV-li faktura` (HF-031) nümunəsini açın: `134,10 + ƏDV 24,14 = 158,24 AZN` → **Təsdiqə hazırdır**. Maliyyə tutuşdurması panelində addımları göstərin. Təsdiqləyin, Excel endirin (`ERP`, `Yoxlama`, `Sətir yoxlaması`).
4. Bir miqdarı dəyişin — təsdiq dərhal ləğv olunur, status yenidən hesablanır. Geri qaytarın, yenidən təsdiqləyin.
5. HF-031-i yenidən açın — Duplicate Guard: əvvəl ixrac edilmiş faktura → təsdiq üçün əsaslandırma tələb olunur.
6. `ST-020` — 2 səhifə, 20 sətir, `720,70 AZN`.

## Nümunə fakturalar (`samples/`)

| PDF | Gözlənilən nəticə |
| --- | --- |
| `01_yoxlama.pdf` | HF-026 · 4 sətir · 1-ci sətirdə 9,00 AZN fərq · **DISCREPANCY** |
| `02_tesdiqli.pdf` | HF-026-R1 · 4 sətir · 134,10 AZN · **VERIFIED** |
| `03_20_setir.pdf` | ST-020 · 2 səhifə · 20 sətir · 720,70 AZN · fərqli sütun adları/sırası · **VERIFIED** |
| `04_edv.pdf` | HF-031 · ara cəm 134,10 + ƏDV 18% 24,14 = 158,24 AZN · **VERIFIED** |

Əlavə sınaq PDF-ləri (`tests/fixtures/`, `make_fixtures.py` ilə yaradılıb): ƏDV-li sətir səhvi (9,00), ara cəm səhvi (6,00), ƏDV qiymətə daxil, ingiliscə faktura (endirim + ƏDV + çatdırılma, minlik ayırıcı, bükülmüş ad), 3 səhifəlik 31 sətirli faktura, iki sütunlu başlıq. Bütün nümunələr uydurmadır.

## Məxfilik və iş rejimləri

- **Lokal oxuma (standart):** PDF bu kompüterdə emal olunur, diskə yazılmır, internetə göndərilmir.
- **Groq (ixtiyari):** çıxarılan mətn Groq xidmətinə göndərilir; `.env` faylında şəxsi `GROQ_API_KEY` tələb olunur. Model də yekun hissəsini (`summary`) ayrıca qaytarmalıdır; nəticə eyni lokal tutuşdurma mühərrikindən keçir.
- **Jurnal:** `data/accounts.sqlite3` daxilində `invoice_checks` cədvəli — nömrə, təchizatçı, tarix, yekun, status, təsdiq/ixrac izi, SHA-256. PDF saxlanmır.

```dotenv
GROQ_API_KEY=
GROQ_MODEL=openai/gpt-oss-120b
```

## Testlər

```powershell
py -3.12 -m unittest discover -s tests -v
```

68 test: ƏDV tanınması, ara cəm/yekun, endirim və əlavə xərclər, ƏDV-nin qiymətə daxil olması və qeyri-müəyyənliyi, çatışmayan və qeyri-müəyyən məlumat, çoxsəhifəli çıxarış, boş məhsul sahələri və frontend/backend sütun müqaviləsi, düzəlişdən sonra təsdiq, düzəlişdən sonra təsdiqin ləğvi, server tərəfli yoxlama, Excel/CSV (formula inyeksiyası daxil), Duplicate Guard, istifadəçi/sessiya izolyasiyası, giriş limiti. Testlər müvəqqəti verilənlər bazası istifadə edir və `data/` qovluğuna toxunmur.

İxtiyari brauzer testi (Chrome + `pip install playwright` lazımdır, standart iş üçün tələb olunmur). 76 yoxlama: bütün səhifələr, naviqasiya, yığılan menyu, bildirişlər, filtrlər, sıralama, CSV ixracları, klaviatura, açıq/tünd mövzu, 1920 / 1440 / 1366 / 1024 / 768 / 390 px ekranlar, PDF yükləmə, yoxlama, Duplicate Guard, təsdiq və hər iki ixrac:

```powershell
py -3.12 tests\ui_e2e_browser.py
```

## Layihə faylları

- `app.py` — lokal HTTP server, hesablar, sənəd sessiyaları, `/extract`, `/check`, `/approve`, `/export`, `/history`.
- `engine.py` — PDF mətni, sütun xəritələnməsi, yekun hissəsinin tanınması, `Decimal` tutuşdurma və statuslar.
- `records.py` — iş sahəsinə bağlı yoxlama jurnalı və Duplicate Guard.
- `exporter.py` — CSV və Excel (`ERP`, `Yoxlama`, `Sətir yoxlaması`).
- `groq_mode.py` — ixtiyari Groq çıxarışı.
- `web/` — landing, giriş/qeydiyyat (`style.css`) və iş sahəsi (`app.css` dizayn sistemi, `app.js`); `web/fonts/` — Inter şrifti.
- `samples/` — dörd demo PDF; `tests/` — testlər və sınaq PDF-ləri; `neticeler/` — nümunə ixrac faylları.

## Məlum məhdudiyyətlər

- Yalnız mətn seçilə bilən PDF; skan üçün əvvəlcə OCR lazımdır. Maksimum 6 MB, 20 səhifə, 250 sətir, bir PDF-də bir faktura.
- Sətir səviyyəsində ƏDV sütunları olan cədvəllər (`Məbləğ | ƏDV | Cəmi`) tanınır, amma əlavə sütun kimi işarələnir və NEEDS_REVIEW verir; sətir-sətir ƏDV tutuşdurması yoxdur.
- Hüceyrədə çox uzun ad növbəti sütuna “daşıb” boşluqsuz yapışarsa (`…edilmiş,dəst`), sahə uydurulmur — “Oxunmadı” kimi göstərilir və əl ilə doldurulmalıdır.
- Bükülmüş məhsul adının ikinci sətri yalnız kiçik hərflə və ya `(`, `-` kimi işarə ilə başlayırsa, yaxud əvvəlki ad vergüllə bitirsə avtomatik birləşdirilir; əks halda sətir yoxlamaya göndərilir.
- Çoxvalyutalı faktura, mənfi qaytarma sətirləri, avans/ilkin ödəniş məntiqi avtomatik yozulmur (operator təsnif edir).
- Duplicate Guard yalnız bu kompüterdəki iş sahəsinin jurnalına baxır; şirkətlər arası mərkəzi baza yoxdur.
- Server lokaldır (`127.0.0.1`), istehsal mühitində internetə açıq yerləşdirmə üçün nəzərdə tutulmayıb. CSV vergüllə ayrılır, UTF-8 BOM ilə.
- `teqdimat/` qovluğundakı slaydlar və video əvvəlki versiyanı göstərir; yeni ekran görüntüləri `teqdimat/ekranlar/` qovluğundadır.
- İnterfeys yalnız Azərbaycan dilindədir (əvvəlki versiyada da başqa dil yox idi).
- Hesabat və icmal qrafikləri jurnaldakı sənədlərə (son 200) əsaslanır; çoxvalyutalı məbləğlər valyutaya görə ayrıca göstərilir, çevrilmir.
- Landing və giriş səhifələri yeni dizayn sisteminə keçirilməyib.
- Riyazi uyğunluq malın təhvil verildiyini və ya əməliyyatın hüquqi doğruluğunu təsdiqləmir.
