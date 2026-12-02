# Quraşdırma (lokal)

## 1. Tələblər

- Python 3.10 və ya yeni (3.12 tövsiyə olunur)
- (İstəyə bağlı) Tesseract OCR + `aze`, `rus`, `eng` dil paketləri — skan edilmiş PDF-lər üçün
- (İstəyə bağlı) PostgreSQL 14+ — çoxistifadəçili/production rejim üçün

## 2. Windows

`BASLAT.bat` faylını işə salın. Skript:

1. `.venv` virtual mühitini yaradır,
2. `requirements.txt` paketlərini quraşdırır,
3. `run.py` vasitəsilə miqrasiyaları tətbiq edir və tətbiqi `http://127.0.0.1:8000` ünvanında açır.

## 3. Linux / macOS

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # lazım olan dəyərləri doldurun
python run.py               # və ya: uvicorn faktura_saas.main:create_app --factory --port 8000
```

## 4. Konfiqurasiya (.env)

Bütün parametrlər `.env.example`-də izah olunub. Ən vacibləri:

| Dəyişən | Nə üçün |
|---|---|
| `FV_SECRET_KEY` | Production-da məcburi. Lokal rejimdə avtomatik yaradılır (`data/.dev_secret`) |
| `DATABASE_URL` | Boşdursa `data/faktura.sqlite3`. Production: `postgresql+psycopg://...` |
| `SMTP_*` | E-poçt təsdiqi, şifrə bərpası, dəvətlər |
| `GROQ_API_KEY`, `GROQ_MODEL` | AI chatbot (yalnız backend-də saxlanılır) |
| `BILLING_PROVIDER`, `STRIPE_*` | Ödəniş (bax BILLING-SETUP.md) |
| `PLAN_PRICE_*` | Planların göstərilən qiymətləri (təyin edilməyibsə «Qiymət təyin edilməyib» yazılır) |

### SMTP olmadan e-poçt təsdiqi

Lokal rejimdə SMTP qurulmayıbsa, məktublar `data/outbox/*.eml` faylları kimi saxlanılır və UI «məktub göndərilmədi» deyir. Administrator keçidi həmin fayldan açaraq hesabı təsdiqləyə bilər. Production rejimində outbox istifadə olunmur — SMTP məcburidir.

## 5. API açarları — siyahı

| Açar | Harada alınır | Məcburi? |
|---|---|---|
| `FV_SECRET_KEY` | özünüz yaradırsınız (`python -c "import secrets;print(secrets.token_urlsafe(48))"`) | production-da bəli |
| `SMTP_HOST/USER/PASSWORD` | e-poçt provayderiniz (Postmark, SES, Mailgun, korporativ SMTP) | e-poçt təsdiqi üçün bəli |
| `GROQ_API_KEY` | console.groq.com | yalnız chatbot üçün |
| `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_*` | Stripe Dashboard (test/live ayrı) | yalnız ödəniş üçün |
| ERP API credentials | ERP administratoru; `.env`-də istənilən adla saxlanılır, konfiqurasiyada yalnız **adı** göstərilir | yalnız gələcək birbaşa inteqrasiya üçün |

Kod heç bir açarı özü yaratmır və saxta açarla «hazır» görünmür.

## 6. Vergi qaydaları

Sistem vergi dərəcəsi uydurmur. «Şirkət məlumatları → Vergi kodları» bölməsində (və ya Excel ilə) hər kod üçün dərəcəni, hüquqi mənbəni, versiyanı və qüvvəyə minmə tarixini daxil edin. Mənbəsi olmayan qayda fakturada «qanuni standart kimi təsdiqlənməyib» qeydi ilə istifadə olunur.

## 7. Testləri işə salmaq

```bash
pip install playwright && python -m playwright install chromium   # brauzer testləri üçün (istəyə bağlı)
python -m pytest tests_saas -q
```
