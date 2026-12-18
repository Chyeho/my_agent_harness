# my-agent-harness

> - AI Prompt位于docs/AI_Prompt.md中
> - 问题解决记录位于docs/RECORD.md中

一个不依赖任何 Agent 框架（LangGraph / OpenHands / OpenClaw）的最小可用 Agent。
仅使用 `openai`、`python-dotenv` 等基础库：工具 Schema 由代码序列化注入 system prompt，
模型按自定义 JSON 协议返回，解析器自行实现，支持多会话隔离、context 压缩、trace 与测试。

## 运行方式

### 1.（可选）创建并激活虚拟环境

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1        # Windows PowerShell
# source .venv/bin/activate         # macOS / Linux
```

系统 Python 已满足依赖时可跳过本节。

### 2. 准备依赖

三种方式任选其一：

```powershell
# 方式一：requirements.txt（pip）
python -m pip install -r requirements.txt

# 方式二：pyproject.toml（pip，带测试依赖）
python -m pip install -e ".[dev]"

# 方式三：uv
uv pip install -r requirements.txt
```

`pyproject.toml` 中 `dependencies` 是运行依赖，`[project.optional-dependencies].dev` 是测试依赖；
`requirements.txt` 把两者合并列出，两种方式装的包一致。

### 3. 配置

复制 `.env.example` 为 `.env`，填入真实值（`.env` 已被 `.gitignore` 忽略）：

```ini
OPENAI_API_KEY=sk-...
OPENAI_BASE_URL=https://your-endpoint/v1
MODEL=gpt-4o-mini
```

缺少任一配置时，启动会给出明确提示并退出，提示中只包含变量名，不会打印 Key。

### 4. 启动 REPL

```powershell
python main.py --session window1
```

REPL 命令：

| 命令 | 说明 |
| --- | --- |
| `/new [id]` | 新建会话（不传 id 自动生成），并切换过去 |
| `/switch <id>` | 切换到已有会话；不存在则新建 |
| `/sessions` | 列出已保存的会话（按最近修改排序） |
| `/history [n]` | 查看当前会话的摘要、待办与最近 n 条记录（默认 10） |
| `/exit` `/quit` | 退出（退出前自动保存） |

会话与待办持久化在 `sessions/<id>.json`，trace 位于 `logs/trace-<id>.jsonl`。

### 5. 运行测试

```powershell
python -m pytest
```

详见 [tests/README.md](tests/README.md)。测试使用假模型，无需真实 Key。

## 系统设计

```
main.py                 CLI REPL：参数、会话命令、持久化、trace 切换
agent/
  config.py             .env 加载与校验（Settings）
  llm.py                OpenAI 兼容客户端（ChatModel 协议，便于测试替换）
  protocol.py           输出协议 prompt + 解析/校验器
  runtime.py            主循环：决策 → 工具 → 回灌 → 终结
  context.py            token 估算、context 组装、压缩
  session.py            Session 模型 + SessionStore 原子落盘
  trace.py              JSONL trace + 控制台回显 + 脱敏
  tools/
    base.py             Tool / ToolResult / ToolContext / ToolRegistry
    calculator.py       AST 白名单安全计算（不使用 eval）
    search.py           mock 检索
    weather.py          mock 天气
    todo.py             会话隔离的待办（add/list/complete/delete）
