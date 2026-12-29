# 增量架构规范 V5.0（Phase 5：六大模块 6×1 精简高光升级）

> **定位**：Phase 5 在 Phase 4 + UI V3.0 稳定基线之上，以**「产品演示惊艳度最大化 × 零重型依赖 × 零界面臃肿」**为铁律，对六大核心模块各做 **1 项高杠杆手术刀级升级**，并严格按**逐个模块、先后端验收再前端联调**的顺序推进。
> **核心不变量**：
> - 严禁引入重型基础设施（不上图数据库、向量数据库、Redis 或重型解析框架），全部基于现有 `FastAPI + SQLite + Next.js` 实现；
> - 严守既有六大红线（零硬编码教学内容、覆盖≠掌握、不造假掌握、Layer-1 不可绕过、私有答案/量规/错因标签严禁泄露前端、短事务 WAL）；
> - 全站坚守 V3.0 纯净冷白零渐变美学，6 项升级中 4 项纯内核/复用原控件，严禁在界面上堆砌冗余按钮与卡片。

---

## 1. Phase 5 逐模块推进总表

| 顺序 | 对应模块 | 工单编号 | 唯一聚焦升级项 | 前端是否改动 |
|---|---|---|---|---|
| **1** | **03 学生建模** | `M5-01A` | 升级 **FSRS-6**（21 参数含 $w_{20}$ 可调幂律遗忘曲线与同日衰减项 $w_{19}$）+ **DAG 先修先验传递**（前置掌握度平滑校准未观测后置节点的 BKT 先验 $P(L_0)$） | 无（纯后端内核，自动呈现在现有光谱轨与保持率曲线） |
| **2** | **02 学习记忆** | `M5-02A` | 迁移 `007`（SQLite 原生 `FTS5` 记忆索引表）+ 跨轮/跨课 **历史类比与顽固误解 Top-3 情景召回** 注入 Prompt | 无（纯后端内核，零 UI 增量） |
| **3** | **06 学习评价** | `M5-03A` | **错因驱动选择题干扰项**（服务端私有 `distractor_misconceptions` 映射；Tier-1 选错 0 延迟确定性诊断具体误解并直接入库驱动下一题靶向变式） | 无（复用现有 `QuizCard` 反馈区） |
| **4** | **04 教学规划** | `M5-04A` → `M5-04B` | **三阶渐进提示阶梯**（`hint_level`: 1 轻点拨 → 2 核心线索 → 3 分步拆解，单题至多 3 阶且绝不泄底）+ **反迎合护栏**（严禁对错误/含糊作答盲目赞美） | 极轻（复用原「需要提示」按钮显示 `1/3` 与累积阶梯提示） |
| **5** | **01 教材与路径** | `M5-05A` → `M5-05B` | **NotebookLM 式原文溯源**（受控课程 `chunks` 按 `chunk_id` 查询接口 + 公开块级引用标注） | 极轻（微角标 `[原文]` + 纯冷白溯源浮窗） |
| **6** | **05 教学执行** | `M5-06A` → `M5-06B` | **费曼「小迷糊同伴」可教代理模式（Teachable Agent）**（费曼入口动态构造带典型误区的初学同伴向学生请教，学生纠错后无缝接双图对照） | 极轻（复用原费曼环节，仅做同伴挑战微视觉区隔） |

---

## 2. 模块 03 · 学生建模增量设计（`M5-01A`）

