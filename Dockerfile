FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SMART_TRAFFIC_DATA_DIR=/data

# Runtime libraries the SUMO wheels link against.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgl1 libxrender1 libxext6 libsm6 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir ".[sumo,osm]"

VOLUME /data
EXPOSE 8000
CMD ["smart-traffic", "serve", "--host", "0.0.0.0", "--port", "8000"]
