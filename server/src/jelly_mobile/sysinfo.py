"""Machine-state checks that explain slowness BEFORE it is mysterious.

Why this exists (17 Sep): the target Mac is shared by three accounts, two of
which run their own AI stacks — Ollama with 65GB and 43GB models, and ComfyUI —
and both park model weights in unified memory (they show up as *wired*, not as
any process's RSS, so Activity Monitor's process list looks innocent). When they
are loaded there is no room for Jelly's ~45GB; macOS pages Jelly's models out and
every GPU stage crawls (MT first token 0.3s -> 4-14s, ASR 0.25s -> 1s). Nothing
in Jelly's own code is different in those moments, so the operator has to be
told what IS different, at startup, in their own words.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass

_PAGE = 16384                     # Apple silicon VM page


@dataclass(frozen=True)
class MemoryState:
    total_gb: float
    wired_gb: float               # held resident by SOMEONE (GPU models are wired)
    free_gb: float                # free + speculative
    swap_used_gb: float


def memory_state() -> MemoryState:
    vm = subprocess.run(["vm_stat"], capture_output=True, text=True).stdout
    pages: dict[str, int] = {}
    for line in vm.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            v = v.strip().rstrip(".")
            if v.isdigit():
                pages[k.strip()] = int(v)
    total = int(subprocess.run(["sysctl", "-n", "hw.memsize"],
                               capture_output=True, text=True).stdout.strip())
    swap = subprocess.run(["sysctl", "-n", "vm.swapusage"],
                          capture_output=True, text=True).stdout
    swap_used = 0.0
    parts = swap.split()
    if "used" in parts:
        swap_used = _mb(parts[parts.index("used") + 2]) / 1024
    gb = lambda p: p * _PAGE / 1024**3
    return MemoryState(
        total_gb=total / 1024**3,
        wired_gb=gb(pages.get("Pages wired down", 0)),
        free_gb=gb(pages.get("Pages free", 0) + pages.get("Pages speculative", 0)),
        swap_used_gb=swap_used,
    )


def _mb(s: str) -> float:
    s = s.rstrip(",")
    if s.endswith("M"):
        return float(s[:-1])
    if s.endswith("G"):
        return float(s[:-1]) * 1024
    if s.endswith("K"):
        return float(s[:-1]) / 1024
    return float(s)


def headroom_warning(need_gb: float, state: MemoryState | None = None) -> str | None:
    """A plain-Thai warning if `need_gb` will not fit comfortably, else None.

    "Comfortably" = free memory (what nobody is using) plus a margin; wired
    memory is what will NOT move, so it is the number that predicts trouble.
    """
    st = state or memory_state()
    others_wired = st.wired_gb        # Jelly has not loaded yet when this runs
    room = st.total_gb - others_wired
    lines = []
    if room < need_gb * 1.3:
        lines.append(
            f"⚠️  ความจำไม่พอ: มีโปรแกรมอื่นล็อกความจำไว้ {others_wired:.0f} GB จาก "
            f"{st.total_gb:.0f} GB (เหลือ {room:.0f} GB แต่ Jelly ต้องการ ~{need_gb:.0f} GB)")
        lines.append(
            "    → ระบบจะช้า 5-20 เท่า (แปล 4-14 วิ แทน 0.3 วิ) เพราะโมเดลถูกไล่ไป swap")
        lines.append(
            "    → ตัวการที่พบบ่อยในเครื่องนี้: Ollama/open-webui (user Sharp) และ ComfyUI "
            "(user khunliang) — ปิดหรือรอให้โมเดลของเขาหมดอายุ (Ollama: 5 นาทีหลังใช้)")
    if st.swap_used_gb > 8:
        lines.append(
            f"⚠️  swap ถูกใช้ไปแล้ว {st.swap_used_gb:.0f} GB — เครื่องเคยล้นความจำมาก่อน "
            "ถ้าช้าให้รีสตาร์ทเครื่องหนึ่งครั้งเพื่อล้าง")
    return "\n".join(lines) if lines else None
