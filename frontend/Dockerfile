# Image de l'interface Streamlit (Partie 3). Contexte de build : racine du dépôt.
#   docker build -f frontend/Dockerfile -t lso-frontend .
FROM python:3.11-slim
WORKDIR /app/frontend
COPY frontend/requirements.txt /tmp/requirements.txt
COPY frontend/requirements.lock.txt /tmp/requirements.lock.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt -c /tmp/requirements.lock.txt
COPY frontend /app/frontend
ENV PYTHONUNBUFFERED=1
EXPOSE 8501

RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid 10001 --create-home app

ENV HOME=/home/app
USER app

HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=2).close()"

CMD ["streamlit", "run", "app.py", "--server.port", "8501", "--server.address", "0.0.0.0", "--server.headless", "true"]
