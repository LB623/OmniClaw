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
COPY entry ./entry
COPY omniclaw ./omniclaw

RUN python -m pip install --no-cache-dir .

FROM base AS runtime

RUN mkdir -p /data/workspace /app/logs

CMD ["omniclaw", "run"]

FROM base AS test

RUN python -m pip install --no-cache-dir pytest

COPY tests ./tests

CMD ["python", "-m", "pytest", "tests/", "-q"]
