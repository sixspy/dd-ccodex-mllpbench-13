"""消息路由决策。"""

from __future__ import annotations

from dataclasses import dataclass

from mllpbench.hl7.scanner import Hl7Message
from mllpbench.router.msh_loop import (
    ROUTE_LOOP,
    detect_msh_self_loop,
)
from mllpbench.router.profiles import profile_for_type
from mllpbench.router.rules import default_next_hop, detect_route_loop, expand_hop_chain


@dataclass
class RouteDecision:
    accepted: bool
    next_hop: str
    profile_code: str
    issues: list[str]
    loop_detected: bool = False
    loop_kind: str = ""


class RouterEngine:
    def decide(self, msg: Hl7Message, *, source_facility: str) -> RouteDecision:
        message_type = msg.message_type()
        profile = profile_for_type(message_type)
        issues: list[str] = []
        loop_kind = ""

        # 第一优先级：MSH 报头收发站码自环（畸形自环帧，无状态硬拒）。
        is_self_loop, loop_issues, stations = detect_msh_self_loop(msg)
        if is_self_loop:
            issues.extend(loop_issues)
            loop_kind = "msh_self_loop"
            # 自环帧没有合法下一跳：回显为拒收廊而非任何业务站。
            return RouteDecision(
                accepted=False,
                next_hop="REJECT_CORRIDOR",
                profile_code=profile.code if profile is not None else "UNROUTED",
                issues=issues,
                loop_detected=True,
                loop_kind=loop_kind,
            )

        if profile is None:
            next_hop = default_next_hop(source_facility, message_type)
            return RouteDecision(
                accepted=False,
                next_hop=next_hop,
                profile_code="UNROUTED",
                issues=["unknown_message_type"],
            )
        hops = expand_hop_chain(source_facility, message_type)
        if detect_route_loop(hops):
            issues.append(ROUTE_LOOP)
            loop_kind = "route_loop"
        msh = msg.segment("MSH")
        if msh and len(msh.fields) > 11 and not msh.fields[11]:
            issues.append("version_gap")
        return RouteDecision(
            accepted=ROUTE_LOOP not in issues,
            next_hop=profile.next_hop,
            profile_code=profile.code,
            issues=issues,
            loop_detected=ROUTE_LOOP in issues,
            loop_kind=loop_kind,
        )
