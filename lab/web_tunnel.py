"""lab/web_tunnel.py — เปิดเว็บแชทที่รันใน client ของ lab จากเบราว์เซอร์บนเครื่องเรา (Phase 7)

ปัญหา: nta web ผูก 127.0.0.1 เสมอ (ตั้งใจ) → ใน container คือ 127.0.0.1 "ของ client"
เบราว์เซอร์บนเครื่องเราเข้าไม่ถึง และ docker -p ก็ช่วยไม่ได้ (port ไม่ได้ฟังบนการ์ดเครือข่าย)

ทางออก = ท่อ (tunnel) แบบ ssh -L / kubectl port-forward — ไม่ต้องเปิด nta web ออกเครือข่าย:
  เบราว์เซอร์ → 127.0.0.1:8775 (เครื่องเรา) → docker exec client socat → 127.0.0.1:8765 (ใน client)
- 1 การเชื่อมต่อของเบราว์เซอร์ = 1 "docker exec ... socat" ที่ส่ง byte ไป-กลับ
- ฟังแค่ 127.0.0.1 ของเครื่องเรา → คนที่ใช้ท่อได้ = คนที่สั่ง Docker บนเครื่องนี้ได้อยู่แล้ว
- Host ที่เบราว์เซอร์ส่งคือ 127.0.0.1:8775 → ผ่านด่าน Host/Origin ของ nta web ตามปกติ

ใช้ (lab เปิดอยู่ และใน client รัน nta web --no-open แล้ว):
  .\\.venv\\Scripts\\python.exe lab/web_tunnel.py      แล้วเปิด http://127.0.0.1:8775
"""

import socket
import subprocess
import sys
import threading

CLIENT = "nta-lab-client-1"
LOCAL_PORT = 8775  # ไม่ชน 8765 ของ nta web บนเครื่องเราเอง
REMOTE_PORT = 8765  # port ของ nta web ใน client
CHUNK = 64 * 1024


def forward_cmd(port: int = REMOTE_PORT) -> list[str]:
    """คำสั่งต่อเข้า 127.0.0.1:port ใน client — list ไม่ผ่าน shell"""
    return ["docker", "exec", "-i", CLIENT, "socat", "-", f"TCP:127.0.0.1:{port}"]


def listen(port: int = LOCAL_PORT) -> socket.socket:
    server = socket.socket()
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", port))  # เครื่องนี้เท่านั้น
    server.listen()
    return server


def _handle(conn: socket.socket, cmd: list[str]) -> None:
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, bufsize=0)

    def upstream() -> None:  # เบราว์เซอร์ → client
        try:
            while data := conn.recv(CHUNK):
                proc.stdin.write(data)
        except OSError:
            pass
        finally:
            try:
                proc.stdin.close()  # ส่งครบ → socat รู้ว่าฝั่งนี้จบแล้ว
            except OSError:
                pass

    threading.Thread(target=upstream, daemon=True).start()
    try:  # client → เบราว์เซอร์ (อ่านเท่าที่มา ไม่รอเต็มก้อน → สตรีม SSE ไหลทันที)
        while data := proc.stdout.read(CHUNK):
            conn.sendall(data)
    except OSError:
        pass
    finally:
        conn.close()
        proc.kill()
        proc.wait()


def serve(server: socket.socket, cmd: list[str] | None = None) -> None:
    """รับการเชื่อมต่อไปเรื่อยๆ จนกว่า server จะถูกปิด"""
    cmd = cmd or forward_cmd()
    while True:
        try:
            conn, _ = server.accept()
        except OSError:
            return
        threading.Thread(target=_handle, args=(conn, cmd), daemon=True).start()


def main() -> int:
    server = listen()
    print(f"🔌 ท่อพร้อม: http://127.0.0.1:{LOCAL_PORT} → nta web ใน {CLIENT} (Ctrl+C = ปิด)")
    try:
        serve(server)
    except KeyboardInterrupt:
        pass
    finally:
        server.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
