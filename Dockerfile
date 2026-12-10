FROM python:3.13-slim
WORKDIR /app
RUN mkdir /data && chown 10001:10001 /data
COPY app.py .
ENV DB_PATH=/data/rental.sqlite3 PYTHONUNBUFFERED=1
USER 10001:10001
EXPOSE 8000
CMD ["python", "app.py"]
