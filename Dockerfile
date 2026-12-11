# Minimal Python 3.11 image; installing requirements also provides the dashboard runtime.
FROM python:3.11-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LLM_PROVIDER=mock
COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN python -m disruption_desk.seed_data
EXPOSE 8501
CMD ["streamlit", "run", "disruption_desk/dashboard.py", "--server.address=0.0.0.0", "--server.headless=true"]
