# 古树名木保护管理系统

古树保护工程师、巡护技师和养护专员共同管理古树名木保护信息，记录生长监测数据，制定养护方案后按规程编制保护档案。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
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
| 古树登记 | `tree_register` | 古树档案 | 古树编号、树种名称、树龄估算 |
| 生长监测 | `growth_monitor` | 监测记录 | 监测编号、古树编号、新梢长度 |
| 土壤检测 | `soil_test` | 检测记录 | 检测编号、古树编号、有机质含量 |
| 养护方案 | `conserve_plan` | 养护方案 | 方案编号、古树编号、养护类型 |
| 病虫害防治 | `pest_control` | 防治记录 | 防治编号、古树编号、害虫种类 |
| 空洞探测 | `cavity_detect` | 探测记录 | 探测编号、古树编号、探测方法 |
| 修剪记录 | `pruning_record` | 修剪记录 | 修剪编号、古树编号、修剪部位 |
| 支撑加固 | `support_install` | 加固记录 | 加固编号、古树编号、支撑类型 |
| 根系保护 | `root_protect` | 保护记录 | 记录编号、古树编号、根系裸露 |
| 树干测量 | `trunk_measure` | 测量记录 | 测量编号、古树编号、胸径CM |
| 叶片分析 | `leaf_analysis` | 分析记录 | 分析编号、古树编号、叶片含氮 |
| 灌溉记录 | `irrigation_log` | 灌溉记录 | 灌溉编号、古树编号、灌溉方式 |
| 铭牌管理 | `heritage_sign` | 铭牌档案 | 铭牌编号、古树编号、铭牌材质 |
| 光照条件 | `light_condition` | 光照记录 | 记录编号、古树编号、光照强度 |
| 风险评估 | `risk_assess` | 评估记录 | 评估编号、古树编号、倒伏风险 |
| 施肥方案 | `fertilizer_plan` | 施肥记录 | 施肥编号、古树编号、肥料类型 |
| 周边环境 | `surround_env` | 环境记录 | 记录编号、古树编号、硬化面积 |
| 繁殖培育 | `propagation` | 繁殖记录 | 繁殖编号、母树编号、繁殖方式 |
| 应急救护 | `emergency_rescue` | 救护记录 | 救护编号、古树编号、受灾类型 |
| 保护档案 | `archive_report` | 档案记录 | 档案编号、古树编号、档案类型 |

## 修剪记录逐笔复查批次（A/B/C 场景）

在通用修剪记录模块之外，新增了一条**复查批次 → 批次回执 → 光照联合复测 → 原批次续做**的完整业务链，
前端入口为侧边栏「修剪复查批次」（路由 `/pruning-review`），光照条件页底部新增「光照复测作业列表」。

### 业务规则

- 养护员勾选同一树冠上的多处剪口（种子场景为 **A/B/C** 三处，均在 `TREE-0002`）建立复查批次；
  批量确认时**每一处剪口都有独立核查结果与失败原因**，确认后保存 append-only 的**复查批次回执**（`RB-…-R1`）。
- 单条失败（如 **B 错号**：申报编号与台账/现场标牌对不上）或更正退回（如 **C 愈合不良更正**）
  只能在**原批次续做**，续做生成 `R2/R3` 续办回执；首次回执 R1 与 **A 的完结永久保留**，
  B/C 的更正不会抹掉 A。
- 光照条件凭批次回执预约该片树冠的实地复测作业单（`LS-…`），联合范围取回执中**当前仍有效**的通过剪口
  （首次为 A+C 的初始结果）。班组领工后，被退回剪口（C）从作业单范围中移除：
  已有班组在**原作业单**内缩小范围继续测剩余地点（A），接口返回 `can_continue=true / needs_reclaim=false`；
  范围清空才需要重新领工。实测读数回填后，实际测到的范围写入批次反馈（回给修剪班），
  并在光照条件模块生成 `LIGH-RT-*` 实地复测记录。
- C 的旧结论（含经办人，种子为「钱复查」）保留在核查历史中并标记作废；更正重查后同一剪口
  **只有一份当前可用于光照验收的结果**，旧经办人仍可按 R1 回查。
- 已在 R1 通过并被作业单引用的 **A 不能通过续做重复登记**（返回 `ok:false` 与冲突说明），
  也不能另开新批次；未办结批次中的剪口只能回原批次续做。

### 主要接口

| 方法与路径 | 说明 |
| --- | --- |
| `GET /api/pruning-review/cuts` | 可复查剪口台账（A/B/C，含编号一致性与最新复查状态） |
| `GET/POST /api/pruning-review/batches` | 批次列表 / 建批（`cut_codes`、`maintainer`） |
| `GET /api/pruning-review/batches/{batch_no}` | 批次详情：逐笔历史、回执链、更正、作业单、实测反馈 |
| `POST /api/pruning-review/batches/{batch_no}/confirm` | 首次批量确认；`items` 可省略，省略时按台账自动核查（B 自动判错号） |
| `POST /api/pruning-review/batches/{batch_no}/continue` | 原批次续做，只受理失败/待续办项；已完结 A 被逐笔拒绝 |
| `POST /api/pruning-review/batches/{batch_no}/corrections` | 登记 `healing_poor` / `number_fix` 更正，联动作废旧结论、推进修剪状态、退回复测剪口 |
| `GET /api/light-surveys` | 光照复测作业列表（可按 `batch_no` 过滤），含有效范围与可否续测 |
| `POST /api/light-surveys/book` | 凭 `receipt_no` 预约联合复测 |
| `POST /api/light-surveys/{order_no}/claim` | 班组领工 |
| `POST /api/light-surveys/{order_no}/return-cut` | 退回联合范围中的剪口并收缩范围 |
| `POST /api/light-surveys/{order_no}/measure` | 回填实测读数，范围回传修剪班并写入光照记录 |

### 场景走查与测试

```bash
# 后端测试（含 tests/test_review_batch.py 的完整 A/B/C 叙事，48 项全绿）
cd backend && .venv/bin/python -m pytest tests/ -q

# 起后端后，用标准库脚本原样走一遍题述流程并做 31 项断言
WORKBENCH_DB=/tmp/review-walkthrough.sqlite3 ./backend/.venv/bin/uvicorn \
  app.main:app --app-dir backend --host 127.0.0.1 --port 8000 &
python3 scripts/walkthrough_review_batch.py
```

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