### 2.1 FSRS-6 间隔调度升级（`backend/app/domain/scheduler.py`）
- **算法升级**：采用 FSRS-6 标准 21 参数默认权重 `_W6`（`w[0]..w[20]`，来自 `open-spaced-repetition/fsrs-rs` 默认集），关键演进：
  1. **动态遗忘曲线衰减参数 $w_{20}$**：
     - `decay = -w[20]`（默认 $w_{20} = 0.1542$，使不同记忆深度呈现更贴合实证的扁平幂律曲线）；
     - `factor = 0.9 ** (1 / decay) - 1`（满足 $R(t = S) = 0.9$ 恒等式）；
     - `retrievability(t, S) = (1 + factor * t / S) ** decay`；
     - `interval(S, target) = S / factor * (target ** (1 / decay) - 1) * strategy_multiplier`。
  2. **同日短间隔稳定性阻尼项 $w_{19}$**：
     - 当 `elapsed < SAME_SESSION_DAYS` 且本次为失败/部分（`rating < 3`）时，更新公式升级为 `S' = S * exp(w[17] * (rating - 3 + w[18])) * S ** (-w[19])`（高稳定性节点在同日失误时的衰减更平滑合理）；
     - 保持既有的 **同会话答对防刷守卫**（`elapsed < SAME_SESSION_DAYS and verdict == CORRECT` 不延长 `stability_days` 与 `next_review_at`）。
  3. **向后兼容旧数据（零迁移破坏）**：
     - 新建与新调度记录写入 `algorithm = "fsrs6"`，并可保留 `decay: float = 0.1542`（在 `RetentionState` 带默认值，旧库 `algorithm = "fsrs5"` 或缺 `decay` 字段时自动无损读取：对 `algorithm == "fsrs5"` 仍按 `FSRS5_DECAY = -0.5` 计算当前保持率，待下一次复习或修改策略时平滑升级为 `fsrs6`）。

### 2.2 DAG 先修先验传递（`backend/app/domain/learner_model.py` + `engine/evaluator.py` + `memory/`）
- **核心思想**：若学生在某知识点 $k$ 尚未产生独立观测（`observation_count == 0`），其 BKT 初始掌握先验 $P(L_0)$ 不应仅机械取静态档位 `_PRIOR[declared_level]`，而应参考其直接先修节点集合 $\text{Pa}(k)$ 的实时掌握表现进行**有界平滑校准**：
  - 定义纯函数 `compute_dag_prior(kp, kp_states, declared_level) -> float`：
    - 基准先验 $p_0 = \text{\_PRIOR}[\text{declared\_level}]$（入门 0.15 / 进阶 0.30 / 精通 0.45）；
    - 若无有效先修节点或所有先修均无观测/未掌握，直接返回 $p_0$；
    - 对每个先修节点 $u \in \text{Pa}(k)$ 取其有效估计 $m_u$：优先取 `u.cognitive["p_mastery"]`（当 `observation_count > 0`），否则若 `u.learning_stage == MASTERED` 且 `u.mastery_score > 0` 取 `u.mastery_score`，若为 `pre_mastered`（大纲声明跳过且无实测）给予克制先验 `0.75`；
    - 仅纳入已有有效信号（非 `not_started`）的先修均值 $\bar{m}$，按保守权重向 $\bar{m}$ 收缩：
      $$p_{\text{adj}} = p_0 + \alpha \cdot (\bar{m} - p_0), \quad \alpha = 0.30$$
    - 严格钳位在 `[0.08, 0.70]`（**绝对红线**：先验传递绝不可把未实测节点推到掌握阈值 $\ge 0.80$，更绝不可改动 `mastery_score`、`independent_attempts` 或 `learning_stage`！）。
- **接入点**：
  1. **建课/大纲提交后及前置节点评测后**：仅在目标后置节点 `cognitive.observation_count == 0` 且 `learning_stage != MASTERED` 时，刷新其 `cognitive.p_mastery`（写入 `kp_states.cognitive_json`），并保留 `observation_count == 0`；
  2. **首次评测 `update_bkt` 时**：若尚无 `CognitiveState`，自动以 `prior_override=compute_dag_prior(...)` 初始化，再做贝叶斯后验更新；
  3. **规划与观测透明化**：前端已有的 `bkt_p_mastery` 与右栏微可视化自动实时受益，零新增 UI 字段。

---

## 3. 模块 02 · 学习记忆增量设计（`M5-02A`：本地 Embedding 语义向量 + SQLite FTS5 混合情景召回）

### 3.1 Embedding 运行时与存储架构（零外部向量库、零 PyTorch）
- **轻量本地中文向量模型**：引入 `fastembed`（ONNX Runtime，无需 PyTorch），默认模型 `BAAI/bge-small-zh-v1.5`（512 维，缓存至 `backend/data/runtime/models`）；同时支持环境变量切换 `EMBEDDING_PROVIDER=local|openai|disabled`（可无缝指向兼容 OpenAI `/embeddings` 的远端接口，或在离线单测/降级场景静默回退）。
- **数据库迁移 `007_memory_fts5.sql`**：
  - `memory_entries` 新增 `embedding_blob BLOB`（`struct` 紧凑 `float32` 数组，每条仅 2KB）与 `embedding_dim INTEGER NOT NULL DEFAULT 0`，与 `id / session_id / path_id / course_id / kp_id / kp_name / entry_type / tag / content / reoccurred_count / resolved / created_at / updated_at` 同表存储；
  - 保留 `memory_entries_fts`（SQLite 3.49 原生 `FTS5` `tokenize='trigram'`）作为**字面精确加权与离线无向量兜底**。
