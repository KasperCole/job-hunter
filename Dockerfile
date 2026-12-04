# Optional: run Job Hunter in a container. Installing it normally (see README) is still the easiest way,
# and the only way pre-fill works. Build and start with:  docker compose up -d   then open http://localhost:8765
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    JOBHUNTER_HOME=/data \
    JOBHUNTER_BIND=0.0.0.0 \
    JOBHUNTER_DOCKER=1

WORKDIR /app
# PDF resumes and Claude-written cover letters. Playwright (pre-fill) is left out: it needs a screen.
RUN pip install --no-cache-dir "pypdf>=4.0" "anthropic>=0.70"

COPY main.py ./
COPY jobhunter ./jobhunter
COPY data ./data
COPY examples ./examples

RUN useradd --create-home --uid 1000 jobhunter && mkdir -p /data && chown jobhunter /data
USER jobhunter
VOLUME /data
EXPOSE 8765

CMD ["python", "main.py", "serve"]
