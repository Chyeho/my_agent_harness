# 最小可用 Agent Harness 开发计划

## 0. 目标与约束

从零实现一个不依赖任何现成 Agent 框架（LangGraph / OpenHands / OpenClaw 等）的最小可用 Agent，仅使用基础库（`openai`、`httpx`、`python-dotenv` 等）。

硬约束：

- 不使用 OpenAI 原生 function calling / tools 参数；工具 Schema 由代码序列化后注入 system prompt。
- LLM 按自定义输出协议返回，解析器自行实现，必须处理解析失败（重试 + 错误回灌 + 兜底）。
- 配置仅从 `.env` 读取：`OPENAI_API_KEY` / `OPENAI_BASE_URL` / `MODEL`；提供 `.env.example`。
- 交互入口为命令行 REPL，支持 `--session <id>` 与 `/new` `/switch` `/history`。
- 会话与 todo 状态持久化到磁盘。
- `.gitignore` 覆盖 `.env`、`.venv`、`sessions/`、`logs/`、`__pycache__`；任何代码、日志、trace 不得输出 Key。

## 1. 总体设计

### 1.1 目录结构

```
my_agent_harness/
├── main.py                    # CLI 入口：参数解析 + REPL
├── agent/
│   ├── __init__.py
│   ├── config.py              # .env 加载与校验
│   ├── llm.py                 # OpenAI 兼容客户端封装（薄封装 + 重试）
│   ├── protocol.py            # 输出协议说明 + 响应解析器
│   ├── runtime.py             # Agent 主循环（step two ~ step four）
│   ├── context.py             # context 构建、token 估算、压缩
│   ├── session.py             # Session 模型、加载/保存、SessionStore
│   ├── trace.py               # JSONL trace 与执行日志（含脱敏）
│   └── tools/
│       ├── __init__.py
│       ├── base.py            # Tool 定义 + ToolRegistry + Schema 序列化
│       ├── calculator.py      # AST 安全计算（禁用 eval）
│       ├── search.py          # mock 搜索
│       ├── todo.py            # 会话隔离的待办
│       └── weather.py         # mock 天气
├── tests/                     # 平铺测试文件 + README.md
├── docs/PLAN.md, docs/RECORD.md
├── .env.example
├── .gitignore
├── pyproject.toml
└── README.md
```

### 1.2 LLM 输出协议（自定义，非 function calling）

每轮要求模型只返回**一个** JSON 对象：

```json
{
  "thought": "简短思考过程",
  "action": {
    "type": "tool_call",
    "tool": "weather",
    "arguments": {"city": "上海"}
  }
}
```

```json
{
  "thought": "简短思考过程",
  "action": {"type": "final", "answer": "给用户的最终回复"}
}
```

解析策略：

