FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY service.py /app/service.py
USER 10001:10001
EXPOSE 8443
CMD ["python", "/app/service.py"]
