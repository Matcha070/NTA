"""ทะเบียน tools — เรียกได้เฉพาะชื่อที่อยู่ในนี้ (allowlist)"""

from collections.abc import Callable

from nta.models import ToolResult
from nta.tools.connectivity.captive_portal import captive_portal_check
from nta.tools.connectivity.dns_check import dns_lookup
from nta.tools.connectivity.gateway import get_default_gateway
from nta.tools.connectivity.http import http_check
from nta.tools.connectivity.interfaces import get_interfaces
from nta.tools.connectivity.ping import ping_host
from nta.tools.connectivity.tcp import tcp_port_check
from nta.tools.connectivity.traceroute import traceroute
from nta.tools.connectivity.wifi import wifi_info
from nta.tools.diagnose import diagnose
from nta.tools.history.background import start_monitor
from nta.tools.history.monitor_results import get_monitor_results
from nta.tools.history.snapshots import compare_snapshots, list_snapshots
from nta.tools.history.suite import run_test_suite
from nta.tools.knowledge.lookup import lookup_concept
from nta.tools.nat.public_ip import public_ip_info
from nta.tools.nat.stun import stun_nat_check
from nta.tools.performance.bandwidth import bandwidth_test
from nta.tools.performance.bufferbloat import bufferbloat_test
from nta.tools.performance.dns_bench import dns_benchmark
from nta.tools.performance.latency import latency_monitor
from nta.tools.performance.segment import segment_latency
from nta.tools.performance.tcp_latency import tcp_latency
from nta.tools.performance.usage import network_usage

TOOL_REGISTRY: dict[str, Callable[..., ToolResult]] = {
    "get_interfaces": get_interfaces,
    "wifi_info": wifi_info,
    "get_default_gateway": get_default_gateway,
    "ping_host": ping_host,
    "captive_portal_check": captive_portal_check,
    "dns_lookup": dns_lookup,
    "tcp_port_check": tcp_port_check,
    "http_check": http_check,
    "traceroute": traceroute,
    # performance
    "latency_monitor": latency_monitor,
    "segment_latency": segment_latency,
    "tcp_latency": tcp_latency,
    "network_usage": network_usage,
    "dns_benchmark": dns_benchmark,
    "bandwidth_test": bandwidth_test,  # ⚠️ ต้องผ่าน confirm.py ก่อน
    "bufferbloat_test": bufferbloat_test,  # ⚠️
    # nat
    "stun_nat_check": stun_nat_check,
    "public_ip_info": public_ip_info,  # ⚠️ ส่ง IP ออกไปบริการภายนอก
    # history
    "run_test_suite": run_test_suite,  # ⚠️ เฉพาะ include_bandwidth=true
    "list_snapshots": list_snapshots,
    "compare_snapshots": compare_snapshots,
    "start_monitor": start_monitor,  # ⚠️ ทำงานเบื้องหลังหลายชั่วโมง
    "get_monitor_results": get_monitor_results,
    # knowledge
    "lookup_concept": lookup_concept,  # อ่าน docs/kb อย่างเดียว
    # rule engine (nta check/perf --summary) เป็น tool ตัวเดียว — tool เบาทั้งหมด
    "diagnose": diagnose,
}
