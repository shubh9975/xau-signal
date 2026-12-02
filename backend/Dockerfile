FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY backtest ./backtest
RUN useradd -r -u 10001 appuser && chown -R appuser /srv
USER appuser
EXPOSE 8000
# One worker process per container: the engine runner holds in-process state.
# Scale API horizontally with ROLE=api + a single ROLE=worker, sharing REDIS_URL.
# --proxy-headers trusts X-Forwarded-* only from FORWARDED_ALLOW_IPS (uvicorn default 127.0.0.1). Never '*':
# the left-most X-Forwarded-For entry is client-controlled. On Render, CLIENT_IP_HEADER=true-client-ip is used.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --no-server-header --ws-ping-interval 20 --ws-ping-timeout 20 --ws-max-size 65536 --timeout-graceful-shutdown 20"]
