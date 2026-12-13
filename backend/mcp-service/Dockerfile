FROM python:3.14-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt
COPY devknowledge_mcp ./devknowledge_mcp
USER 65534:65534
CMD ["python", "-m", "devknowledge_mcp.server"]
