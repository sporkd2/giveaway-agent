FROM mcr.microsoft.com/playwright/python:v1.49.0-noble

WORKDIR /app

# Node + Claude Code CLI for the subscription-auth brain (design §3)
RUN apt-get update && apt-get install -y --no-install-recommends nodejs npm \
    && npm install -g @anthropic-ai/claude-code \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY scripts/ ./scripts/

ENV PYTHONUNBUFFERED=1 \
    DATA_DIR=/app/data

EXPOSE 8130

CMD ["python", "-m", "app.main"]
