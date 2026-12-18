# 测试说明

## 执行方式

依赖安装见根目录 README（虚拟环境可选）。在项目根目录执行：

```powershell
python -m pytest
```

只跑某个文件：

```powershell
python -m pytest tests/test_runtime.py -v
```

测试全部使用内置的 `FakeLLM` 假模型驱动，**不需要真实 API Key，也不会发起网络请求**。

## 测试文件说明（平铺存放）

| 文件 | 覆盖内容 |
| --- | --- |
| `conftest.py` | 公共夹具：`FakeLLM` 假模型、`tool_call()` / `final()` 协议构造器、`settings` 与临时 `store` |
| `test_calculator.py` | 四则/幂/整除/取模计算；拒绝函数调用、变量、字符串、布尔等非白名单语法；零除、指数爆炸、超长表达式；源码不含 `eval(` |
| `test_search_weather.py` | mock 检索与天气结果、`top_k` 边界、缺失/非法参数 |
| `test_protocol.py` | JSON 提取（代码块、前后缀文本、字符串内花括号）、字段校验失败原因、多动作拒绝、system prompt 区块组装、纯文本兜底 |
| `test_registry.py` | 工具注册/重复注册、Schema 序列化、未知工具、handler 异常与非 `ToolResult` 返回、结果截断 |
| `test_runtime.py` | 多工具链、工具失败回灌、单轮工具上限、解析重试与兜底、LLM 异常、待办注入、带工具追问、context 压缩触发、system prompt 计入预算、trace 事件 |
| `test_session.py` | 会话序列化往返、原子落盘、非法 id、损坏文件备份、双会话隔离、脏消息跳过 |
| `test_context.py` | token 估算；按条数/预算（含 system prompt）触发压缩；三段摘要（用户目标/关键结论/完成记录）；200 轮压缩后首条目标仍在；摘要每行完整、总长不超 2000；旧格式摘要兼容；句边界截断；消息组装 |
| `test_trace.py` | 递归脱敏（敏感字段与 `sk-` 字面量）、JSONL 追加、写盘失败降级、控制台回显筛选 |
| `test_main_repl.py` | `/new` `/switch` `/sessions` `/history` 行为、未知命令、保存失败降级、启动配置错误与非法会话 id |

## 测试结果（2026-12-18）

```
121 passed in 2.45s
```

覆盖的关键异常/隔离场景：

- 工具：注入式表达式被 AST 白名单拒绝、handler 抛异常转结构化失败、未知工具提示可用工具。
- 解析：坏 JSON、缺字段、未知工具名、多动作、纯文本回复（重试 + 错误回灌 + 兜底）。
- Runtime：工具调用超限、LLM 调用失败、空输入。
- Session：窗口 1/窗口 2 待办与历史互不影响、损坏文件备份后新建、非法 id 拒绝路径穿越。
- Context：压缩后仍保留首条用户目标、待办与最近工具结果；窗口从用户输入开始；摘要按行丢弃不切半行；
  系统 prompt 的 token 计入压缩预算。
- Trace：日志不含 API Key（`***` 脱敏），写盘失败不影响对话。
