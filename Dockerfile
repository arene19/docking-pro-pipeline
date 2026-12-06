# syntax=docker/dockerfile:1

# ── Stage 1: compile fpocket (needs build toolchain) ─────────────────────────
FROM python:3.11-slim-bookworm AS fpocket-builder

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    git \
    && rm -rf /var/lib/apt/lists/*

RUN git clone --depth 1 https://github.com/Discngine/fpocket.git /tmp/fpocket && \
    make -C /tmp/fpocket && \
    make -C /tmp/fpocket install

# ── Stage 2: Python dependencies in an isolated venv ───────────────────────────
FROM python:3.11-slim-bookworm AS python-deps

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    pkg-config \
    swig \
    libopenbabel-dev \
    libboost-all-dev \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"

COPY requirements-docker.txt requirements.txt pyproject.toml README.md VERSION ./
RUN pip install --no-cache-dir --upgrade pip setuptools wheel && \
    pip install --no-cache-dir openbabel-wheel==3.1.1.23 && \
    pip install --no-cache-dir -r requirements-docker.txt && \
    pip install --no-cache-dir plip --no-build-isolation

COPY src ./src
RUN pip install --no-cache-dir -e . --no-deps

# ── Stage 3: production runtime ────────────────────────────────────────────────
FROM python:3.11-slim-bookworm AS runtime

# DOCKING_PRO_BUILD_MODE is a *build-time* value baked into the image layer,
# not a runtime env var. It must only ever be set to "customer" by
# scripts/publish-image.sh when building images that ship to paying
# customers. Unlike DOCKING_PRO_DEPLOY/DOCKING_PRO_USE_PREBUILT (which are
# ordinary runtime env vars a customer can override or delete from their own
# compose file/.env), this value cannot be changed without rebuilding the
# image, so it is used by is_production_deploy() as a tamper-resistant
# signal that this image is a licensed commercial build (see H-06).
ARG DOCKING_PRO_BUILD_MODE=dev

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DOCKING_PRO_ROOT=/app \
    PYTEST_CACHE_DIR=/tmp/.pytest_cache \
    DOCKING_PRO_API_PORT=8000 \
    DOCKING_PRO_API_BIND=0.0.0.0 \
    PATH="/opt/venv/bin:${PATH}" \
    BABEL_LIBDIR=/usr/lib/x86_64-linux-gnu/openbabel/3.1.1 \
    BABEL_DATADIR=/usr/share/openbabel/3.1.1

WORKDIR /app

RUN echo "${DOCKING_PRO_BUILD_MODE}" > /app/.docking_pro_build_mode

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    openbabel \
    autodock-vina \
    default-jre-headless \
    libnetcdf-dev \
    libopenbabel-dev \
    libboost-all-dev \
    && rm -rf /var/lib/apt/lists/*

COPY --from=fpocket-builder /usr/local/bin/fpocket /usr/local/bin/fpocket
# fpocket install drops molfile plugins under /usr/local/lib (not libfpocket.so*).
COPY --from=fpocket-builder /usr/local/lib/ /usr/local/lib/
RUN ldconfig

RUN curl -fsSL -o /tmp/p2rank.tar.gz https://github.com/rdk/p2rank/releases/download/2.5/p2rank_2.5.tar.gz && \
    mkdir -p /opt/p2rank && \
    tar -xzf /tmp/p2rank.tar.gz -C /opt/p2rank --strip-components=1 && \
    rm /tmp/p2rank.tar.gz && \
    chmod +x /opt/p2rank/prank

ENV P2RANK_HOME=/opt/p2rank \
    PATH="/opt/p2rank:/opt/venv/bin:${PATH}"

COPY scripts/install_gnina.sh /tmp/install_gnina.sh
RUN chmod +x /tmp/install_gnina.sh && GNINA_VARIANT=default /tmp/install_gnina.sh && rm /tmp/install_gnina.sh

ENV GNINA_GPU=0

COPY --from=python-deps /opt/venv /opt/venv
COPY src ./src
COPY config ./config
COPY data ./data
COPY .streamlit ./.streamlit
COPY pyproject.toml README.md VERSION ./
# Optional React SPA (build with `cd web && npm run build` before docker build)
COPY web/dist ./web/dist

# Re-link editable install to /app/src (python-deps stage used /build).
RUN pip install --no-cache-dir -e . --no-deps

# Release safety: fail the build if a secret-bearing file reached the image
# (dev .env, .env backups, vendor signing key). See scripts/check_release_secrets.py.
RUN bad="$(find /app -xdev \( -name '.env' -o -name '.env.backup*' -o -name '.env.pre-upgrade*' \
        -o -name 'vendor.env*' -o -name '*.pem' \) -print)"; \
    if [ -n "$bad" ]; then echo "ERROR: secret-bearing file(s) in image: $bad" >&2; exit 1; fi

RUN mkdir -p \
    results/docked_poses results/ligands results/plots results/vina_maps results/archive \
    logs workspaces runs figures \
    ligands pdbqt_ligands pdbqt_receptors \
    proteins/raw proteins/clean proteins/protonated proteins/custom proteins/ensemble \
    /tmp/matplotlib && \
    chmod -R a+rwx results logs workspaces runs figures ligands pdbqt_ligands pdbqt_receptors proteins /tmp/matplotlib

EXPOSE 8000

# Streamlit (port 8501) remains in the image for optional ``--profile streamlit``
# rollback; the default process is the FastAPI + React ship path.
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')" || exit 1

CMD ["python", "-m", "docking_pro.api.server"]
