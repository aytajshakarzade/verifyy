# Ödəniş sisteminin qurulması

## Prinsiplər

- Plan **yalnız** server tərəfindən təsdiqlənmiş, imzası yoxlanılmış webhook hadisəsi ilə aktivləşir. Brauzerin Stripe-dan qayıtması planı dəyişmir.
- Real provayder məlumatları yoxdursa, provayder «qoşulmayıb» kimi göstərilir və heç bir checkout yaradılmır.
- Açarlar yalnız `.env`-də; secret key frontend-ə çıxmır. Test və live rejimi ayrıdır (`STRIPE_MODE`), açarın prefiksi rejimə uyğun olmalıdır, live hadisə test rejimində (və əksinə) qəbul edilmir.
- Qiymətlər kodda yoxdur: göstərilən qiymətlər `PLAN_PRICE_*`, ödəniş edilən qiymətlər Stripe Price obyektlərindən gəlir.

## Əvvəlcə: Stripe sizin ölkənizdə işləyirmi?

Stripe merchant hesabı yalnız Stripe-ın dəstəklədiyi ölkələrdə qeydiyyatlı şirkətlərə açılır. Rəsmi siyahını yoxlayın: <https://stripe.com/global>. Bu iş zamanı veb axtarış əlçatan olmadığı üçün siyahı yenidən yoxlanılmayıb; mənim məlumatıma görə (2026-cı ilin ortası) **Azərbaycan bu siyahıda deyil**. Bu halda variantlar:

1. Stripe-ın dəstəklədiyi ölkədə qeydiyyatlı hüquqi şəxs vasitəsilə işləmək (hüquqi və vergi məsləhəti tələb edir);
2. Yerli bank/ödəniş şlüzü (Azərbaycanda kart ödənişi qəbul edən banklar və ödəniş provayderləri) üçün adapter yazmaq — aşağıya baxın.

## Stripe qurulması

1. Stripe Dashboard → **Products**: «Go» və «Pro» məhsulları, hər biri üçün aylıq və illik **recurring Price** yaradın.
2. `.env`:
   ```env
   BILLING_PROVIDER=stripe
   STRIPE_MODE=test
   STRIPE_SECRET_KEY=sk_test_...
   STRIPE_WEBHOOK_SECRET=whsec_...
   STRIPE_PRICE_GO_MONTHLY=price_...
   STRIPE_PRICE_GO_YEARLY=price_...
   STRIPE_PRICE_PRO_MONTHLY=price_...
   STRIPE_PRICE_PRO_YEARLY=price_...
   PLAN_PRICE_CURRENCY=USD
   PLAN_PRICE_GO_MONTHLY=...     # göstəriləcək qiymət, Stripe Price ilə eyni olmalıdır
   ```
3. **Webhook**: Developers → Webhooks → endpoint `https://SIZIN-DOMEN/api/billing/webhook`. Hadisələr:
   `checkout.session.completed`, `customer.subscription.created`, `customer.subscription.updated`, `customer.subscription.deleted`, `invoice.paid`, `invoice.payment_failed`.
   Lokal test: `stripe listen --forward-to localhost:8000/api/billing/webhook` (CLI verdiyi `whsec_...` dəyərini `.env`-ə yazın).
4. **Customer Portal**: Settings → Billing → Customer portal — plan dəyişmə və ləğvi aktivləşdirin, məhsulları əlavə edin.

## Axın

| Əməliyyat | Endpoint | Nə olur |
|---|---|---|
| Plan seç | `POST /api/billing/checkout` | Stripe Checkout Session (subscription), `client_reference_id = workspace_id` |
| Ödənişdən sonra | webhook `checkout.session.completed` | müştəri/abunə id-ləri iş sahəsinə bağlanır |
| Aktivləşmə | webhook `customer.subscription.created/updated` (`active`/`trialing`) | Price ID → plan; `workspaces.plan` yenilənir, audit + bildiriş |
| Plan dəyiş | `POST /api/billing/change` | Stripe abunəsinin elementi dəyişdirilir (proration); plan webhook ilə yenilənir |
| Ləğv | `POST /api/billing/cancel` | `cancel_at_period_end=true`; dövr sonunda `deleted` → Free |
| Uğursuz ödəniş | webhook `invoice.payment_failed` | `past_due`, ödəniş tarixçəsi, bildiriş; giriş Stripe retry müddətində saxlanılır |
| Kart/faktura | `POST /api/billing/portal` | Stripe Customer Portal |

Webhook imzası (`Stripe-Signature`, HMAC-SHA256, 5 dəqiqəlik tolerans) yoxlanılır; hadisələr `webhook_events` cədvəli ilə idempotentdir.

## Başqa provayder adapteri

`faktura_saas/services/billing.py` → `PaymentProvider` interfeysi: `checkout`, `portal`, `change_plan`, `cancel`, `parse_webhook`. Yeni provayder üçün:

1. Bu metodları həmin provayderin rəsmi API-si ilə həyata keçirin (imza/hash yoxlaması məcburi);
2. hadisələri `handle_event`-ə oxşar funksiya ilə `Subscription`/`PaymentRecord`-a köçürün;
3. `provider()` funksiyasında `BILLING_PROVIDER` dəyərinə görə qaytarın.

Plan limitləri (`config/plans.json`) provayderdən asılı deyil və backend-də yoxlanılır.
