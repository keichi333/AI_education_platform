# 项目进度与交接看板 (PROGRESS.md)

> **用途**：本文件是项目唯一的实时进度与交接真相源。每完成一个阶段或工单审核，指挥官（Antigravity）必须同步更新本文件。任何新会话接手时，先读 `AGENTS.md` + `PROGRESS.md` + `docs/architecture.md` 即可无缝衔接。

---

## 1. 当前项目状态快照

- **当前阶段**：`Phase 5 正式收官！六大模块 6×1 精简高光升级（M5-01A 至 M5-06A 后端 + M5-04B/05B/06B 前端三连打包）已 100% 验收提交：后端 743/743、前端 102/102 全绿，真实 deepseek-flash + 本地 BGE + 多屏浏览器全栈实测一次通过。`
- **最后更新**：`2026-12-30`
- **负责人决策与 RFC 裁决记录（已冻结）**：
  1. **教材与动态生成**：严禁预制任何路径或交互实验；必须由 Agent 根据任意输入教材动态拆解与生成。
  2. **底层 LLM**：默认 `deepseek-flash`，低延迟环节显式关闭思考模式（`extra_body={"thinking": {"type": "disabled"}}`），统一单次纠错重试与安全降级。
  3. **数据库与幂等（D1/D2）**：8 张核心表（含 `teaching_turns`）+ 轻量迁移 + 短事务 WAL + `request_id` 幂等 + `assessment_id` 唯一计分约束 + `assessment_kind` 区分独立应用证据。
  4. **双层状态机与 8 级护栏（D3/D4）**：分离 `KPState.learning_stage` 与 `Session.interaction_state`，冻结 Layer-1 优先级消除死锁，支持受 Layer-1 约束的确定性快速通道（D6）。
  5. **完整契约与工单拆分（D7/D8）**：冻结完整前后端共享 DTO、服务端 `/hint` 接口、SSE 断流恢复、`intent=start|continue|message`，并将 `M1-03` 拆为 `A / B / C` 三阶段审核。
  6. **显性三档分层与动态难度（V1.1 增量）**：不改数据库表结构，利用 `sessions.learner_profile_json` 支持 `learner_level`（`beginner | intermediate | advanced`）+ `prior_knowledge` + `target_difficulty`（`easy | medium | hard`），使同一份教材针对不同基础学生动态产出不同路径粒度、开场策略（`teach_first` vs `probe_first`）、讲解深度与出题难度。

---

## 2. 总体里程碑与任务工单状态

状态说明：`[ ] 待派发` | `[>] Codex执行中` | `[?] 待指挥官审核` | `[!] 需返工` | `[x] 已验收提交`

### Phase 0：工程初始化与总控基线
| 工单 ID | 任务名称 | 负责方 | 工单文档 | 状态 | 备注 / 审核记录 |
|---|---|---|---|---|---|
| `P0-GOV` | 开源调研、Architecture V1.0、视觉规范与进度看板 | Antigravity | [architecture.md](docs/architecture.md) | `[x]` | 已完成三大开源项目源码拆解与首版基线 |
| `P0-RFC` | Codex 动手前 RFC 技术评审 + Architecture V1.1 修订裁决 | Codex + Antigravity | [architecture.md](docs/architecture.md) | `[x]` | 采纳全部 8 项裁决（D1–D8），升级 V1.1 契约并拆分 `M1-03A/B/C` |
| `M0-01` | 后端脚手架、8 表迁移、DeepSeek Flash 客户端与样例教材 | Codex | [M0-01](docs/tasks/M0-01-backend-scaffold-and-storage.md) | `[x]` | 已独立复跑 `ruff` 全绿、`pytest` 15/15 通过，契约一致，一次通过 |
| `M0-02` | 前端脚手架、V1.1 共享 DTO、设计系统与三栏壳层 | Codex | [M0-02](docs/tasks/M0-02-frontend-scaffold-and-design-system.md) | `[x]` | 已独立复跑 `tsc`、`vitest`(12/12) 与 `build` 全绿，契约与视觉规范一次通过 |

### Phase 1：MVP 六大核心模块完整闭环
| 工单 ID | 任务名称 | 负责方 | 工单文档 | 状态 | 依赖 |
|---|---|---|---|---|---|
| `M1-01` | 领域核心（DAG校验 / 证据与掌握度状态机 / 8级护栏 / Tier-1判题） | Codex | [M1-01](docs/tasks/M1-01-domain-core-dag-mastery-policy-grading.md) | `[x]` | `M0-01` |
| `M1-02` | 教材解析、来源与 DAG 严校验拆解引擎及路径 API | Codex | [M1-02](docs/tasks/M1-02-ingestion-and-mastery-path-api.md) | `[x]` | `M1-01` |
| `M1-03A` | 学习记忆账本、统一混合评价引擎、服务端提示与幂等评分 | Codex | [M1-03A](docs/tasks/M1-03A-memory-and-evaluation-engine.md) | `[x]` | `M1-02` |
| `M1-03B` | 教学轮次协调器（Orchestrator）、受约束规划（含快速通道）与 7 类动作执行 | Codex | [M1-03B](docs/tasks/M1-03B-orchestrator-planner-and-executor.md) | `[x]` | `M1-03A` |
| `M1-03C` | 会话/测验 REST & SSE 路由、轮次持久化、断流恢复与闭环集成测试 | Antigravity(执行官) | [M1-03C](docs/tasks/M1-03C-session-sse-api-and-recovery.md) | `[x]` | `M1-03B` |
| `M1-04` | MVP 高级感学习工作台联调（含恢复、提示、终态与真实浏览器验收） | Antigravity(执行官) | [M1-04](docs/tasks/M1-04-mvp-learning-studio-ui.md) | `[x]` | `M0-02`, `M1-03C`（Phase 1 收官） |

### Phase 2：高光交互体验（Architecture V2.0 已冻结，按「后端三连 → 前端三连」推进，共 6 张原子工单）
| 工单 ID | 任务名称 | 负责方 | 工单文档 | 状态 | 依赖 / 顺序 |
|---|---|---|---|---|---|
| `P2-SPEC` | Phase 2 增量架构 V2.0 定稿与 6 张原子工单签发 | Antigravity | [architecture-v2.md](docs/architecture-v2.md) | `[x]` | Phase 1 (`ca74e17`) |
| `M2-01A` | 后端 1/3：迁移 002、规划器升级（策略矩阵 + `visual_mode`）与 `step_svg` / `interactive_widget` 动态生成 | Codex | [M2-01A](docs/tasks/M2-01A-backend-visuals-and-planner-upgrade.md) | `[x]` | `ca74e17` |
| `M2-02A` | 后端 2/3：旁问分支无限嵌套隔离上下文、结案提炼 `BranchTakeaway` 回流与实验遥测 API | Codex | [M2-02A](docs/tasks/M2-02A-backend-branching-mergeback-and-telemetry.md) | `[x]` | `M2-01A` |
| `M2-03A` | 后端 3/3：费曼偷看 `/peek` 防作弊、双图对照生成校验与质性闭环（Phase 2 后端收官） | Codex | [M2-03A](docs/tasks/M2-03A-backend-feynman-dual-diagram.md) | `[x]` | `M2-02A`（Phase 2 后端收官） |
| `M2-01B` | 前端 1/3：`StepSvgViewer`（单 SVG 分步显隐）与 `SandboxWidgetViewer`（Websandbox + KaTeX + 遥测） | Codex | [M2-01B](docs/tasks/M2-01B-frontend-step-svg-and-websandbox.md) | `[x]` | `M2-03A` |
| `M2-02B` | 前端 2/3：跨 HTML/KaTeX/SVG 复合划选锚定、右栏卡片⇄全页嵌套与原位高亮回归 | Codex | [M2-02B](docs/tasks/M2-02B-frontend-selection-branching-and-return.md) | `[x]` | `M2-01B`, `M2-02A` |
| `M2-03B` | 前端 3/3：费曼隐去原文回忆模式、双图对照视图与 Phase 2 真实浏览器端到端验收 | Codex | [M2-03B](docs/tasks/M2-03B-frontend-feynman-and-phase2-e2e.md) | `[x]` | `M2-02B`, `M2-03A`（Phase 2 收官） |