- **短事务与隐私铁律**：
  - 所有文本先经 `_PRIVATE` 过滤后再计算向量（敏感词绝不送入 Embedding 模型）；
  - 向量推理（`asyncio.to_thread` 本地 ONNX 或远端 HTTP）**严格在 SQLite 事务之外执行**，算完向量后再进入短写/读事务；
  - 调用 `ProfileRepository.reset_profile()` 时同步清空 `memory_entries`（含向量）与 `memory_entries_fts`。

### 3.2 四类写入点
1. **评测误解记录/复发（`backend/app/engine/evaluator.py`）**：`_apply_grade` 检测到 `MisconceptionItem` 时，先在事务外计算向量，再在短事务内写入/递增 `reoccurred_count`。
2. **旁问结案回流（`backend/app/storage/branch_repo.py`）**：分支结案写入 `BranchTakeaway` 前在事务外为 `one_line_summary` 与 `exposed_misconceptions` 批量计算向量，再随结案短事务一并落库。
3. **L2 滚动压缩沉淀（`backend/app/storage/memory_repo.py` `save_summary`）**：在进入写事务前为 `effective_analogies`、`key_breakthroughs`、`resolved_misconceptions` 预计算向量，CAS 更新成功后同事务写入。
4. **重置清空（`backend/app/storage/profile_repo.py` `reset_profile`）**：同步清空 `memory_entries` 与 `memory_entries_fts`。

### 3.3 语义 + 字面混合召回与 Prompt 注入
- 在 `MemoryRepository` 实现 `retrieve_episodic_memories(conn, query_text, *, session_id, kp_id, query_embedding=None, limit=3)`：
  - **主路径（语义向量余弦相似度）**：当 `query_embedding` 可用时，扫描同维度非敏感候选记忆（最近 500 条内 `<2ms`），过滤相似度阈值（如 `cos >= 0.45`），即使**跨学科零字面重合**（如数学“天平平衡”类比 → 化学方程式配平）也能精准召回；并叠加 FTS5 精确命中微加分、复发次数加权与跨课复用加权；
  - **兜底路径（FTS5 中文滑动 trigram + 短词 `LIKE`）**：当向量关闭或推理异常返回 `None` 时无感降级，对 `>=4` 字连续中文片段切分滑动 3 字 trigram（剔除常见疑问虚词防误召回），确保零崩溃；
- 在 `MemoryService.build_turn_context(..., thread_id="main")` 事务外计算查询向量，仅当召回非空时注入 Top-3 `episodic_memories` 至 `planner_summary` 与 `executor_context`，并在 `prompts.py` 引导模型自然关联而不将其当作掌握证据。

---

## 4. 模块 06 · 学习评价增量设计（`M5-03A`：错因驱动选择题干扰项）

### 4.1 核心动机与零延迟诊断闭环
当前 Tier-1 选择题确定性判题（`backend/app/domain/grading.py`）仅返回 `verdict=INCORRECT`，`error_type`、`misconception_tag`、`feedback_md` 均为空：学生选错无法获得针对所选干扰项的精准纠偏，系统也无法将选择题暴露的误解写入 `kp_states.active_misconceptions`、`memory_entries`（`M5-02A` 情景记忆）与下轮 `quiz_targeting`。

`M5-03A` 将选择题干扰项升级为**错因驱动设计（Misconception-Driven Distractors）**：出题阶段为每个错误选项绑定位私有诊断契约；判题阶段依然保持 **Tier-1 纯确定性 0ms 判定（零额外 LLM 调用）**，选错即刻命中对应误解，自动打通：
`选错干扰项 → 0ms 确定性命中 DistractorDiagnosis → 即时展示靶向 feedback_md → 写入 active_misconceptions + learning_evidence(error_type) + memory_entries(向量情景记忆) → 驱动下轮教学纠偏与 quiz_targeting 靶向变式出题`（**纯后端升级，复用前端现有 `QuizCard` 反馈区，零前端代码改动**）。

