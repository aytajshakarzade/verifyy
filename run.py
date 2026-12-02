"""Local launcher for FAKTURA VERIFY (Windows: BASLAT.bat calls this).

Starts the SaaS web application (API + UI + background verification worker) on http://127.0.0.1:8000.
Configuration comes from .env (see .env.example). Without DATABASE_URL a local SQLite file in data/ is used;
production deployments use PostgreSQL (see DEPLOYMENT.md).
"""
from __future__ import annotations

import os
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    try:
        import uvicorn
        from faktura_saas.main import create_app
        from faktura_saas.settings import load_settings
    except ImportError as exc:
        print(f"Paket tapılmadı: {exc}. 'pip install -r requirements.txt' icra edin.")
        return 2
    port = int(os.environ.get("FV_PORT", "8000"))
    host = os.environ.get("FV_HOST", "127.0.0.1")
    settings = load_settings()
    if settings.base_url == "http://127.0.0.1:8000" and port != 8000:
        settings.base_url = f"http://127.0.0.1:{port}"
    print("[1/3] Məlumat bazası miqrasiyaları yoxlanılır...", flush=True)
    app = create_app(settings)
    print("[2/3] FAKTURA VERIFY başladılır...", flush=True)
    url = f"http://127.0.0.1:{port}"
    print(f"[3/3] Hazırdır: {url}  (dayandırmaq üçün Ctrl+C)", flush=True)
    if not settings.groq_configured:
        print("      Qeyd: GROQ_API_KEY yoxdur — AI chatbot 'konfiqurasiya edilməyib' kimi göstərilir.", flush=True)
    if os.environ.get("FV_NO_BROWSER") != "1":
        threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
