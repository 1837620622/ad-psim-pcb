# 高压电源 PCB 审板规则说明（12 维规则与板厂预设）

## 支持的板厂工艺预设（`--fab`）

| 预设名 | 适用场景 | 最小线宽 | 最小钻孔 | 最小焊环 | 普通板边距 | 高压板边距 |
| --- | --- | --- | --- | --- | --- | --- |
| `hv-industrial-2oz` | 高压工业级 4 层 2oz 默认 | 0.20mm | 0.30mm | 0.15mm | 0.50mm | 2.00mm |
| `jlcpcb-4l-2oz` | JLCPCB 4 层 2oz 参考 | 0.20mm | 0.30mm | 0.15mm | 0.40mm | 2.00mm |
| `jlcpcb-2l` | JLCPCB 2 层参考 | 0.15mm | 0.25mm | 0.125mm | 0.30mm | 1.50mm |
| `pcbway-2oz` | PCBWay 标准 2oz 参考 | 0.18mm | 0.30mm | 0.15mm | 0.40mm | 2.00mm |

> 下单前请核对目标板厂最新工艺能力页面。

## 12 维审板规则清单

| 维度 | 检查项 | 判定方式 | 错误码 |
| --- | --- | --- | --- |
| 1. 一致性 | 原理图漏件/多件/封装不符 | 脚本判 | `SCH_PCB_MISSING_PART` / `EXTRA_PART` / `FOOTPRINT_MISMATCH` |
| 2. 隔离间距 | 原副边缺失机械隔离铣槽 / 跨隔离走线过近 | 脚本判 | `PCB_MISSING_ISOLATION_SLOT` / `PCB_ISOLATION_CLEARANCE_FAIL` |
| 3. 隔离底禁布 | 隔离器件/变压器底部 Keepout 区穿线或过孔 | 脚本判 | `PCB_COPPER_UNDER_ISOLATOR` |
| 4. 载流过孔 | 大电流线宽低于 IPC-2152 近似需求 / 换层过孔不足 | 脚本判 | `PCB_TRACE_TOO_NARROW` / `PCB_INSUFFICIENT_VIAS` |
| 5. SiC 驱动 | 驱动距 MOSFET 超 25mm / 栅极环路超 25mm 或缺 KS 回流 | 脚本判 | `PCB_DRIVER_TOO_FAR` / `PCB_GATE_LOOP_TOO_LONG` |
| 6. 高压分压 | 高压分压电阻下方穿过低压铜线 | 脚本判 | `PCB_HV_DIVIDER_COPPER` |
| 7. 热管理 | 大功率 MOSFET/Diode 附近热过孔提示 | 人工判 | `PCB_THERMAL_VIAS` |
| 8. 装配干涉 | 器件外框出板框 / 同层外框碰撞 | 脚本判 | `PCB_PART_OUTSIDE_BOARD` / `PCB_PART_COLLISION` |
| 9. 板边安全 | 走线距板边不足（区分低压与高压） | 脚本判 | `PCB_COPPER_TO_EDGE` |
| 10. DFM 工艺 | 最小线宽、钻孔、过孔焊环 | 脚本判 | `PCB_DFM_MIN_WIDTH` / `MIN_DRILL` / `VIA_ANNULAR_RING` |
| 11. 锐角陷阱 | 同层同网相邻走线夹角 `<45°` | 脚本判 | `PCB_ACUTE_ANGLE` |
| 12. 综合签署 | 开尔文源返回、3D 干涉、安规认证、Mark 点与 CPL 预览 | 人工判 | `PCB_MANUAL_REVIEW` |

## KiCad 9+ 自定义高压规则（`.kicad_dru`）

运行 `native_pcb.py rules <out.json> --kicad-dru <project.kicad_dru>` 可导出 KiCad 9+ 高压加强绝缘规则。**重要规范**：本文件刻意不包含无条件的全局最小 `clearance` / `edge_clearance` 规则，以免覆盖板厂设置或高压 Net Class 间距。
