FROM python:3.13-slim

WORKDIR /app
COPY . .

RUN pip install --no-cache-dir ".[imaging,web]"

ENV MRI_ALLOWED_ORIGINS=https://wilsonwu-ai.github.io
EXPOSE 10000

CMD ["uvicorn", "scripts.mri_server:app", "--host", "0.0.0.0", "--port", "10000"]
