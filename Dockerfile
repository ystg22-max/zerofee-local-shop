# ZeroFee Local Shop — SoloHost app image.
# One pure-Python dependency; no compiler, no build step, no shell in the image.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080 \
    DATA_DIR=/data

WORKDIR /opt/shop

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# Products, orders and download tokens live in /data (a named volume).
RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin shop \
    && mkdir -p /data/files \
    && chown -R shop:shop /opt/shop /data
USER shop

VOLUME ["/data"]
EXPOSE 8080

# Listens on 0.0.0.0 *inside* the container; the compose file publishes it only
# on the host loopback, so the shop is never exposed to the network.
HEALTHCHECK --interval=30s --timeout=5s --start-period=8s --retries=3 \
    CMD python3 -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/health',timeout=3)" || exit 1

CMD ["python3", "-u", "-m", "app.server"]
