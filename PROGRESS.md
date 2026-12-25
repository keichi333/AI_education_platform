# 项目进度与交接看板 (PROGRESS.md)

> **用途**：本文件是项目唯一的实时进度与交接真相源。每完成一个阶段或工单审核，指挥官（Antigravity）必须同步更新本文件。任何新会话接手时，先读 `AGENTS.md` + `PROGRESS.md` + `docs/architecture.md` 即可无缝衔接。

---

## 1. 当前项目状态快照

- **当前阶段**：`Phase 0 -> Phase 1 准备就绪（待派发首张 Codex 工单 M0-01）`
- **最后更新**：`2026-12-25`
- **负责人决策记录（已冻结）**：
  1. **教材与动态生成**：允许提供简单样例教材用于演示/测试，但**严禁预制任何路径或交互实验**；必须由 Agent 根据任意输入教材自主拆解与动态生成教学内容。
  2. **底层 LLM**：主用 **DeepSeek API**（预计使用 `deepseek-flash` 等快速模型），通过 OpenAI 兼容协议 + 环境变量配置，做好 JSON 容错解析与单次纠错重试。
  3. **定位形态**：**演示级全栈 Web 应用**（Next.js + FastAPI + SQLite），单机一键启动，强调高级感前端体验与完整逻辑闭环。
  4. **开发节奏**：先在 **Phase 1 完整跑通六大核心模块闭环**，再在 Phase 2 上线「边讲边画分层可视化 + 划选旁问分支回流 + 费曼双图对照」，Phase 3 上线「DAG 自动前置补学分支 + 间隔复习 + 决策可观测面板」。
  5. **协作模式**：Antigravity 任总指挥与审核官，Codex 任具体代码执行官。

---

## 2. 总体里程碑与任务工单状态

状态说明：`[ ] 待派发` | `[>] Codex执行中` | `[?] 待指挥官审核` | `[!] 需返工` | `[x] 已验收提交`

### Phase 0：工程初始化与总控基线
| 工单 ID | 任务名称 | 负责方 | 工单文档 | 状态 | 备注 / 审核记录 |
|---|---|---|---|---|---|
| `P0-GOV` | 开源调研、架构冻结、视觉规范与进度看板搭建 | Antigravity | [architecture.md](docs/architecture.md) / [frontend-design-spec.md](docs/frontend-design-spec.md) | `[x]` | 已完成三大开源项目源码拆解并冻结 V1 契约 |
| `M0-01` | 后端工程脚手架、SQLite 迁移、DeepSeek 客户端与样例教材 | Codex | [M0-01](docs/tasks/M0-01-backend-scaffold-and-storage.md) | `[ ]` | **下一张建议派发给 Codex 的工单** |
| `M0-02` | 前端工程脚手架、高级感设计系统与布局壳层 | Codex | [M0-02](docs/tasks/M0-02-frontend-scaffold-and-design-system.md) | `[ ]` | 可与 `M0-01` 并行或紧随其后派发 |

### Phase 1：MVP 六大核心模块完整闭环
| 工单 ID | 任务名称 | 负责方 | 工单文档 | 状态 | 依赖 |
|---|---|---|---|---|---|
| `M1-01` | 领域核心（DAG校验 / 掌握度状态机 / Layer-1确定性护栏 / Tier-1判题器） | Codex | [M1-01](docs/tasks/M1-01-domain-core-dag-mastery-policy-grading.md) | `[ ]` | `M0-01` |
| `M1-02` | 教材解析与动态 Mastery Path 拆解引擎及 API | Codex | [M1-02](docs/tasks/M1-02-ingestion-and-mastery-path-api.md) | `[ ]` | `M1-01` |
| `M1-03` | 六模块闭环教学引擎（学习记忆 + 受约束规划 + 动作执行 + 混合评价 + SSE流） | Codex | [M1-03](docs/tasks/M1-03-closed-loop-tutor-engine.md) | `[ ]` | `M1-02` |
| `M1-04` | MVP 高级感学习工作台前端联调（导入→路径→对话→测验→掌握度闭环） | Codex | [M1-04](docs/tasks/M1-04-mvp-learning-studio-ui.md) | `[ ]` | `M0-02`, `M1-03` |

### Phase 2：高光交互体验（Phase 1 验收后细化工单）
| 规划项 | 核心内容 | 状态 |
|---|---|---|
| `M2-01` | Tier 1 内联分步图解（`vibe-learning` 单 SVG `data-step`/`data-say` + 流式修复） | `[ ]` 待 Phase 1 完成后签发 |
| `M2-02` | Tier 2 交互式小实验沙盒（剥离 `OpenIntelligentUI` Websandbox + KaTeX + 遥测 RPC） | `[ ]` 待 Phase 1 完成后签发 |
| `M2-03` | 划选旁问分支（右侧卡片→全页嵌套→原位回归 + 关键收获回流记忆与学生模型） | `[ ]` 待 Phase 1 完成后签发 |
| `M2-04` | 费曼复述模式与双图对照纠偏（接入质性通关闭环） | `[ ]` 待 Phase 1 完成后签发 |

### Phase 3：智能进阶与科研可观测（Phase 2 验收后细化工单）
| 规划项 | 核心内容 | 状态 |
|---|---|---|
| `M3-01` | DAG 自动前置回溯补学分支（后置卡壳自动拉起前置补学并回归） | `[ ]` 待规划 |
| `M3-02` | SRS 间隔复习调度器（移植 `DeepTutor/scheduler.py`，掌握与遗忘解耦） | `[ ]` 待规划 |
| `M3-03` | 教学规划决策可观测面板 & 交互日志导出（用于汇报/学术实验） | `[ ]` 待规划 |

---

## 3. 交接操作手册（如何派发与审核）

1. **派发给 Codex 时**，直接给它一句明确指令即可，例如：
   > 请先阅读根目录 `AGENTS.md`、`docs/architecture.md`，然后严格按照 `docs/tasks/M0-01-backend-scaffold-and-storage.md` 执行开发并跑通工单要求的全部校验命令。
2. **Codex 完成后**，把它的完成汇报发回给 Antigravity（指挥官），说「审核 `M0-01`」。
3. **Antigravity 审核通过后**：更新本 `PROGRESS.md` 状态表格、补充审核记录、提交 Git，并指出下一张工单。

---

## 4. 审核日志与关键变更记录

- **2026-12-25 (`P0-GOV`)**：完成 `DeepTutor`、`OpenIntelligentUI`、`vibe-learning` 本地源码调研；确立六模块闭环架构、三层受约束教学决策机制、DeepSeek 兼容适配策略、高级感学术工作台视觉规范；签发 `M0-01` 至 `M1-04` 共 6 张 Phase 0/1 工单。
