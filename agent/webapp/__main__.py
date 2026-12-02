"""Start the web app:  python -m webapp   (then open http://127.0.0.1:8000)"""
import logging
import sys
import threading
import webbrowser

import uvicorn

from .app import create_app
from .settings import Settings


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings()
    app = create_app(settings)
    url = f"http://{settings.host}:{settings.port}"
    print(f"\n  FAKTURA VERIFY is running at {url}\n  Press Ctrl+C to stop.\n", flush=True)
    if "--no-browser" not in sys.argv:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    # access_log=False: request lines are not logged (job ids only appear in our own minimal log lines)
    uvicorn.run(app, host=settings.host, port=settings.port, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
