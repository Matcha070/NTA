"""tool_schemas — "เมนู" ที่ส่งให้โมเดลทุกรอบ: tool ชื่ออะไร ทำอะไร รับ argument อะไร

แนวคิด:
- รูปแบบ OpenAI function calling: {"type": "function", "function": {name, description, parameters}}
- ขอบเขต (minimum/maximum/enum) ใน schema = แค่บอกโมเดล — ตัว tool + validation.py ยังตรวจเองเสมอ
  (เมนูบอกลูกค้าว่าสั่งอะไรได้ แต่ครัวยังตรวจวัตถุดิบเอง)
- lazy groups: เริ่มที่ core แล้วโมเดลเปิดกลุ่มอื่นด้วย enable_tools — โมเดลเล็กเห็น tool น้อย = สับสนน้อย
- description เป็นภาษาอังกฤษ (โมเดลเล็กทำตามคำสั่งอังกฤษแม่นกว่า) · ไม่เปิดให้ตั้ง timeout
"""

from nta.models import PLAN_STEPS_MAX, PLAN_STEPS_MIN
from nta.monitor import EVERY_MIN_S, HOURS_MAX
from nta.tools.connectivity.dns_check import RECORD_TYPES
from nta.tools.connectivity.http import SCHEMES
from nta.tools.history.monitor_results import HOURS_MAX as RESULTS_HOURS_MAX
from nta.tools.history.snapshots import LIST_MAX
from nta.tools.knowledge.lookup import QUESTION_MAX
from nta.validation import HOPS_MAX, LABEL_MAX, MONITOR_MAX_S, MONITOR_MIN_S, PING_COUNT_MAX

# ลำดับในแต่ละกลุ่ม = ลำดับที่ส่งให้โมเดล (core มาก่อนเสมอ)
GROUPS: dict[str, tuple[str, ...]] = {
    "core": (
        "get_interfaces", "get_default_gateway", "wifi_info", "ping_host", "dns_lookup",
        # เทียบเครือข่าย + ดูผลเก่า — ลองกับ qwen3:8b: อยู่หลัง enable_tools แล้วโมเดลไม่รู้ว่ามี
        # → ถามกลับ / พูดว่า "กำลังวัด" แต่ไม่เรียก / หยิบ tool ที่มองเห็นมาตอบแทน
        "run_test_suite", "list_snapshots", "compare_snapshots", "get_monitor_results",
        "lookup_concept",  # คำถามความรู้มาได้ตั้งแต่ข้อความแรก
        "diagnose",  # rule engine (12/12 ใน lab) — ต้องมองเห็นตั้งแต่แรก
        "enable_tools", "report_plan", "show_report",
    ),
    "connectivity": ("captive_portal_check", "tcp_port_check", "http_check", "traceroute"),
    "performance": (
        "latency_monitor", "segment_latency", "tcp_latency", "network_usage", "dns_benchmark",
        "bandwidth_test", "bufferbloat_test",
    ),
    "nat": ("stun_nat_check", "public_ip_info"),
    "history": ("start_monitor",),  # เบื้องหลังหลายชั่วโมง + ถามยืนยันเสมอ
}

# ---------- ชิ้นส่วน argument ที่ใช้ซ้ำ ----------
TARGET = {"type": "string", "description": "IPv4/IPv6 address or hostname, e.g. github.com"}
OPTIONAL_TARGET = {**TARGET, "description": TARGET["description"] + " (optional)"}
PORT = {"type": "integer", "minimum": 1, "maximum": 65535, "description": "one TCP port"}
DURATION = {
    "type": "integer", "minimum": MONITOR_MIN_S, "maximum": MONITOR_MAX_S,
    "description": "seconds to measure",
}
CONFIRM = " Uses a lot of data; NTA asks the user to confirm first."
LABEL = {"type": "string", "maxLength": LABEL_MAX,
         "description": "short name for this network, e.g. dorm, hotspot"}


def _tool(name: str, description: str, properties: dict | None = None,
          required: tuple[str, ...] = ()) -> dict:
    parameters: dict = {"type": "object", "properties": properties or {}}
    if required:
        parameters["required"] = list(required)
    return {
        "type": "function",
        "function": {"name": name, "description": description, "parameters": parameters},
    }


