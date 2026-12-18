FROM python:3.12-slim AS build

WORKDIR /build
COPY pyproject.toml README.md ./
COPY noticedeck ./noticedeck
RUN python -m pip wheel --no-cache-dir --wheel-dir /wheels .

FROM python:3.12-slim
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    NOTICEDECK_DATA_DIR=/data

RUN groupadd --gid 10001 noticedeck \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin noticedeck \
    && install -d -m 0700 -o noticedeck -g noticedeck /data \
    && install -d -m 0755 /app
WORKDIR /app
RUN --mount=type=bind,from=build,source=/wheels,target=/wheels \
    python -m pip install --no-cache-dir --no-index --find-links /wheels noticedeck \
    && python -m pip uninstall -y pip
USER 10001:10001
EXPOSE 8080
CMD ["uvicorn", "noticedeck.app:app", "--host", "0.0.0.0", "--port", "8080"]