### 4.2 私有契约与防泄露边界（`backend/app/domain/models.py`、`memory_compressor.py`）
- 新增私有值对象 `DistractorDiagnosis(Model)`：
  - `misconception_tag: Identifier = Field(max_length=80)`：简洁可复用的误解标签（如 `"混淆两次与三次握手"`）；
  - `error_type: ErrorType = ErrorType.STRUCTURAL`：标准四类错因之一（`structural | deviation | application | metacognitive`）；
  - `diagnosis: Identifier = Field(max_length=240)`：面向学生的 1–2 句靶向诊断反馈，点明选择该干扰项暴露的思维误区，**严禁泄露标准答案、其他选项正误或评分量规**。
- `QuizContract`（服务端完整契约）新增私有字段：
  - `distractor_misconceptions: dict[str, DistractorDiagnosis] = Field(default_factory=dict)`（键为错误选项键，如 `"B"` / `"C"` / `"D"`）。
- **严防泄露铁律**：
  - `distractor_misconceptions` **绝不进入 `_QuizFields` 或 `QuizCardPublic`**，`QuizContract.to_public()` 无论判前判后均将其彻底剥离（判后仅在学生选错时，通过既有 `feedback_md` 与 `error_type` 展示被命中的那一条诊断，未选干扰项的内部标签永不下发）；
  - `backend/app/engine/memory_compressor.py` 的 `_PRIVATE` 正则补充 `distractor_misconceptions`，确保私有字段名绝不进入 L2 摘要或情景记忆。

### 4.3 数据库迁移 `008_phase5_distractor_misconceptions.sql` 与仓储兼容
- 新增迁移 `backend/app/storage/008_phase5_distractor_misconceptions.sql` 并注册至 `migrations.py`（版本升至 `8`）：
  ```sql
  ALTER TABLE quiz_interactions
  ADD COLUMN distractor_misconceptions_json TEXT NOT NULL DEFAULT '{}';
  ```
- `backend/app/storage/quiz_repo.py`：
  - `insert_quiz` 序列化持久化 `distractor_misconceptions_json`；
  - `read_quiz` 反序列化还原至 `QuizContract.distractor_misconceptions`（历史迁移旧行默认 `{}` 无损读取）。

### 4.4 出题提示词、强校验与 Tier-1 确定性诊断
- **`backend/app/engine/prompts.py`（`ACTIONS[A.POP_QUIZ]`）**：
  - 要求 `question_type == "single_choice"` 时，每个错误选项都必须对应一个真实的典型学习误区（而非随意凑数），并在 `distractor_misconceptions` 中为**每一个错误选项键**提供 `{misconception_tag, error_type, diagnosis}`；非单选题输出 `{}`。
- **`backend/app/engine/executor.py`（`QuizDraft` + `validate_quiz`）**：
  - `QuizDraft` 增加 `distractor_misconceptions: dict[str, DistractorDiagnosis] = Field(default_factory=dict)`；
  - 单选题强校验（触发 `complete_json` 统一单次纠错重试）：
    1. `set(quiz.distractor_misconceptions.keys()) == {o.key for o in quiz.options if o.key != quiz.expected_answer}`（必须精准覆盖全部错误选项，严禁包含 `expected_answer` 或不存在的键）；
    2. 每一条 `diagnosis` 与 `misconception_tag` 必须通过 `_contains_private_text(quiz, ...)` 检查（不得泄露答案/量规/解析）；
    3. 每个 `option.text` 不得包含对应 `misconception_tag`（长度 `>= 4` 时）或显性正误/干扰标注（如 `（错误）`/`（误区）`），防止题面直接暴露干扰意图。
  - 非单选题强校验：`distractor_misconceptions` 必须为空 dict。
- **`backend/app/domain/grading.py`（`deterministic_grade`）**：
  - 当 `question_type == SINGLE_CHOICE` 且判定 `not correct` 时，按大小写无关查找 `given` 对应的 `DistractorDiagnosis`：
    - 命中时直接返回 `GradeResult(verdict=INCORRECT, error_type=diag.error_type, misconception_tag=diag.misconception_tag, feedback_md=diag.diagnosis, criteria_results=...)`；
    - 历史旧题无映射（`{}`）时保持原有 `error_type=None, misconception_tag=None, feedback_md=""` 无损兼容。
