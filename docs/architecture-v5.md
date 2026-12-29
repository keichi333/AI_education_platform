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

## 3. 模块 02 · 学习记忆增量设计（`M5-02A`：SQLite FTS5 情景记忆召回）

### 3.1 数据库迁移 `007_memory_fts5.sql`
- 新增普通表 `memory_entries`（结构化情景记忆条目，带时序与复发计数）与同步 FTS5 虚表 `memory_entries_fts`（采用 SQLite 3.49 原生 `tokenize='trigram'`，免外部中文分词依赖）：
  - `memory_entries` 字段：`id TEXT PRIMARY KEY`、`session_id TEXT NOT NULL`、`path_id TEXT NOT NULL`、`course_id TEXT NOT NULL`、`kp_id TEXT NOT NULL`、`kp_name TEXT NOT NULL`、`entry_type TEXT NOT NULL`（`'misconception' | 'analogy' | 'branch_takeaway' | 'breakthrough'`）、`tag TEXT NOT NULL DEFAULT ''`、`content TEXT NOT NULL`、`reoccurred_count INTEGER NOT NULL DEFAULT 1`、`resolved INTEGER NOT NULL DEFAULT 0`、`created_at TEXT NOT NULL`、`updated_at TEXT NOT NULL`。
  - `memory_entries_fts`：`CREATE VIRTUAL TABLE IF NOT EXISTS memory_entries_fts USING fts5(entry_id UNINDEXED, kp_name, tag, content, tokenize='trigram');`（应用层在同事务内同步增删改，避免触发器在跨版本迁移下的隐性复杂性）。
- **隐私与防泄露红线**：复用 `memory_compressor._PRIVATE` 守卫，所有写入与召回均拦截含 `expected_answer / rubric / criteria_results / api_key / sk-...` 的内容；调用 `ProfileRepository.reset_profile()` 重置长期学习档案时同步清空 `memory_entries` 与 `memory_entries_fts`，确保隐私可一键彻底清除。

### 3.2 四类写入点（均复用既有短事务，零新增 LLM 调用）
1. **评测误解记录/复发（`backend/app/engine/evaluator.py`）**：`_apply_grade` 检测到 `MisconceptionItem` 时，若已有同 `entry_type='misconception'` 且同 `tag` 的记录，则递增 `reoccurred_count` 并更新 `updated_at` / `resolved`；否则插入新条目。
2. **旁问结案回流（`backend/app/storage/branch_repo.py`）**：分支结案写入 `BranchTakeaway` 时，将 `one_line_summary` 记为 `branch_takeaway`，并将 `exposed_misconceptions` 记为 `misconception`。
3. **L2 滚动压缩沉淀（`backend/app/storage/memory_repo.py` `save_summary`）**：保存新摘要时，去重索引其中的 `effective_analogies`（`analogy`）、`key_breakthroughs`（`breakthrough`）与 `resolved_misconceptions`（标记或写入已化解）。
4. **重置清空（`backend/app/storage/profile_repo.py` `reset_profile`）**：同步清空 `memory_entries` 与 `memory_entries_fts`。

### 3.3 精准情景召回与 Prompt 注入
- 在 `MemoryRepository` 实现 `retrieve_episodic_memories(conn, query_text, *, session_id, kp_id, limit=3)`：
  - 安全提取中英文关键词（过滤符号、对 FTS5 特殊字符做严格引号转义，绝不因 `C++`/`OR`/`"`/`*` 抛出 `OperationalError`）；
  - 优先用 FTS5 `trigram` + `bm25()` 匹配 3 字以上词组；若不足 `limit` 条，对 2 字关键词做参数化 `LIKE` 温和回退；
  - 排序权重兼顾相关性、`reoccurred_count`（顽固复发误解优先）与跨会话/跨知识点复用价值，至多返回 3 条精炼条目（每条 `content` 截断至 `<= 160` 字）。
- 在 `MemoryService.build_turn_context(..., thread_id="main")` 仅当召回结果非空时注入 `executor_context["episodic_memories"]` 与 `planner_summary["episodic_memories"]`，并在 `prompts.py` 增加 1 句克制提示：教学时可自然关联学生过往买账的类比或提前防范复发误区，但严禁把历史记忆当作当前知识点已掌握的证据。

---

## 4. 后续模块接口预留摘要（逐模块细化签发）

- **`M5-03A`（模块 06 评价）**：`QuizContract` 新增私有字段 `distractor_misconceptions: dict[str, str]`（`to_public()` 严格剥离），Tier-1 选择题判错时直接命中选项对应错因写入 `MisconceptionItem` 并回流至下轮 `quiz_targeting`。
- **`M5-04A/B`（模块 04 规划）**：`QuizContract` 新增 `hints_given: list[str]` 与 `max_hints: int = 3`，`/hint` 按 1→2→3 阶递增生成不泄底提示；规划/执行提示词加入反迎合条款。
- **`M5-05A/B`（模块 01 教材溯源）**：新增 `GET /api/v1/courses/{course_id}/chunks?ids=...`（只返回受控切片，不暴露全书 `raw_text`）；前端知识点与讲解卡渲染极轻 `[原文]` 角标与冷白浮窗。
- **`M5-06A/B`（模块 05 费曼可教代理）**：费曼动作生成带典型误解的「小迷糊同伴」请教开场（`feynman_persona` 区块），学生纠错回答进入既有费曼评分与双图对照闭环。
