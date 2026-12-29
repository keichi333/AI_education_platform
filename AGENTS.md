# AGENTS.md — AI 个性化教学 Agent 项目总规约

本项目为「基于 AI Agent 的个性化教学系统」（演示级全栈 Web 应用），采用 **指挥官（Antigravity）× 执行官（Codex）** 协同开发模式。所有参与开发的 Agent 必须严格遵守以下规则。

---

## 1. 角色边界与协作纪律

- **Antigravity（指挥官 & 审核官）**：负责架构设计、数据与接口契约维护（`docs/architecture.md`）、视觉规范（`docs/frontend-design-spec.md`）、原子工单签发（`docs/tasks/`）、进度与交接看板更新（`PROGRESS.md`）、代码 Review、验收验证与 Git 提交。**不直接编写业务源码。**
- **Codex（执行官）**：严格按指派工单（`docs/tasks/Mx-yy-*.md`）编写业务代码与自动化测试，交付前必须运行工单要求的全部校验命令并确保全绿。
  - **禁止越界**：未经工单许可，不得改动冻结的数据表 Schema、API/SSE/DTO 字段契约、或引入未批准的重型框架（如 LangChain、LangGraph、CopilotKit、Redis、PocketBase 等）。
  - **遇到歧义立即停手反馈**，不要自行猜测改写架构。
- **阶段推进节奏**：每个阶段/Track 严格遵循**先完成全部后端工单与验收，再启动对应前端工单与全栈验收**（避免同阶段前后端并行导致联调偏差）。

---

## 2. 不可妥协的核心产品红线

1. **严禁硬编码/预制教学内容**：
   - 知识点路径（Mastery Path）、教学讲解、随堂练习题、以及后续 Phase 2 的交互式图解与小实验，**必须由 Agent 根据用户实际输入的教材/讲义动态拆解与生成**。
   - 测试样例教材可放在 `backend/data/samples/` 供演示导入，但代码逻辑中绝不允许针对样例教材写死分支、写死路径或写死交互实验组件。
2. **严禁覆盖等于掌握，严禁重复计分制造虚假掌握**：
   - AI 讲解完成仅推进为 `covered`，使用服务端提示后答对仅推进为 `practiced_assisted`；只有独立、唯一且有效的评测证据才可推进量化掌握度或质性通关。
   - 必须通过 `request_id` 幂等与数据库原子状态流转确保同一道题或同一轮交互绝不被重复计分。
3. **严禁无护栏自由发挥**：
   - 每轮教学动作必须经过 `Layer 1 确定性教学护栏` 计算合法动作集（含快速通道场景也必须经 Layer 1 校验），严禁跳过护栏直接放飞 LLM。
4. **题目答案与内部量规严禁泄露前端或回传 LLM 记忆**：
   - 随堂测验的题干、标准答案、评分量规与解析必须持久化在服务端 SQLite 中；公开 DTO 与服务端完整模型严格分离，未提交测验严禁下发 `expected_answer` 或 `rubric`。
5. **SQLite 短事务纪律**：
   - 启用 `PRAGMA foreign_keys = ON`、合理 `busy_timeout` 与文件库 `WAL` 模式；**严禁持有 SQLite 写事务等待任何 LLM 网络调用返回**。

---

## 3. 技术栈与 DeepSeek (`deepseek-flash`) 适配约定

- **后端**：Python 3.12 (`uv`) + FastAPI + Uvicorn + Pydantic v2 + SQLite (`aiosqlite`) + `openai` 官方异步 SDK + `pymupdf4llm`。
- **前端**：Next.js (App Router) + React 19 + TypeScript (strict) + Tailwind CSS v4 + `katex` + `react-markdown` + `dompurify` + `lucide-react`（Phase 2 引入 `@jetbrains/websandbox`）。
- **LLM 接口规范（默认 `deepseek-flash`）**：
  - 统一通过环境变量配置：`LLM_API_KEY`、`LLM_BASE_URL`（默认 `https://api.deepseek.com`）、`LLM_MODEL`（默认 `deepseek-flash`）、可选 `LLM_PLANNER_MODEL`。
  - **严禁将真实 API Key 写入仓库、测试文件或日志**；仅提交 `.env.example`。
  - **思考模式显式控制**：`deepseek-flash` 默认开启思考模式，且思考模式下 `temperature` 等采样参数不生效。低延迟环节（规划、常规教学、出题、语义评审）默认通过 `extra_body={"thinking": {"type": "disabled"}}` 关闭思考；复杂教材 DAG 拆解可按配置按需开启。
  - **统一单次纠错流水线（禁止嵌套重试）**：所有结构化输出统一走 `模型请求 → 空响应/纯空白/截断检查 → JSON 提取 → Pydantic 校验 → 领域校验 → 至多 1 次统一纠错重试 → 场景专属安全降级`，详见 `docs/architecture.md` 第 6 节。
  - **纯文本优先**：默认教材解析走文本/Markdown/LaTeX 抽取，不强制依赖视觉多模态 VLM 才能运行主流程。

---

## 4. 前端视觉与交互铁律

详细设计规范见 [docs/frontend-design-spec.md](docs/frontend-design-spec.md)，核心底线如下：
- **审美定位**：克制、通透、高级感的现代学术研究工作台（Editorial Academic Studio）—— 拒绝廉价渐变紫、拒绝粗糙卡片堆砌、拒绝花哨装饰。
- **靠布局表达层次**：避免多余的辅助标签、无意义徽章和冗长说明文字。
- **结构前瞻性**：Phase 1 的主布局必须原生支持响应式三栏（`>=1440px` 三栏 / `<1200px` 右栏抽屉 / `<960px` 双侧栏折叠）、`data-message-id` + `data-block-id` 复合锚点结构与 `blocks_json` 统一包络，确保 Phase 2 接入「旁问分支」与「交互实验沙盒」时零推翻重构。

---

## 5. 本地参考项目库（只读）

`references/` 目录存放三个开源参考项目（已被 `.gitignore` 忽略，**严禁修改其中任何文件或将其提交至主仓库**）：
- `references/DeepTutor`（Apache-2.0）：参考领域模型、DAG 校验、掌握度计算、混合判题与提示词。
- `references/OpenIntelligentUI`（MIT）：Phase 2 参考安全沙盒渲染器、设计系统 Token 与 SVG 绘图规范。
- `references/vibe-learning`（MIT）：Phase 2 参考单 SVG 分步图解、DOM/SVG 划选锚定、旁问分支与费曼双图对照。

---

## 6. 校验命令（Codex 每次交付前必跑）

- 后端测试与代码检查（在 `backend/` 下）：
  - `uv run ruff check .`
  - `uv run pytest`
- 前端类型检查与测试（在 `frontend/` 下）：
  - `pnpm tsc --noEmit`
  - `pnpm vitest run`
  - `pnpm build`
