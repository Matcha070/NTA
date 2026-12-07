"""เทส lab/web_tunnel.py — ท่อจากเบราว์เซอร์บนเครื่องเรา ไปเว็บแชทใน client ของ lab (ไม่ต้องมี Docker)"""

import importlib.util
import socket
import sys
import threading
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "lab_web_tunnel", Path(__file__).parent.parent / "lab" / "web_tunnel.py"
)
wt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wt)

# แทน "docker exec ... socat": โปรแกรมที่อ่านจนจบแล้วตอบกลับเป็นตัวพิมพ์ใหญ่
UPPER = [sys.executable, "-c",
         "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read().upper())"]


def test_command_is_a_list_into_the_lab_client_only():
    cmd = wt.forward_cmd(8765)
    assert cmd == ["docker", "exec", "-i", "nta-lab-client-1", "socat", "-", "TCP:127.0.0.1:8765"]


def test_tunnel_listens_on_this_machine_only():
    server = wt.listen(0)
    try:
        assert server.getsockname()[0] == "127.0.0.1"
    finally:
        server.close()


def test_bytes_go_through_both_ways():
    server = wt.listen(0)
    port = server.getsockname()[1]
    threading.Thread(target=wt.serve, args=(server, UPPER), daemon=True).start()
    with socket.create_connection(("127.0.0.1", port), timeout=10) as c:
        c.sendall(b"GET / HTTP/1.1\r\n")
        c.shutdown(socket.SHUT_WR)  # บอกปลายทางว่าส่งครบแล้ว
        got = b""
        while chunk := c.recv(1024):
            got += chunk
    server.close()
    assert got == b"GET / HTTP/1.1\r\n".upper()
