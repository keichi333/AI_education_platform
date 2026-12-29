# 工单 M5-05A：模块 01 教材与路径（后端）— NotebookLM 式受控原文切片溯源

- **所属阶段**：Phase 5（第 5 个模块 · 01 教材与路径，纯后端先行、零数据库迁移、零前端改动；与 `M5-04A`/`M5-06A` 后端统一验收后再签发前端 `M5-05B`）
- **负责方**：后端 Codex（执行官）
- **前置依赖**：`M5-04A` 完成（无代码冲突，可紧接连续开发）；详细设计见 [docs/architecture-v5.md](file:///d:/Astudy/研究生/横向_AI教育_教学Agent/docs/architecture-v5.md) 第 6 节
- **核心目标**：
  1. 新增受控原文切片查询接口 `GET /api/v1/courses/{course_id}/chunks?ids=...`，支持按切片 ID 精准按需获取教材片段，严禁暴露全书 `raw_text` 或允许批量扒取全书；
  2. 为 `ChatMessagePublic` 与 SSE `done` 事件增量提供防作弊的 `source_chunk_ids` 溯源标注（仅讲解类消息挂载，测验/费曼回忆/跑题拉回严格留空）。

---

## 1. 严守红线（交付否决项）

1. **零全书泄露与单次上限**：`GET /api/v1/courses/{course_id}/chunks` 必须要求显式传入 `ids` 参数且单次最多查询 **10** 个唯一切片 ID；仅返回 `CourseChunkPublic`（`chunk_id`, `page_or_section`, `heading`, `text`），绝不返回 `courses.raw_text` 或未请求的切片。
2. **防作弊溯源边界**：`POP_QUIZ`、`FEYNMAN_RETELL`、`DIAGNOSE_PROBE`、`SOCRATIC_QUESTION`、`ADVANCE_NEXT` 及 `redirect` 轮次的 `source_chunk_ids` 必须为 `[]`；当会话存在进行中费曼复述待答时，该费曼提示消息绝不附带原文切片 ID。
3. **零数据库迁移、纯后端范围**：不新增 SQL 迁移文件，不修改 `frontend/` 下任何文件；所有 DTO 改动严格向后兼容（带安全默认值 `[]`）。

---

## 2. 具体实现范围与文件清单

### 2.1 公开模型扩展（`backend/app/domain/models.py`）
- 新增两个公开 DTO：
  ```python
  class CourseChunkPublic(Model):
      chunk_id: Identifier
      page_or_section: str
      heading: str
      text: str


  class CourseChunksResponse(Model):
      course_id: Identifier
      chunks: list[CourseChunkPublic] = Field(default_factory=list)
      missing_ids: list[str] = Field(default_factory=list)
  ```
- 在 `ChatMessagePublic` 新增增量可选字段（默认值 `[]`，不破坏既有调用与测试）：
  - `source_chunk_ids: list[Identifier] = Field(default_factory=list)`

### 2.2 课程切片受控查询（`backend/app/storage/course_repo.py`、`backend/app/api/courses.py`）
- **`backend/app/storage/course_repo.py`**：
  - 新增 `CourseRepository.get_course_chunks(self, course_id: str, chunk_ids: list[str]) -> CourseChunksResponse`：
    - 短读查询 `SELECT chunks_json FROM courses WHERE id=?`；不存在抛 `MissingPath("课程不存在")`（由全局异常处理器映射为 `404`）；
    - 解析 `chunks_json` 建立 `by_id` 索引，按请求的去重保序 `chunk_ids` 投影为 `CourseChunkPublic`（`text` 安全截断至 `2000` 字符以内），未命中的 ID 收集入 `missing_ids` 返回。
- **`backend/app/api/courses.py`**：
  - 新增路由 `@router.get("/{course_id}/chunks")`：
    - 接收必填查询参数 `ids: str = Query(..., description="逗号分隔的切片 ID，单次最多 10 个")`；
    - 拆分为去重保序列表 `[part.strip() for part in ids.split(",") if part.strip()]`（使用 `dict.fromkeys` 去重）；
    - 校验：若为空 → `raise ValueError("请提供至少一个原文切片 ID")`（映射为 `422`）；若 `len(unique_ids) > 10` → `raise ValueError("单次最多查询 10 个原文切片")`（映射为 `422`）；
    - 调用 `request.app.state.course_repo.get_course_chunks(course_id, unique_ids)` 返回 `CourseChunksResponse`。

### 2.3 消息级防作弊溯源标注（`backend/app/storage/turn_repo.py`、`backend/app/engine/orchestrator.py`）
- 在 `backend/app/storage/turn_repo.py` 增加纯辅助函数 `_message_source_chunk_ids(role: str, thread_id: str, kp_id: str | None, decision: PublicDecisionSummary | None, kp_chunk_map: dict[str, list[str]], *, mode: str | None = None) -> list[str]`：
  - 若 `role != "assistant"` 或 `not kp_id` 或 `kp_id not in kp_chunk_map`：返回 `[]`；
  - 若 `thread_id != "main"`（旁问分支讲解）：返回 `list(kp_chunk_map[kp_id])`；
  - 若 `thread_id == "main"`：仅当 `mode != "redirect"` 且 `decision is not None` 且 `decision.action in (A.EXPLAIN_CONCEPT, A.REMEDIATE_PREREQ)` 时返回 `list(kp_chunk_map[kp_id])`；其余动作（`POP_QUIZ` / `FEYNMAN_RETELL` / `DIAGNOSE_PROBE` / `SOCRATIC_QUESTION` / `ADVANCE_NEXT`）以及跑题拉回一律返回 `[]`。
  - 注意：`load_session_messages` 读取历史消息时，`teaching_turns` 若该轮为 `redirect`（可由 `decision.allowed_actions == [EXPLAIN_CONCEPT]` 或结合 `decision.rationale` / `learning_evidence` 的 `mode` 判断——更简单精准：查本会话 `learning_evidence` 中 `evidence_type='intervention_log'` 且 `json_extract(payload_json,'$.mode')='redirect'` 的 `turn_id` 集合，一并排除 `redirect` 轮次！），并从 `data.path.modules` 构建 `kp_chunk_map`。
- 在 `backend/app/engine/orchestrator.py`：
  - 在流式结束发出 SSE `done` 事件时，增加 `"source_chunk_ids"` 字段（使用同一规则：旁问讲解或主线非 `redirect` 的 `EXPLAIN_CONCEPT` / `REMEDIATE_PREREQ` 返回对应 `kp.source_chunk_ids`，否则 `[]`；重放分支 `replay` 也保持一致）。
  - 注意检查既有测试是否对 SSE `done` 事件做整字典精确相等判断，如有请兼容或同步更新断言。

### 2.4 单元测试新增（`backend/tests/test_source_chunk_citations.py`）
请新增独立测试文件覆盖：
1. **受控切片查询正反例**：
   - 正常查询 1–2 个切片，按请求顺序返回 `CourseChunkPublic`，不含 `raw_text`；
   - 重复 ID 自动去重保序；部分未知 ID 进入 `missing_ids` 而非报错；
   - 空 `ids`（`?ids=` / `?ids= , `）、缺少 `ids` 参数、超过 10 个唯一 ID 均返回 `422`；
   - 课程不存在返回 `404`；
   - 超长切片文本（`> 2000` 字）在响应中被安全截断至 `<= 2000` 字。
2. **消息级溯源标注与防作弊边界**：
   - `EXPLAIN_CONCEPT`、`REMEDIATE_PREREQ` 及旁问分支回复在 `/messages` 与 SSE `done` 中正确携带绑定知识点的 `source_chunk_ids`；
   - `POP_QUIZ`、`FEYNMAN_RETELL`、`DIAGNOSE_PROBE`、`SOCRATIC_QUESTION`、`ADVANCE_NEXT`、用户消息以及跑题 `redirect` 回复的 `source_chunk_ids` 均严格为 `[]`；
   - 相同 `request_id` 重放时 `done` 事件的 `source_chunk_ids` 与首次一致。

---

## 3. 交付前必跑校验清单

请在 `backend/` 目录下运行并确保全绿：
1. `uv run ruff check .`
2. `uv run pytest`（全量离线通过，零外网调用）
