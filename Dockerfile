FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir uv==0.14.0
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
COPY market market
COPY migrations migrations
COPY alembic.ini .
USER 65534
CMD ["uvicorn", "market.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