### Phase 3：体验升级、智能进阶与科研可观测（Architecture V3.0 已定稿，按「后端三连 → 前端三连」推进）
| 工单 ID | 核心内容 | 负责方 | 工单文档 | 状态 |
|---|---|---|---|---|
| `P3-00` | 前端体验：多分辨率流体字号与宽屏/笔记本全尺寸自适应排版升级 | Codex | [P3-00](docs/tasks/P3-00-responsive-typography-and-widescreen-layout.md) | `[x]` 已验收（`d0daaa5`） |
| `P3-01` | 后端智能：有界自主权（Bounded Agency）与零正则联合语义意图规划升级 | Codex | [P3-01](docs/tasks/P3-01-bounded-agency-and-semantic-intent-planning.md) | `[x]` 已验收（`d5172b7`） |
| `P3-SPEC` | Phase 3 增量架构 V3.0 定稿与全部 6 张原子工单签发 | Antigravity | [architecture-v3.md](docs/architecture-v3.md) | `[x]` 已定稿 |
| `M3-01A` | 后端 1/3：迁移 003、DAG 自动前置回溯补学栈、达标回弹与 `/remediation` API | Codex | [M3-01A](docs/tasks/M3-01A-backend-remediation-stack.md) | `[x]` |
| `M3-02A` | 后端 2/3：SRS 间隔复习调度器、`retention_json` 联动与 `/review-queue` API | Codex | [M3-02A](docs/tasks/M3-02A-backend-srs-scheduler.md) | `[x]` |
| `M3-03A` | 后端 3/3：`/analytics` 决策聚合统计与 `/export?format=json\|csv` 安全导出 | Codex | [M3-03A](docs/tasks/M3-03A-backend-analytics-and-export.md) | `[x]`（Phase 3 后端收官） |
| `M3-01B` | 前端 1/3：补学栈面包屑、旁问一键「去补前置」与路径栏补学状态 | Codex | [M3-01B](docs/tasks/M3-01B-frontend-remediation-stack.md) | `[x]` |
| `M3-02B` | 前端 2/3：路径栏到期复习提醒、复习队列与状态栏记忆保持率 | Codex | [M3-02B](docs/tasks/M3-02B-frontend-srs-review-queue.md) | `[x]` |
| `M3-03B` | 前端 3/3：「教学观测」可视化面板、一键导出与 Phase 3 全栈验收 | Executor | [M3-03B](docs/tasks/M3-03B-frontend-observability-and-phase3-e2e.md) | `[x]` 已验收（`1aea9f7`） |

### Phase 4：动态学生建模、全学科精细评价与长期记忆（Architecture V4.0 已定稿，分 Track 推进）
| 工单 ID | 核心内容 | 负责方 | 工单文档 | 状态 |
|---|---|---|---|---|
| `P4-SPEC` | Phase 4 增量架构 V4.0 定稿（Track 0 / A / B / C）与首批工单签发 | Antigravity | [architecture-v4.md](docs/architecture-v4.md) | `[x]` 已定稿 |
| `P4-00` | Track 0：一键启动脚本、`README.md` 同步、审计长表 `sticky` 表头、清理标题/掌握标准偶发 `\(...\)` | Codex | [P4-00](docs/tasks/P4-00-demo-polish-and-launch-kit.md) | `[x]` 已验收 |
| `M4-01A` | Track A 后端 1/2：迁移 004、BKT + 连续能力 θ + 带滞回动态层次 + 多维画像 + FSRS-5 与 4 套复习预设 | Codex | [M4-01A](docs/tasks/M4-01A-backend-dynamic-learner-model-and-fsrs5.md) | `[x]` 已验收 |
| `M4-02A` | Track A 后端 2/2：ZPD 连续难度/脚手架匹配、轻量微计划与规划/观测接口融合 | Codex | [M4-02A](docs/tasks/M4-02A-backend-zpd-microplan-and-analytics.md) | `[x]` 已验收 |
| `M4-01B` | Track A 前端：动态层次演化/能力值/多维画像展示、复习预设切换与观测同步 | Codex | [M4-01B](docs/tasks/M4-01B-frontend-dynamic-profile-and-fsrs-presets.md) | `[x]` 已验收 |
| `P4-UI` | 专项体验（前端）：UI V2.0 纯色无渐变重设计（对话层次/旁问线程/输入坞）+ 费曼原位收起提示 + SVG 渲染防重叠兜底 | Codex | [P4-UI](docs/tasks/P4-UI-studio-visual-redesign-and-feynman-placeholder.md) | `[x]` 已验收 |
| `P4-SVG` | 专项体验（后端）：`step_svg` 中英文文本包围盒防重叠与越界静态自审 + 生成提示词分区约束 | Codex | [P4-SVG](docs/tasks/P4-SVG-backend-step-svg-anti-overlap-validator.md) | `[x]` 已验收 |
| `P4-GUARD` | 防作弊加固：评测期间旁问防泄底与受助联动 + 费曼复述 n-gram 反照抄检测（待后续推进） | Codex | [P4-GUARD](docs/tasks/P4-GUARD-branch-anti-cheat-and-copy-guard.md) | `[ ]` 暂缓 |
| `M4-03A` | Track B 后端：迁移 005、全学科结构化分点量规评分与错因靶向变式出题 | Codex | [M4-03A](docs/tasks/M4-03A-backend-rubric-criteria-and-targeted-quiz.md) | `[x]` 已验收 |
| `M4-03B` | Track B 前端：`QuizCard` 分点量规核对清单与 Track B 全栈验收 | Codex | [M4-03B](docs/tasks/M4-03B-frontend-rubric-checklist-and-track-b-e2e.md) | `[x]` 已验收 |
| `M4-04A` | Track C 后端：迁移 006、L2 滚动记忆压缩、跨课程长期档案与大纲 Preview/Diff/Commit | Codex | [M4-04A](docs/tasks/M4-04A-backend-l2-memory-profiles-and-outline-preview.md) | `[x]` 已验收 |
| `M4-04B` | Track C 前端：长期档案入口与重置、入课大纲交互预览修订与 Track C 收官验收 | Codex | [M4-04B](docs/tasks/M4-04B-frontend-profiles-and-outline-preview.md) | `[x]` 已验收 |
| `P4-UI-V3` | 专项体验（前端）：UI V3.0 纯净冷白重设计（知序宽屏首页/动态 DAG 路线图双视图 + Figma 三栏微可视化右栏 + 6 类克制动效） | Codex | [P4-UI-V3](docs/tasks/P4-UI-V3-clean-white-redesign-and-motion.md) | `[x]` 已验收 |

