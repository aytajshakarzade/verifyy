"""Safe reading of Excel/CSV uploads, column recognition and value normalization."""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
import zipfile
from decimal import Decimal, InvalidOperation

from faktura_core.extraction.normalize import fold, normalize_amount, normalize_date, normalize_rate

MAX_ROWS = 5000
MAX_COLS = 60
MAX_UNZIPPED = 120 * 1024 * 1024


class SheetError(ValueError):
    pass


def neutralize(v):
    """Neutralize spreadsheet formula injection (=, +, -, @, tab, CR) in text written to CSV/XLSX."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        # keep plain negative numbers usable
        if re.fullmatch(r"-\d+([.,]\d+)?", v):
            return v
        return "'" + v
    return v


def _cell_text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, float):
        # openpyxl hands numbers over as floats: use the shortest repr, then Decimal (no binary noise)
        d = Decimal(repr(v))
        s = format(d.normalize(), "f") if d == d.to_integral() else format(d, "f")
        return s
    if isinstance(v, int):
        return str(v)
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    return re.sub(r"\s+", " ", str(v)).strip()


def _check_zip(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            total = sum(i.file_size for i in z.infolist())
            if total > MAX_UNZIPPED or len(z.infolist()) > 5000:
                raise SheetError("Excel faylı çox böyükdür və ya zədələnib.")
            names = set(z.namelist())
            if "[Content_Types].xml" not in names:
                raise SheetError("Fayl Excel (.xlsx) formatında deyil.")
            if any(n.lower().endswith("vbaproject.bin") for n in names):
                raise SheetError("Makro olan Excel faylları qəbul edilmir (.xlsm). Faylı .xlsx kimi saxlayın.")
    except zipfile.BadZipFile as exc:
        raise SheetError("Fayl Excel (.xlsx) formatında deyil və ya zədələnib.") from exc


def read_table(data: bytes, filename: str) -> tuple[list[str], list[list[str]], list[str]]:
    """Return (headers, rows, warnings). Values are text; numbers are rendered without float noise."""
    name = (filename or "").lower()
    warnings: list[str] = []
    if name.endswith((".xlsx", ".xltx")) or data[:2] == b"PK":
        _check_zip(data)
        from openpyxl import load_workbook
        try:
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as exc:  # noqa: BLE001
            raise SheetError("Excel faylı oxuna bilmədi.") from exc
        ws = wb.worksheets[0]
        raw_rows = []
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i > MAX_ROWS + 20:
                warnings.append(f"Yalnız ilk {MAX_ROWS} sətir oxundu.")
                break
            raw_rows.append([_cell_text(v) for v in row[:MAX_COLS]])
        wb.close()
        if len(wb.worksheets) > 1:
            warnings.append("Faylda bir neçə vərəq var; yalnız birinci vərəq oxundu.")
    elif name.endswith((".csv", ".txt", ".tsv")):
        text = None
        for enc in ("utf-8-sig", "cp1251", "cp1254", "latin-1"):
            try:
                text = data.decode(enc)
                if enc != "utf-8-sig":
                    warnings.append(f"Fayl {enc} kodlaşdırması ilə oxundu; simvolları yoxlayın.")
                break
            except UnicodeDecodeError:
                continue
        if text is None or "\x00" in text[:4096]:
            raise SheetError("CSV faylı oxuna bilmədi.")
        sample = text[:20000]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=";,\t|")
            delim = dialect.delimiter
        except csv.Error:
            delim = ";" if sample.count(";") > sample.count(",") else ","
        raw_rows = []
        for i, row in enumerate(csv.reader(io.StringIO(text), delimiter=delim)):
            if i > MAX_ROWS + 20:
                warnings.append(f"Yalnız ilk {MAX_ROWS} sətir oxundu.")
                break
            raw_rows.append([_cell_text(v) for v in row[:MAX_COLS]])
    else:
        raise SheetError("Yalnız .xlsx və .csv faylları qəbul edilir.")

    raw_rows = [r for r in raw_rows if any(c for c in r)]
    if not raw_rows:
        raise SheetError("Faylda məlumat tapılmadı.")
    # header = first row (within the first 15) that has >=2 text cells and is followed by data
    header_idx = 0
    for i, r in enumerate(raw_rows[:15]):
        texts = [c for c in r if c and not re.fullmatch(r"[-\d.,\s%]+", c)]
        if len(texts) >= 2:
            header_idx = i
            break
    headers = raw_rows[header_idx]
    width = max(len(r) for r in raw_rows[header_idx:])
    headers = [(h or f"Sütun {i + 1}") for i, h in enumerate(headers + [""] * (width - len(headers)))]
    seen: dict[str, int] = {}
    uniq = []
    for h in headers:
        seen[h] = seen.get(h, 0) + 1
        uniq.append(h if seen[h] == 1 else f"{h} ({seen[h]})")
    rows = [r + [""] * (width - len(r)) for r in raw_rows[header_idx + 1:]][:MAX_ROWS]
    if header_idx:
        warnings.append(f"Başlıq sətri {header_idx + 1}-ci sətirdə tapıldı; yuxarıdakı sətirlər nəzərə alınmadı.")
    return uniq, rows, warnings


# --------------------------------------------------------------------------- column recognition
SYNONYMS: dict[str, list[str]] = {
    # invoice lines
    "name": ["mehsul adi", "mehsul", "mal", "malin adi", "ad", "adi", "name", "product", "product name", "item",
             "description", "tesvir", "naimenovanie", "наименование", "товар", "xidmet", "mal/xidmet"],
    "code": ["mehsul kodu", "kod", "code", "sku", "artikul", "артикул", "код", "item code", "product code", "barkod"],
    "quantity": ["miqdar", "say", "quantity", "qty", "kolichestvo", "количество", "kol-vo", "кол-во", "eded"],
    "unit": ["vahid", "olcu vahidi", "unit", "uom", "ед", "ед. изм", "единица", "olcu"],
    "unit_price": ["vahid qiymeti", "qiymet", "price", "unit price", "цена", "qiymeti", "vahidin qiymeti"],
    "discount": ["endirim", "discount", "скидка", "endirim mebleg", "discount amount"],
    "discount_percent": ["endirim %", "endirim faizi", "discount %", "discount percent", "скидка %"],
    "tax_code": ["vergi kodu", "tax code", "edv kodu", "vat code", "налоговый код", "vergi"],
    "amount": ["mebleg", "amount", "sum", "total", "cem", "сумма", "line total", "setir meblegi", "yekun"],
    "partner": ["terefdas", "alici", "musteri", "partner", "customer", "buyer", "клиент", "покупатель", "kontragent"],
    "invoice_date": ["faktura tarixi", "tarix", "date", "invoice date", "дата"],
    # master data
    "tax_id": ["voen", "vöen", "tax id", "inn", "инн", "vergi id", "vat number", "tin"],
    "address": ["unvan", "address", "адрес"],
    "email": ["e-poct", "email", "e-mail", "epoct", "почта"],
    "phone": ["telefon", "phone", "tel", "телефон"],
    "bank_account": ["hesab", "iban", "bank hesabi", "hesab nomresi", "account", "р/с", "счет"],
    "bank_name": ["bank", "bankin adi", "bank name", "банк"],
    "swift": ["swift", "bic", "swift kodu"],
    "currency": ["valyuta", "currency", "валюта"],
    "rate": ["derece", "faiz", "rate", "ставка", "vergi derecesi"],
    "description": ["izah", "tesvir", "description", "описание"],
    "source": ["menbe", "source", "qanun", "huquqi menbe", "legal source", "источник"],
    "source_version": ["versiya", "version", "redaksiya", "редакция"],
    "effective_from": ["qüvveye minme tarixi", "quvveye minme", "effective from", "baslama tarixi", "valid from"],
    "effective_to": ["bitme tarixi", "effective to", "valid to"],
    "internal_code": ["daxili kod", "internal code", "kod"],
    "erp_code": ["erp kodu", "erp code", "sap code", "1c code", "kod 1c"],
    "erp_system": ["sistem", "erp", "system"],
    "entity": ["nov", "entity", "type", "tip"],
}

PARTY_NAMES = ["sirket adi", "sirket", "company", "company name", "ad", "adi", "name", "наименование", "организация"]
KIND_SYNONYMS: dict[str, dict[str, list[str]]] = {
    "customers": {"name": ["musteri adi", "musteri", "alici", "alici adi", "customer", "customer name", "клиент", "покупатель"] + PARTY_NAMES},
    "suppliers": {"name": ["techizatci adi", "techizatci", "satici", "supplier", "vendor", "поставщик"] + PARTY_NAMES},
    "products": {"unit_price": ["qiymet", "vahid qiymeti", "price", "unit price", "цена", "satis qiymeti"]},
    "units": {"code": ["vahid", "vahid kodu", "kod", "code", "unit"]},
    "ledger_accounts": {"code": ["hesab", "hesab kodu", "account", "kod", "code", "счет"], "name": ["ad", "adi", "name", "hesabin adi"]},
}

KIND_FIELDS: dict[str, list[tuple[str, str, bool]]] = {
    # (field, label, required)
    "invoice_lines": [("name", "Məhsul adı", True), ("code", "Məhsul kodu", False), ("quantity", "Miqdar", True),
                      ("unit", "Vahid", False), ("unit_price", "Vahid qiyməti", True), ("discount", "Endirim (məbləğ)", False),
                      ("discount_percent", "Endirim (%)", False), ("tax_code", "Vergi kodu", False),
                      ("amount", "Məbləğ (fayldakı)", False), ("partner", "Tərəfdaş", False),
                      ("invoice_date", "Faktura tarixi", False)],
    "customers": [("name", "Ad", True), ("code", "Kod", False), ("tax_id", "VÖEN", False), ("address", "Ünvan", False),
                  ("email", "E-poçt", False), ("phone", "Telefon", False), ("bank_account", "Bank hesabı", False)],
    "suppliers": [("name", "Ad", True), ("code", "Kod", False), ("tax_id", "VÖEN", False), ("address", "Ünvan", False),
                  ("email", "E-poçt", False), ("phone", "Telefon", False), ("bank_account", "Bank hesabı", False)],
    "products": [("name", "Məhsul adı", True), ("code", "Məhsul kodu", False), ("unit", "Vahid", False),
                 ("unit_price", "Qiymət", False), ("tax_code", "Vergi kodu", False), ("currency", "Valyuta", False)],
    "units": [("code", "Vahid kodu", True), ("name", "Ad", False)],
    "tax_codes": [("code", "Vergi kodu", True), ("rate", "Dərəcə", True), ("description", "İzah", False),
                  ("source", "Hüquqi mənbə", False), ("source_version", "Versiya", False),
                  ("effective_from", "Qüvvəyə minmə tarixi", False), ("effective_to", "Bitmə tarixi", False)],
    "bank_accounts": [("bank_account", "IBAN / hesab", True), ("bank_name", "Bank", False), ("swift", "SWIFT", False),
                      ("currency", "Valyuta", False)],
    "ledger_accounts": [("code", "Hesab kodu", True), ("name", "Ad", False)],
    "erp_mappings": [("internal_code", "Daxili kod", True), ("erp_code", "ERP kodu", True),
                     ("erp_system", "ERP sistemi", False), ("entity", "Növ", False)],
}

KIND_LABELS = {"customers": "Müştərilər", "suppliers": "Təchizatçılar", "products": "Məhsullar və kodlar",
               "units": "Vahidlər", "tax_codes": "Vergi kodları", "bank_accounts": "Bank məlumatları",
               "ledger_accounts": "Mühasibat hesabları", "erp_mappings": "ERP mapping", "invoice_lines": "Faktura sətirləri"}


_TRANSLIT = str.maketrans({"ə": "e", "ı": "i", "ğ": "g", "ş": "s", "ç": "c", "ö": "o", "ü": "u", "\u0307": ""})


def _norm_header(h: str) -> str:
    t = fold(h or "").lower().translate(_TRANSLIT)
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9а-яё% ]+", " ", t)).strip()


def suggest_mapping(headers: list[str], kind: str) -> dict[str, str | None]:
    """field -> header. Exact synonym first, then contained synonym; each header used once."""
    fields = KIND_FIELDS[kind]
    normed = {h: _norm_header(h) for h in headers}
    used: set[str] = set()
    out: dict[str, str | None] = {}
    for exact in (True, False):
        for field, _, _ in fields:
            if out.get(field):
                continue
            syns = [_norm_header(s) for s in KIND_SYNONYMS.get(kind, {}).get(field, SYNONYMS.get(field, [field]))]
            for h, n in normed.items():
                if h in used or not n:
                    continue
                hit = (n in syns) if exact else any(s and (s == n or (len(s) > 3 and s in n)) for s in syns)
                if field == "discount" and "%" in n:
                    hit = False
                if field == "discount_percent" and "%" not in n and "faiz" not in n and "percent" not in n:
                    hit = False if not exact else hit
                if hit:
                    out[field] = h
                    used.add(h)
                    break
    return {f: out.get(f) for f, _, _ in fields}


def apply_mapping(headers: list[str], rows: list[list[str]], mapping: dict[str, str | None]) -> list[dict]:
    index = {h: i for i, h in enumerate(headers)}
    out = []
    for r in rows:
        rec = {}
        for field, header in mapping.items():
            if header and header in index:
                rec[field] = (r[index[header]] if index[header] < len(r) else "").strip()
        if any(v for v in rec.values()):
            out.append(rec)
    return out


# --------------------------------------------------------------------------- value parsing
def parse_amount(raw: str) -> tuple[str | None, str | None]:
    """Return (decimal string, problem). Never guesses an ambiguous value."""
    raw = (raw or "").strip()
    if not raw:
        return None, None
    v, status, note = normalize_amount(raw)
    if status == "present" and v is not None:
        try:
            Decimal(v)
        except InvalidOperation:
            return None, f"«{raw}» rəqəm kimi tanınmadı"
        return v, None
    if status == "ambiguous":
        return None, f"«{raw}» birmənalı deyil (min ayırıcı və ya onluq?)"
    return None, f"«{raw}» rəqəm kimi tanınmadı"


def parse_rate(raw: str) -> tuple[str | None, str | None]:
    raw = (raw or "").strip()
    if not raw:
        return None, None
    v, status, _ = normalize_rate(raw)
    if status == "present" and v is not None:
        return v, None
    return None, f"«{raw}» dərəcə kimi tanınmadı"


def parse_date(raw: str) -> tuple[str | None, str | None]:
    raw = (raw or "").strip()
    if not raw:
        return None, None
    v, status, _ = normalize_date(raw)
    if status == "present":
        return v, None
    return None, f"«{raw}» tarix kimi tanınmadı"
