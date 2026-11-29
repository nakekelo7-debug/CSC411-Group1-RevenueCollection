FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY web web
COPY schemas schemas
ENV PORT=8000 RCS_DATA_DIR=/srv/data
EXPOSE 8000
CMD ["sh", "-c", "RCS_PEER_BASE_URL=${RCS_PEER_BASE_URL:-http://127.0.0.1:$PORT} uvicorn app.main:app --host 0.0.0.0 --port $PORT"]