### Phase 5：六大模块「6×1 精简高光」逐模块升级（Architecture V5.0 已定稿，严守零臃肿与先后端后前端纪律）
| 工单 ID | 对应模块 & 核心内容 | 负责方 | 工单文档 | 状态 |
|---|---|---|---|---|
| `P5-SPEC` | Phase 5 增量架构 V5.0 定稿（6×1 精简高光路线图）与首单签发 | Antigravity | [architecture-v5.md](docs/architecture-v5.md) | `[x]` 已定稿 |
| `M5-01A` | 模块 03 学生建模（纯后端）：FSRS-6（21 参数 $w_{20}$/$w_{19}$）+ DAG 先修先验传递 | Codex | [M5-01A](docs/tasks/M5-01A-backend-fsrs6-and-dag-prior-propagation.md) | `[x]` 已验收 |
| `M5-02A` | 模块 02 学习记忆（纯后端）：迁移 `007` 本地 Embedding 语义向量（`bge-small-zh-v1.5`）+ SQLite `FTS5` 混合情景召回 | Codex | [M5-02A](docs/tasks/M5-02A-backend-sqlite-fts5-episodic-memory.md) | `[x]` 已验收 |
| `M5-03A` | 模块 06 学习评价（纯后端）：错因驱动选择题干扰项（私有 `DistractorDiagnosis` + 0ms 确定性诊断入库回流） | Codex | [M5-03A](docs/tasks/M5-03A-backend-misconception-driven-distractors.md) | `[x]` 已验收 |
| `M5-04A` | 模块 04 教学规划（后端）：迁移 `009` 三阶渐进提示阶梯（1/3→2/3→3/3 顺序幂等不泄底）+ 反迎合护栏 | Codex | [M5-04A](docs/tasks/M5-04A-backend-progressive-hints-and-anti-sycophancy.md) | `[x]` 已验收 |
| `M5-05A` | 模块 01 教材与路径（后端）：零迁移受控原文切片接口 `/courses/{id}/chunks?ids=...` + 防作弊消息级 `source_chunk_ids` | Codex | [M5-05A](docs/tasks/M5-05A-backend-source-chunk-citations.md) | `[x]` 已验收 |
| `M5-06A` | 模块 05 教学执行（后端）：零迁移费曼「小迷糊同伴」可教代理 `feynman_persona` 块 + 无损降级 | Codex | [M5-06A](docs/tasks/M5-06A-backend-feynman-teachable-agent.md) | `[x]` 已验收（Phase 5 后端收官） |
| `M5-04B/05B/06B` | Phase 5 前端收官三连打包：三阶提示阶梯 + `[原文]` 溯源浮窗 + `FeynmanPersonaCard` + `FSRS-6` 标签同步 | Codex | [M5-FE-PACK](docs/tasks/M5-04B-05B-06B-frontend-phase5-polish-pack.md) | `[x]` 已验收（Phase 5 正式收官） |

---

## 3. Phase 1 最终端到端验收清单（全部打勾方可进入 Phase 2）

- [x] 1. 两份不同教材动态生成不同且 `source_chunk_ids` 真实有效的 DAG 知识路径。
- [x] 2. 连续讲解 2 轮后 Layer-1 防灌输护栏生效，第 3 轮切入检验动作。
- [x] 3. 连续答错 2 次后进入合法补救动作（存在未掌握前置时优先前置回顾，否则有限度补救重讲，不死锁）。
- [x] 4. 调用服务端 `/hint` 获取提示后答对，仅推进 `practiced_assisted`，不提升独立掌握度。
- [x] 5. 同一题重复提交（双击/重试）仅产生 1 条有效计分记录，绝不刷出虚假掌握。
- [x] 6. 等待费曼复述/摸底探测期间，学生发普通追问（如“没懂再讲下”）判为 `ungraded`，不被误判为答错。
- [x] 7. 未完成测验刷新页面后可完整恢复，且未提交前响应中绝不泄露 `expected_answer` 与 `rubric`。
- [x] 8. SSE 流中断后可通过历史接口恢复权威状态，不重复计分或推进。
- [x] 9. 质性（费曼）与量化/独立应用条件均满足后合法推进下一节点。
- [x] 10. 全部暂缓（`all_remaining_deferred`）与全部掌握（`course_completed`）严格区分。
- [x] 11. 真实 DeepSeek API（`deepseek-flash`）完成至少 1 次完整教学闭环烟雾测试。
- [x] 12. 单机一键启动并在真实浏览器走通全流程交互与视觉验收。（真实 `deepseek-flash` 端到端闭环与 1440/1100/390px 响应式验收通过）

---

## 4. Phase 2 最终端到端验收清单（详见 `docs/architecture-v2.md` 第 7 节）

- [x] 1. 规划器结合语境合理路由 `none` / `step_svg` / `interactive_widget` 且不绕过 Layer-1。
- [x] 2. `step_svg` 分步图解流畅切换（`data-step` / `data-say`）、多图 ID 隔离且拦截恶意脚本与外链。
- [x] 3. `interactive_widget` 在零同源 Websandbox 内滑块实时联动 KaTeX 公式，零预制硬编码，支持导出独立 HTML。
- [x] 4. 实验滑块遥测节流落库 `behavior_signal`，不虚假提升掌握度。
- [x] 5. 划选正文/KaTeX/SVG 发起右栏旁问卡片，并可升格全页继续多层嵌套。
- [x] 6. 交互实验支持「带当前参数快照发起旁问」。（真实浏览器 `w1=1.5, w2=2, b=2.5` 调参同步后发起旁问、引用参数并结案回流通过）
- [x] 7. 旁问上下文严格隔离，不污染主线 `interaction_state`、待完成测验或讲解计数。
- [x] 8. 点击「懂了，回主线」提炼 `BranchTakeaway` 回流记忆与活跃误解，并精准滚回锚点高亮闪烁。
- [x] 9. 费曼复述默认隐去原讲解（偷看调 `/peek` 记受助），生成双图对照并接入 `qualitative_verified` 闭环。（实测独立复述生成双图并排/缩放/图内划选，偷看 `/peek` 刷新持久化且仅计受助练习）
- [x] 10. Phase 1 全部既有测试 + Phase 2 新增测试全绿，真实浏览器结合 `deepseek-flash` 全套闭环通过。（后端 352/352 + 前端 43/43 + 真实浏览器零报错全通）

---

## 4.1 Phase 3 最终验收清单（对应 [架构 V3 第 6 节](docs/architecture-v3.md#6-phase-3-最终验收标准)）

- [x] 1. V2 旧会话经迁移 003 无损升级，补学栈默认为空数组（test_upgrade_v2_session）。
- [x] 2. 后置节点两次独立答错，REMEDIATE_PREREQ 自动压栈，主线指针保持不变。
- [x] 3. 前置达标后 ADVANCE_NEXT 自动回归并清零失败状态。手动退栈实测通过，嵌套、已掌握复核、防环及深度上限由自动化覆盖。
- [x] 4. 真实旁问结案提取前置缺口，双视口均可一键补学、查看面包屑并返回。
- [x] 5. 保持率衰减与掌握度解耦，重复练习不延长间隔，修改目标不新增证据。
- [x] 6. 到期队列按风险排序，路径栏和状态栏一致，完成复习后下次复习时间更新。
- [x] 7. 教学观测与日志一致，JSON 含证据时间线，CSV 轮次表带 UTF-8 BOM，隐私与公式注入测试通过。
- [x] 8. 全部五条校验通过，真实 Chrome、deepseek-flash 与独立内存库双视口复验通过。

---

## 5. 审核日志与关键变更记录

