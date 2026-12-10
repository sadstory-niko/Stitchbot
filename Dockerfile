FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/app/var

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
RUN useradd --create-home --uid 1000 bot \
    && mkdir -p /app/var/tmp \
    && chown -R bot:bot /app/var
USER bot

VOLUME ["/app/var"]
CMD ["python", "main.py"]
