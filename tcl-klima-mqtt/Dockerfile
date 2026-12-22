FROM python:3.11-alpine

WORKDIR /app
RUN pip install --no-cache-dir broadlink paho-mqtt

COPY bridge.py .

CMD ["python", "-u", "bridge.py"]
