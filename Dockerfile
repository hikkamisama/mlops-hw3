FROM python:3.11.14-slim-bookworm
WORKDIR /app
ENV OPENBLAS_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN --mount=type=bind,source=.,target=/src if [ -d /src/.cache/wheels ]; then export PIP_FIND_LINKS=/src/.cache/wheels PIP_NO_INDEX=1; fi; pip install --no-cache-dir -r requirements.txt
COPY nimbus nimbus
COPY config config
COPY data data
USER 65534
