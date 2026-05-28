# ── Build stage ─────────────────────────────────────────────────────────────
FROM python:3.12-slim AS builder

WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends \
    gdal-bin libgdal-dev gcc g++ && \
    rm -rf /var/lib/apt/lists/*

COPY pyproject.toml .
COPY geo_repair/ ./geo_repair/
RUN pip install --no-cache-dir --prefix=/install ".[all]"

# ── Runtime stage ────────────────────────────────────────────────────────────
FROM python:3.12-slim AS runtime

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgdal32 && \
    rm -rf /var/lib/apt/lists/* && \
    groupadd -r georepair && useradd -r -g georepair georepair

COPY --from=builder /install /usr/local
COPY --chown=georepair:georepair geo_repair/ /app/geo_repair/

USER georepair
WORKDIR /data

ENTRYPOINT ["geo-repair"]
CMD ["--help"]
