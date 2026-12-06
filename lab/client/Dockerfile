# client — เครื่องของ "ผู้ใช้" ใน lab ที่มี NTA จริง (build จาก root ของ repo ดู .dockerignore)
FROM python:3.12-slim

# เครื่องมือที่ NTA เรียกบน Linux + socat (ทางไป Ollama) + ca-certificates (เชื่อ CA ของ lab)
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        iputils-ping traceroute iproute2 socat ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/nta
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .

COPY lab/client/entrypoint.sh /entrypoint.sh
# httpx ใช้ certifi เป็นค่าเริ่มต้น → ชี้ให้ใช้ชุด CA ของระบบ (ที่มี CA ของ lab) แทน
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
# data/ ของ NTA (snapshot, แชทที่ /save) อยู่ใน container นี้ ไม่ปนกับของเครื่องจริง
WORKDIR /work
ENTRYPOINT ["sh", "/entrypoint.sh"]
CMD ["sleep", "infinity"]
