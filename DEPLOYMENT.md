# Production yerləşdirmə

## Arxitektura

```text
İnternet ──HTTPS──▶ Reverse proxy (Caddy / Nginx / bulud LB, TLS)
                        │
                        ▼
                 web: uvicorn faktura_saas.main:create_app  (FV_RUN_WORKER=0)
                        │                    ▲
                        ▼                    │  agent_jobs cədvəli (SKIP LOCKED)
                  PostgreSQL ◀──────── worker: python -m faktura_saas.worker
                        │
                 Şəxsi fayl yaddaşı (/data/storage — orijinal PDF-lər read-only, ixrac faylları, loqolar)
```

## Docker Compose ilə

```bash
cp .env.example .env
# .env: FV_ENV=production, FV_SECRET_KEY, FV_BASE_URL=https://app.sizin-domen.az,
#       FV_COOKIE_SECURE=1, FV_ALLOWED_HOSTS=app.sizin-domen.az, POSTGRES_PASSWORD, SMTP_*
docker compose up -d --build
```

Web konteyneri yalnız `127.0.0.1:8000`-ə açılır; HTTPS üçün qarşısında reverse proxy olmalıdır. Nümunə (Caddy):

```text
app.sizin-domen.az {
    reverse_proxy 127.0.0.1:8000
}
```

## Yoxlama siyahısı

- [ ] `FV_ENV=production` — tətbiq `FV_SECRET_KEY` və `FV_COOKIE_SECURE=1` olmadan başlamır.
- [ ] HTTPS (HSTS başlığı avtomatik əlavə olunur).
- [ ] `FV_ALLOWED_HOSTS` — Host header yoxlaması.
- [ ] `FV_TRUST_PROXY=1` yalnız etibarlı proxy arxasında (rate-limit IP-ləri üçün).
- [ ] PostgreSQL ehtiyat nüsxəsi (gündəlik `pg_dump` + WAL arxivi) və `/data` həcminin ehtiyat nüsxəsi.
- [ ] SMTP (production-da outbox yoxdur).
- [ ] Log toplanması: tətbiq JSON log yazır (`faktura.*` logger-ləri) — Loki/ELK/CloudWatch-a yönləndirin.
- [ ] Monitorinq: `GET /health` (DB + worker vəziyyəti, 503 = problem). Səhv izləmə üçün Sentry SDK əlavə etmək olar (`sentry_sdk.init` main.py-da), DSN `.env`-də.
- [ ] Miqrasiyalar web başlayanda avtomatik tətbiq olunur (`alembic upgrade head`). Bir neçə web replika varsa, miqrasiyanı deploy addımında ayrıca işlədin: `alembic upgrade head`.
- [ ] Rate limiting proses daxilindədir; bir neçə replika üçün proxy səviyyəsində də limit qoyun (giriş cəhdləri əlavə olaraq DB-də sayılır).
- [ ] Redis tələb olunmur: növbə PostgreSQL-dədir. Yük artarsa worker sayını artırın.

## Miqyaslama

- Web: bir neçə replika (`FV_RUN_WORKER=0`).
- Worker: bir neçə konteyner; işlər `SELECT ... FOR UPDATE SKIP LOCKED` ilə paylanır, hər PDF ayrıca tranzaksiyadadır.
- Fayl yaddaşı: `services/infra.py` → `Storage` sinfi lokal həcmdir; S3-uyğun yaddaş üçün eyni interfeysli (put/get/local_path) adapter yazmaq kifayətdir.

## Docker olmadan (systemd)

```ini
[Service]
WorkingDirectory=/opt/faktura
EnvironmentFile=/opt/faktura/.env
ExecStart=/opt/faktura/.venv/bin/uvicorn faktura_saas.main:create_app --factory --host 127.0.0.1 --port 8000 --proxy-headers
Restart=always
```

Worker üçün ayrıca xidmət: `ExecStart=/opt/faktura/.venv/bin/python -m faktura_saas.worker`.