- **2026-12-25 (`P0-GOV`)**：完成三大开源项目源码调研，建立 `AGENTS.md`、`PROGRESS.md`、`docs/architecture.md` V1.0、`docs/frontend-design-spec.md` V1.0 与首批 6 张工单。
- **2026-12-25 (`P0-RFC`)**：完成 Codex 动手前 RFC 技术评审；全面采纳 D1–D8 全部 8 项高价值建议，升级 Architecture 与视觉规范至 V1.1，将 `M1-03` 拆分为 `M1-03A / M1-03B / M1-03C`（共 8 张 Phase 0/1 工单），新增 Phase 1 十二项最终验收标准。
- **2026-12-25 (`M0-01` 验收通过)**：独立 Review 全部 14 个交付文件并复跑 `uv run ruff check .` 与 `uv run pytest`（15/15 全绿）。8 表迁移、WAL 短事务、部分唯一索引、`deepseek-flash` 思考模式开关与单次纠错流水线均严格符合 V1.1。后续衔接提示：`M1-01` 的 `DAGValidationError` 需继承 `ValueError` 以便复用 `complete_json` 统一纠错；`M1-02` 接入请求级短连接时可在 `lifespan` 完成迁移后即关闭迁移连接并挂 `app.state.settings`。
- **2026-12-25 (`M0-02` 验收通过)**：独立 Review 全部 19 个前端文件并复跑 `pnpm tsc --noEmit`、`pnpm vitest run`（12/12）与 `pnpm build` 全绿。V1.1 共享 DTO（含 `cc35fe0` 新增的 4 项公开类型）、POST SSE 分片与中止解析、50ms 流式未闭合公式防闪烁与三栏响应式学术工作台设计系统均一次达标。后续衔接提示：`M1-04` 将有状态侧栏面板接入 `StudioShell` 时可按需懒渲染抽屉副本以避免双挂载重复副作用。
- **2026-12-25 (`M1-01` 验收通过)**：独立 Review 全部 10 个文件（`backend/app/domain/` 5 文件 + 5 组测试，含 5,120 种 idle 护栏组合不变量验证与上标防误判），首轮审核发现 `PublicDecisionSummary` 缺失 `kp_id` 后已完成补丁复核；`ruff` 全绿、`pytest` 99/99 通过。已确认两条衔接约定：`M1-03A` 调用 `apply_evaluation_update` 时传升序完整有效计分历史；`M1-03B` 协调器优先拦截 `course_completed` 与 `all_remaining_deferred` 终态。
- **2026-12-25 (契约增量：显性三档分层与动态难度)**：在 `docs/architecture.md`、`docs/frontend-design-spec.md` 与 `M1-02 / M1-03B / M1-04` 补齐 `LearnerLevel`、`DifficultyLevel`、`SessionPublic.learner_level`、`PublicDecisionSummary.target_difficulty` 及入课参数（均带安全默认值，不改 DB Schema）。`M1-02` 审核时核对是否已同步该扩展，并在 `M1-04` 顺手同步 `frontend/src/types/tutor.ts`。
- **2026-12-25 (`M1-02` 验收通过)**：独立 Review 全部 9 个新增/修改文件并复跑 `ruff` 与 `pytest`（130/130 通过）。同步完成了 `26b56ad` 三档学生层次适配，真实 `deepseek-flash` 实测同一份《一元一次方程》教材按 `beginner`（10 KP）与 `advanced`（8 KP）动态产出差异化路径并全过 DAG/来源校验；PyMuPDF 线程锁、防公式截断分块、防路径穿越、无写锁长事务均严格达标。
- **2026-12-25 (`M1-03A` 验收通过)**：独立 Review 全部 9 个新增/修改文件，首轮审核揪出 `_contains_private_text` 对单字母选项与短数字的 STEM 提示/反馈误杀问题，Codex 修复并追加 37 项正反回归用例后复跑 `ruff` 全绿、`pytest` 201/201 通过。共享 `Database` 封装、并发提示合并与竞态保护、原子抢占判题、旧题快照重放及费曼追问 `ungraded` 零惩罚全部达标。
- **2026-12-25 (`M1-03B` 验收通过)**：独立 Review 全部 10 个新增/修改文件并复跑 `ruff` 全绿、`pytest` 225/225 通过。`orchestrator` / `planner` / `executor` / `prompts` / `turn_repo` 解耦清晰，三档分层与动态难度、Layer-1 快速通道、题卡防泄底校验与安全降级、`owner_turn_id` 并发保护及取消/异常状态恢复全部一次达标。
- **2026-12-25 (`M1-03C` 验收通过 — Phase 1 后端收官)**：独立 Review 全部 5 个新增/修改文件并复跑 `ruff` 全绿、`pytest` 236/236 通过。`sessions.py` 流前 priming 拦截 404/409/422 及 `_SSEStreamingResponse` + `anyio.CancelScope(shield=True)` 断连回收严谨；`turn_repo.load_session_messages()` 实时通过 `QuizContract.to_public()` 投影 `active_quiz` 与消息内嵌 `quiz_card`，零泄底；真实 `deepseek-flash` 端到端烟雾闭环（拆解→讲解→出题→恢复→提示→幂等判题）验证通过。Phase 1 验收清单 1–11 项已打勾，仅余第 12 项待 `M1-04` 前端全栈合龙。
- **2026-12-26 (`M1-04` 验收通过 — Phase 1 MVP 全栈合龙)**：独立 Review 全部 19 个新增/修改前端文件并复跑 `pnpm tsc --noEmit`、`pnpm vitest run`（20/20）与 `pnpm build` 全绿。完整同步三档分层与动态难度契约、引入轻量 `remark-gfm` 支持表格+KaTeX、`StudioShell` 消除双挂载、`useStudio` 实现单写锁/StrictMode 保护/`turn_id` 隔离与刷新恢复、`QuizCard` 落实服务端提示与同答幂等提交，并在真实浏览器结合 `deepseek-flash` 完成全闭环与 1440/1100/390px 响应式验收。Phase 1 十二项验收标准 100% 达标！
- **2026-12-26 (`P2-SPEC` Phase 2 设计定稿)**：定稿增量架构契约 `docs/architecture-v2.md`（数据库迁移 `002_phase2_branches.sql`、规划器策略矩阵与 `visual_mode` 路由、双层可视化安全规范、无限嵌套旁问与 `BranchTakeaway` 回流、费曼双图对照与 `/peek` 防作弊），签发 `M2-01A / M2-02A / M2-03A / M2-01B / M2-02B / M2-03B` 六张原子工单，零破坏兼容 Phase 1。
- **2026-12-26 (`M2-01A` 验收通过)**：独立 Review 全部 13 个新增/修改文件并复跑 `ruff` 全绿、`pytest` 316/316 通过（含新增 80 项）。迁移 `002_phase2_branches.sql`、`domain/visuals.py` 静态安全防线、`planner.py` 策略矩阵与 `route_visual()` 硬门控、`orchestrator.py` 两步视觉生成（`block_start`→`content_block`）及失败纯文本无损降级均一次达标。
- **2026-12-26 (`M2-02A` 验收通过)**：独立 Review 全部 14 个新增/修改文件并复跑 `ruff` 全绿、`pytest` 331/331 通过（含新增 15 项）。无限嵌套分支 CRUD 与锚点存在校验、严格按线程隔离且绝不干扰主线 `interaction_state`/`kp_states`、结案 `expected_count` 并发保护与 `BranchTakeaway` 原子回流误解库，以及 8KB/`FiniteFloat` 实验遥测不计分均一次达标。
- **2026-12-26 (`M2-03A` 验收通过 — Phase 2 后端收官)**：独立 Review 全部 10 个新增/修改文件并复跑 `ruff` 全绿、`pytest` 352/352 通过（含新增 21 项）。`mark_retell_peeked()` 串行防作弊、`feynman_diagram.py` 同 `viewBox` 双图校验、无损降级、`turn_repo._replay()` 与 `branch_repo` 均支持 `feynman_diff`。指挥官额外执行真实 `deepseek-flash` 离线库外实测，`step_svg`（4.85s）、`interactive_widget`（8.26s，含 `renderFormula` 与 `tutorBridge`）、`branch_summarizer`（0.86s）与 `feynman_diff`（`partial` 5.84s 双图 / `correct` 3.02s 单图）5/5 全部一次通过校验！
- **2026-12-26 (`M2-01B` 验收通过)**：独立 Review 全部 13 个新增/修改前端文件并复跑 `pnpm tsc --noEmit`、`pnpm vitest run`（26/26）与 `pnpm build` 全绿。私有 DOMPurify SVG 净化与 ID 隔离、`StepSvgViewer` 分步显隐与内联 DOM 锚点、零同源 `@jetbrains/websandbox` + KaTeX `WeakMap` 退化 + 2s 节流遥测与独立沙盒 HTML 导出、以及 `block_start` / `content_block` 流式渲染均一次达标，且真实浏览器已验证沙盒隔离、KaTeX 与 RPC 回传。
- **2026-12-27 (`M2-02B` 验收通过)**：独立 Review 全部 18 个新增/修改前端文件并结合真实 `deepseek-flash` 完成两轮浏览器端到端联调与视觉巡检。首轮实测发现跨 KaTeX 划选捕获隐藏 `<math>` 导致符号三倍重复，Codex 在 `textAnchor.ts` 统一采用可见文本节点坐标空间修复并补测后，复跑 `pnpm tsc --noEmit`、`pnpm vitest run`（37/37）与 `pnpm build` 全绿；二轮真实浏览器跨双 KaTeX 公式（`$\hat{y}$`、`$y$`）实测零重复、`math .branch-mark` 为 0、SVG `<tspan>` 划选与分步回跳展开、右栏卡片⇄全页二级嵌套、`/resolve` 提炼回流与 `.branch-flash` 原位高亮、主线测验草稿隔离及 1100px 窄屏抽屉全部达标。备忘：`M2-03B` 收官联调时同步完成真实浏览器 `interactive_widget` 带参旁问验证。
- **2026-12-27 (`M2-03B` 验收通过 — Phase 2 正式收官)**：独立 Review 全部 10 个新增/修改前端文件并复跑全量校验（前端 `tsc` 0 错、`vitest` 43/43、`build` 成功；后端 `ruff` 全绿、`pytest` 352/352）。`FeynmanRecallCard` 精准遮罩同 KP 先前讲解并在 `/peek` 成功后自动回滚聚焦，`FeynmanDiffView` 实现双图并排/单图居中/独立 ID 隔离/缩放保锚与图内 `<tspan>` 划选，`frameContent.ts` 以 IIFE 隔离生成脚本修复全局 `renderFormula` 同名覆盖冲突。指挥官独立开展真实 `deepseek-flash` + Chrome 全栈复验，实测零同源沙盒调参+公式联动+遥测+带参旁问、费曼隐去原文+双图对照+图内划选、`/peek` 刷新持久化且不虚假点亮质性通关全部通过，Phase 2 十项验收标准 100% 达标！后续可优化项（纳入 Phase 3 / 体验抛光）：放宽后端 `planner.py` 实验快捷正则、为掌握标准与费曼摘要补轻量行内公式渲染。
- **2026-12-27 (`P3-00` 前端多屏流体排版验收通过)**：独立 Review 提交 `d0daaa5` 涉及的全部 8 个前端文件并复跑 `pnpm tsc --noEmit`、`pnpm vitest run`（43/43）与 `pnpm build` 全绿，同时完成 `1280×800` / `1440×900` / `1920×1080` / `2560×1440` 四视口真实浏览器视觉复验：流体根字号平滑伸缩（`16 → 16.39 → 17.68 → 19.41px`）、导入画布（`680 → 960px`）与三栏工作台（2K 下 `370 / 1700 / 490px`、内层阅读宽 `1126px`）比例舒展、`.reading` 滚动条全视口贴靠 `<main>` 右边界无悬空、`StepSvgViewer` 按已绘步骤动态收紧高度，且四视口均零横向溢出、零控制台报错。
- **2026-12-27 (`P3-01` 后端有界自主权与零正则语义规划验收通过)**：独立 Review 全部 10 个后端新增/修改文件并复跑 `uv run ruff check .` 与 `uv run pytest`（**422/422 通过**，含 `test_bounded_agency.py` 新增 70 项）。彻底删除 `planner.py` 全部自然语言正则，落地 9 类 `StudentTurnIntent` + `decline_visual` 单次联合语义规划与确定性 `align_plan()` 护栏裁决，`_DecisionFields` 严守前端 DTO 零破坏兼容，`redirect` 与 `SEEK_ANSWER` 裁剪上下文防泄底且对 `kp_states` 零副作用，`EXPLAIN_CONCEPT` / `FEYNMAN_RETELL` 提示词彻底净化动作边界。真实 `deepseek-flash` + Chrome 联调实测：首轮讲解无偷跑小练习、长句“请做一个可以调参的单个神经元交互实验，让我拖动权重和偏置看输出变化”直出零同源交互实验、跑题“聊电影”1 句温和桥接拉回且学习状态零变化。
- **2026-12-27 (`M3-01A` 验收通过 — Phase 3 后端 1/3)**：独立 Review 全部 16 个新增/修改后端文件并复跑 `uv run ruff check .` 与 `uv run pytest`（**442/442 通过**，含 `test_remediation_stack.py` 新增 20 项）。迁移 `003_phase3_remediation_and_srs.sql` 无损升级、纯函数 `domain/remediation.py` 严格守住深度上限 5/防环/多跳祖先校验、`remediation_repo.py` 复用轮次短事务实现自动压栈与达标自动回弹（含提交前二次 `ready_to_return` 校验与 `mastery_paths.current_kp_id` 主线保护）、已掌握前置回溯需自 `pushed_at` 后独立正确评测方可回归、`/remediation/push|pop` 404/409/422 冲突隔离全部一次达标。
- **2026-12-27 (`M3-02A` 验收通过 — Phase 3 后端 2/3)**：独立 Review 全部 10 个新增/修改后端文件并复跑 `uv run ruff check .` 与 `uv run pytest`（**459/459 通过**，含 `test_srs_scheduler.py` 新增 17 项）。零新表复用 `kp_states.retention_json`，纯函数 `domain/scheduler.py` 完整落地分类型先验、指数遗忘、同会话 `<0.25` 天防刷稳定性守卫、遗忘风险队列排序与无假证据 `desired_retention` 重算；`evaluator.py` 与 `policy.py` 在发题时冻结 `is_retention_review` 实现“到期复习错题记失误但绝不抹除 `mastered`”及结课后仍可复习，且受助与 `ungraded` 零污染 SRS、重放轮次复用 `completed_at` 保持时钟幂等。
- **2026-12-27 (`M3-03A` 验收通过 — Phase 3 后端正式收官 3/3)**：独立 Review 全部 5 个新增/修改后端文件并复跑 `uv run ruff check .` 与 `uv run pytest`（**471/471 通过**，含 `test_analytics_and_export.py` 新增 12 项）。`analytics_repo.py` 单次短读快照实现零新表全维度聚合，采用白名单证据投影、凭证正则脱敏、含前导空白与 BOM 的 CSV 公式注入防护、`utf-8-sig` BOM 及 `Cache-Control: no-store` / `X-Content-Type-Options: nosniff`，并在 `main.py` CORS 暴露 `Content-Disposition` 便于前端跨源下载，严守零答案/量规/教材原文泄露。Phase 3 后端三连全部收官！
- **2026-12-27 (`M3-01B` 验收通过 — Phase 3 前端 1/3)**：独立 Review 全部 11 个新增/修改前端文件并复跑 `pnpm tsc --noEmit`、`pnpm vitest run`（**50/50 通过**，含 `remediation.test.tsx` 新增 7 项）与 `pnpm build` 全绿。`remediationTargets()` 实现跨模块 DAG 祖先遍历与深度 5/栈内防重校验，`RemediationTrail` 采用暖琥珀细线与 `.reading-width` 完美对齐 V1.2 排版，`BranchRailCard` / `BranchPageView` 双入口支持旁问一键「去补前置」，`useStudio` 复用单写锁并在 SSE `state_update` 即时同步补学栈与模式，且主线测验/分支忙碌态严格隔离保护。
- **2026-12-27 (`M3-02B` 验收通过 — Phase 3 前端 2/3)**：独立 Review 全部 9 个新增/修改前端文件并复跑 `pnpm tsc --noEmit`、`pnpm vitest run`（**56/56 通过**，含 `srs.test.tsx` 新增 6 项）与 `pnpm build` 全绿。`useStudio` 实现 `queueRevision` 竞态防覆盖与 `scheduledStates` 精准调度字段投影，`MasteryPathSidebar` 展示可折叠「到期复习（N）」并保留已掌握节点绿色身份与 `待复习` 解耦共存，`LearnerStatusPanel` 展示记忆保持率、语义 `<time>` 下次复习时间与 `85%/90%/95%` 目标保持率切换，`StudioShell` 同步收窄右抽屉自动关闭选择器避免误关抽屉。

