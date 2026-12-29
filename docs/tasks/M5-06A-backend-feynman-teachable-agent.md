# 工单 M5-06A：模块 05 教学执行（后端）— 费曼「小迷糊同伴」可教代理挑战模式

- **所属阶段**：Phase 5（第 6 个模块 · 05 教学执行，纯后端先行、零数据库迁移、零前端改动；与 `M5-04A`/`M5-05A` 后端统一验收后再签发前端 `M5-06B`）
- **负责方**：后端 Codex（执行官）
- **前置依赖**：`M5-04A`、`M5-05A` 完成（无迁移冲突，可紧接连续开发）；详细设计见 [docs/architecture-v5.md](file:///d:/Astudy/研究生/横向_AI教育_教学Agent/docs/architecture-v5.md) 第 7 节
- **核心目标**：在费曼复述入口动态生成基于当前教材与学生活跃误解的 `feynman_persona`（小迷糊同伴请教）结构化内容块，让学生以“小老师”视角纠正同伴的典型误解并梳理完整因果链，回答后无缝衔接既有的 `/peek` 防作弊、语义评审与 `feynman_diff` 双图对照闭环；模型生成失败时自动无损降级为纯文本费曼复述。

---

## 1. 严守红线（交付否决项）

1. **严禁硬编码同伴话术或教材内容**：`persona_name`、`stance`、`confused_statement`、`guiding_prompt` 必须由 LLM 根据当前知识点、教材切片与活跃误解动态生成，绝不可针对样例教材写死分支或预置台词。
2. **严防泄底与不破既有闭环**：
   - `FeynmanPersonaPayload` 的所有字段均须过 `_PRIVATE` 与防泄底校验（绝不出现 `expected_answer`、`rubric`、`mastery_criteria` 原文或内部提示词）；
   - 严禁绕过 Layer-1 护栏、严禁绕过 `/peek` 受助防作弊、严禁降低 `qualitative_verified` 通过门槛；
   - 已有 `retell_grade` 的回合（学生刚提交完费曼复述，本轮需要渲染 `feynman_diff` 双图对照）**优先保留 `feynman_diff`**，绝不覆盖 `turn.visual`。
3. **无损安全降级**：`generate_feynman_persona` 失败、超时或离线测试未提供对应 JSON 时，必须记录 warning 并静默降级为无 `feynman_persona` 块的纯文本费曼复述，绝不中断流式输出或破坏任何既有费曼测试。
4. **零数据库迁移、纯后端范围**：复用既有 `messages.blocks_json`，不新增 SQL 迁移，不修改 `frontend/` 下任何文件。

---

## 2. 具体实现范围与文件清单

### 2.1 领域模型扩展（`backend/app/domain/models.py`）
- 新增 `FeynmanPersonaPayload(Model)`：
  ```python
  class FeynmanPersonaPayload(Model):
      persona_name: Identifier = Field(max_length=24)
      stance: Identifier = Field(max_length=48)
      confused_statement: Identifier = Field(max_length=320)
      guiding_prompt: Identifier = Field(max_length=160)
  ```
- 在 `ContentBlockEnvelope` 中：
  - `type` 扩展为 `Literal["quiz_card", "step_svg", "interactive_widget", "feynman_diff", "feynman_persona"]`；
  - `validate_payload` 的 `schema` 映射加入 `"feynman_persona": FeynmanPersonaPayload`。

### 2.2 动态同伴挑战生成器（`backend/app/engine/feynman_persona.py` 新文件、`backend/app/engine/prompts.py`）
- **`backend/app/engine/prompts.py`**：
  - 新增 `FEYNMAN_PERSONA_SYSTEM`：指导模型基于 `knowledge_point`（不含 `mastery_criteria` 评审细则，仅传 `name`/`type`/`summary`）、`source_chunks` 与可选 `active_misconceptions`，动态构造一位自然可信的初学同伴（`persona_name`、`stance`、`confused_statement`、`guiding_prompt`）。
  - 要求：
    - `confused_statement` 必须呈现一个贴近本节核心机制的真实典型困惑或逻辑反转（若 `active_misconceptions` 非空，优先将其中一条未解决误解自然化用为同伴的困惑），但**不给出标准答案、不替学生推导正确因果链**；
    - `guiding_prompt` 用 1 句真诚请教学生帮自己讲清错因与因果链；
    - 仅输出合法 JSON，禁止额外字段或内部术语。
- **`backend/app/engine/feynman_persona.py`**：
  - 参考 `feynman_diagram.py` 风格，实现：
    ```python
    async def generate_feynman_persona(
        client: LLMClient,
        block_id: str,
        kp: KnowledgePoint,
        source_chunks: list[dict],
        active_misconceptions: list[dict] | None = None,
    ) -> ContentBlockEnvelope:
    ```
  - 请求负载仅传入 `knowledge_point`（`id`/`name`/`type`/`summary`）、`source_chunks`（精简 `heading`/`text`）和未解决的 `active_misconceptions`（`tag`/`description`，最多 2 条）；**严禁传入 `mastery_criteria`、`rubric` 或任何测验答案**；
  - `domain_validator` 校验所有文本字段不命中 `_PRIVATE`，且 `confused_statement` 不包含 `kp.mastery_criteria` 原文（长度 `>= 8` 时）；
  - 使用 `LLMCallOptions(thinking=False, max_tokens=512, json_mode=True)` 调用 `client.complete_json(...)`，封装返回 `ContentBlockEnvelope(block_id=block_id, type="feynman_persona", payload=payload.model_dump(mode="json"))`。

### 2.3 编排接入与断流重放（`backend/app/engine/orchestrator.py`、`backend/app/storage/turn_repo.py`）
- **`backend/app/engine/orchestrator.py`**：
  - 在 `run_teaching_turn` 中：当 `turn.mode == "teach" and turn.decision.action == A.FEYNMAN_RETELL and not turn.retell_grade` 时（即首次发起费曼复述挑战，且本轮非刚刚评完上一次复述）：
    - 在正文流式完成后、`turn_repo.complete` 之前，先 `checkpoint`，发出 `OrchestratorEvent("block_start", {**ids, "block_id": block_id, "block_type": "feynman_persona"})`；
    - `try:` 调用 `turn.visual = await generate_feynman_persona(client, block_id, kp, context["source_chunks"], active_misconceptions)`；
    - 若生成成功且 `quiz is not None`：将同伴困惑同步并入 `quiz.prompt_md`（如 `f"{action_text}\n\n【同伴困惑】{persona_name}：{confused_statement}"`），使下一轮学生回复时 `evaluator._review` 明确知晓学生正在纠正哪一条困惑；
    - `except (ValueError, OpenAIError, OSError, RuntimeError, StructuredOutputError) as exc:` 捕获记录 warning 并保持 `turn.visual = None` 与原 `quiz.prompt_md`，无损降级为纯文本费曼复述！
- **`backend/app/storage/turn_repo.py`**：
  - `_replay` 中的视觉块类型白名单从 `("step_svg", "interactive_widget", "feynman_diff")` 扩展为 `("step_svg", "interactive_widget", "feynman_diff", "feynman_persona")`，确保相同 `request_id` 重放时稳定还原 `content_block`。
- **注意兼容既有测试**：离线既有测试（如 `test_feynman_dual_diagram.py`、`test_orchestrator.py`）若发起 `FEYNMAN_RETELL` 但未在 `FakeLLM` 队列提供 `feynman_persona` JSON，应通过上述 `except` 优雅降级并保持 100% 绿过（请核对 `FakeLLM` 队列耗尽时抛出的异常类型——若为 `IndexError`/`AssertionError` 或 `RuntimeError`，确保不会误把 `test_feynman_dual_diagram.py` / `test_orchestrator.py` 的原有计数或状态弄坏，必要时在 `test_feynman_teachable_agent.py` 中使用独立测试验证正常生成与降级路径）。

### 2.4 单元测试新增（`backend/tests/test_feynman_teachable_agent.py`）
请新增独立测试文件覆盖：
1. **模型与防泄底校验**：
   - 合法 `FeynmanPersonaPayload` 经 `ContentBlockEnvelope(type="feynman_persona", ...)` 校验通过；超长/空字段被拒；
   - `generate_feynman_persona` 传给模型的消息中不含 `mastery_criteria`/`rubric`/`expected_answer`；含 `_PRIVATE` 或照抄 `mastery_criteria` 的输出触发校验拒绝与单次纠错重试；
2. **完整发题 + 持久化 + 断流重放**：
   - 发起 `FEYNMAN_RETELL` 成功流出 `block_start(block_type="feynman_persona")` → `content_block(type="feynman_persona")` → `state_update(session_interaction_state="awaiting_retell")`；
   - `GET /messages` 与同 `request_id` 重放均正确包含 `feynman_persona` 块；
   - `quiz_interactions.prompt_md` 同步包含同伴困惑，下轮学生纠错回答进入既有费曼评审并正常产出 `feynman_diff` 双图对照；
   - 若 KP 存在活跃未解决误解，该误解被传入 `generate_feynman_persona` 上下文；
3. **无损降级与优先级保护**：
   - `generate_feynman_persona` 抛 `TimeoutError` / `StructuredOutputError` 时，本轮仍成功落库 `awaiting_retell` 且无 `feynman_persona` 块，后续 `/peek` 与学生作答闭环完全正常；
   - 费曼复述评为 `partial` 后同轮再出 `FEYNMAN_RETELL`（`turn.retell_grade` 非空）时，优先保留 `feynman_diff`，不被 `feynman_persona` 覆盖；
   - `/peek` 偷看标记后答对仍只计 `practiced_assisted`，不虚假点亮 `qualitative_verified`。

---

## 3. 交付前必跑校验清单

请在 `backend/` 目录下运行并确保全绿：
1. `uv run ruff check .`
2. `uv run pytest`（全量离线通过，零外网调用）

全部三张后端工单（`M5-04A`、`M5-05A`、`M5-06A`）完成后**不要提交 Git**，逐单汇总改动文件、新增测试数量与全量校验结果，随后交回指挥官统一进行 Code Review、真实 `deepseek-flash` 联合实测、Git 提交与前端三连（`M5-04B/05B/06B`）签发。
