# Container for the bbapp web app (the headless core + FastAPI UI).
# Build:  docker build -t bbapp .
# Run:    docker run -p 8000:8000 bbapp   ->  http://localhost:8000
FROM python:3.12-slim

WORKDIR /app

# Install deps first so the layer caches when only app code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Only the package is needed to serve (prototypes/tests are excluded).
COPY bbapp ./bbapp

ENV PYTHONUNBUFFERED=1
EXPOSE 8000

# PaaS platforms (Render/Railway/Fly) inject $PORT; default to 8000 locally.
CMD ["sh", "-c", "uvicorn bbapp.web.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