- **`backend/app/engine/evaluator.py`（纵深防御）**：
  - 在 `_evaluate` 拿到 Tier-1 `grade` 后，同样执行 `_contains_private_text` 兜底净化（若异常历史数据意外触发私密文本，安全置空而非透出前端或写入记忆）；
  - 既有 `_commit` / `_apply_grade` 无需重构即可自动将 `grade.misconception_tag` 与 `grade.feedback_md` 事务外向量化、写入 `kp_states.active_misconceptions` 与 `memory_entries`，并将 `grade.error_type` 写入 `learning_evidence` 与长期档案统计，完整闭合到下轮 `quiz_targeting`。

---

## 5. 模块 04 · 教学规划增量设计（`M5-04A` → `M5-04B`：三阶渐进提示阶梯 + 反迎合护栏）

### 5.1 三阶渐进提示阶梯（Progressive 3-Tier Hint Ladder）
当前 `POST /api/v1/quizzes/{quiz_id}/hint` 单题仅能生成 1 条静态提示，遇到难题时学生无阶梯式脚手架可用。`M5-04A` 将服务端提示升级为严格有序、绝不泄底的 **3 阶渐进阶梯**：
1. **Level 1（轻点拨）**：指出应关注的关键条件或概念边界（1–2 句思考切入点），不点破解法与答案；
2. **Level 2（核心线索）**：在前一阶基础上进一步点明核心原理、关键对比维度或通用思路，不重复第 1 阶内容；
3. **Level 3（分步拆解）**：给出 2–3 步分析/推导框架及第一步切入方式，将最终判断/计算严格留给学生，仍绝不泄露正确选项、最终数值、标准答案、量规或干扰项诊断。

#### 5.1.1 协议与幂等防连点设计（100% 向后兼容）
- **请求体（可选）**：`POST /api/v1/quizzes/{quiz_id}/hint` 接受可选 JSON `QuizHintRequest(level: int | None = Field(default=None, ge=1, le=3))`：
  - `body` 省略或 `level is None`（兼容旧客户端）：等价于请求第 1 阶；若已生成 $\ge 1$ 阶则直接幂等返回当前已有提示（零 LLM 调用）；
  - `level <= len(hints_given)`：直接幂等返回已持久化的全部提示（连点同一阶绝不跳阶、不重复调模型）；
  - `level == len(hints_given) + 1`：在单题 `asyncio.Lock` 保护下（**SQLite 事务外**）调用模型生成对应阶梯提示，经 `_safe_hint` 防泄底与防重复校验后落库；
  - `level > len(hints_given) + 1`（如未看第 1 阶直接请求第 3 阶）：返回 HTTP `409` `QuizConflict("请按顺序逐级获取提示")`；
  - `status != "awaiting_input"` 时请求尚未生成的新阶梯（或无历史提示）：返回 HTTP `409` `QuizConflict("该题已提交")`。
- **响应 DTO（`QuizHint`）与公开题卡（`_QuizFields` / `QuizCardPublic`）**：
  - `_QuizFields`（`QuizCardPublic` & `QuizContract` 共享）保留 `hint_text: str | None = None`（恒等于最新一条提示 `hints_given[-1]`），新增：
    - `hints_given: list[str] = Field(default_factory=list)`（当 `assistance_used == False` 时 `to_public()` 严格投影为 `[]` 与 `hint_text=None`，严禁泄出预存提示）；
    - `max_hints: int = Field(default=3, ge=1, le=3)`；
  - `QuizHint` 保留 `quiz_id`、`hint_text`、`assistance_used=True`，新增 `hint_level: int`（`1..3`）、`max_hints: int = 3`、`hints_given: list[str]`、`has_more_hints: bool`。
