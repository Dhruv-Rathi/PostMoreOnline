FROM python:3.14-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py ./
COPY postmore/ postmore/
COPY static/ static/
ENV HOST=0.0.0.0 PORT=8080 POSTMORE_DB=/data/postmore.db PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python", "app.py"]
