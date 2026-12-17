FROM python:3.12-slim
ENV TZ=Asia/Shanghai PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.txt /srv/requirements.txt
RUN pip install --no-cache-dir -r /srv/requirements.txt
COPY scripts/ /srv/
COPY skills/invoice-ledger/scripts/ /srv/
EXPOSE 8000
CMD ["python3", "-u", "/srv/serve_dashboard.py", "--ledger", "/data/finance/报销/报销台账.xlsx", "--root", "/srv/dashboard", "--port", "8000", "--auth-check-url", "http://backend:8080/api/me"]
