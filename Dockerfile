# One container: FastAPI API + static frontend. Works on Cloud Run, Render, HF Spaces, Railway.
FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY desk desk
COPY api api
COPY web web
COPY server.py .
# run as an unprivileged user
RUN useradd --create-home kavach
USER kavach
ENV PORT=8080
EXPOSE 8080
CMD ["sh", "-c", "uvicorn server:app --host 0.0.0.0 --port ${PORT} --proxy-headers"]
