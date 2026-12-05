FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Read every PDF once at build time so the text cache (agent/.cache) is baked into the image.
RUN python agent/close.py q3w > /dev/null

# Run as an unprivileged user; /app stays writable for decisions, history, memory and the LLM cache.
RUN useradd -m app && chown -R app /app
USER app

WORKDIR /app/agent
EXPOSE 8000
CMD ["sh", "-c", "uvicorn api:app --host 0.0.0.0 --port ${PORT:-8000}"]
