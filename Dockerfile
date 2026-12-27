FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /src

COPY . .

RUN pip install --no-cache-dir . \
    && useradd --create-home --uid 10001 omdt

WORKDIR /data
USER omdt

ENTRYPOINT ["omni-md-toolkit"]
