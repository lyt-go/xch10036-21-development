# 桥梁健康监测智能分析系统

桥梁工程师、检测技师和结构分析师共同监测桥梁健康状态，采集传感器数据，AI模型分析结构损伤趋势后按规范生成评估报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/RepairIntakeView.vue   维修接审专用清单页
│   ├── src/components/RepairIntakePanel.vue  病害页内嵌的接审办理面板
│   ├── src/data/modules.ts              业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/repair_intake.py  维修接审流程专用接口（request_id 幂等）
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 桥梁档案 | `bridge_register` | 桥梁档案 | 桥梁编号、桥梁名称、结构类型 |
| 传感器部署 | `sensor_deploy` | 传感器档案 | 传感器编号、传感器类型、安装位置 |
| 应变数据 | `strain_data` | 应变记录 | 记录编号、传感器编号、应变值 |
| 振动数据 | `vibration_data` | 振动记录 | 记录编号、传感器编号、振动频率 |
| 位移监测 | `displacement_data` | 位移记录 | 记录编号、传感器编号、水平位移 |
| 巡检任务 | `inspection_task` | 巡检任务 | 任务编号、对应桥梁、巡检类型 |
| 病害记录 | `defect_record` | 病害记录 | 病害编号、对应桥梁、病害类型 |
| 维修方案 | `repair_plan` | 维修方案 | 方案编号、对应病害、维修工艺 |
| 施工单 | `work_order` | 候补施工单 | 施工单编号、桥梁名称、构件位置、维修工序、材料批号、批号状态 |
| 维修接审 | `repair_intake` | 维修接审单（流程型） | 接审单编号、病害编号、施工单编号、材料资格、分阶段事件 |
| 荷载试验 | `load_test` | 试验记录 | 试验编号、对应桥梁、试验类型 |
| 腐蚀监测 | `corrosion_monitor` | 腐蚀记录 | 记录编号、对应桥梁、检测部位 |
| 索力监测 | `cable_force` | 索力记录 | 记录编号、对应桥梁、拉索编号 |
| 温度监测 | `temperature_monitor` | 温度记录 | 记录编号、对应桥梁、测点位置 |
| 预应力监测 | `tendon_monitor` | 预应力记录 | 记录编号、对应桥梁、钢束编号 |
| 损伤预测 | `damage_predict` | 预测结果 | 预测编号、对应桥梁、预测模型 |
| 支座监测 | `bearing_monitor` | 支座记录 | 记录编号、对应桥梁、支座编号 |
| 风振监测 | `wind_monitor` | 风振记录 | 记录编号、对应桥梁、风速值 |
| 伸缩缝监测 | `expansion_joint` | 伸缩缝记录 | 记录编号、对应桥梁、缝编号 |
| 裂缝监测 | `crack_monitor` | 裂缝记录 | 记录编号、对应桥梁、裂缝位置 |
| AI模型配置 | `ai_model_config` | 模型配置 | 模型编号、模型名称、预测目标 |
| 报告生成 | `report_generate` | 评估报告 | 报告编号、对应桥梁、报告类型 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 维修接审流程（病害 → 候补施工单 → 接审 → 材料/施工闭环）

入口在「病害记录」列表的「维修接审办理」，全量清单在「维修接审」页（`/repair-intake`）。

1. **同桥同构件候补检索**：`GET /api/repair-intake/candidates/{defect_id}` 只返回
   桥梁名称与构件位置都一致的候补施工单；邻桥同编号（如别桥的 `R-2`）、同桥异构件施工单
   进入 `excluded` 并给出排除原因，不参与受理。
2. **出具维修接审单**：工长点选候补（如西台裂缝的 `R-2`）后
   `POST /api/repair-intake`，接审来由（病害、桥梁、构件、施工单编号、工序）随即锁定，
   单据进入「维修待审清单」；未被工长点选的候补（如 `R-3`）不能替代已选的 `R-2`，
   后台换单请求会被 `replace-order` 显式拒绝。
3. **领取接审**：复核员从待审清单 `POST /{id}/claim` 领取，领取后离开待审清单，不可重复领取。
4. **材料验收与更正**：`material-acceptance` 遇失效批号会驳回并保留原接审来由；
   送检人只能用 `supplement-evidence` 补传**相同工序**的新批号证据，
   复核员再通过 `reverify` 做后来补核。材料更正先到接审人还是病害工长，都不改变原接审来由。
5. **施工准备与发料**：材料资格待核时工长仍可 `preparation` 领取准备工序（实际材料不取用）、
   `site-check` 领取与原范围一致的现场校核，或用 `next-reviewer` 确认下一位复核责任；
   只有「有效工序 + 合格材料批号」双确定并实际批准后，`issue-material` 才发放实际施工材料。
6. **施工能否继续**：`GET /{id}/construction-status` 直接回显可否继续、阻塞项与各阶段事件，
   供病害页直接检查这次施工。

### 幂等与阶段可分辨

- 所有写接口都要求 `request_id`；同一 `request_id` 重试返回原结果（`idempotent: true`），
  不重复建单、不重复发料、不追加事件，审核响应中断后可安全重试。
- 事件按「原接审 / 施工准备 / 实际批准 / 后来补核 / 施工实施」五个阶段留痕，
  原接审、实际批准、后来补核在时间线上彼此可分辨。
- `repair_intake` 是流程型模块，不挂通用 CRUD 资源路由；其专用路由在
  `app/routers/__init__.py` 中排在通用 `resource` 路由之前，避免被 `/api/{module}` 抢先匹配。
- 跨模块写（如补核后回写施工单批号/状态）在独立事务中完成，因为写事务内读取的他模块数据
  是 JSON 快照副本，直接修改不会落库。
