FROM python:3.14-slim AS runtime

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY requirements.txt ./
RUN pip install --no-cache-dir --require-hashes -r requirements.txt \
    && useradd --system --uid 10001 --create-home mcp \
    && mkdir -p /var/lib/devknowledge-mcp \
    && chown mcp:mcp /var/lib/devknowledge-mcp

COPY devknowledge_mcp ./devknowledge_mcp

USER 10001:10001

CMD ["python", "-m", "devknowledge_mcp.server"]
