FROM python:3.12-slim
WORKDIR /app
RUN useradd --create-home --uid 10001 pravex
COPY pyproject.toml README.md ./
COPY backend ./backend
RUN pip install --no-cache-dir -e .
ENV PYTHONPATH=/app/backend PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER pravex
EXPOSE 8000
CMD ["uvicorn", "pravex.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