tests/                  平铺测试 + README
```

### 主循环

1. 接收用户输入并写入会话历史。
2. 组装 context（system prompt + 摘要 + 待办 + 最近消息），请求模型。
3. 解析模型输出：
   - `final`：直接返回答案并结束本轮；
   - `tool_call`：执行工具，把结构化结果作为【工具执行结果】消息回灌，继续循环。
4. 单轮内工具调用达到 `max_tool_rounds`（默认 5）时返回友好提示并终止。

### 输出协议

模型每轮只输出一个 JSON 对象，不使用原生 function calling：

```json
{"thought": "简短思考", "action": {"type": "tool_call", "tool": "weather", "arguments": {"city": "上海"}}}
{"thought": "简短思考", "action": {"type": "final", "answer": "上海多云"}}
```

解析器用括号配平扫描提取 JSON（容忍代码块与前后缀文本），逐字段校验；失败时把原因回灌要求重写，
同一轮最多重试 2 次，仍失败则回退为纯文本答案（`stop_reason=parse_fallback`）。

### 工具注册

`Tool = name + description + parameters(JSON Schema) + handler`，`ToolRegistry.to_prompt()`
把工具清单序列化进 system prompt。`ToolRegistry.execute()` 统一捕获异常并转成
`ToolResult(ok=False, ...)` 回灌给模型，进程不会因工具失败而中断。

### 异常处理

| 场景 | 行为 |
| --- | --- |
| 缺少配置 | 启动报错退出，仅提示变量名 |
| LLM 调用失败 | 客户端重试 2 次，最终返回「模型调用失败，请稍后重试」 |
| 工具执行异常 | 转为失败结果回灌，模型自行解释或改用其他方案 |
| 输出不符合协议 | 错误回灌重试，耗尽后走纯文本兜底 |
| 会话文件损坏 | 备份为 `*.json.corrupt-<时间戳>` 后新建空会话 |
| trace 写盘失败 | 静默降级，不影响对话 |

## memory 的召回时机与放置方式

这里的 memory 指「跨轮保留的会话状态」，全部落在单个 Session 内，按窗口隔离。

### 召回时机

1. **每轮决策前**（`AgentRuntime._compose`）：检查是否需要压缩，再把摘要、待办与最近消息注入 context。
2. **每次工具调用前**：工具通过 `ToolContext` 拿到当前会话的 `TodoStore`，读写的是本窗口的状态。
3. **会话切换/重启时**：`SessionStore.load_or_create` 从 `sessions/<id>.json` 恢复消息、待办与摘要。

### 放置方式

| 信息 | 放置位置 | 说明 |
| --- | --- | --- |
| 角色、工具 Schema、输出协议 | system prompt 固定段 | 每轮重新生成，保证工具变更即时生效 |
| 历史摘要（用户目标、关键结论、完成记录） | system prompt「历史对话摘要」 | 由压缩产生，三段结构，总长上限 2000 字符 |
| 当前待办 | system prompt「当前待办」 | 结构化注入，不参与压缩，永远是最新状态 |
| 最近对话 | messages（user / assistant） | 超出窗口的旧消息被折叠 |
| 工具结果 | 以 user 角色的【工具执行结果】消息 | 仅最近窗口保留，单条超 2000 字符会截断 |
| Agent 思考过程 | 随工具调用动作一起写入 assistant 消息 | 只保留最近窗口，压缩时折叠为一行摘要 |

### 压缩策略

- 触发条件：消息数 > `max_messages`（默认 40），或「消息估算 token + system prompt 估算 token」> `token_budget`（默认 6000）。
  把 system prompt 也算进预算，避免工具 Schema 较大时压缩触发偏晚。
- 摘要结构：固定三段，每段独立字符上限 600，总长不超 2000：
  - `【用户目标】`：来自用户输入，**保留首条目标 + 最近 5 条**，首个目标永不被挤掉；
  - `【关键结论】`：来自助手的 `final` / 兜底回复；
  - `【完成记录】`：工具调用与工具结果等过程信息。
- 每条摘要项先按句末标点或空格边界截断到 120 字符并补 `…`，不会出现半句话；
  超长时按 `splitlines()` 整行从最早丢弃，绝不切割半行。
- 兼容旧格式：没有分段标题的历史摘要按行前缀归类（`用户：` → 用户目标，`助手：` → 关键结论，其余 → 完成记录），
  无法识别的行整体保留。
- 压缩窗口从某条用户输入开始，保证每轮目标与其工具上下文成对出现。
- 压缩不调用 LLM，属于「基础压缩」，复杂摘要不在本项目范围内。

### 追问为什么能生效

- 纯对话追问：历史消息保留在最近窗口中，模型可直接引用上一轮结论。
- 带工具追问：上一轮工具结果仍在 context 里，配合每轮注入的待办，模型可基于已有结果继续调用工具。