_ALL = [
    # ---------- core ----------
    _tool("get_interfaces", "List network adapters, their IP addresses, and detect 169.254.x.x "
          "(DHCP failed)."),
    _tool("get_default_gateway", "Find the router (default gateway) IP address."),
    _tool("wifi_info", "Wi-Fi or cable? SSID, signal (dBm), band 2.4/5/6 GHz, channel, link rate."),
    _tool("ping_host", "Ping a host: reachable?, latency, packet loss. ICMP may be blocked even "
          "when the host works.",
          {"target": TARGET,
           "count": {"type": "integer", "minimum": 1, "maximum": PING_COUNT_MAX}},
          ("target",)),
    _tool("dns_lookup", "Resolve a name with the system DNS and with 1.1.1.1, and compare.",
          {"target": {"type": "string",  # eval: โมเดลใส่ IP 2/4 รอบ → error
                      "description": "a hostname such as github.com — not an IP address"},
           "record": {"type": "string", "enum": list(RECORD_TYPES)}},
          ("target",)),
    _tool("diagnose", "NTA's tested checks + diagnosis (root cause first) for a described "
          "problem. kind=connect: site/internet will not open. kind=slow: slow, lag, ping, "
          "stutter, game/voice cannot connect.",
          {"kind": {"type": "string", "enum": ["connect", "slow"]},
           "target": OPTIONAL_TARGET},
          ("kind",)),
    _tool("lookup_concept", "Search NTA's Thai knowledge base for a networking concept (latency, "
          "jitter, packet loss, NAT, ...). Returns the best page in full; base your answer on it.",
          {"question": {"type": "string", "maxLength": QUESTION_MAX,
                        "description": "the user's question or the concept name, in the user's words"}},
          ("question",)),
    _tool("enable_tools", "Unlock more tool groups for the next steps: connectivity (TCP, HTTPS, "
          "traceroute, captive portal), performance (latency, speed), nat (UDP/NAT for games), "
          "history (background monitor for hours).",
          {"groups": {"type": "array",
                      "items": {"type": "string", "enum": [g for g in GROUPS if g != "core"]}}},
          ("groups",)),
    _tool("report_plan", "Show the user your investigation plan before you start (for 3+ tool "
          "calls). Call again if results change the plan. Write purpose in Thai.",
          {"understood_as": {"type": "string",
                             "description": "what you understood the user wants, in Thai"},
           "steps": {"type": "array", "minItems": PLAN_STEPS_MIN, "maxItems": PLAN_STEPS_MAX,
                     "items": {"type": "object",
                               "properties": {"action": {"type": "string",
                                                         "description": "tool name or ask_user"},
                                              "purpose": {"type": "string"}},
                               "required": ["action", "purpose"]}}},
          ("understood_as", "steps")),
    _tool("show_report", "When the investigation reaches a conclusion, show the user a summary "
          "card. Write in Thai; every number must come from tool results.",
          {"title": {"type": "string"},
           "findings": {"type": "array", "minItems": 1, "items": {"type": "string"},
                        "description": "what the tools showed, with real numbers"},
           "likely_cause": {"type": "string", "description": "omit if unclear"},
           "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
           "recommendations": {"type": "array", "minItems": 1, "items": {"type": "string"}},
           "beginner_explanation": {"type": "string",
                                    "description": "2-3 simple sentences for a beginner"}},
          ("title", "findings", "confidence", "recommendations", "beginner_explanation")),
    # ---------- connectivity ----------
    _tool("captive_portal_check", "Check whether this network needs a login page "
          "(hotel/dorm/cafe Wi-Fi)."),
    _tool("tcp_port_check", "Try one TCP connection to host:port: open, refused or timeout.",
          {"target": TARGET, "port": PORT}, ("target", "port")),
    _tool("http_check", "Open a website: TLS certificate, HTTP status, response time, redirects.",
          {"target": TARGET, "scheme": {"type": "string", "enum": list(SCHEMES)}},
          ("target",)),
    _tool("traceroute", "Show each hop on the path to a host and where latency jumps.",
          {"target": TARGET,
           "hops": {"type": "integer", "minimum": 1, "maximum": HOPS_MAX}},
          ("target",)),
    # ---------- performance ----------
    _tool("latency_monitor", "Ping once per second for a while: median, p95, jitter, loss, spikes.",
          {"target": TARGET, "duration": DURATION}, ("target",)),
    _tool("segment_latency", "Measure router, 1.1.1.1 and the target at the same time to find "
          "which segment (A Wi-Fi/LAN, B ISP, C distance/server) adds the delay.",
          {"target": OPTIONAL_TARGET, "duration": DURATION}),
    _tool("tcp_latency", "Latency by timing TCP handshakes; use when ping (ICMP) is blocked.",
          {"target": TARGET, "port": PORT,
           "count": {"type": "integer", "minimum": 1, "maximum": PING_COUNT_MAX}},
          ("target",)),
    _tool("network_usage", "How many Mbps this computer is using right now (5 s sample)."),
    _tool("dns_benchmark", "Time the system DNS vs 1.1.1.1, 8.8.8.8 and 9.9.9.9.",
          {"target": OPTIONAL_TARGET}),
    _tool("bandwidth_test", "Download/upload speed test in Mbps." + CONFIRM),
    _tool("bufferbloat_test", "Latency idle vs while the line is full; grade A-F." + CONFIRM),
    # ---------- nat ----------
    _tool("stun_nat_check", "Can UDP get out? NAT type (cone/symmetric) for games and voice chat."),
    _tool("public_ip_info", "Which ISP/organisation owns this public IP. Sends the IP to an outside "
          "service; NTA asks the user to confirm first."),
    # ---------- history ----------
    _tool("run_test_suite", "Run the standard measurement set on the current network (~40 s) and "
          "save it under a label such as dorm or hotspot, for compare_snapshots later.",
          {"label": LABEL, "target": OPTIONAL_TARGET,
           "include_bandwidth": {"type": "boolean",
                                 "description": "also run a speed test (~300 MB); NTA asks the "
                                                "user to confirm first"}},
          ("label",)),
    _tool("list_snapshots", "List saved measurements (label, time, target), newest first.",
          {"limit": {"type": "integer", "minimum": 1, "maximum": LIST_MAX}}),
    _tool("compare_snapshots", "Compare the latest saved measurements of two labels: numbers, "
          "which is better, and warnings when the comparison is unfair. Quote its numbers.",
          {"label_a": LABEL, "label_b": LABEL}, ("label_a", "label_b")),
    _tool("start_monitor", "Measure latency/jitter/loss to a target every N minutes for M hours in "
          "the background, to find bad times of day. Only one at a time; NTA asks the user to "
          "confirm first.",
          {"label": LABEL, "target": TARGET,
           "every": {"type": "string", "pattern": r"^\d+[smh]$",
                     "description": f"interval such as 10m or 1h (at least {EVERY_MIN_S // 60}m)"},
           "hours": {"type": "number", "exclusiveMinimum": 0, "maximum": HOURS_MAX},
           "duration": DURATION},
          ("label", "target")),
    _tool("get_monitor_results", "Hour-by-hour summary of a monitor: worst and best hour with "
          "median, p95, loss and failed rounds. Use it to answer which time is worst.",
          {"label": LABEL,
           "hours": {"type": "number", "exclusiveMinimum": 0, "maximum": RESULTS_HOURS_MAX,
                     "description": "look back this many hours from the latest round"}},
          ("label",)),
]
SCHEMAS: dict[str, dict] = {s["function"]["name"]: s for s in _ALL}


def schemas_for(groups: set[str]) -> list[dict]:
    """schema ของกลุ่มที่เปิดอยู่ — core ก่อนเสมอ แล้วตามลำดับใน GROUPS · ชื่อกลุ่มที่ไม่รู้จัก = ข้าม"""
    wanted = {"core"} | groups
    return [SCHEMAS[n] for g, tools in GROUPS.items() if g in wanted for n in tools]
