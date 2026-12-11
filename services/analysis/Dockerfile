FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY services/analysis/requirements.txt ./requirements.txt
COPY services/analysis/requirements.lock.txt ./requirements.lock.txt

RUN pip install --no-cache-dir -r requirements.txt -c ./requirements.lock.txt

COPY services/analysis ./services/analysis


RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid 10001 --create-home app

ENV HOME=/home/app
USER app

HEALTHCHECK --interval=3s --timeout=2s --start-period=5s --retries=2 \
  CMD python -m services.analysis.healthcheck

CMD ["python", "-m", "services.analysis.analysis_worker"]
