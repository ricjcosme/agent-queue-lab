FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir '.[test]'
COPY migrations ./migrations
COPY tests ./tests
COPY scenarios ./scenarios
COPY examples ./examples
RUN useradd --create-home --uid 10001 lab
USER lab
