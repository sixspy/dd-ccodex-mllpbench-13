"""接收管线：MLLP 解帧 → HL7 扫描 → 路由 → 落册。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from mllpbench.framing.mllp_codec import MllpFrameError, unwrap_lenient, wrap_hl7_body
from mllpbench.framing.stream_scanner import scan_stream
from mllpbench.hl7.scanner import Hl7ScanError, scan_message
from mllpbench.hl7.validators import (
    validate_ack_code,
    validate_obr_chain,
    validate_pid_registered,
    validate_structure,
    validate_version,
)
from mllpbench.ledger.book import LandingBook
from mllpbench.ledger.status_codes import IN_TRANSIT, LANDED, REJECTED
from mllpbench.router.engine import RouterEngine
from mllpbench.router.msh_loop import detect_msh_self_loop
from mllpbench.settings import QUEUE_HARD_LIMIT, QUEUE_SOFT_LIMIT
from mllpbench.store.repos import PatientRepo, QueueStatsRepo, RejectRepo, dumps_issues

# 自环帧拒译原因码（拒收廊 reason 列），正式落地册对此类帧零增。
REJECT_REASON_MSH_SELF_LOOP = "msh_self_loop"
REJECT_REASON_HL7_SCAN = "hl7_scan"
REJECT_REASON_ROUTE_OR_VALIDATE = "route_or_validate"


@dataclass
class IngestReport:
    frames: int = 0
    message_id: int | None = None
    control_id: str = ""
    status: str = ""
    issues: list[str] = field(default_factory=list)
    route_profile: str = ""
    next_hop: str = ""
    hard_rejected: bool = False
    loop_kind: str = ""


class IngestPipeline:
    def __init__(self, store) -> None:
        self.store = store
        self.book = LandingBook(store)
        self.patients = PatientRepo(store)
        self.rejects = RejectRepo(store)
        self.queue = QueueStatsRepo(store)
        self.router = RouterEngine()

    def ingest_bytes(self, blob: bytes, *, source_facility: str = "LAB") -> list[IngestReport]:
        scan = scan_stream(blob)
        reports: list[IngestReport] = []
        for frame in scan.frames:
            reports.append(self.ingest_text(frame.text(), source_facility=source_facility))
        if scan.issues and not reports:
            rep = IngestReport(issues=scan.issues)
            reports.append(rep)
        return reports

    def ingest_text(self, text: str, *, source_facility: str = "LAB") -> IngestReport:
        report = IngestReport()
        try:
            msg = scan_message(text)
        except Hl7ScanError as err:
            report.issues.append(str(err))
            self.rejects.add("", REJECT_REASON_HL7_SCAN, str(err))
            report.status = REJECTED
            report.hard_rejected = True
            return report
        control_id = msg.control_id()
        report.control_id = control_id

        # 甲路径（无状态硬拒）：MSH 收发站码畸形自环帧在任何落地册写入
        # 之前拦下——messages 表零增、不保留自环载荷，仅记拒译明细。
        is_self_loop, loop_issues, stations = detect_msh_self_loop(msg)
        if is_self_loop:
            report.issues.extend(loop_issues)
            report.route_profile = "SELF_LOOP_BLOCKED"
            report.next_hop = "REJECT_CORRIDOR"
            report.status = REJECTED
            report.hard_rejected = True
            report.loop_kind = "msh_self_loop"
            detail = {
                "issues": loop_issues,
                "source_facility": source_facility,
                "stations": {
                    "sending_app": stations.sending_app if stations else "",
                    "sending_facility": stations.sending_facility if stations else "",
                    "receiving_app": stations.receiving_app if stations else "",
                    "receiving_facility": stations.receiving_facility if stations else "",
                },
                # 只记字节长度等取证元数据，不保留自环载荷本身。
                "payload_byte_size": len(text.encode("utf-8")),
                "message_type": msg.message_type(),
            }
            self.rejects.add(
                control_id,
                REJECT_REASON_MSH_SELF_LOOP,
                json.dumps(detail, ensure_ascii=False),
            )
            return report

        report.issues.extend(msg.issues)
        report.issues.extend(validate_structure(msg))
        report.issues.extend(validate_version(msg))
        report.issues.extend(validate_pid_registered(msg, self.patients.all_ids()))
        report.issues.extend(validate_obr_chain(msg))
        decision = self.router.decide(msg, source_facility=source_facility)
        report.route_profile = decision.profile_code
        report.next_hop = decision.next_hop
        report.issues.extend(decision.issues)
        depth = self.book.messages.count_in_transit()
        self.queue.bump_depth(depth + 1)
        if depth >= QUEUE_SOFT_LIMIT:
            report.issues.append("quota_soft")
        if depth >= QUEUE_HARD_LIMIT:
            report.issues.append("quota_hard")
        status = IN_TRANSIT if decision.accepted else REJECTED
        if decision.accepted and not report.issues:
            status = LANDED
        message_id = self.book.record_inbound(
            control_id=control_id or f"anon-{len(text)}",
            message_type=msg.message_type(),
            payload_text=text,
            route_profile=decision.profile_code,
            status=status,
            issues_json=dumps_issues(report.issues),
        )
        report.message_id = message_id
        report.status = status
        if status == REJECTED:
            self.rejects.add(control_id, REJECT_REASON_ROUTE_OR_VALIDATE, json.dumps(report.issues, ensure_ascii=False))
        return report

    def ingest_ack_only(self, text: str) -> IngestReport:
        report = IngestReport()
        try:
            msg = scan_message(text)
        except Hl7ScanError as err:
            report.issues.append(str(err))
            return report
        msa = msg.segment("MSA")
        if msa is None:
            report.issues.append("ack_without_msa")
        else:
            code = msa.fields[1] if len(msa.fields) > 1 else ""
            report.issues.extend(validate_ack_code(code))
        control_id = msg.control_id()
        report.control_id = control_id
        parent = self.book.by_control(control_id)
        if parent is None:
            report.issues.append("ack_without_msg")
        return report

    def wrap_preview(self, text: str) -> dict:
        try:
            raw = wrap_hl7_body(text)
        except MllpFrameError as err:
            return {"ok": False, "error": str(err)}
        frame, rest, warnings = unwrap_lenient(raw)
        return {
            "ok": True,
            "byte_length": len(raw),
            "warnings": warnings,
            "rest_length": len(rest),
            "frame_bytes": len(frame.payload) if frame else 0,
        }
