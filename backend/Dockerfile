# CPU inference image. Build from the repository root:
#   docker build -f backend/Dockerfile -t neuroscan-api .
#   docker run -p 8000:8000 -v %cd%/weights:/app/weights neuroscan-api
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu \
 && pip install -r backend/requirements.txt
COPY neuroscan neuroscan
COPY backend backend
# Pre-download pretrained weights into the image so containers start without network access.
RUN python -c "from neuroscan.engine import Engine; Engine()"
EXPOSE 8000
CMD ["sh", "-c", "uvicorn backend.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
