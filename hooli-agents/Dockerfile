# Use a Python image with uv pre-installed
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/dagster/app

# Enable bytecode compilation
ENV UV_COMPILE_BYTECODE=1
ENV UV_PROJECT_ENVIRONMENT=/usr/local

# Copy from the cache instead of linking since it's a mounted volume
ENV UV_LINK_MODE=copy

# Skip building a type snapshot of every community component on each definitions load (~7s per run start)
ENV DAGSTER_COMMUNITY_COMPONENTS_SKIP_LIBRARY_JSON=1

# Install the project's dependencies using the lockfile and settings
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-install-project --no-dev

# Then, add the rest of the project source code and install it
# Installing separately from its dependencies allows optimal layer caching
ADD . /opt/dagster/app
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# Build the synthetic warehouse into the image: pods do not share /tmp, and the data is deterministic.
RUN mkdir -p /opt/dagster/warehouse && python scripts/build_warehouse.py && ls -l /opt/dagster/warehouse
