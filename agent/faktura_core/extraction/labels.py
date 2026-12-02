"""Multilingual label dictionaries (Azerbaijani, English, Russian).

Patterns are regular expressions on FOLDED text (lowercase, diacritics
removed, 'ə' kept; see normalize.fold). E.g. 'VÖEN' -> 'voen',
'Ödəniş tarixi' -> 'odəniş tarixi' -> written here as 'odənis tarixi'.
Longer, more specific labels win over shorter ones at overlapping positions.
"""
from __future__ import annotations

# field -> list of regex patterns (folded text)
HEADER_LABELS: dict[str, list[str]] = {
    "invoice_number": [
        r"invoice\s*(?:no\.?(?![\w])|number|num\.?|#)", r"inv\.?\s*no\.?(?![\w])",
        r"hesab[- ]?faktura(?:nın)?\s*(?:№|no\.?(?![\w])|nomrəsi)", r"faktura\s*(?:№|no\.?(?![\w])|nomrəsi)", r"e-?qaimə\s*(?:№|no\.?(?![\w])|nomrəsi)",
        r"qaimə\s*(?:№|no\.?(?![\w])|nomrəsi)", r"hesab\s*№",
        r"sənəd(?:in)?\s*(?:№|no\.?(?![\w])|nömrəsi|nomrəsi)",
        r"сч[еe]т[- ]?фактура\s*№", r"сч[еe]т\s*№", r"номер\s*сч[еe]та", r"инвойс\s*№",
    ],
    "invoice_date": [
        r"invoice\s*date", r"date\s*of\s*issue", r"issue\s*date", r"(?<![\w])date",
        r"hesab[- ]?faktura(?:nın)?\s*tarixi", r"(?<![\w])tarix(?:i)?",
        r"дата\s*сч[еe]та", r"дата\s*выписки", r"(?<![\w])дата",
    ],
    "due_date": [
        r"due\s*date", r"payment\s*due(?:\s*date)?", r"pay\s*by",
        r"odənis\s*tarixi", r"odəmə\s*tarixi", r"son\s*odəmə\s*tarixi", r"odənis\s*muddəti",
        r"срок\s*оплаты", r"оплатить\s*до",
    ],
    "delivery_date": [r"delivery\s*date", r"təhvil\s*tarixi", r"catdırılma\s*tarixi", r"дата\s*поставки", r"дата\s*отгрузки"],
    "currency": [r"currency", r"valyuta", r"валюта"],
    "supplier_name": [
        r"supplier(?:\s*name)?", r"seller", r"vendor",
        r"təchizatcı(?:nın\s*adı)?", r"satıcı", r"icracı",
        r"поставщик", r"продавец", r"исполнитель",
    ],
    "buyer_name": [
        r"buyer(?:\s*name)?", r"customer", r"bill\s*to", r"client",
        r"alıcı(?:nın\s*adı)?", r"sifarisci", r"mustəri",
        r"покупатель", r"заказчик", r"плательщик",
    ],
    "buyer_tax_id": [
        r"buyer\s*(?:tax\s*id|tin|vat\s*no\.?(?![\w]))", r"customer\s*(?:tax\s*id|tin)",
        r"alıcı(?:nın)?\s*voen(?:-?i)?", r"инн\s*покупателя", r"инн\s*заказчика",
    ],
    "supplier_tax_id": [
        r"supplier\s*(?:tax\s*id|tin|vat\s*no\.?(?![\w]))", r"təchizatcı(?:nın)?\s*voen(?:-?i)?", r"satıcı(?:nın)?\s*voen(?:-?i)?",
        r"инн\s*поставщика", r"инн\s*продавца",
    ],
    # bare tax-id labels: assigned to the party block they appear in
    "_tax_id": [r"(?<![\w])voen", r"tax\s*id", r"(?<![\w])tin(?![\w])", r"vat\s*(?:reg\.?\s*)?no\.?(?![\w])", r"(?<![\w])инн"],
    "supplier_bank_account": [
        r"bank\s*account", r"iban", r"account\s*no\.?(?![\w])", r"h/h", r"hesablasma\s*hesabı", r"bank\s*hesabı",
        r"р/с", r"расч[еe]тный\s*сч[еe]т",
    ],
    "po_reference": [
        r"po\s*(?:ref\.?|reference|number|no\.?(?![\w])|#)", r"purchase\s*order(?:\s*no\.?(?![\w]))?", r"order\s*(?:no\.?(?![\w])|ref\.?)",
        r"sifaris\s*(?:№|no\.?(?![\w])|nomrəsi)", r"alıs\s*sifarisi",
        r"заказ\s*№", r"номер\s*заказа", r"договор\s*№",
    ],
}

