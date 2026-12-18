ARG PI_PYTHON_BASE=python:3.12-slim
FROM ${PI_PYTHON_BASE}
ENV TZ=Asia/Shanghai PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.txt /srv/requirements.txt
RUN pip install --no-cache-dir --disable-pip-version-check -r /srv/requirements.txt && pip check
COPY scripts/ /srv/
COPY skills/invoice-ledger/scripts/ /srv/
RUN mkdir -p /srv/dashboard && python -B -c "import serve_dashboard, chat_archive_sync, psycopg"
EXPOSE 8000
CMD ["python3", "-u", "/srv/serve_dashboard.py", "--ledger", "/data/finance/报销/报销台账.xlsx", "--root", "/srv/dashboard", "--port", "8000", "--auth-check-url", "http://backend:8080/api/me"]
