FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY services/analysis/requirements.txt ./requirements.txt

RUN pip install --no-cache-dir -r requirements.txt

COPY services ./services

CMD ["python", "-m", "services.analysis.analysis_worker"]