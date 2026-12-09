FROM python:3.13.18-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3 AS sandbox
# Runtime for candidate code. Add team ML dependencies only by reviewing and rebuilding this stage.
USER 10001:10001
WORKDIR /tmp

FROM sandbox AS infrastructure
USER root
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --no-deps --only-binary=:all: -r requirements.txt \
    && python -m pip check
COPY infrastructure/ infrastructure/
COPY tests/ tests/
COPY pyproject.toml .
USER 10001:10001
CMD ["python", "-m", "infrastructure.network_simulator", "tests/fixtures", "--final-step-minutes", "5"]
