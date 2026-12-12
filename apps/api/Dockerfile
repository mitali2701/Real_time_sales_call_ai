FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN addgroup --system convora && adduser --system --ingroup convora convora

COPY requirements.lock ./
RUN pip install --upgrade pip && pip install -r requirements.lock

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

RUN chown -R convora:convora /app
USER convora

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