- **2026-12-27（M3-03A-R1，`e5479b2`）**：临时审核官实测发现七次快捷操作均误记为 continue_lesson。后端执行官修复允许的 action_hint 映射，复验新轮次出题、换例、复述分别记录 request_practice、ask_explain、request_retell。原始历史未回填，分析旧会话时需注意此偏差。
- **2026-12-27（M3-03B，`1aea9f7`，Phase 3 收官）**：交付仅涉及前端 7 个文件，原生 CSS 图表，未引入图表库。首次复跑前端 62、后端 471 项通过。实测两次取消和一次自动回归都计入 pop，前端执行官将“已回弹”修正为“已退栈”。隔离构建副本曾导致 Vitest 重复收集，清理后独立复跑 pnpm tsc --noEmit、pnpm vitest run（11 个文件，63/63）、pnpm build、uv run ruff check .、uv run pytest（475/475）全部通过。
  - **浏览器与数据条件**：本机无头 Chrome，Next 生产构建，真实 deepseek-flash 动态拆解《一元一次方程》得到 10 个知识点。仅在 :memory: 中设置已接触后置节点的起始状态、回拨复习时间模拟跨日，修复重启时内存传递同一会话。选择题以服务端答案作为测试判据，前端未收到私有字段。真实旁问提取 K1，K2 连错两题后自动转 K1，两次独立答对并通过费曼复述后回归 K2，失败计数归零。两次同会话练习稳定性和原截止日不变。目标切换 95% / 85% / 90% 未增加证据，两次到期复习均将队列从 2 降至 1，保留已掌握状态。
  - **观测与导出**：1280×800 抽屉及 2560×1440 三栏实测，根字号 16 / 19.412px，补学、复习、面板和审计表无横向溢出。最终 16 轮，首字延迟中位数 1287ms，独立验证 5/7（71%），旁问回流 2，补学压栈及退栈各 5，到期 1。两视口均实际下载并核对 JSON 3.0（43 条证据）及 CSV（16 行数据，逐字段比对），文件名、BOM、敏感字段检查通过。按 M3-03A 具体工单，CSV 仅含轮次，证据明细取 JSON，架构第 4 节的 CSV 描述较宽，交接时注意此口径。
  - **边界与清理**：主动点击未解锁节点触发预期 409，正常验收路径控制台零报错。长表滚到底部后表头不固定，可后续轻量优化。关闭 Chrome 时 Playwright 输出 Target closed 清理提示，已确认浏览器断开，前后端进程退出，3000/8000 无残留监听，未落盘数据库。未推送，未开启 Phase 4。
