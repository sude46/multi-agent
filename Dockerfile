FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN adduser --disabled-password --gecos "" helix

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY helix ./helix
COPY agents ./agents
COPY scenarios ./scenarios
COPY web ./web
COPY evals ./evals
COPY README.md .env.example ./

RUN mkdir -p /app/workspace && chown -R helix:helix /app
USER helix

EXPOSE 8765
CMD ["python", "-m", "helix", "serve", "--host", "0.0.0.0", "--port", "8765"]
