# 水域生态巡护记录

巡护员、监测员和河长在移动端中记录水域生态巡护路线、水质采样与岸线变化，支持离线工作、断网回传和现场照片归档。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/HandoverView.vue        巡护交接回执演练台（16-22 桩班次流转）
│   ├── src/data/modules.ts              18个业务模块配置 + 交接链路4个模块
│   ├── src/api/              统一请求封装（含 handover.ts）
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/handover.py  巡护交接专用接口（请求/回执/改派/签到/下段/回看）
│   ├── app/services/<key>.py    每个模块独立领域逻辑（handover.py 为交接全链路）
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存/SQLite 数据仓库与示例数据
├── backend/tests/test_handover_scenario.py  交接场景 11 个用例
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
| 巡护路线 | `patrol_route` | 路线 | 路线名称、起止点位、巡护频次 |
| 水质采样 | `water_sample` | 采样记录 | 采样点、pH值、溶解氧 |
| 岸线变化 | `bankline` | 岸线记录 | 观测点位、变化类型、变化幅度 |
| 物种观察 | `species` | 物种记录 | 物种名称、个体数量、观察生境 |
| 气象观测 | `weather` | 气象记录 | 观测时间、气温、风速 |
| 现场影像 | `photo` | 影像记录 | 拍摄位置、拍摄时间、图片描述 |
| 污染事件 | `pollution` | 事件记录 | 事件描述、发现位置、污染类型 |
| 监测设备 | `device` | 设备 | 设备编号、设备类型、安装位置 |
| 离线同步 | `offline_sync` | 同步队列 | 同步类型、数据条数、创建时间 |
| 任务派发 | `dispatch` | 任务单 | 任务内容、指派人员、执行时段 |
| 月度简报 | `report` | 简报 | 简报周期、覆盖河段、异常项数 |
| 整改督办 | `rectify` | 整改单 | 整改事项、责任单位、整改期限 |
| 季度评估 | `season_report` | 评估报告 | 评估指标、数据来源、评分结果 |
| 本底调查 | `baseline` | 调查记录 | 调查区域、调查方法、调查人员 |
| 预警阈值 | `warning` | 阈值配置 | 监测指标、预警上限、预警下限 |
| 巡护船艇 | `vehicle` | 船艇记录 | 船艇编号、船艇类型、巡航里程 |
| 协调会议 | `meeting` | 会议记录 | 会议主题、参会单位、决议事项 |
| 界桩标识 | `marker` | 界桩 | 界桩编号、经纬度、设置日期 |
| 巡护交接回执 | `handover_receipt`（别名 `handover`/`patrol_handover`/`receipt`） | 交接回执 | 手续编号、交班/接班班次与人员、已巡与待巡桩号/河湾、签收状态 |
| 界桩签到记录 | `patrol_checkin` | 签到记录 | 桩号、签到人（实际巡护人）、班次、签到时间、所属手续 |
| 河段巡护登记 | `patrol_segment` | 河段登记 | 河湾/桩号区间、登记人、凭以登记的回执 |
| 交班消息 | `handover_message` | 交班消息 | 手续编号、接收手机/人、消息内容、送达顺序 |

## 巡护交接回执（桩号 16-22 班次流转）

桩号 16 到 22 的在途巡护任务通过「巡护交接回执」随班次流转，完整脚本与不变量由
`backend/tests/test_handover_scenario.py` 锁定（服务层 + FastAPI TestClient 共 11 个用例）。

业务规则：

- 旧班手机发出交班请求时，手续中写清**已巡桩号/已巡河湾**与**待巡桩号/待巡河湾**；
  同一张交班手续（`手续编号` 幂等键）只对应**一个回执**，设备在河湾失联重发同一手续不会重复建档。
- 河长临时改派后，派发单 `当前班次/班次责任人` 切换，未签收手续上的接班人同步更新；
  同一河段的交班消息分别投递到交班手机与接班手机（`handover_message`，按 `送达顺序` 排序）。
- 接班人到达界桩后**交付回执（签收）**才构成「实际接班手续」；此后同一段未走河岸
  只有回执 `签收人` 有权调用下段登记，旧班或其他人员会被权限校验拒绝。
- 界桩签到只追加、不改写，`签到人` 永远是实际走到该桩的人；临时改班后仍可按原河段/原路线回看
  （例如路线 `PATR-1622` 的 17 桩回看为旧班 `张巡护`，18 桩依次有 `张巡护`、`李巡护` 两条签到）。
- 晚班可凭新的手续编号**另办一张回执**，派发单班次再次切换为晚班。
- 当前班凭已签收回执登记下一段；已登记/已巡河段幂等返回原记录，不用再走。

专用接口（前缀 `/api/handover`，同时通用资源路由 `/api/{module}` 可对四个新模块做清单/登记/动作）：

| 步骤 | 方法与路径 |
| --- | --- |
| 幂等引导 16-22 场景（路线/界桩 16-22/任务单/16、17 桩既有签到） | `POST /api/handover/setup-scenario` |
| 一键按题面顺序演练全脚本 | `POST /api/handover/demo/run` |
| 场景当前状态（班次、桩回看、回执、消息、河段） | `GET /api/handover/scenario` |
| 旧班手机发出交班请求（同手续幂等） | `POST /api/handover/requests`（别名 `/send`、`/receipts`） |
| 河长临时改派、切换现行班次 | `POST /api/handover/reassign` |
| 界桩签到 | `POST /api/handover/checkins`（别名 `/checkin`、`/marker-checkin`） |
| 接班人到桩后交付回执 | `POST /api/handover/receipts/{手续编号或id}/accept`（别名 `/deliver`、`/sign`） |
| 凭回执登记下一段未走河岸 | `POST /api/handover/segments/register`（别名 `/register-segment`） |
| 手机交班消息收件箱 | `GET /api/handover/messages?phone=...` |
| 回到派发查现行班次 | `GET /api/handover/dispatch/{任务单编号}/current-shift` |
| 从路线回看各桩巡护人 | `GET /api/handover/route-lookback/{路线编号或id}` |

前端在左侧导航新增「交接演练台」（`/handover-console`，`frontend/src/views/HandoverView.vue`），
可一键引导场景、执行完整演练并查看轨迹、班次流转、16-22 桩巡护人、回执与两边手机消息；
四个新模块同时出现在通用工作台中。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
