FROM python:3.12-slim

WORKDIR /app

# Install runtime deps. lxml needs libxml2/libxslt headers; the slim image
# already has libc and zlib which is enough for everything else.
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libxml2-dev libxslt1-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# init_db() creates the DB + seeds on first boot. uploads/, backups/, logs/
# are created at startup, so no need to declare volumes here.
EXPOSE 5000
CMD ["python", "app.py"]
