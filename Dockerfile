FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HS_DOCKER=1 HOME=/home/app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 10001 app
WORKDIR /app
COPY requirements.txt .
ARG YTDLP_STAMP=0
RUN pip install -r requirements.txt
COPY . .
RUN mkdir -p /app/data /app/private /home/app/.cache && chown -R app:app /app/data /app/private /home/app
USER app
EXPOSE 8083
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request,os;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('HS_PORT','8083')+'/api/health',timeout=4)"
CMD ["python", "app.py"]
