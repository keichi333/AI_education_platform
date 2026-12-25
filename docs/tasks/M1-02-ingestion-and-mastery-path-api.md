# 工单 M1-02：教材解析与动态 Mastery Path 拆解引擎及 API

- **所属阶段**：Phase 1（模块 01：学习目标设定）
- **前置依赖**：`M0-01`, `M1-01`
- **执行方**：Codex
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture.md`
- **参考源码指针（只读借鉴）**：
  - `references/DeepTutor/deeptutor/learning/topic_generation.py`
  - `references/DeepTutor/deeptutor/learning/prompts/zh.yaml`（`topic:` 拆解提示词思路）

---

## 1. 任务目标

实现从任意用户上传的教材/讲义（Markdown / TXT / PDF）或示例教材出发，经文本解析切片 + DeepSeek 动态拆解为带前置依赖（DAG）的知识点主路径，并持久化初始化所有 `kp_states` 与默认学习会话的完整后端 API。

---

## 2. 具体交付清单

1. **教材解析与切片器 (`backend/app/ingestion/parser.py`)**：
   - 支持 `.md` / `.txt` 直接解析与 `.pdf` 基于 `pymupdf4llm` 抽取文本。
   - 按标题/页码切分为结构化 `TextChunk(chunk_id, page_or_section, heading, text)`（单块约 600–1200 字，保留原文公式与标题层级），用于后续知识点绑定 `source_chunk_ids`。
2. **动态 Mastery Path 拆解器 (`backend/app/ingestion/path_builder.py`)**：
   - 精心设计中文系统 Prompt：要求 LLM 依据教材原文与用户的 `learning_goal`，生成 **2–5 个 Module、每 Module 2–5 个 KnowledgePoint** 的循序渐进主路径；
   - 强制为每个 `KnowledgePoint` 生成：唯一短 ID（如 `kp_01`）、`name`、`type`（`memory|concept|procedure|design`）、`summary`、`mastery_criteria`、`prerequisite_ids`、`source_chunk_ids`。
   - 调用 `LLMClient.complete_json()` 生成后，**强制过 `validate_mastery_path_dag()` 校验**；若 LLM 输出含环路或非法依赖 ID，自动附带具体 DAG 报错信息重试修正 1 次（若仍存在孤立无效引用则安全降级清理并记录 warning，确保接口稳健不崩）。
3. **持久化仓储层 (`backend/app/storage/repositories.py`)**：
   - 封装 `courses`、`mastery_paths`、`kp_states`、`sessions` 的异步 CRUD，创建路径时在单个事务中初始化全部 `kp_states`（初始为 `not_started`）并创建主线 `session`（`active_kp_id` 指向拓扑首个知识点）。
4. **REST 路由 (`backend/app/api/courses.py` & `backend/app/api/paths.py`)**：
   - `POST /api/v1/courses/ingest`：支持文件上传（`multipart/form-data`）与 JSON 文本/示例导入（`sample_id` 仅读取 `backend/data/samples/` 下文件内容，**后续解析与拆解 100% 走真实动态管线**）。
   - `GET /api/v1/courses`：列出所有课程、关联 `path_id`、掌握进度百分比与更新时间。
   - `GET /api/v1/paths/{path_id}`：返回 `course` 元信息、`mastery_path`、`kp_states`、基于 `compute_path_annotations()` 实时计算的节点标注、`session` 及总体完成率。
   - `POST /api/v1/paths/{path_id}/select-kp`：支持切换当前学习/回看知识点，或传递 `defer: true` 标记某节点暂缓（不记为已掌握）。
5. **集成测试 (`backend/tests/test_ingestion_api.py`)**：
   - 使用 `FakeLLMClient` 测试：Markdown 文本导入、样例教材导入、LLM 首次输出含环路 DAG 时自动纠错重试成功、`GET /api/v1/paths/{path_id}` 返回准确路径标注、`select-kp` 切换与 `defer` 标记。

---

## 3. 禁止事项

- **红线**：严禁针对 `neural_network_intro.md` 或任何特定教材硬编码预设的 `LearningModule` 或 `KnowledgePoint`！所有路径必须由 `path_builder` 经 `LLMClient` 动态产出。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd backend
uv run ruff check .
uv run pytest
```
