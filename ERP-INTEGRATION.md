# ERP və ixrac

## Standart formatlar (bütün planlar)

| Format | Məzmun |
|---|---|
| PDF | Kommersiya hesab-fakturası: loqo, 3 şablon (Klassik, Korporativ, Minimal), ƏDV bölgüsü, təsdiq məlumatı və sənəd hash-i. **Rəsmi e-qaimə deyil.** |
| Excel | «Faktura» vərəqi + «ERP sətirləri» vərəqi (hər sətirdə bütün sahələr) |
| CSV | UTF-8 BOM, `;`, sabit sütun adları (`faktura_saas/services/exporters.py` → `SOURCE_FIELDS`) |
| XML | FAKTURA VERIFY Invoice XML v1, sxem: `faktura_saas/config/faktura-invoice-v1.xsd`; hər ixrac XSD ilə yoxlanılır |
| Database | Faktura təsdiqlənmiş versiya ilə platformanın reyestrində saxlanılır |

Yoxlanılmış PDF fakturalar üçün Excel/CSV faktura_core-un ERP-ə hazır formatında (`faktura_core.export`) yaradılır.

## SAP və 1C (Pro)

SAP və 1C üçün **universal import formatı yoxdur**: SAP-da IDoc, BAPI, LSMW, S/4HANA Migration Cockpit, OData kimi müxtəlif üsullar, 1C-də isə konfiqurasiyadan asılı mübadilə qaydaları (məs. EnterpriseData versiyaları) mövcuddur. Ona görə platforma heç bir format uydurmur. Konfiqurasiya müştərinin öz sistemindən götürülür:

1. **İxrac mərkəzi → Custom şablonlar**: ERP-nin idxal faylının nümunəsini (başlıq sətri olan .xlsx/.csv) yükləyin. Sistem sütunları tanıyır və mənbə sahələrini təklif edir; hər sütunu platformanın sahəsinə, sabit dəyərə (`const:...`) bağlayın və ya boş saxlayın.
2. **İxrac mərkəzi → ERP konfiqurasiyası**:
   - sistem (SAP/1C), **versiya**, **konfiqurasiya** (məs. şirkət kodu, modul), **rəsmi import spesifikasiyasının adı və versiyası** — məcburi;
   - import üsulu (fayl / API), fayl formatı (CSV, Excel, XML);
   - sütun şablonu və **məcburi sütunlar**.
3. **Kod uyğunluqları**: «Şirkət məlumatları → ERP mapping» — daxili məhsul/müştəri/vergi kodlarını ERP kodlarına bağlayın (`item_erp_code`, `buyer_erp_code`, `tax_erp_code` sahələri).
4. Faktura yaradarkən (3-cü addım) SAP/1C seçildikdə konfiqurasiya seçilir. ERP Mapping agenti məcburi sahələri **təsdiqdən əvvəl** yoxlayır; boş qalan sahə səbəbi ilə göstərilir və ixrac bloklanır.

### Birbaşa göndərmə

Bu versiyada ERP-yə birbaşa göndərmə **aktiv deyil**. İmport üsulu «API» seçildikdə də fayl hazırlanır və «göndərilməyi gözləyir» (`pending_posting`) statusunda qalır — bu, real posting-dən əvvəlki təhlükəsiz gözləmə mərhələsidir. Real inteqrasiya üçün lazımdır:

- ERP-nin rəsmi API-si (SAP OData/BAPI, 1C HTTP-servis/OData) və test sistemi;
- texniki istifadəçi və minimal icazələr;
- credentials `.env`-də (konfiqurasiyada yalnız mühit dəyişəninin **adı** saxlanılır, məs. `SAP_API_TOKEN`);
- `ExportJob(status=pending_posting)` işlərini götürüb göndərən və nəticəni (sənəd nömrəsi/xəta) yazan bir göndərici modul.

## Custom Template

Bütün planlarda olmayan, Pro-ya aid funksiya: istənilən mühasibat proqramının idxal faylı üçün şablon. Önizləmə düyməsi seçilmiş faktura üçün faylın ilk sətirlərini və çatışmayan məcburi sahələri göstərir. CSV üçün ayırıcı və kodlaşdırma (UTF-8 / Windows-1251) seçilə bilər.

## Təhlükəsizlik

- İxrac yalnız aktiv təsdiq olan və hash-i təsdiqlənmiş versiya ilə üst-üstə düşən sənəd üçün mümkündür.
- Bütün mətn xanalarında formula injection (`=`, `+`, `-`, `@`, tab, CR) neytrallaşdırılır.
- Uğursuz və bloklanmış ixraclar tarixçədə qalır və «Yenidən sına» ilə təkrarlana bilər.
