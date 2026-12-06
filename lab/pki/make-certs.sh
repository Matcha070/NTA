#!/bin/sh
# สร้าง CA ของ lab + ใบรับรองของ web.lab.test ลง /pki (Docker volume) — ทำครั้งเดียว มีแล้วข้าม
# CA นี้มีแค่ใน lab: client ของ lab เชื่อมันเพื่อให้ขั้น HTTPS ของ nta check ผ่าน · key ไม่เข้า git
set -e
cd /pki
if [ -f web.crt ]; then
    echo "pki: มีใบรับรองแล้ว ข้าม"
    exit 0
fi

openssl req -x509 -newkey rsa:2048 -nodes -days 3650 \
    -subj "/CN=NTA Lab CA" -keyout ca.key -out ca.crt

openssl req -newkey rsa:2048 -nodes -subj "/CN=web.lab.test" -keyout web.key -out web.csr
cat > web.ext <<'EOF'
subjectAltName = DNS:web.lab.test
basicConstraints = CA:FALSE
keyUsage = digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid,issuer
EOF
openssl x509 -req -in web.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
    -days 365 -extfile web.ext -out web.crt

chmod 644 ca.crt web.crt
echo "pki: สร้าง CA + ใบรับรอง web.lab.test แล้ว"
