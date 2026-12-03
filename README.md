# NTA — Network Troubleshooting Agent

ผู้ช่วยแชทเรื่อง network ที่รันบนเครื่องเราเอง ใช้ local LLM (Ollama) — ฟรี, ข้อมูลไม่ออกนอกเครื่อง, ใช้ได้แม้เน็ตล่ม

> 🚧 กำลังพัฒนา — ดูแผนทั้งหมดใน [plan.md](plan.md)

## เริ่มต้นใช้งาน (Windows / PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
nta --help
```

ต้องมี [Ollama](https://ollama.com) และโมเดล `qwen3:8b` (`ollama pull qwen3:8b`)
