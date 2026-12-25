# 工单 M1-02：教材解析、来源与 DAG 严校验拆解引擎及路径 API（V1.1）

- **所属阶段**：Phase 1（模块 01：学习目标设定）
- **前置依赖**：`M0-01`, `M1-01`
- **执行方**：Codex
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture.md`（V1.1 第 2/4/5/6 节）
- **参考源码指针（只读借鉴）**：
  - `references/DeepTutor/deeptutor/learning/topic_generation.py`
  - `references/DeepTutor/deeptutor/learning/prompts/zh.yaml`

---

## 1. 任务目标

实现任意教材（Markdown / TXT / PDF / 样例素材）的文本切片解析、基于 `deepseek-flash` 的动态 DAG 主路径拆解（强制来源切片与环路严格校验，禁止静默删边）、短/长教材自适应模块规模，以及完整的课程与主路径 REST API。

---

## 2. 具体交付清单

1. **教材解析与切片器 (`backend/app/ingestion/parser.py`)**：
   - 支持 `.md` / `.txt` 与 `.pdf`（`pymupdf4llm`）；
   - 处理空文本、乱码/无法解析的损坏 PDF、扫描件无文本层等异常，抛出可读 `DocumentParseError`；
   - 按标题层级或页码切分为 `list[TextChunk]`（单块约 600–1200 字，保留原文 LaTeX 公式）。
2. **动态 Mastery Path 拆解器 (`backend/app/ingestion/path_builder.py`)**：
   - 中文系统 Prompt：依据教材切片清单、`learning_goal` 以及可选的 `learner_level`（`beginner | intermediate | advanced`）与 `prior_knowledge` 动态生成差异化课程结构（基础入门拆细铺垫、基础扎实合并入门琐碎点并提高原理与迁移达成标准）；
   - **长短教材自适应**：推荐 2–5 个 Module × 2–5 个 KP，若教材较短允许自适应缩减至 1–2 个 Module × 1–3 个 KP，避免为凑数量注水；
   - 统一通过 `LLMClient.complete_json(..., domain_validator=...)` 执行拆解，在 `domain_validator` 内同时调用 `validate_mastery_path_dag(modules, valid_chunk_ids=...)` 校验 **DAG 无环、前置 ID 全存在、且每个 KP 至少关联 1 个真实 `source_chunk_id`**；
   - **严格失败策略（V1.1 P0-07）**：由 `complete_json` 统一最多纠错重试 1 次；若仍校验失败，**严禁静默删除未知依赖边或伪造路径**，必须向上抛出失败并让接口记录 `courses.status = 'failed'` + `error_message` 后返回 `422`。
3. **课程与路径仓储 (`backend/app/storage/course_repo.py`)**：
   - 封装 `courses`、`mastery_paths`、`kp_states`、`sessions` 的短事务读写；
   - 导入成功时在**单个短事务**内原子写入 `courses(ready)`、`mastery_paths(revision=1)`、初始化全部 `kp_states`、并创建 `sessions(interaction_state='idle', active_kp_id=first_kp_id, learner_profile_json=...)`（`advanced` 自动将 `teaching_strategy` 设为 `probe_first`，其余为 `teach_first`）；失败时写入或回滚并保证无半残路径。
4. **REST 路由 (`backend/app/api/courses.py` & `backend/app/api/paths.py`)**：
   - `POST /api/v1/courses/ingest`（支持 `multipart/form-data` 文件上传与 JSON `raw_text` / `sample_id`，均接收可选 `learner_level` 默认 `"beginner"` 与 `prior_knowledge`；`sample_id` 仅读文件文本，后续解析与拆解 100% 走真实动态管线）；
   - `GET /api/v1/courses`；
   - `GET /api/v1/paths/{path_id}`（含实时路径标注、`active_quiz` 公开 DTO、`path_progress_pct`, `course_completed`, `all_remaining_deferred`）；
   - `POST /api/v1/paths/{path_id}/select-kp`（严格支持 `action: "focus" | "defer" | "undefer"`，明确区分“查看回看”与“主线推进指针”）。
5. **集成测试 (`backend/tests/test_ingestion_api.py`)**：
   - 使用 `FakeLLMClient` 测试：两份不同样例教材各自走通动态拆解、短教材自适应生成、首次输出含环路或无效 `source_chunk_id` 时经统一 1 次纠错成功、连续两次失败返回 `422` 且不写入残缺路径、空文本/损坏 PDF 返回可读错误、`select-kp` 的 `focus` / `defer` / `undefer` 语义正确。

---

## 3. 禁止事项

- **红线**：严禁针对 `neural_network_intro.md`、`linear_equation_intro.md` 或任何教材写死模块/知识点。
- 严禁在 `path_builder` 外层再套一层重试循环（防止嵌套重试）。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd backend
uv run ruff check .
uv run pytest
```
