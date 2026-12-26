FROM mcr.microsoft.com/playwright/python:v1.50.0-noble

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    ACTIONVANI_HEADLESS=1 \
    ACTIONVANI_PLAYWRIGHT_HEADLESS=1 \
    ACTIONVANI_USE_MOCK_AI=0 \
    ACTIONVANI_USE_MOCK_SPEECH=0 \
    ACTIONVANI_DEMO_MODE=1

WORKDIR /app

# System dependencies for Whisper (ffmpeg), soundfile, EasyOCR/OpenCV
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libsndfile1 \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /app/backend/requirements.txt
COPY backend/ai/requirements.txt /app/backend/ai/requirements.txt

RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cpu && \
    pip install --no-cache-dir -r /app/backend/requirements.txt -r /app/backend/ai/requirements.txt && \
    playwright install chromium

COPY backend /app/backend

RUN mkdir -p /app/data/uploads /app/data/receipts

WORKDIR /app/backend
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5)" || exit 1

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
