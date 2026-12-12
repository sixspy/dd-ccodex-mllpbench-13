"""切口 13 · 段型 RTE · route_loop（mllpbench-13 已接线）。

主链路：MSH 路由自环帧禁升落地册。
院内定调（甲路径 · 无状态硬拒）：
  - MSH 收发站码（MSH-3/4 vs MSH-5/6）畸形自环帧当场硬拒；
  - 正式落地册（messages 表）零增，不保留自环载荷；
  - 拒收廊只记自环拒译明细（reason=msh_self_loop）；
  - 路由追踪不得再把死循环标成直达。
"""
from __future__ import annotations

CUT_ID = 13
SEG_TYPE = "RTE"
SLUG = "route_loop"
TITLE = "路由环仍记账"
SYMPTOM = "下一跳指回源仍记成功"
H3_AXIS = "环检测拒 vs 环廊挂起"
POLICY = "甲路径：报头自环无状态硬拒，落地册零增、不留载荷"


def wired() -> bool:
    return True


def fault_card() -> dict:
    return {
        "cut_id": CUT_ID,
        "seg_type": SEG_TYPE,
        "slug": SLUG,
        "title": TITLE,
        "symptom": SYMPTOM,
        "h3_axis": H3_AXIS,
        "wired": wired(),
        "policy": POLICY,
    }