- **2026-12-28 (`P4-SPEC` Phase 4 立项定稿)**：完成指挥官交接与全学科架构复盘，确定 BKT/$\theta$ 与现有 `mastery_score` 双轨共存、保持全学科通用零重型数学库依赖；定稿增量架构 `docs/architecture-v4.md`（Track 0 / A / B / C），同步修正 `docs/architecture-v3.md` CSV 导出口径，签发首批原子工单 `P4-00` 与 `M4-01A`。
- **2026-12-28 (`P4-00` & `M4-01A` 并行验收通过)**：独立 Review 前后端全部交付文件并复跑全量校验——后端 `uv run ruff check .` 全绿、`uv run pytest` **492/492 通过**（含 `test_dynamic_learner_model.py` 新增 17 项）；前端 `pnpm tsc --noEmit` 0 错、`pnpm vitest run` **65/65 通过**、`pnpm build` 成功。`P4-00` 一键回环启动脚本、`README.md` 同步、`sticky` 审计表头与 `InlineMath` / `normalizeMath` 定界符清理一次达标；`M4-01A` 迁移 `004`、纯函数 `learner_model.py`（BKT + 1PL-IRT $\theta$ + 带滞回 `effective_level` + 多维画像）与纯 Python FSRS-5 + 4 套复习策略预设严守受助不刷分、同会话防刷与短事务纪律。同步签发 `M4-02A` 与 `M4-01B` 并行推进 Track A 合龙。
- **2026-12-28 (`M4-02A` & `M4-01B` 验收保底 + 切换至 UI V2.0 专项改版)**：独立 Review 全部前后端交付文件并复跑全量校验——后端 `uv run ruff check .` 全绿、`uv run pytest` **518/518 通过**（含 `test_zpd_and_microplan.py` 26 项）；前端 `pnpm tsc --noEmit` 0 错、`pnpm vitest run` **70/70 通过**、`pnpm build` 成功，顺手清理 Next.js 生成的 `frontend/AGENTS.md`。按负责人实测反馈与最新决策：暂缓 Track B/C，将 `docs/frontend-design-spec.md` 升级为 **V2.0（纯色零渐变、清晰对话卡片与动作语义区分、Readwise/Linear 级旁问线程、费曼原位收起提示）**，并并行签发专项工单 `P4-UI`（前端）与 `P4-SVG`（后端分步 SVG 防重叠自审）。
- **2026-12-28 (`P4-UI` & `P4-SVG` 验收通过 — 真实浏览器实测达标)**：独立 Review 全部前后端交付文件并复跑全量校验——后端 `uv run ruff check .` 全绿、`uv run pytest` **554/554 通过**（含 `test_step_svg_layout.py` 36 项中英文包围盒防重叠/越界与纠错重试测试）；前端 `pnpm tsc --noEmit` 0 错、`pnpm vitest run` **75/75 通过**（含 `studio-surfaces.test.ts` 零渐变防回归、`feynman.test.tsx` 原位收起提示与 `branching.test.tsx` 双向锚点高亮测试）、`pnpm build` 成功。真实浏览器（`1440×900` 与 `1280×800`）复验通过：纯色无渐变三层表面对比鲜明、AI 导师纯白卡片（动作语义竖条+胶囊+折叠决策依据）与柔雾蓝学生气泡层次清晰、深色悬浮划选条与右栏旁问聚焦线程卡及主线 `.branch-mark-active` 双向联动流畅，零横向溢出、零控制台与网络报错。
- **2026-12-29 (`M4-03A` Track B 后端验收通过)**：独立 Review 全部 15 个新增/修改后端文件并复跑 `uv run ruff check .` 全绿、`uv run pytest` **577/577 通过**（含 `test_rubric_criteria_and_targeting.py` 23 项），零外部重依赖。指挥官额外使用真实 `deepseek-flash` 与独立 `:memory:` 库完成非数学学科（生物学《光合作用》）全流程实测：简答题自动生成 4 条 `rubric_criteria` 且未判题公开 DTO 零泄露、不完整作答精准评出 `partial`/`missed` 逐条反馈与 `error_type=structural`、下一轮 `quiz_targeting` 精确捕获 4 条缺失要点并生成新情境靶向变式题。按「先后端验收、后前端联调」纪律，签发前端工单 `M4-03B`。
- **2026-12-29 (`M4-03B` Track B 全栈收官验收通过)**：独立 Review 全部 4 个前端修改文件并复跑 `pnpm tsc --noEmit` 0 错、`pnpm vitest run` **81/81 通过**、`pnpm build` 成功，确认零渐变红线。指挥官启动临时 `:memory:` 后端与真实 `deepseek-flash` + 浏览器完成全栈联调：粘贴非数学教材《光合作用两阶段》动态生成路径与简答题、确认提交前 `.rubric-checklist` 为 0（零泄露）、提交不完整作答后 `QuizCard` 原位渲染「得分要点 · 已达标 1 / 4」三态核对清单与评注，右栏实时同步主要错因与 BKT/SRS 状态，`1440×900` 与 `1280×800` 均零横向溢出、零控制台与网络报错，验收后已关闭临时服务并确认端口清空。按先后端验收纪律，签发 Track C 后端工单 `M4-04A`。
- **2026-12-29 (`M4-04A` Track C 后端验收通过)**：独立 Review 全部 23 个新增/修改后端文件并复跑 `uv run ruff check .` 全绿、`uv run pytest` **592/592 通过**（含 `test_track_c_memory_profiles_outline.py` 15 项）。迁移 `006` 无损升级、`PathDraftCache` 防并发重放且不泄露 `raw_text`、`MemoryCompressor` 异步事务外执行+12s 超时+双向隐私正则过滤、`ProfileRepository` 去重沉淀长期档案均一次达标。真实 `deepseek-flash` + `:memory:` 实测计算机网络《HTTP 与会话》：`preview-path` 拆解 3 KP 且无 `raw_text`、`commit-path` 标记 `K1` 已掌握后自动跳过聚焦 `K2`（进度 33.3%）且重放返回 404、`MemoryCompressor` 精准提炼通话类比与误解化解摘要。按先后端后前端纪律，签发前端工单 `M4-04B`。
- **2026-12-29 (`M4-04B` Track C 前端验收通过 — Phase 4 正式收官)**：独立 Review 全部 9 个新增/修改前端文件（含新增 `OutlinePreview.tsx` 与 `outline-and-profile.test.tsx`）并复跑 `pnpm tsc --noEmit` 0 错、`pnpm vitest run`（14 文件 **88/88 通过**）与 `pnpm build` 成功，核对 `globals.css` 零渐变红线。指挥官启动临时 `:memory:` 后端与真实 `deepseek-flash` + Chrome 完成 Track C 全栈闭环实测：粘贴计算机网络《HTTP 与会话》经 `POST /courses/preview-path` 动态渲染「学习路径预览」、修改课程标题追加「（已定制）」并勾选跳过 KP1（底栏实时汇总「已修改标题 · 已勾选 1 个跳过项」）、点击「确认并开始学习」经 `commit-path` 建课进入工作台——左栏显示定制标题与 `总体掌握 33.3%`、KP1 标为绿色已掌握并同步显示于右栏前置知识、中栏自动跳过 KP1 聚焦 KP2《TCP 三次握手》并完成首轮讲解与 4 步无重叠 SVG 时序图渲染；`1440×900` 与 `1280×800` 双视口零横向溢出、零控制台与网络报错，验收后已关闭临时服务并确认 `3000/18000` 端口无残留监听。至此 **Phase 4 全部主线 Track（Track 0 / Track A / UI V2.0 & SVG / Track B / Track C）正式收官**（后端 592/592、前端 88/88 全绿）。
- **2026-12-29 (`P4-UI-V3` 视觉规范 V3.0 定稿与工单签发)**：完成 Figma 纯净冷白高保真重设计与对 Codex 输出蓝本 `zhixu-desktop.html`（首页、路线图、大纲三视口）的独立视觉与契约审查；确立「彻底去暖黄、严守零渐变、前两页采用知序宽屏双栏+动态拓扑路线图/大纲双视图、三栏工作台采用 Figma V3.0 去大数字微可视化右栏与 6 类克制动效」方案，升级 [docs/frontend-design-spec.md](docs/frontend-design-spec.md) 至 V3.0 并签发前端工单 `P4-UI-V3`。
- **2026-12-29 (`P4-UI-V3` 前端 UI V3.0 纯净冷白重设计验收通过)**：独立 Review 全部 17 个新增/修改前端文件（零后端及 API/DTO 契约改动），复跑 `pnpm tsc --noEmit` 0 错、`pnpm vitest run`（15 文件 **96/96 通过**，含 `dagLayout.test.ts` 与全仓零渐变/零暖黄测试 `studio-surfaces.test.ts`）与 `pnpm build` 成功。`dagLayout.ts` 实现 Kahn 最长路径动态拓扑分层与超 3 节点自动分行，`RouteMap.tsx` 实现长边外绕避障贝塞尔连线与 `ResizeObserver` 响应式重算，`OutlinePreview.tsx` 实现无损源图投影与撤销移除（恢复模块/先修边/跳过态）及 FLIP 模块调序，`CourseIngestView.tsx` 落地宽屏双栏导入、确定性书脊继续学习列表与 41 格标尺二次确认重置，`LearnerStatusPanel.tsx` 彻底移除大号 KPI 数字盒升级为能力光谱轨、4px 掌握条、FSRS-5 迷你衰减曲线与通关点阵，全站落地 6 类克制动效与 `prefers-reduced-motion` 降级。真实 `deepseek-flash` + `:memory:` 后端 + Chrome 三视口实测通过：`1280×800` 笔记本首屏按钮 `y=661px` 完整可见且工作台自动折叠右抽屉、`2560×1440` 2K 屏流体根字号平滑放缩至 `~19.41px`、`1440×900` 三栏工作台与动态路线图跳过/撤销联动均零横向溢出、零控制台报错、24/24 网络请求全绿，验收后已关闭临时服务并确认端口清空。
- **2026-12-29 (`P5-SPEC` Phase 5 立项定稿与首单 `M5-01A` 签发)**：围绕「产品演示惊艳度最大化 × 零重型依赖 × 零界面臃肿」原则，完成六大模块 6×1 精简高光路线图定稿（[docs/architecture-v5.md](docs/architecture-v5.md)），采用逐个模块、先后端后前端节奏，率先签发第 1 个模块后端工单 `M5-01A`（模块 03 学生建模：FSRS-6 间隔调度 + DAG 先修先验传递）。
- **2026-12-29 (`M5-01A` 验收通过 & 签发 `M5-02A`)**：独立 Review 全部 9 个新增/修改后端文件并复跑 `uv run ruff check .` 全绿、`uv run pytest` **607/607 通过**（含 `test_fsrs6_and_dag_prior.py` 15 项）。`scheduler.py` 准确升级至 FSRS-6 标准 21 参数（$w_{20}=0.1542$、$w_{19}$ 同日阻尼），满足 $R(t=S)=0.90$ 恒等式并无损兼容历史 `fsrs5`/`v3_srs` 记录；`learner_model.py` 实现单跳真实信号 DAG 先验传递（严守 `[0.08, 0.70]` 钳位与 `observation_count=0` 零虚假掌握边界），并在 `evaluator.py` 与 `course_repo.py` 短事务接入。已本地提交 `25b2af4`，并细化 [docs/architecture-v5.md](docs/architecture-v5.md) 签发第 2 个模块后端工单 `M5-02A`（迁移 `007` SQLite FTS5 `trigram` 情景记忆召回）。
- **2026-12-29 (`M5-02A` 初版 Review → R1 语义向量升级)**：审核后端 Codex 交付的纯 FTS5 初版，实测发现连续无空格中文长句（如课程标题或学生自然语言提问）被整体括入双引号导致 FTS5 召回为空。经与负责人确认，将 [docs/architecture-v5.md](docs/architecture-v5.md) 第 3 节与 [M5-02A](docs/tasks/M5-02A-backend-sqlite-fts5-episodic-memory.md) 升级为 R1 方案：引入轻量 `fastembed`（ONNX Runtime，默认 `BAAI/bge-small-zh-v1.5`）在 SQLite 事务外计算 `float32 BLOB` 语义向量并做余弦召回，同时修复 FTS5 中文滑动 3 字 trigram 作为字面加分与离线兜底；待后端 Codex 按 R1 返工交付后统一验收提交。
- **2026-12-29 (`M5-02A` R1 语义向量升级验收通过)**：独立 Review 全部新增/修改后端文件（含 `embeddings.py`、`007_memory_fts5.sql`、`memory_repo.py`、`memory/service.py`、`evaluator.py`、`branch_repo.py`、`profile_repo.py`、`orchestrator.py`、`prompts.py`、`config.py`、`main.py` 及 45 项 `test_episodic_memory_fts5.py` 测试），复跑 `uv run ruff check .` 零警告、`uv run pytest` **652/652 全绿**（沙盒无网零外网下载）。指挥官额外开展真实 `BAAI/bge-small-zh-v1.5`（512 维 ONNX）+ `deepseek-flash` 联合实测：热查询延迟 **`3.4–4.8ms`**、7 条批量 `20.1ms`（`2.9ms/条`）；跨学科零字面重合精准召回（化学配平 → 一元一次方程天平类比 `0.656`、网络三次确认 → TCP 打电话类比 `0.629`、自变量/因变量混淆 → 函数定义域/值域误解 `0.617`、无关问句 `0 hits`）；真实《质量守恒定律》首轮教学（`5.59s`）自然借用数学“天平”类比且零内部字段泄露、零虚假掌握（`stage=covered / mastery=0.0`），重置长期档案后 `memory_entries` 与 `memory_entries_fts` 同步归零。
- **2026-12-30 (`M5-03A` 错因驱动选择题干扰项验收通过)**：独立 Review 全部 9 个修改源码文件、迁移 `008_phase5_distractor_misconceptions.sql` 与 37 项新增单测（[test_distractor_misconceptions.py](backend/tests/test_distractor_misconceptions.py)），复跑 `uv run ruff check .` 零警告、`uv run pytest` **689/689 全绿**。`QuizContract.distractor_misconceptions` 严守私有隔离（`to_public()` / `/messages` / `/hint` / `/export` 与 `_PRIVATE` 零泄露），`validate_quiz` 强制覆盖全部错误选项并拦截互抄与泄底，`deterministic_grade` 实现 0ms Tier-1 错因诊断，`memory/service.py` 顺手按 `detected_at` 倒序取最新 3 条活跃误解供 `quiz_targeting`。真实 `deepseek-flash` + `BAAI/bge-small-zh-v1.5` 实测：计算机网络/化学/生物多学科单选干扰项 **6/6 一次通过**（`1.86–3.39s`）；选错干扰项 `'B'` 端到端 **`30.2ms`（`LLM review calls = 0`）**，即时返回 `[structural]` 靶向纠偏、写入 `active_misconceptions` 与 512 维向量情景记忆，并驱动下轮 `quiz_targeting` 在 `2.46s` 内针对「第二次握手 `SYN-ACK`」生成全新情境变式题。
- **2026-12-30 (`M5-04A / M5-05A / M5-06A` 后端收官三连统一验收通过)**：独立 Review 全部 15 个生产文件（含新增 `009_phase5_progressive_hints.sql` 与 `feynman_persona.py`）及 54 项新增单测（`test_progressive_hints_and_anti_sycophancy.py` / `test_source_chunk_citations.py` / `test_feynman_teachable_agent.py`），复跑 `uv run ruff check .` 零警告、`uv run pytest` **743/743 全绿**，零前端文件改动。真实 `deepseek-flash` 联合实测全部达标：`M5-05A` `EXPLAIN` 精确挂载 `source_chunk_ids`、`GET /courses/{id}/chunks` 受控返回切片且零 `raw_text`、`POP_QUIZ`/`FEYNMAN_RETELL` 严格留空防作弊；`M5-04A` 三阶渐进提示（`0.81s / 1.04s / 1.20s`）层次分明不泄底、跳阶 `409`、同阶幂等、3 阶受助答对仍仅推进 `practiced_assisted / mastery=0.0`，对抗质疑「两次握手就够了」温和坚守教材依据零迎合；`M5-06A` `3.35s` 动态生成初学同伴「小林」困惑卡片（重放一致），学生纠偏后 `10.00s` 无缝产出 `feynman_diff` 并肯定对同伴误解的纠正。至此 **Phase 5 全部 6 个模块后端 100% 收官**，签发前端收官三连打包工单 [M5-04B-05B-06B](docs/tasks/M5-04B-05B-06B-frontend-phase5-polish-pack.md)。
- **2026-12-30 (`M5-04B / M5-05B / M5-06B` 前端收官三连验收通过 — Phase 5 正式收官)**：独立 Review 全部 14 个新增/修改前端文件（零后端改动），复跑 `pnpm tsc --noEmit` 0 错、`pnpm vitest run`（16 文件 **102/102 通过**，含 `phase5-polish.test.tsx` 6 项及 `studio-surfaces.test.ts` 零渐变零暖黄守卫）与 `pnpm build` 成功。指挥官启动临时 `:memory:` 真实后端（`deepseek-flash` + 本地 `BAAI/bge-small-zh-v1.5`）+ Next.js 生产构建并在真实浏览器完成 `1440×900` / `1280×800` / `2560×1440` 三视口全栈验收：
  - `FSRS-6` 标签同步生效，全站生产 CSS 样式表 `gradient(` 计数严格为 `0`；
  - `M5-05B` 首轮讲解消息与顶部知识点头栏均展示 `[原文]` / `教材原文` 胶囊，点击弹出纯冷白 Portal 浮窗（完全位于视口内、防裁切、`Escape` 关闭），测验待答与费曼未偷看回忆态下严格自动隐藏防作弊；
  - `M5-04B` `QuizCard` 原按钮清晰递进 `需要提示 (1/3)` → `更进一步提示 (2/3)` → `更进一步提示 (3/3)` → `已展示全部提示 (3/3)` 禁用，依次累积呈现 `01 轻点拨`、`02 核心线索`、`03 分步拆解`；
  - `M5-06B` 费曼环节动态呈现同伴「林小满」困惑卡片（`.persona-card`）与遮罩回忆提示，学生以小老师视角纠偏后无缝渲染 `FeynmanDiffView` 因果图与 4 项拆解，最终答对随堂题达 `总体掌握 100%` 结课；
  - 全程零控制台报错、零 `>=400` 网络失败、三视口零横向溢出，验收后已关闭临时服务并确认 `3000/18000` 端口清空。至此 **Phase 5 六大模块 6×1 精简高光升级正式全栈收官**（后端 **743/743** + 前端 **102/102** 全绿）。

