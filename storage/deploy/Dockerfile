FROM python:3.12-slim
WORKDIR /service
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SALES_MODE=production
COPY deploy/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && pip check
COPY app app
COPY migrations migrations
COPY deploy/*.sql deploy/
COPY demo/02.sql deploy/operations.sql
USER 10001:10001
CMD ["uvicorn","app.api:app","--host","0.0.0.0","--no-proxy-headers","--limit-concurrency","64","--no-access-log"]
