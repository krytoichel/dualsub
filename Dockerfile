FROM python:3.12-slim AS base
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
COPY scripts ./scripts
RUN python scripts/make_sample.py
ENV PYTHONPATH=/app/src
RUN useradd --create-home appuser && mkdir /app/media && chown appuser /app/media
USER appuser

FROM base AS tests
COPY tests ./tests

FROM base AS app
EXPOSE 8000
CMD ["uvicorn", "dualsub.main:app", "--host", "0.0.0.0", "--port", "8000"]
