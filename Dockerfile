# The public demo of EQA (docs/deploy.md): the app, its frontend, the local embedding model and
# Hermes Agent v0.22.5 at the same commit as the development machine, in one Linux image.
# No keys are in the image: DEPLOY_API_KEY (and optionally KAKAO_REST_API_KEY) come at run time.
#
#   python scripts/make_public_snapshot.py      # deploy/data: the list without art-map, nothing personal
#   docker build -t eqa-demo .
#   docker run --env-file deploy/.env -p 8765:8765 -v eqa-data:/data eqa-demo
#
# The image carries the snapshot's exhibition text and posters: push it only to a private registry.

ARG HERMES_COMMIT=bf0203a794a07aac3ff764972ab9087baa4e4f4e

FROM node:24-slim AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim-trixie
ARG HERMES_COMMIT
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends \
        bash ca-certificates curl git xz-utils tini \
    && rm -rf /var/lib/apt/lists/*

# Hermes, pinned. Browser and computer-use tools are left out: the demo runs only the curator,
# whose tools are the read-only `curator` MCP server.
ENV HERMES_HOME=/opt/hermes HERMES_RUNTIME_DIR=/opt/hermes/tools
RUN curl -fsSL "https://raw.githubusercontent.com/NousResearch/hermes-agent/${HERMES_COMMIT}/scripts/install.sh" \
        -o /tmp/hermes-install.sh \
    && bash /tmp/hermes-install.sh --commit "${HERMES_COMMIT}" --dir /opt/hermes/hermes-agent \
        --hermes-home /opt/hermes --skip-setup --skip-browser --skip-computer-use \
    && test "$(git -C /opt/hermes/hermes-agent rev-parse HEAD)" = "${HERMES_COMMIT}" \
    && rm -f /tmp/hermes-install.sh /opt/hermes/.hermes-update-in-progress.lock \
    && chmod -R a+rX /opt/hermes

# EQA's own Python environment (Hermes keeps its own interpreter). CPU-only torch keeps the image small.
WORKDIR /opt/eqa
RUN python -m venv /opt/eqa/.venv
ENV PATH=/opt/eqa/.venv/bin:$PATH
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.15.0
COPY backend/pyproject.toml backend/
COPY backend/eqa backend/eqa
# Editable: eqa.config finds the project root (frontend/dist, .env) from the source folder.
RUN pip install -e ./backend

# The embedding model, at the revision index.py names, outside the data volume.
ENV EQA_EMBEDDING_CACHE=/opt/eqa/embedding-cache
RUN python -c "from eqa import index; from sentence_transformers import SentenceTransformer; \
SentenceTransformer(index.MODEL, revision=index.REVISION, device='cpu', cache_folder='/opt/eqa/embedding-cache')"

COPY hermes-home.template hermes-home.template
COPY scripts/setup_hermes_home.py scripts/
COPY deploy/entrypoint.sh deploy/
COPY --from=frontend /src/dist frontend/dist
COPY deploy/data snapshot

# Hermes keeps one dependency environment per data root. In the container EQA's Hermes home is the
# install's own root (there is no personal Hermes to keep apart), owned by the user that runs it.
RUN useradd --create-home --uid 10001 eqa && mkdir -p /data && chown eqa /data /opt/eqa \
    && chown -R eqa /opt/hermes \
    # COPY keeps the checkout's modes, which a Codespace leaves world-writable (666/777): normalize them.
    && chmod -R u=rwX,go=rX backend hermes-home.template scripts deploy frontend snapshot \
    && chmod +x deploy/entrypoint.sh
USER eqa
ENV EQA_PUBLIC=1 EQA_DATA=/data EQA_SKILLS=/opt/eqa/skills EQA_HERMES_INSTALL=/opt/hermes \
    EQA_HERMES_HOME=/opt/hermes EQA_HOST=0.0.0.0 EQA_PORT=8765 HF_HUB_OFFLINE=1
VOLUME /data
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s CMD curl -fsS http://127.0.0.1:8765/api/health || exit 1
ENTRYPOINT ["tini", "--", "/opt/eqa/deploy/entrypoint.sh"]
