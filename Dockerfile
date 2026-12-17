# Needs Python >= 3.13: it supports TLS-PSK natively (the dishwasher listens on port 443)
FROM python:3.13-slim
RUN pip install --no-cache-dir websocket-client
WORKDIR /app
COPY app.py hc.py ./
COPY public ./public
ENV PORT=8080 DATA_DIR=/data
EXPOSE 8080
USER 1000:1000
CMD ["python", "-u", "app.py"]
