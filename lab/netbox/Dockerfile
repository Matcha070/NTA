# netbox — image กลางของเครื่องใน lab ที่ไม่ใช่ NTA (router, "อินเทอร์เน็ต", DNS, ...)
# ติดตั้งเครื่องมือตอน build เท่านั้น: เครือข่ายใน lab ปิดตาย (internal) ออกเน็ตจริงไม่ได้
FROM alpine:3.22

RUN apk add --no-cache \
        iproute2 iproute2-tc iptables \
        iputils-ping traceroute bind-tools \
        dnsmasq socat nginx openssl coturn

CMD ["sleep", "infinity"]
