# 센서 MQTT → 서비스 REST 임시 중계기 (S15P31B104-205). 분석 서버가 생기면 없앤다.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY bridge.py .
USER nobody
CMD ["python", "bridge.py"]
