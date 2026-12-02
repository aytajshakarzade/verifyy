# Demo check results

As-of date: 2026-12-01 · jurisdiction: XX-TEST (synthetic rules) · OCR: tesseract ['rus', 'eng']

## correct: `syn-001-correct.pdf`

- Extraction: PDF mətn qatından oxundu, 1 page(s), 3 line items, fields present 34, missing 0, unreadable 0, needs confirmation 0
- Result: **NO_ISSUES_FOUND** (Problem tapılmadı), fact-check COMPLETED, PO used: PO-7781
- Exports: `correct.xlsx`, `correct.csv`


## faulty: `syn-010-multiple.pdf`

- Extraction: PDF mətn qatından oxundu, 1 page(s), 4 line items, fields present 43, missing 0, unreadable 0, needs confirmation 0
- Result: **ISSUES_FOUND** (Problemlər tapıldı), fact-check COMPLETED, PO used: PO-7781
- Exports: `faulty.xlsx`, `faulty.csv`

  - [Yüksək] Sətir məbləği miqdar × qiymətə bərabər deyil — Sənəddə: 465,00 · Hesablanmış: 455,00 · Fərq: 10,00
  - [Yüksək] ƏDV dərəcəsi konfiqurasiya edilmiş qaydalarda yoxdur
  - [Yüksək] Qiymət sifarişdəkindən yüksəkdir
  - [Yüksək] Məhsul sifarişdə yoxdur
  - [Yüksək] Təchizatçının bank hesabı dəyişib
  - [Orta] Ödəniş tarixi hesab-faktura tarixindən əvvəldir

## scanned-ocr: `syn-011-scanned-wrong-vat.pdf`

- Extraction: Skan edilmiş sənəd — OCR ilə oxundu, 1 page(s), 3 line items, fields present 27, missing 0, unreadable 0, needs confirmation 6
- Result: **ISSUES_FOUND** (Problemlər tapıldı), fact-check COMPLETED, PO used: none
- Exports: `scanned-ocr.xlsx`, `scanned-ocr.csv`

  - [Yüksək] Vacib məlumat etibarlı oxunmadı: Təchizatçının VÖEN-i
  - [Yüksək] ƏDV məbləği baza × dərəcəyə bərabər deyil — Sənəddə: 103,32 · Hesablanmış: 114,80 · Fərq: -11,48
  - [Orta] Vacib məlumat etibarlı oxunmadı: Tarix

