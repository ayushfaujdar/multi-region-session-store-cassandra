FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt requirements-cassandra.txt .
RUN pip install --no-cache-dir -r requirements.txt -r requirements-cassandra.txt
COPY app ./app
COPY run.py .
EXPOSE 5000
CMD ["python", "run.py"]
