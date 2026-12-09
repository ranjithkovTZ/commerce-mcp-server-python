FROM python:3.13-slim

# Unbuffered so print() audit lines reach Cloud Run logs immediately.
ENV PYTHONUNBUFFERED=1 PORT=8080

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src/ src/

RUN useradd --create-home app
USER app

CMD ["python", "src/server.py"]