- **数据库迁移 `009_phase5_progressive_hints.sql`**：
  ```sql
  ALTER TABLE quiz_interactions ADD COLUMN hints_given_json TEXT NOT NULL DEFAULT '[]';
  ```
  - 兼容历史旧行：`read_quiz` 读取时若 `hints_given_json` 为空但 `assistance_used=1` 且 `hint_text` 非空，自动还原为 `hints_given=[hint_text]`；
  - 行为证据隔离：第 1 阶（`assistance_used` 首次变为 `True`）记录 `{"event": "hint_used", "hint_level": 1}`；第 2/3 阶记录 `{"event": "hint_escalated", "hint_level": level}`（既保留研究级阶梯遥测，又不破坏既有 `hint_used` 计数与受助状态机）。

### 5.2 反迎合护栏（Anti-Sycophancy Guardrails）
针对教学 Agent 常见的“顺着学生错误前提附和、对含糊/错误作答盲目赞美”问题，在规划、执行、评审三处建立确定性 + 提示词联动护栏：
1. **全局指令与旁问守则（`backend/app/engine/prompts.py`）**：
   - `BASE` 与 `BRANCH` 明确禁止空洞迎合与附和错误前提；当学生质疑教材结论或坚持错误理解时，仅平静认可其思考/追问态度，随即紧扣教材依据或反例温和而明确地指出分歧，绝不迁就修改正确结论；
2. **规划器确定性指令（`backend/app/engine/planner.py` `align_plan`）**：
   - `CLAIM_UNDERSTOOD`：显式下发 `override_guidance`，禁止在未经独立检验前夸赞学生「已经掌握」，直接自然发起本轮简短检验；
   - `READY_TO_ADVANCE`（未达标）：收紧引导语，严禁盲目赞美未验证掌握，清楚说明通过检验即可推进；
3. **执行器错后联动与评审器约束（`backend/app/engine/executor.py`、`evaluator.py`）**：
   - `execution_messages` 在主线 `mode == "teach"` 且 `last_feedback.verdict in ("incorrect", "partial")` 时，自动追加确定性反迎合指令，要求温和直指偏差、严禁先夸「很棒/完全正确」再拐弯；
   - `evaluator.py` `_REVIEW` 明确禁止对 `incorrect`/`partial` 作答使用迎合式赞美。

---

## 6. 模块 01 · 教材与路径增量设计（`M5-05A` → `M5-05B`：NotebookLM 式受控原文切片溯源）

### 6.1 核心动机与零全书泄露边界（零数据库迁移）
教材切片 `courses.chunks_json` 与知识点 `kp.source_chunk_ids` 已在既有表结构中持久化，但前端尚无法按需预览讲解或知识点对应的教材原文切片。`M5-05A` 零表结构改动新增受控切片查询接口与消息级溯源标注，实现 NotebookLM 式「点击 `[原文]` 即刻验证教材依据」体验：
- **受控切片查询接口**：`GET /api/v1/courses/{course_id}/chunks?ids=chunk_01,chunk_02`
  - **强限流防整书抓取**：`ids` 必填，逗号分隔并去重保序；为空返回 `422`，单次超过 **10** 个唯一 ID 返回 `422`；课程不存在返回 `404`；
  - **零 `raw_text` 暴露**：返回 DTO `CourseChunksResponse(course_id, chunks: list[CourseChunkPublic], missing_ids: list[str])`，其中 `CourseChunkPublic` 仅包含 `chunk_id`、`page_or_section`、`heading`、`text`（单条安全截断至 2000 字符），绝不暴露 `courses.raw_text` 或任意路径外敏感字段。
- **消息级防作弊溯源标注（`ChatMessagePublic.source_chunk_ids` + SSE `done`）**：
  - `ChatMessagePublic` 新增增量可选字段 `source_chunk_ids: list[Identifier] = Field(default_factory=list)`（默认空数组，向后兼容）；
  - 仅在 **讲解类助手消息** 上投影绑定知识点的 `kp.source_chunk_ids`：
    - 旁问分支回复（`thread_id != "main"` 且 `role == "assistant"`）；
    - 主线 `decision.action in (EXPLAIN_CONCEPT, REMEDIATE_PREREQ)` 且 `turn.mode != "redirect"`；
  - **防作弊留空**：`POP_QUIZ`、`FEYNMAN_RETELL`、`DIAGNOSE_PROBE`、`SOCRATIC_QUESTION`、`ADVANCE_NEXT`、跑题拉回（`redirect`）以及当前存在未完成费曼复述时，相关消息 `source_chunk_ids` 必须为 `[]`，防止在测验或隐去原文回忆阶段直接挂出 `[原文]` 绕过 `/hint` 或 `/peek`；
  - 在 SSE `done` 事件载荷同步附带 `source_chunk_ids` 字段，使流式回复完成瞬间即可渲染 `[原文]` 角标而无需刷新页面。

