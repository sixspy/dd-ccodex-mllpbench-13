# MLLPBench 医院 HL7/MLLP 接口机母仓

**所属领域**：系统与存储 · 畸形字节流对抗编解码  
**场景**：住院系统集成 · HL7 v2 文本经 MLLP 帧界（`0x0B` … `0x1C 0x0D`）进出；消息**落地册**与**拒收廊**分轨。

与 `50-walseg`（WAL 页式段卷）、`pulsegrid` / `ribwave` / `drumcan` 线**架构正交**：本仓不使用 WAL 页或槽本，切口通过 **段型目录**（`seg_catalog/segments/<段型>/`）发现登记。

## 一键起栈

```bash
docker compose up -d --build
```

浏览器打开：`http://127.0.0.1:15438/`  
默认值班账号：`mllp01` / `mllp01`

## 本地开发（秒级 pytest）

```powershell
cd projects/51-mllpbench
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
$env:PYTHONPATH="backend"
$env:MLLPBENCH_DB="data/mllpbench.sqlite"
$env:MLLPBENCH_FIXTURES="fixtures"
uvicorn mllpbench.app:app --host 127.0.0.1 --port 15426
```

另开终端：

```powershell
pytest -q
python scripts/count_loc.py
```

## 目录要点

| 路径 | 说明 |
| --- | --- |
| `backend/mllpbench/framing/` | MLLP 编解码与字节流扫描 |
| `backend/mllpbench/hl7/` | 段扫描、转义、校验 |
| `backend/mllpbench/router/` | 院内路由档案与环检测 |
| `backend/mllpbench/ledger/` | 落地册 / 拒收廊 / 归档读 |
| `backend/mllpbench/seg_catalog/` | **段型目录**切口登记（15 空桩） |
| `static/` | Vue3 控制台：入站大厅、落地册、拒收廊、段型目录 |
| `fixtures/` | 患者名册、归档 HL7 样本 |

## 环境变量

- `MLLPBENCH_DB`：SQLite 路径（默认 `data/mllpbench.sqlite`）
- `MLLPBENCH_FIXTURES`：种子目录（默认 `fixtures`）

## 切口空桩（段型目录）

共 15 个 slug，见 `ops/plans/50-52_系统存储_畸形字节流_三仓切口规划.md` 中 `51-mllpbench` 表；除切口 13（`RTE/route_loop`，mllpbench-13 已接线）外，其余 `wired()` 均为 `false`，供后续功能题埋雷。

## mllpbench-13 · MSH 路由自环帧禁升落地册（切口 13，甲路径）

复现样本：`fixtures/hl7_samples/ml_rte_13_self_loop.hl7`（ML-RTE-13）。
畸形自环定义：MSH 报头收发站码自相指向——MSH-3 发送应用 == MSH-5 接收应用
（`msh_self_loop`），或 MSH-4 发送设施 == MSH-6 接收设施（`msh_station_loop`），
按 `^` 首组分配对。

院内定调（甲路径 · 无状态硬拒，一经定调不再反复）：

1. **环路侦测面**：路由前由 `router/msh_loop.py` 直接从报头识破，
   `RouteDecision.accepted=False`、`loop_kind=msh_self_loop`，下一跳回 `REJECT_CORRIDOR`；
2. **消息落地册面**：`messages` 表对自环帧**零增**，不保留自环载荷，
   队列深度/配额逻辑不被自环帧污染；
3. **路由追踪栏面**：报告 `hard_rejected=true`、`route_profile=SELF_LOOP_BLOCKED`，
   死循环不再被标成直达齐套；
4. **拒收廊面**：仅写一条 `reason=msh_self_loop` 拒译明细（问题码、站码快照、
   字节长度、消息类型），不含段载荷；
5. 并发双路同冲与自环帧风暴下进程零崩溃（存储层串行化锁 + WAL），
   单帧拒记账 p95 在 50ms 预算内。

实证：`pytest tests/test_msh_self_loop.py tests/test_msh_self_loop_api.py`（27 项全量测试）。