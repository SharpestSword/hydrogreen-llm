FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app
COPY . .

EXPOSE 8000

# 云端平台通常注入 $PORT，本地默认 8000
CMD ["sh", "-c", "python run.py --host 0.0.0.0 --port ${PORT:-8000}"]
