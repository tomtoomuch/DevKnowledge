FROM python:3.14-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN mkdir /state && chown 65534:65534 /state
COPY server.py parsers.py ./
USER 65534:65534
CMD ["python", "server.py"]