---

## 6. 已知局限与后续可替换优化清单

| 编号 | 所属模块 / 工单 | 当前方案 | 已知局限（小缺陷） | 后续替换 / 升级路径 |
|---|---|---|---|---|
| `TD-01` | 模块 02 学习记忆（`M5-02A`） | `fastembed`（CPU ONNX）+ `BAAI/bge-small-zh-v1.5`（512 维，约 95MB） | 1. 属纯中文轻量模型，对**全英文教材或重度代码内容**语义召回偏弱；<br>2. 对极抽象跨学科暗喻的相似度区分边界略窄，实测理工科无关条目存在 `0.46–0.52` 基底分，在默认阈值 `0.45` 下偶有次位伴随噪声（强命中在 `0.61–0.66`，当前由 LLM 自行忽略）；<br>3. 首次真实运行需从 HuggingFace 拉取约 95MB 权重（国内直连慢时需配置 `HF_ENDPOINT=https://hf-mirror.com`，超 10s 时首轮自动降级至 FTS5 待后台缓存完成）。 | 已预留配置解耦与 `embedding_dim` 按行隔离：<br>1. **零代码切换**：改环境变量 `EMBEDDING_MODEL` 为 `BAAI/bge-base-zh-v1.5` 或多语种模型（如 `intfloat/multilingual-e5-small`），或切 `EMBEDDING_PROVIDER=openai` 接入远端 Embedding API；后续也可视需要微调 `min_similarity`（如 `0.52–0.55`）；<br>2. **本机 GPU 升级**：后续如需利用本地 PyTorch GPU 环境跑大模型（如 `BAAI/bge-m3` / `Qwen3-Embedding`），仅需在 `backend/app/engine/embeddings.py` 新增一个 provider 分支（或起独立本地 OpenAI 兼容 embedding 服务对接 `provider=openai`），无需改动数据库或召回主逻辑。 |
