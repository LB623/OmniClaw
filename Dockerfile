FROM python:3.11-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Shanghai \
    OMNICLAW_WORKSPACE=/data/workspace

WORKDIR /app

RUN apt-get update \
    && apt-get install --no-install-recommends -y tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt setup.py ./

RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install -r requirements.txt

COPY entry ./entry
COPY omniclaw ./omniclaw

RUN python -m pip install --no-deps --no-build-isolation .

FROM base AS runtime

RUN mkdir -p /data/workspace /app/logs

CMD ["omniclaw", "run"]

FROM base AS test

RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install pytest

COPY tests ./tests

CMD ["python", "-m", "pytest", "tests/", "-q"]
