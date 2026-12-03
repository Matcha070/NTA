"""แปลงชื่อเป็น IP ด้วย resolver ของระบบ — ใช้ร่วมกันหลาย tool (ping, tcp, ...)"""

import ipaddress
import socket


def resolve_host(host: str) -> str:
    """คืน IP (เลือก IPv4 ก่อน) — raise OSError ถ้าแปลงชื่อไม่ได้

    host ต้องผ่าน validate_target มาแล้ว
    """
    try:
        ipaddress.ip_address(host.split("%")[0])
        return host  # เป็น IP อยู่แล้ว
    except ValueError:
        pass
    infos = socket.getaddrinfo(host, None)
    v4 = [i[4][0] for i in infos if i[0] == socket.AF_INET]
    return v4[0] if v4 else infos[0][4][0]