---

## 7. 模块 05 · 教学执行增量设计（`M5-06A` → `M5-06B`：费曼「小迷糊同伴」可教代理挑战模式）

### 7.1 动态同伴挑战契约（零硬编码、零数据库迁移）
传统费曼环节仅发一句「请用自己的话复述……」，演示交互感较弱。`M5-06A` 基于既有 `ContentBlockEnvelope` 体系引入可选块类型 `feynman_persona`，将费曼入口升级为 **Teachable Agent（小迷糊同伴请教模式）**——由 LLM 依据**当前教材切片与学生真实活跃误解**动态构造一位带着典型困惑的初学同伴向学生请教，学生以“小老师”身份帮同伴纠偏并讲清因果链，随后无缝进入既有的 `/peek` 防作弊、费曼语义评审与 `feynman_diff` 双图对照闭环：
- **新增块载荷 `FeynmanPersonaPayload(Model)`（`backend/app/domain/models.py`）**：
  - `persona_name: Identifier = Field(max_length=24)`：简洁自然的同伴称呼（如 `"初学同伴·阿明"`）；
  - `stance: Identifier = Field(max_length=48)`：简短人设情境（如 `"刚读完这一节，但把两步顺序想反了"`）；
  - `confused_statement: Identifier = Field(max_length=320)`：源自本节教材与活跃误解的真实困惑/错误理解（**绝不硬编码、绝不泄露 `expected_answer`/`rubric`/`_PRIVATE`**）；
  - `guiding_prompt: Identifier = Field(max_length=160)`：向学生发出的请教邀请（如 `"你能帮我指出这里错在哪，并顺着因果讲一遍吗？"`）。
- **接入 `ContentBlockEnvelope`**：
  - `ContentBlockEnvelope.type` 扩展为 `Literal["quiz_card", "step_svg", "interactive_widget", "feynman_diff", "feynman_persona"]`，复用既有 `messages.blocks_json` 持久化与断流重放（`turn_repo._replay` 同步支持 `"feynman_persona"`）；
- **编排与安全降级（`backend/app/engine/feynman_persona.py` + `orchestrator.py`）**：
  - 仅在主线发起新费曼挑战（`turn.mode == "teach" and turn.decision.action == A.FEYNMAN_RETELL and not turn.retell_grade`）时，在正文流式完成后发送 `block_start(block_type="feynman_persona")` 并调用 `generate_feynman_persona(...)`；
  - 若生成成功：落库为 `turn.visual` 并在发送 `content_block` 后同步将同伴的 `confused_statement` 附入该条 `QuizContract.prompt_md`（仅作为服务端评审语境，确保下轮 `evaluator._review` 能精准判断学生是否真正纠正了同伴的困惑并讲清完整因果）；
  - 若生成失败/超时或离线测试未提供该 JSON：捕获异常记录 warning 并静默降级为纯文本费曼复述，**绝不中断教学主线或破坏既有费曼测试**；
  - 严守既有红线：同伴挑战绝不绕过 Layer-1、绝不绕过 `/peek` 受助标记、绝不凭学生客套话虚假点亮 `qualitative_verified`。

---

## 8. 后续前端三连联调规划（待 `M5-04A / 05A / 06A` 后端统一验收后签发）

- **`M5-04B`（前端）**：复用 `QuizCard` 现有「需要提示」按钮渲染 `1/3 → 2/3 → 3/3` 累积提示阶梯，零新增冗余按钮。
- **`M5-05B`（前端）**：在知识点条目与带 `source_chunk_ids` 的讲解消息卡渲染极轻 `[原文]` 角标与纯净冷白溯源浮窗（调用 `GET /api/v1/courses/{course_id}/chunks`）。
- **`M5-06B`（前端）**：在消息渲染器新增轻盈纯色 `FeynmanPersonaCard` 渲染 `feynman_persona` 区块，与现有隐去原文回忆卡、`/peek` 及双图对照无缝衔接。
