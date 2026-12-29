# 参考设计出处与官方 PCB 布局排线经验

## 官方参考设计调研汇总

| 编号 | 厂商 | 标题 | 核心 PCB 布局排线要点 | 链接 |
| --- | --- | --- | --- | --- |
| `TI-PMP22650` | Texas Instruments | 6.6kW Bidirectional Totem-Pole PFC + Full-Bridge CLLC OBC | 4~6 层 2oz+ 重铜叠层；完整内层地参考平面；SiC TO-247-4 独立开尔文源；原副边强隔离与铣槽 | <https://www.ti.com/tool/PMP22650> |
| `TI-TIDM-02002` | Texas Instruments | Bidirectional CLLLC Resonant DAB Reference Design | 对称谐振腔；紧凑高频换流环路；大电流母排并联与敏感采样隔离 | <https://www.ti.com/tool/TIDM-02002> |
| `TI-TIDA-01604` | Texas Instruments | 6.6kW Totem-Pole Bridgeless PFC Reference Design | 交流输入→EMI→预充→主功率单向流；功率管沿散热器冷板边沿一字对齐 | <https://www.ti.com/tool/TIDA-01604> |
| `TI-UCC21750` | Texas Instruments | 10A Reinforced Isolated SiC Gate Driver Datasheet | 芯片下方全层禁布 Keepout 保 CMTI >150V/ns；CLAMP/DESAT/去耦就近放置 | <https://www.ti.com/product/UCC21750> |
| `WOLFSPEED-CRD-06600FF10N` | Wolfspeed | 6.6kW Bi-Directional EV OBC Reference Design (SiC) | 叠层平行 DC+/DC- 母排磁通对消；栅极与 KS 紧耦合平行走线；并联管几何对称 | <https://www.wolfspeed.com/products/power/reference-designs/> |
| `INFINEON-COOLSIC` | Infineon | CoolSiC / EliteSiC 6.6~7kW OBC 布局指南 | 2~4oz 铜厚、VIPPO 热过孔阵列、IEC 60664-1 爬电/间隙与 1.5~2.5mm 机械开槽 | <https://www.infineon.com/cms/en/product/power/mosfet/silicon-carbide/> |

## 7 大黄金排线规范（已固化进 7kW PCB 样例与 `pcb_review.py`）

1. **单向功率流 + 顶边散热对齐**：交流左侧进 → 原边功率 → 中央隔离带 → 副边输出；`Q1`、`Q2`、`D1` 沿顶边 `Heatsink / Cold Plate Edge` 对齐。
2. **叠层磁通对消母排**：`C1~C4` 紧贴 `Q1/Q2` 构成最小高频换流环路，`HV_BUS_P`（L1 Top）与 `PGND_PFC`（L4/L2）全正交叠层平行走线。
3. **开尔文源紧耦合驱动环路**：`U1/U6` 紧靠 `Q1/Q2`（≤16mm），`DRV_*_G` 与 `DRV_*_KS` 短粗紧耦合平行引出，严禁接入功率源铜皮。
4. **隔离器件底部全层禁布（Keepout）**：`T1`、`T2`、`U1`、`U6`、`U2`、`U7`、`U3`、`U5` 下方不穿任何走线与过孔。
5. **机械隔离铣槽**：原副边强隔离带开设 2.5mm 宽铣槽（兼顾结构刚度）。
6. **高压分压电阻下挖空**：`R4~R6` 下方禁走低压线与铺铜，抑制局部放电与寄生耦合。
7. **规则不互覆盖（KiCad/AD）**：自定义 `.kicad_dru` 仅写高压 Net Class 约束，不写无条件通用 clearance 规则。
