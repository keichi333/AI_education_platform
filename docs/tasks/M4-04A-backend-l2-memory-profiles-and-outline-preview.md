# 工单 M4-04A：Track C 后端 — L2 滚动记忆压缩、跨课程长期档案与交互式大纲预览修订

- **所属阶段**：Phase 4（Track C 后端，严格遵循先后端验收、后前端联调）
- **前置依赖**：Track B 全栈验收通过（`M4-03B`）
- **执行方**：Codex（后端会话）
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v4.md`（第 4 节）、`docs/architecture.md`（V1.1 第 2、5.1 节）

---

## 1. 任务目标

补齐模块 02（学习记忆）与模块 01（学习目标设定）的最后三项核心能力，保持零破坏兼容既有 `/courses/ingest` 与全部 577 项后端测试：
1. **迁移 `006` (`backend/app/storage/006_phase4_memory_and_profiles.sql`)**：新增轻量 `learner_profiles` 表（默认本地 `profile_id = 'default'`）；
2. **跨课程长期学习者档案**：
   - 新开课程若未显式覆盖初始层次，可读取长期档案先验并支持前端展示；
   - 会话评测触发 `ability_theta` / `effective_level` / `dominant_error_type` 更新时，同步短事务增量写回 `learner_profiles`；
   - 提供 `GET /api/v1/learner-profile` 与 `POST /api/v1/learner-profile/reset`（一键重置长期档案，不影响历史已存课程）；
3. **启用 `sessions.summary_memory_json` L2 滚动压缩记忆**：
   - 当某会话主线已完成消息数超过阈值（如 `>= 8` 条）且距上次压缩新增 `>= 4` 条时，触发轻量 `MemoryCompressor`（关闭思考模式，384 tokens，`complete_json`，**在 SQLite 事务外执行**，失败安全降级不阻塞主线回复），将早期历史提炼为结构化 `SessionSummaryMemory`（`compressed_upto_seq`、`effective_analogies`、`resolved_misconceptions`、`key_breakthroughs`、`rolling_summary`）落库 `sessions.summary_memory_json`；
   - `MemoryService.build_turn_context()` 将 `summary_memory` 紧凑注入 `planner_summary` 与 `executor_context`，避免长会话遗忘早期有效类比与突破点；
4. **交互式大纲预览与修订（Preview → Diff → Commit）**：
   - `POST /api/v1/courses/preview-path`：复用教材解析与动态 DAG 拆解引擎，返回草稿结构（`PreviewPathResponse`：含临时 `draft_id` 或 `course_draft` + `modules` + 推荐 `learner_profile`），**不创建正式会话**；
   - `POST /api/v1/courses/commit-path`：接收用户修订后的 `modules`（支持重排模块顺序、删除/编辑 KP、标记 `pre_mastered_kp_ids` 表示“已掌握跳过”），**必须再次通过完整的 `validate_mastery_path_dag()` 与 `source_chunk_ids` 存在性校验**（非法环路/悬空前置/空模块返回明确 `422`），落库建课并返回标准 `IngestResponse`（`pre_mastered_kp_ids` 初始化为 `learning_stage='mastered'`、`mastery_score=1.0`、`qualitative_verified=True` 且记录 `INTERVENTION_LOG(event="pre_mastered_declared")`，自动跳过将 `current_kp_id`/`active_kp_id` 指向首个未掌握节点）；
   - 原有 `POST /api/v1/courses/ingest` 保持 100% 向后兼容。

---

## 2. 具体交付清单（改动严格限定在 `backend/`）

### 2.1 数据库增量迁移 (`backend/app/storage/006_phase4_memory_and_profiles.sql` & `migrations.py`)
1. 新增 `backend/app/storage/006_phase4_memory_and_profiles.sql`：
   ```sql
   CREATE TABLE IF NOT EXISTS learner_profiles (
       profile_id TEXT PRIMARY KEY DEFAULT 'default',
       declared_level TEXT NOT NULL DEFAULT 'beginner',
       effective_level TEXT NOT NULL DEFAULT 'beginner',
       ability_theta REAL NOT NULL DEFAULT -0.6,
       profile_json TEXT NOT NULL DEFAULT '{}',
       updated_at TEXT NOT NULL
   );
   ```
2. 在 `backend/app/storage/migrations.py` 将 `_MIGRATIONS` 升级为 6 步（`db_version = 6`），确保 V5 旧库无损升级。

### 2.2 领域模型扩展 (`backend/app/domain/models.py`)
1. 新增 `SessionSummaryMemory(Model)`：
   - `compressed_upto_seq: int = 0`
   - `rolling_summary: str = ""`
   - `effective_analogies: list[str] = Field(default_factory=list)`
   - `resolved_misconceptions: list[str] = Field(default_factory=list)`
   - `key_breakthroughs: list[str] = Field(default_factory=list)`
   - `updated_at: str | None = None`
2. 新增 `LongTermProfilePublic(Model)`：
   - `profile_id: str = "default"`
   - `declared_level: LearnerLevel = LearnerLevel.BEGINNER`
   - `effective_level: LearnerLevel = LearnerLevel.BEGINNER`
   - `ability_theta: float = -0.6`
   - `prior_knowledge: str = ""`
   - `courses_completed_count: int = 0`
   - `total_independent_evals: int = 0`
   - `dominant_error_type: ErrorType | None = None`
   - `error_distribution: dict[str, int] = Field(default_factory=dict)`
   - `updated_at: str | None = None`
3. 新增大纲预览/提交模型：
   - `PreviewPathResponse(Model)`：`title: str`, `learning_goal: str`, `source_filename: str`, `source_format: Literal["markdown", "pdf", "text"]`, `raw_text: str`, `chunks: list[TextChunk]`, `modules: list[LearningModule]`, `learner_level: LearnerLevel`, `prior_knowledge: str = ""`（注：或用服务端临时草稿表/缓存 `draft_id` 避免前端回传大段 `raw_text`——优先采用**服务端内存 TTL 草稿缓存 `draft_id`（上限 20 条、30 分钟过期）**，这样 `PreviewPathResponse` 严守不向前端下发 `raw_text` 的红线！）
   - `CommitPathRequest(Model)`：`draft_id: Identifier`, `title: str | None = None`, `modules: list[LearningModule]`, `pre_mastered_kp_ids: list[Identifier] = Field(default_factory=list)`, `learner_level: LearnerLevel | None = None`, `prior_knowledge: str | None = None`。

### 2.3 跨课程长期档案 (`storage/profile_repo.py` & `api/profiles.py` & `engine/evaluator.py`)
1. 新增 `ProfileRepository`：
   - `get_profile(profile_id="default") -> LongTermProfilePublic`（不存在时返回默认初值，不报错）；
   - `sync_from_session(conn, profile: LearnerProfile, diagnostics: LearnerDiagnosticsPublic | None, *, now: str)`：在现有短写事务内 upsert `learner_profiles`；
   - `reset_profile(profile_id="default") -> LongTermProfilePublic`：重置为干净默认档案并返回。
2. 在 `main.py` 注册 `GET /api/v1/learner-profile` 与 `POST /api/v1/learner-profile/reset`；
3. `evaluator.py` 评测短写事务更新 `ability_theta` / `effective_level` 后，调用 `sync_from_session()` 沉淀至长期档案；建课若未传 `learner_level`，可复用长期档案（显式传入则优先采用本次入参）。

### 2.4 L2 滚动记忆压缩 (`engine/memory_compressor.py`、`memory/service.py`、`engine/orchestrator.py`)
1. 新增 `MemoryCompressor`：
   - `should_compress(total_completed_messages: int, compressed_upto_seq: int) -> bool`：当 `total_completed_messages >= 8` 且未压缩旧消息数（不含最近 4 条保留窗口）`>= 4` 时返回 `True`；
   - `compress(existing: SessionSummaryMemory, messages: list[dict], client: LLMClient | None) -> SessionSummaryMemory`：
     - 使用 `complete_json(..., LLMCallOptions(thinking=False, max_tokens=384, json_mode=True))` 增量合并早期消息（严禁传题卡答案/量规）；
     - 若 `client is None` 或模型异常/校验失败，安全降级返回 `existing`（绝不阻塞或搞崩主线轮次）；
2. `orchestrator.py` 在主线轮次完成落库后（事务外执行 LLM 压缩 → 独立短写事务更新 `sessions.summary_memory_json`），严禁持有 SQLite 写锁等待压缩调用；
3. `MemoryService.build_turn_context()` 读取 `sessions.summary_memory_json`，若 `rolling_summary` 非空则紧凑注入 `planner_summary["memory_summary"]` 与 `executor_context["summary_memory"]`。

### 2.5 交互式大纲 Preview → Diff → Commit (`api/courses.py` & `ingestion/path_builder.py` & `storage/course_repo.py`)
1. `POST /api/v1/courses/preview-path`：
   - 支持与 `/courses/ingest` 相同的 `multipart/form-data` 与 `application/json` 入参；
   - 解析教材并动态生成 `modules`（经完整 DAG 与 `source_chunk_ids` 校验），存入服务端轻量 TTL 缓存（含 `raw_text` 与 `chunks`，不泄露给前端），返回 `PreviewPathPublic(draft_id, title, learning_goal, source_filename, source_format, chunk_count, modules, learner_level, prior_knowledge)`；
2. `POST /api/v1/courses/commit-path`：
   - 从缓存取回 `draft_id`（不存在或已过期返回 `404`）；
   - 重新规范化 `module.order` 并对用户修订后的 `modules` 执行完整 `validate_mastery_path_dag()` + `source_chunk_ids` 存在性校验（非法返回 `422`）；
   - 校验 `pre_mastered_kp_ids` 均属于修订后的 `modules`（若全部被标记已掌握则合法进入 `course_completed` 态，否则 `current_kp_id`/`active_kp_id` 自动指向拓扑序首个未掌握节点）；
   - 复用 `CourseRepository.save_course()` 落库建课并消费删除 `draft_id`，返回标准 `IngestResponse`。

### 2.6 自动化测试 (`backend/tests/test_track_c_memory_profiles_outline.py`)
覆盖以下全部离线测试场景（零网络请求、全绿）：
1. 迁移 `006`：V5 旧库无损升级至 V6，`learner_profiles` 表创建成功；
2. 长期档案：默认读取、评测后跨课程沉淀 `ability_theta`/`effective_level`/`error_distribution`、`POST /learner-profile/reset` 一键重置；
3. L2 滚动压缩：`should_compress` 阈值判断、压缩写入 `sessions.summary_memory_json` 并注入 `build_turn_context()`、模型异常时安全降级不阻塞主线、严禁将答案/量规送入压缩输入；
4. 大纲 Preview → Commit：`preview-path` 不下发 `raw_text` 且不创建正式课程；`commit-path` 支持重排模块、删改 KP、标记 `pre_mastered_kp_ids` 自动跳过首节点并记 `INTERVENTION_LOG`；成环或悬空前置被 `422` 拦截；重复提交已消费 `draft_id` 返回 `404`；原有 `/courses/ingest` 100% 兼容。

---

## 3. 交付前必跑校验命令（全部全绿）

- `uv run ruff check .`
- `uv run pytest`
