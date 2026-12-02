# AI agentləri

Agentlər iş axınının məsuliyyət bölmələridir. Maliyyə qərarlarını (hesablama, uyğunsuzluq, vergi) **dil modeli vermir** — `agent/faktura_core` deterministik Python kodu verir. Hər agentin işi `agent_events` cədvəlinə `started → completed / failed / skipped` hadisəsi, müddət (ms) və strukturlaşdırılmış JSON nəticə ilə yazılır. AI Agent Mərkəzindəki statuslar yalnız bu hadisələrdən hesablanır:

| Status | Şərt |
|---|---|
| İşləyir | son hadisə `started`, 10 dəqiqədən yenidir |
| Hazır | son hadisə uğurlu |
| Son işdə xəta | son hadisə `failed` |
| Hələ işləməyib | hadisə yoxdur |
| Quraşdırılmayıb | (OCR) serverdə OCR mühərriki tapılmadı |

## Agentlər

| Agent | Axın | Nə edir | Kod |
|---|---|---|---|
| Orchestrator | hər ikisi | Ardıcıllıq, nəticələrin ötürülməsi, xəta izolyasiyası | `invoice_service.validate_created`, `verify_worker.Worker.process` |
| Document Reader | yoxla | PDF mətn qatı, səhifələr | `faktura_core.extraction.read_pdf` |
| OCR Agent | yoxla (Go/Pro) | Skan səhifələr (Tesseract aze/rus/eng) | `faktura_core.extraction.ocr` |
| Data Extraction | yoxla, yarat | Rekvizit/sətir/yekun çıxarılması; Excel sətirlərinin gətirilməsi | `InvoiceParser`, `/api/create/map` |
| Data Mapping | yarat | Sütun tanıma (az/en/ru sinonimlər), məhsul/müştəri bazası ilə uyğunlaşdırma | `services/sheets.py`, `invoice_engine.match_products` |
| Financial Validator | hər ikisi | Miqdar × qiymət, endirim, sətir/yekun, yuvarlaqlaşdırma; yaradılan faktura faktura_core ilə **müstəqil** yenidən yoxlanılır | `invoice_engine.compute`, `faktura_core.validator` |
| Tax Validator | hər ikisi | Yalnız şirkətin mənbəli TaxCode qaydaları; qüvvə tarixi; mənbəsiz qayda «qanuni standart deyil» | `invoice_engine` |
| Duplicate Guard | hər ikisi | Eyni nömrə (yarat), eyni fayl SHA-256 və faktura_core tarixçə yoxlaması (yoxla) | `verify_worker.exact_duplicates`, `faktura_core.risk` |
| Risk Analyzer | yoxla | Bank hesabı/ad dəyişikliyi; qeyri-adi məbləğ (Pro) | `faktura_core.risk` |
| PO Comparator | yoxla (Go/Pro) | Faktura ↔ PO miqdar/qiymət | `faktura_core.comparator` |
| Invoice Generator | yarat | Önizləmə və PDF (3 şablon, loqo, QARALAMA su nişanı) | `services/pdf_render.py` |
| ERP Mapping | yarat, ixrac | SAP/1C/Custom sahə xəritəsi və məcburi sahələr | `invoice_service.target_status`, `exporters` |
| Export Validator | ixrac | Aktiv təsdiq + hash uyğunluğu; XML üçün XSD | `invoice_service.run_export` |
| Report Generator | yoxla | İnsan üçün Azərbaycan dilində nəticə görünüşü | `faktura_core.presenter.build_view` |

## Agentlər arası məlumat

- Yaratma: `doc` (normallaşdırılmış JSON) → `computed` (sətirlər, yekunlar, ƏDV bölgüsü) → `validation` (findings, questions, core_check) → `targets` statusu. Hamısı `InvoiceVersion.data`-da saxlanılır.
- Yoxlama: `core_invoice` (invoice.schema.json) → `result` (verification-result.schema.json) → `view`. Sxemlər `agent/schemas/`.

## Groq chatbot

- `services/chat.py`. Model `GROQ_MODEL` (default `openai/gpt-oss-120b`), açar yalnız serverdə.
- Alətlər (yalnız oxuma, yalnız cari iş sahəsi): `get_workspace_stats`, `list_invoices`, `get_invoice_details`, `get_plan_usage`, `get_excel_format_guide`, `get_erp_requirements`.
- **Təsdiq/ixrac/silmə aləti yoxdur.** Sistem təlimatı modelin özünün hesablamasını və vergi dərəcəsi uydurmasını qadağan edir; rəqəmlər alət nəticəsindən götürülür.
- İlk istifadədən əvvəl istifadəçidən Groq-a məlumat ötürülməsinə açıq razılıq alınır; mətn UI-də göstərilir.
- Mesaj limitləri plan üzrə backend-də sayılır.
