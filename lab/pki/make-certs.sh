#!/bin/sh
# สร้าง CA ของ lab + ใบรับรองของเว็บใน lab ลง /pki (Docker volume) — ใบไหนมีแล้วข้าม
# CA นี้มีแค่ใน lab: client ของ lab เชื่อมันเพื่อให้ขั้น HTTPS ผ่าน · key ไม่เข้า git
# ออกใบให้เฉพาะชื่อ *.lab.test ของเราเอง (ไม่ทำใบปลอมของโดเมนจริง)
set -e
cd /pki

if [ ! -f ca.crt ]; then
    openssl req -x509 -newkey rsa:2048 -nodes -days 3650 \
        -subj "/CN=NTA Lab CA" -keyout ca.key -out ca.crt
    chmod 644 ca.crt
    echo "pki: สร้าง CA แล้ว"
fi

# issue <ไฟล์> <ชื่อเว็บ> → <ไฟล์>.crt + <ไฟล์>.key
issue() {
    [ -f "$1.crt" ] && { echo "pki: มี $2 แล้ว ข้าม"; return 0; }
    openssl req -newkey rsa:2048 -nodes -subj "/CN=$2" -keyout "$1.key" -out "$1.csr"
    cat > "$1.ext" <<EOF
subjectAltName = DNS:$2
basicConstraints = CA:FALSE
keyUsage = digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid,issuer
EOF
    openssl x509 -req -in "$1.csr" -CA ca.crt -CAkey ca.key -CAcreateserial \
        -days 365 -extfile "$1.ext" -out "$1.crt"
    chmod 644 "$1.crt"
    echo "pki: ออกใบรับรอง $2 แล้ว"
}

issue web web.lab.test
issue speed speed.lab.test  # speed server ของ lab (แทน speed.cloudflare.com)
