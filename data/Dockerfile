FROM python:3.11-slim

WORKDIR /app

COPY data/requirements.txt /app/data/requirements.txt
COPY data/requirements.lock.txt /app/data/requirements.lock.txt

RUN pip install --no-cache-dir -r /app/data/requirements.txt -c /app/data/requirements.lock.txt

COPY data /app/data

COPY services/analysis/migrations /app/services/analysis/migrations
COPY services/catalog/migrations /app/services/catalog/migrations
COPY services/sales/migrations /app/services/sales/migrations
COPY services/inventory/migrations /app/services/inventory/migrations

ENV PYTHONUNBUFFERED=1


RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid 10001 --create-home app

ENV HOME=/home/app
USER app

CMD ["python", "-m", "data.migrate"]