1. 先尝试整体 `json.loads`；失败则用括号配对扫描提取首个完整 JSON 对象（容忍 ```json 代码块、前后寒暄）。
2. 校验字段：`action.type` 必须为 `tool_call` / `final`；`tool_call` 必须有 `tool` 名且存在于注册表；`arguments` 必须是 dict。
3. 解析失败或校验失败：把错误原因回灌给 LLM 要求重写，同一轮最多重试 2 次。
4. 超出重试次数：兜底——若模型有纯文本内容，则当作 `final` 直接返回并标记 `parse_fallback`；否则返回友好错误提示。

### 1.3 工具注册机制

每个工具包含：`name`、`description`、`parameters`（JSON Schema）、`handler`。

`ToolRegistry.to_prompt()` 将注册表序列化为可读文本段落注入 system prompt；执行时统一捕获异常，把异常信息转为结构化的工具错误结果回灌给 LLM，而不是让进程崩溃。

工具清单（4 个）：

| 工具 | 说明 | 关键点 |
| --- | --- | --- |
| `calculator` | 数学表达式计算 | AST 白名单节点 + 运算符白名单，禁用 `eval` |
| `search` | 检索 | mock，返回固定假数据，标注为 mock |
| `todo` | 待办管理 | add / list / complete / delete，按 session 隔离并持久化 |
| `weather` | 天气查询 | mock，按城市返回固定数据 |

### 1.4 Context 管理策略

**放入 context 的信息**：

- system prompt（角色、工具 Schema、输出协议）
- 长期记忆摘要（压缩产生的 summary，含用户目标、已完成事项、关键结论）
- 当前 todo 列表（结构化渲染后每轮注入，保证压缩后不丢）
- 近期对话消息（用户输入、Agent 最终回答）
- 近期工具调用记录（工具名 + 参数 + 结果摘要）

**不放入**：完整的历史思考链（只保留最近少量）、原始超长工具输出（截断）。

**轮次限制**：单次用户输入内最多 N 轮工具调用（默认 5），超限返回友好提示并结束本轮。

**压缩触发**：估算 token 超过预算（默认 6000）或消息数超过上限（默认 40）。压缩方式：保留最近 K 条消息原文 + 结构化 summary，将更早消息折叠为摘要；todo 与用户目标单独结构化保留。

### 1.5 Session 与持久化

- Session 字段：`id`、`created_at`、`updated_at`、`messages`（事件列表）、`todos`、`summary`、`turn_count`。
- 存储路径：`sessions/<session_id>.json`，原子写入（先写临时文件再替换）。
- `--session <id>` 启动即加载；`/new` 创建新 session；`/switch <id>` 切换；`/history` 打印当前 session 历史摘要。
- 不同 session 的 messages / todos / summary 完全独立。

### 1.6 Trace 与异常处理

- trace 文件：`logs/trace-<session_id>.jsonl`，每次工具调用与每轮 LLM 调用记录一行：时间、轮次、动作、工具名、参数、结果摘要、耗时、是否成功。
- 控制台打印简要执行日志；trace 中统一经 `redact()` 脱敏（key/token/secret 字段替换为 `***`）。
- 异常分层：配置缺失 → 启动即报错退出；LLM 网络错误 → 客户端重试后返回友好提示；工具异常 → 结构化错误回灌 LLM；解析失败 → 重试 + 兜底。

## 2. 阶段划分

### 阶段一：核心 Runtime + 工具注册 + 4 个工具

**开发计划**

1. 环境准备：确认 `.venv` 可用，安装 `openai`、`python-dotenv`、`pytest`（venv 当前无 pip，使用 `uv pip install --python .venv\Scripts\python.exe`）。
2. 更新 `.gitignore`：补 `.env`、`sessions/`、`logs/`、`.pytest_cache/`。
3. `agent/config.py`：读取并校验 `.env`，缺失时报清晰错误且不打印 key 值；提供 `.env.example`。
4. `agent/llm.py`：封装 chat 调用，返回纯文本；超时与网络异常重试。
5. `agent/protocol.py`：协议文本 + `parse_model_output()` 解析器（JSON 提取、校验、错误分类）。
6. `agent/tools/base.py`：`Tool` 数据结构 + `ToolRegistry`（注册、查找、Schema 序列化、安全执行）。
7. 实现 4 个工具：`calculator`（AST 白名单）、`search`（mock）、`weather`（mock）、`todo`（内存版，阶段二再持久化）。
8. `agent/runtime.py`：实现 step one ~ step four 主循环，含最大轮次限制与解析重试回灌。
9. `main.py`：最小可用单会话 REPL，跑通「一句话 → 工具 → 回答」链路。

**重点审查**

- 是否引入任何 Agent 框架依赖（检查 `pyproject.toml` 与 import）。
- 输出解析器对脏输出（代码块、前后缀文本、坏 JSON、缺字段、未知工具）的健壮性。
- 工具抛异常时是否结构化回灌 LLM 而不是中断进程。

**成果清单**

- [x] `.venv` 安装依赖并记录版本（openai 3.73.0 / python-dotenv 1.2.4 / pytest 9.2.0）
- [x] `.gitignore` 补齐 `.env` / `sessions` / `logs` / `__pycache__` / `.pytest_cache`
- [x] `agent/config.py` + `.env.example`（仅含占位值）
- [x] `agent/llm.py` 客户端封装（异常重试、不泄露 key）
- [x] `agent/protocol.py` 输出协议与解析器（提取 + 校验 + 失败分类）
- [x] `agent/tools/base.py` 注册机制（name/description/schema/handler + `to_prompt()`）
- [x] `calculator` 工具（AST 安全计算，禁止 eval）
- [x] `search` 工具（mock）
- [x] `weather` 工具（mock）
- [x] `todo` 工具（add/list/complete/delete，第一阶段内存版）
- [x] `agent/runtime.py` 主循环（含 N 轮上限、解析重试与兜底）
- [x] `main.py` 可交互 REPL，跑通工具调用链路
- [x] git commit：`feat: 实现核心 runtime 与工具注册`

### 阶段二：Session 隔离 + Context 压缩 + Todo 状态与追问

**开发计划**

1. `agent/session.py`：`Session` 数据结构 + `SessionStore`（加载、创建、保存、列举、原子写）。
2. `todo` 工具接入 session 作用域：通过 session 上下文读写待办，实现窗口 1 / 窗口 2 互不影响。
3. `main.py` 支持 `--session <id>`、`/new`、`/switch <id>`、`/sessions`、`/history`、`/exit`。
4. `agent/context.py`：token 估算（中英混合启发式）、消息裁剪、摘要压缩、todo 与目标的结构化注入。
5. 压缩落地：触发阈值（token 预算 / 消息数）、保留最近 K 条、summary 更新策略、压缩后仍保留目标/待办/最近工具结果。
6. 追问支持验证：纯对话追问、带工具追问（如「那北京呢」应复用上一轮工具上下文）。
7. 单轮工具轮次上限与超限友好提示接入 runtime。

**重点审查**

- 两个窗口（session）并发存在时，messages / todos / summary 是否完全隔离。
- 压缩后目标、待办、最近工具结果是否仍然保留。
- 最大轮次限制是否可配置且不会死循环。

**成果清单**

- [x] `agent/session.py` 会话模型与磁盘持久化（原子写、容错读取）
- [x] todo 按 session 隔离（窗口 1 / 窗口 2 互不干扰）
- [x] REPL 支持 `--session`、`/new`、`/switch`、`/sessions`、`/history`、`/exit`
- [x] `agent/context.py` token 估算与 context 组装
- [x] context 压缩（阈值触发、保留目标/待办/最近工具结果）
- [x] 单轮工具调用轮次上限 + 超限友好提示
- [x] 纯对话追问可用
- [x] 带工具追问可用（复用上轮工具上下文）
- [x] git commit：`feat: 实现 session 隔离与 context 压缩`

### 阶段三：Trace 日志 + 测试用例 + README/设计说明

**开发计划**

1. `agent/trace.py`：JSONL trace 写入、控制台简要日志、`redact()` 脱敏。
2. runtime 接入 trace：每轮 LLM 调用、每次工具调用、压缩事件、异常事件落盘。
3. `tests/` 平铺测试：工具单测（calculator 安全性与非法表达式、todo 隔离、search/weather schema）、解析器单测、runtime 单测（假 LLM 脚本驱动多轮工具、轮次超限、解析失败重试兜底）、session 持久化与隔离、context 压缩、trace 脱敏。
4. 引入 `FakeLLMClient` 测试替身，测试不依赖真实 API Key。
5. `tests/README.md`：执行方式、各测试文件说明、结果说明。
6. 根目录 `README.md`：运行方式、系统设计、memory 的召回时机与放置方式。
7. 收尾核查：`.gitignore`、`docs/PLAN.md`、`docs/RECORD.md`、`tests/README.md`、`README.md` 与项目现状一致。

**重点审查**

- 测试覆盖异常场景（工具抛错、坏 JSON、轮次超限、缺配置）与隔离场景（多 session）。
- 测试与代码中不硬编码 API Key，也未把真实 `.env` 提交。

**成果清单**

- [x] `agent/trace.py`（JSONL + 控制台日志 + 脱敏）
- [x] runtime 全链路 trace 埋点
- [x] `tests/` 平铺测试文件（工具 / 解析器 / runtime / session / context / trace）
- [x] `FakeLLMClient` 测试替身，全量测试无需真实 Key
- [x] `tests/README.md`（执行方式 + 文件说明 + 结果说明）
- [x] 根目录 `README.md`（运行方式 / 系统设计 / memory 召回与放置）
- [x] 全部测试通过并记录结果（112 passed）
- [x] 最终一致性核查（.gitignore、PLAN、RECORD、README）
- [x] git commit：`test: 补充测试与文档`

## 3. 其他约定

- commit 信息格式：`type: 描述`（`feat:` / `fix:` / `docs:` / `test:` / `refactor:`）。
- 注释风格：仅对不直观逻辑写简短注释，避免大段说明。
- 不做需求外功能：不接入真实搜索/天气 API、不做 Web UI、不做多用户鉴权。
