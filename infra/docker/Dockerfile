# syntax=docker/dockerfile:1.7
#
# One Dockerfile, three images (docker-compose.yml selects one with `target`):
#   web     the API; no ML libraries
#   worker  background jobs; the only image with sentence-transformers and
#           the embedding model
#   seed    the worker image plus the pinned HR datasets for scripts/seed_db.py

FROM python:3.11-slim AS python-base

WORKDIR /app

ENV PYTHONPATH=/app/backend \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FILE_STORAGE_DIR=/var/lib/hitnquit/resumes \
    HF_HOME=/var/lib/hitnquit/hf-cache

# The processes handle personal data and the worker parses files that come
# from outside, so none of them runs as root. Web and worker share the UID and
# therefore the files in the resume volume. A new volume mounted over one of
# these directories is created with the owner set here.
RUN useradd --system --uid 10001 --home-dir /app app \
    && mkdir -p "$FILE_STORAGE_DIR" "$HF_HOME" \
    && chown app:app "$FILE_STORAGE_DIR" "$HF_HOME"


FROM python-base AS web-deps

COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt


FROM web-deps AS worker-deps

COPY backend/requirements-worker.txt backend/requirements-worker.txt
# CPU-only PyTorch first: the default wheel bundles gigabytes of CUDA libraries.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r backend/requirements-worker.txt

# The embedding model is part of the image: the worker and the seed start
# without a download and cannot drift to another revision. To use another
# model, build with these two arguments and run with the same two variables.
ARG EMBEDDING_MODEL_PATH=sentence-transformers/all-MiniLM-L6-v2
ARG EMBEDDING_MODEL_REVISION=1110a243fdf4706b3f48f1d95db1a4f5529b4d41
USER app
RUN python -c "import sys; from sentence_transformers import SentenceTransformer; SentenceTransformer(sys.argv[1], revision=sys.argv[2])" \
    "$EMBEDDING_MODEL_PATH" "$EMBEDDING_MODEL_REVISION"
USER root
# From here on the model comes from the image only; nothing is fetched at run time.
ENV HF_HUB_OFFLINE=1


FROM web-deps AS web

COPY backend backend
COPY --chmod=755 infra/docker/entrypoint.sh /usr/local/bin/docker-entrypoint.sh

USER app
EXPOSE 8000
ENTRYPOINT ["docker-entrypoint.sh"]


FROM worker-deps AS worker

COPY backend backend

USER app
CMD ["python", "-m", "app.workers.main"]


FROM worker AS seed

# Each dataset comes from a pinned commit and the build fails when its SHA-256
# differs from the one recorded here.
ADD --chown=app:app \
    --checksum=sha256:a5c31e38bd7fafc9bc333884eb181b06b41b8e5e488e8f7ccb27199fb3be7659 \
    ["https://raw.githubusercontent.com/ohhparkash/IBM-HR-Analytics-Employee-Attrition-Prediction-Model/04b59ba6e0424ab238b3db7f8c135df3c3104d35/IBM%20HR%20Employee%20Attrition%20Data.csv", "backend/data/hr/IBM HR Employee Attrition Data.csv"]
ADD --chown=app:app \
    --checksum=sha256:cf7b7b7f17e4ec163ba50181967f2faede90eb1b3d081b0c6c9fe0b971dd7079 \
    ["https://raw.githubusercontent.com/tarockson/employee-retention-analytics/a290e31ed22784d7e77c0adad1e0a2cbffa0279e/data/sample_hris_anonymized.csv", "backend/data/hr/sample_hris_anonymized.csv"]
ADD --chown=app:app \
    --checksum=sha256:438d22b19c27b2f888bc6bfe20038d480c6879c84593d96a524d952064c0b013 \
    ["https://raw.githubusercontent.com/as16082023/Employee-Survey-Analysis/fb1b0ecdf0f4e48747c312446e3d42c004c5a0f7/HR%20Employee%20Survey%20Responses_Dataset.xlsx", "backend/data/hr/HR Employee Survey Responses_Dataset.xlsx"]
