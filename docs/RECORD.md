# 开发记录

> 记录开发过程中遇到的问题与解决方案，按阶段归档。若某阶段无错误，简要记录该阶段完成的工作。

## 阶段一：核心 Runtime + 工具注册 + 4 个工具

### 环境与依赖

- 问题：`.venv`（Python 3.13.0）里没有 pip（`No module named pip`），无法直接 `pip install`。
- 解决：使用本机已安装的 `uv`，执行 `uv pip install --python .venv\Scripts\python.exe "openai>=1.0" "python-dotenv>=1.0" "pytest>=8.0"`，装成 openai 3.73.0 / python-dotenv 1.2.4 / pytest 9.2.0。
- 结果：`pyproject.toml` 同步声明运行依赖与 `dev` 可选依赖，并配置 `testpaths = ["tests"]`。

### 配置文件与启动校验

- 实现 `agent/config.py`：`load_dotenv` 读取 `.env`，校验 `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `MODEL` 三项。
- 问题：报错不能带出 Key。解决：错误信息只拼接缺失变量名，绝不打印变量值。
- 验证：无 `.env` 时 `python main.py` 输出「缺少必要配置：OPENAI_API_KEY、OPENAI_BASE_URL、MODEL」并以退出码 1 结束。
- `Settings` 同时承载运行时阈值（`max_tool_rounds` / `token_budget` / `max_messages` / `recent_messages`），便于测试注入小阈值。

### LLM 客户端

- `agent/llm.py` 仅封装一次 `chat(messages) -> str`，对外暴露 `ChatModel` Protocol，便于测试注入假模型。
- 网络类异常重试 2 次（递增等待），最终抛 `LLMError`；异常信息只保留异常类型名，规避请求详情/Key 泄露到日志。

### 输出协议与解析器

- 协议：每轮只输出一个 JSON 对象，`{"thought": ..., "action": {"type": "tool_call"|"final", ...}}`；工具清单以文本形式注入 system prompt，未使用原生 function calling。
- 解析器 `parse_model_output`：括号配平扫描（跳过字符串内的括号）提取所有 JSON 候选 → 逐个 `json.loads` → 字段校验（未知工具、arguments 非对象、final 缺 answer 等）→ 只有唯一候选通过时才接受。
- 问题：`str.format` 与 JSON 花括号冲突。解决：system prompt 用 `.replace("{tools}", ...)` 注入，模板内 JSON 保持原生双花括号写法。
- 已验证：纯文本回复触发 `ParseError` 并回灌「【协议错误】…」；连续 3 次失败走兜底，返回模型可读文本并标记 `parse_fallback`。

### 工具注册机制

- `Tool` = name + description + parameters(JSON Schema) + handler；`ToolRegistry.to_prompt()` 将其渲染进 system prompt。
- `ToolRegistry.execute()` 统一 try/except，把工具异常转成 `ToolResult(ok=False, ...)` 回灌给模型，进程不中断。
- 问题：`base.py` 需要标注 `TodoStore` 类型，而 `todo.py` 依赖 `base.py`，直接 import 会循环。解决：`base.py` 中用 `if TYPE_CHECKING` 延迟导入，运行期不产生循环。

### calculator 工具

- `ast.parse(expression, mode="eval")` + 节点白名单（Expression / Constant / BinOp / UnaryOp），运算符白名单仅 `+ - * / // % **`，未使用 `eval`。
- 防护：表达式长度 ≤200 字符、指数绝对值 ≤100（防 9**9**9 卡死）、拒绝 bool 常量、结果必须有限。
- 验证：`__import__('os').system(...)` 被判定为 `Call` 节点拒绝，返回「无法计算：不支持的语法：Call」并由模型转述。

### search 工具

- 返回固定 3 条 mock 文本，支持 `top_k`（1~5，默认 3），输出显式标注「mock 数据，非真实检索结果」。

### weather 工具

- 内置 5 个城市的固定数据，未知城市返回参考值，输出同样标注 mock。

### todo 工具

- `TodoStore` 以 `ToolContext.todos` 注入，天然按会话隔离；支持 add / list / complete / delete。
- 参数校验：add 需非空 text（≤200 字），complete/delete 需整型 todo_id，不存在时返回明确错误而非抛异常。
- 第一阶段的 store 只存内存，但已提供 `to_dicts()` / `from_dicts()`，为阶段二持久化预留。

### Runtime 主循环

- `AgentRuntime.run_turn()` 实现四步循环：追加用户消息 → `_decide()` 请求模型并解析 → 执行工具 → 结果回灌后继续循环，直到 `final`。
- 轮次限制：工具调用次数达到 `max_tool_rounds`（默认 5）时返回友好提示，`stop_reason="limit"`。
- 解析重试：同一轮最多重试 2 次，错误原因回灌；仍失败则兜底返回纯文本。
- 验证脚本（假模型驱动）结果：weather + calculator 两轮工具后正确 final；工具报错回灌后模型给出 final；坏 JSON 第 2 次成功；连续坏 3 次走兜底。

### REPL 入口

- `main.py` 支持 `--session <id>`，`/exit` `/quit` 退出；无 `.env` 时清晰报错。
- 阶段一为单会话内存态，命令与持久化在阶段二补齐。

### 阶段小结

阶段一完成：配置加载、LLM 封装、自定义协议解析器、工具注册表、4 个工具与 runtime 主循环全部就绪，假模型冒烟通过。未引入任何 Agent 框架，依赖仅 openai / python-dotenv / pytest。


## 阶段二：Session 隔离 + Context 压缩 + Todo 状态与追问

### Session 模型与持久化

### 多窗口隔离

### REPL 会话命令

### token 估算

### context 压缩

### 最大轮次限制

### 追问支持

### 阶段小结

## 阶段三：Trace 日志 + 测试用例 + README/设计说明

### Trace 与脱敏

### 测试替身与测试用例

### 测试执行结果

### 文档与收尾核查

### 阶段小结
