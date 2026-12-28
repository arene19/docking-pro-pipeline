# syntax=docker/dockerfile:1

# ── Stage 1: compile fpocket (needs build toolchain) ─────────────────────────
FROM python:3.11-slim-bookworm AS fpocket-builder

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    git \
    && rm -rf /var/lib/apt/lists/*

# Slow links drop GitHub's HTTP/2 streams mid-clone ("RPC failed; curl 92").
# Clone over HTTP/1.1 with retries, in its own layer so a good clone is cached.
RUN git config --global http.version HTTP/1.1 && \
    git config --global http.postBuffer 524288000 && \
    for i in 1 2 3 4 5; do \
        rm -rf /tmp/fpocket; \
        git clone --depth 1 https://github.com/Discngine/fpocket.git /tmp/fpocket && break; \
        echo "fpocket clone attempt $i failed; retrying" >&2; sleep 10; \
    done && \
    test -f /tmp/fpocket/makefile -o -f /tmp/fpocket/Makefile

RUN make -C /tmp/fpocket && \
    make -C /tmp/fpocket install

# ── Stage 1b: ADFR suite (prepare_receptor, the middle receptor-prep tier) ─────
# Sannerlab MIT-like Source-Available License v1.0 (see THIRD_PARTY_NOTICES.txt
# and docs/decisions/GNINA_CPU_AND_ADFR.md). Installed into the same path it is
# copied to, because install.sh bakes ADS_ROOT into the wrapper scripts.
# Two bundled components are not licensed for commercial use and are removed:
# MSMS/MSLIB (MSMS License: academic only) and UTpackages (UT Austin: non-
# commercial only). prepare_receptor uses neither. Their removal is recorded in
# /opt/adfrsuite/licenses/MODIFICATIONS.txt, as the ADFR licence (s.5d) asks.
#
# Offline/slow-link builds can supply the tarball instead of downloading it:
#   docker build --build-context adfr-src=/dir/holding/the/tarball ...
# The sha256 is checked either way.
FROM scratch AS adfr-src

FROM python:3.11-slim-bookworm AS adfr-builder

ARG ADFR_URL=https://github.com/sannerlab/downloads/releases/download/adfrsuite-1.0/ADFRsuite_x86_64Linux_1.0.tar.gz
ARG ADFR_SHA256=b7754d348cdcd0ba257583b7ff8a348463c9f079300d442ff87068c453379c02

RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN --mount=type=bind,from=adfr-src,target=/adfr-src \
    if [ -f /adfr-src/ADFRsuite_x86_64Linux_1.0.tar.gz ]; then \
        cp /adfr-src/ADFRsuite_x86_64Linux_1.0.tar.gz /tmp/adfr.tgz; \
    else \
        for i in 1 2 3 4 5; do \
            curl -fL --retry 10 --retry-delay 5 -C - -o /tmp/adfr.tgz "${ADFR_URL}" && break; sleep 5; \
        done; \
    fi && \
    echo "${ADFR_SHA256}  /tmp/adfr.tgz" | sha256sum -c - && \
    mkdir -p /tmp/adfr && tar -xzf /tmp/adfr.tgz -C /tmp/adfr --strip-components=1 && \
    # "N" answers install.py's "ACADEMIC INSTALLATION (Y/N)?" prompt: the
    # commercial install activates the MSMS-free mslib stub (mslibCOM).
    cd /tmp/adfr && echo N | ./install.sh -d /opt/adfrsuite -c 0 && \
    test -f /opt/adfrsuite/CCSBpckgs/mslib/__init__.py && \
    mkdir -p /opt/adfrsuite/licenses && \
    cp LICENSE.md THIRD_PARTY_NOTICES.md COPYING.LESSER /opt/adfrsuite/licenses/ && \
    cd /opt/adfrsuite && \
    for p in bin/msms CCSBpckgs/mslibACA CCSBpckgs/UTpackages; do \
        test -e "$p" || { echo "expected $p in ADFRsuite" >&2; exit 1; }; \
    done && \
    rm -rf bin/msms CCSBpckgs/mslibACA CCSBpckgs/UTpackages && \
    printf '%s\n' \
      "Arene Docking ships ADFRsuite 1.0 (sha256 ${ADFR_SHA256}), installed as the" \
      "commercial variant (install.sh answered N to ACADEMIC INSTALLATION), with" \
      "these paths removed because their licences do not permit commercial use:" \
      "  bin/msms               MSMS program (MSMS License, academic use only)" \
      "  CCSBpckgs/mslibACA     MSLIB academic build (MSMS License)" \
      "  CCSBpckgs/UTpackages   University of Texas at Austin, non-commercial only" \
      "No other file was changed." \
      > /opt/adfrsuite/licenses/MODIFICATIONS.txt && \
    cd / && rm -rf /tmp/adfr /tmp/adfr.tgz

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

# Only what the dependency install reads. VERSION, pyproject.toml and README.md
# come after it: copied here, every version bump threw away this layer and
# reinstalled every Python dependency (docs/validation/2026-12-28/
# install_update_e2e.md, finding 5).
COPY requirements-docker.txt requirements.txt ./
RUN pip install --no-cache-dir --upgrade pip setuptools wheel && \
    pip install --no-cache-dir openbabel-wheel==3.1.1.23 && \
    pip install --no-cache-dir -r requirements-docker.txt && \
    pip install --no-cache-dir plip --no-build-isolation

COPY pyproject.toml README.md VERSION ./
COPY src ./src
RUN pip install --no-cache-dir -e . --no-deps

# Prove PoseBusters works, not merely that pip said it installed. No "|| true":
# a pose-validity checker that silently degrades to "nothing was checked" is
# the GNINA failure again (docs/VALIDATION.md), and worse, because an
# unchecked pose must never be mistakable for a valid one.
COPY docker/verify_posebusters.py /tmp/verify_posebusters.py
RUN python /tmp/verify_posebusters.py && rm /tmp/verify_posebusters.py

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

# No GNINA in the CPU image. Every GNINA build links NVIDIA CUDA/cuDNN, which
# NVIDIA licenses only for systems with NVIDIA GPUs, and without those
# libraries the binary cannot start. GNINA ships in the GPU edition
# (Dockerfile.gpu). See docs/decisions/GNINA_CPU_AND_ADFR.md.
ENV GNINA_GPU=0

# ADFR suite: only prepare_receptor is put on PATH. The suite's bin/ also holds
# its own Python 2.7 and Open Babel 2 wrappers, which must not shadow ours.
COPY --from=adfr-builder /opt/adfrsuite /opt/adfrsuite
RUN ln -s /opt/adfrsuite/bin/prepare_receptor /usr/local/bin/prepare_receptor && \
    prepare_receptor 2>&1 | grep -qi "usage" || { echo "prepare_receptor does not run" >&2; exit 1; }

COPY --from=python-deps /opt/venv /opt/venv
COPY src ./src

# 10#5: the same build mode, inside the package. is_production_deploy() reads
# the marker from a fixed location rather than through DOCKING_PRO_ROOT, which a
# customer's compose file controls, so the marker has to sit somewhere the
# runtime environment cannot point away from.
RUN echo "${DOCKING_PRO_BUILD_MODE}" > ./src/docking_pro/_build_mode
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