TOTAL_LABELS: dict[str, list[str]] = {
    "subtotal": [
        r"sub[- ]?total", r"total\s*(?:excl\.?|excluding|before)\s*vat", r"net\s*amount\s*before\s*discount",
        r"cəmi\s*\(?ədv[- ]?siz\)?", r"ədv[- ]?siz\s*(?:cəmi|məbləg)", r"ara\s*cəm",
        r"итого\s*без\s*ндс", r"сумма\s*без\s*ндс",
    ],
    "discount_total": [r"(?<![\w])discount(?:\s*total)?", r"(?<![\w])endirim(?:\s*cəmi)?", r"(?<![\w])скидка"],
    "net_total": [r"net\s*total", r"total\s*net", r"xalis\s*məbləg", r"endirimdən\s*sonra", r"итого\s*нетто", r"итого\s*со\s*скидкой"],
    "vat_total": [
        r"vat\s*total", r"total\s*vat", r"vat\s*amount", r"ədv\s*cəmi", r"cəmi\s*ədv", r"ədv\s*məbləgi",
        r"(?<![\w])ədv\s*\(\s*\d+(?:[.,]\d+)?\s*%\s*\)",
        r"сумма\s*ндс", r"итого\s*ндс", r"ндс\s*итого", r"всего\s*ндс",
    ],
    "grand_total": [
        r"total\s*due", r"grand\s*total", r"amount\s*due", r"total\s*payable", r"total\s*incl\.?\s*vat", r"total\s*amount",
        r"yekun\s*məbləg", r"(?<![\w])yekun(?![\w])", r"odəniləcək\s*məbləg", r"umumi\s*məbləg", r"cəmi\s*odənilməli", r"ədv\s*daxil\s*cəmi",
        r"всего\s*к\s*оплате", r"итого\s*к\s*оплате", r"итого\s*с\s*ндс",
    ],
}

VAT_WORDS = r"(?:vat|ədv|ндс|kdv)"

# Table columns: column key -> patterns (folded). Order of appearance in the header row defines the columns.
COLUMN_LABELS: dict[str, list[str]] = {
    "line_no": [r"(?<![\w])#", r"(?<![\w])№", r"(?<![\w])no\.?(?![\w])(?![\w])", r"s/s", r"п/п"],
    "item_code": [r"item\s*code", r"(?<![\w])code", r"(?<![\w])sku", r"article", r"(?<![\w])kod(?:u)?", r"артикул", r"(?<![\w])код"],
    "description": [r"description", r"item(?!\s*code)", r"product", r"goods", r"service",
                    r"məhsul(?:un)?\s*(?:adı)?", r"malın\s*adı", r"adı", r"təsvir", r"xidmət",
                    r"наименование", r"товар", r"описание"],
    "quantity": [r"(?<![\w])qty", r"quantity", r"miqdar(?:ı)?", r"(?<![\w])say(?![\w])", r"кол-?во", r"количество"],
    "unit": [r"(?<![\w])unit(?!\s*price)", r"(?<![\w])uom", r"vahid(?!\s*qiyməti)", r"olcu\s*vahidi", r"ед\.?\s*изм\.?", r"(?<![\w])ед\.?(?![\w])"],
    "unit_price": [r"unit\s*price", r"(?<![\w])price", r"(?<![\w])rate(?!\s*%)", r"vahid(?:in)?\s*qiyməti", r"qiymət", r"цена"],
    "discount_amount": [r"discount", r"endirim", r"скидка"],
    "vat_rate": [r"vat\s*%", r"vat\s*rate", r"(?<![\w])vat(?!\s*amount)", r"ədv\s*%", r"ədv\s*dərəcəsi", r"(?<![\w])ədv(?!\s*məbləgi)",
                 r"ставка\s*ндс", r"ндс\s*%", r"(?<![\w])ндс"],
    "line_vat": [r"vat\s*amount", r"ədv\s*məbləgi", r"сумма\s*ндс"],
    "line_net": [r"(?<![\w])net(?:\s*amount)?", r"(?<![\w])amount", r"line\s*total", r"(?<![\w])total",
                 r"məbləg", r"cəmi", r"сумма", r"стоимость"],
}

# which table columns are numeric
NUMERIC_COLUMNS = {"quantity", "unit_price", "discount_amount", "vat_rate", "line_vat", "line_net"}
REQUIRED_COLUMNS = {"description", "quantity", "line_net"}

# party block markers -> which party a bare tax-id label belongs to
PARTY_OF_FIELD = {"supplier_name": "supplier", "buyer_name": "buyer"}
