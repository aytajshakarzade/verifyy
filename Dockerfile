# FAKTURA VERIFY — production image (web + worker use the same image)
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-rus tesseract-ocr-aze \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY agent/faktura_core agent/faktura_core
COPY agent/config agent/config
COPY agent/schemas agent/schemas
COPY faktura_saas faktura_saas
COPY migrations migrations
COPY alembic.ini run.py ./
RUN useradd -r -u 10001 fv && mkdir -p /data && chown fv /data
USER fv
ENV FV_DATA_DIR=/data FV_ENV=production
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:'+__import__('os').environ.get('PORT','8000')+'/health',timeout=4)"
CMD ["sh", "-c", "exec python -m uvicorn faktura_saas.main:create_app --factory --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --workers 1"]
