#!/bin/sh
# ตั้งเครื่อง client ให้เหมือนคอมในบ้าน แล้วค่อยรันคำสั่งหลัก
set -e

# gateway = router ของ lab (แทน .254 ของ Docker ที่ออกเน็ตจริงได้)
ip route replace default via 192.168.50.1

# DNS = DNS ของบ้านใน lab (แทน DNS ภายในของ Docker 127.0.0.11)
echo "nameserver 192.168.50.53" > /etc/resolv.conf

# เชื่อ CA ของ lab → ขั้น HTTPS ของ nta check ผ่านเหมือนเว็บจริง
if [ -f /pki/ca.crt ]; then
    cp /pki/ca.crt /usr/local/share/ca-certificates/nta-lab-ca.crt
    update-ca-certificates > /dev/null 2>&1
fi

# ทางไป Ollama: NTA คุยกับ localhost:11434 เหมือนบนเครื่องจริง → ส่งต่อไป ollama-proxy ใน lan
socat TCP-LISTEN:11434,bind=127.0.0.1,fork,reuseaddr TCP:192.168.50.5:11434 &

exec "$@"
