# AI_Prompt

> - 使用工具：Trae CN（模型：deepseek）
> - 本文档记录和Agent对话的提示词
> - 问题与解决方案记录见仓库 docs/RECORD.md

## 第一轮：生成两份文档

**上下文信息**

我需要你帮我从零实现一个最小可用 Agent，但是不能依赖任何现有agent框架（langgraph/openhands/openclaw）。但是基础的库可以使用（openai，httpx等）。该agent的基本要求如下：

- 用python实现，现在项目文件夹已有虚拟环境.venv，请使用该虚拟环境开发。
- loop的基本步骤：
  - Step one 接收用户输入
  - Step two 判断是直接回复，还是调用工具
  - Step three 调用工具
  - Step four 根据工具结果判断是继续loop，还是返回结果给用户
-  工具相关：
  -   至少实现三个工具
    - calculator（AST 安全计算，禁止 eval）
    - search：mock返回固定值
    - todo（**todo必须实现**，并按session隔离）
    - weather
  - 需实现工具注册机制（每个工具包含名称、描述、参数 Schema），LLM 基于 Schema 自主决策调用。需实现 LLM 输出的解析逻辑，提取思考过程、工具调用或最终答案。
-  session管理
  - 用户 A 开了窗口 1：让 Agent 查天气记待办
  - 用户 A 开了窗口 2：让 Agent 写周报记待办
  - 这两个窗口应该是独立的session，用户A可以随时接着窗口1/2和继续聊，彼此不会影响。
-  context的有效管理
  - 最大轮次限制：
    - 单次用户输入内最多循环调用工具 N 轮（超限返回友好提示）
    - context 压缩的触发阈值（如估算 token 超过预算或消息数超过 M）
  - 用户持续的对话，要能记住之前的状态。
  - 能支持追问
    - 纯对话追问
    - 带着工具的追问
  - 要如何实现？哪些信息要塞入context更合适？
    - 用户输入、工具执行结果、Agent 思考过程等，自行判断。
  - context过长要有基础的压缩，复杂的压缩不用在这里实现。
-  基本异常处理
- 工具调用trace或执行日志
- 构建测试用例，用来测试以上功能
  - 新建tests文件夹，文件采用平铺形式存放
  - 在里面新建README.md，用于说明测试如何执行，测试文件简洁说明，测试的结果简要说明

**角色**

你是一名熟悉agent harness的高级工程师，具备不依赖任何现有agent框架就能写出最小可用 Agent的能力。

**行动**

理解完我的需求后，不要直接开始开发，先在docs/下新建两份文档，分别是PLAN.md和RECORD.md。

- PLAN.md：该文档用于记录你完成本次开发所做的计划，共分三个阶段：
  - 阶段一：核心 Runtime + 工具注册 + 3 个工具
    - 重点审查：禁止 LangGraph/OpenHands等现成agent框架、输出解析健壮性、工具异常返回给 LLM 的处理。
  - 阶段二：Session 隔离 + Context 压缩 + Todo 状态与追问
    - 重点审查：多窗口独立、压缩后保留目标/待办/最近工具结果、最大轮次限制。
  - 阶段三：Trace 日志 + 测试用例 + README/设计说明
    - 重点审查：测试覆盖异常和隔离场景，不硬编码 API Key。
  - 注意事项：
    - 每个阶段都需要写上你的在该阶段的开发计划以及对应的成果清单，完成本阶段后对成果清单进行打勾。
    - 每个阶段开发完成后，检查.gitignore，docs/PLAN.md等文件的更新，保持为最新状态和项目现状保持一致。
    - 所有阶段完成后，检查tests/README.md，.gitignore，README.md，docs/PLAN.md等文件的更新，保持为最新状态和项目现状保持一致。
- RECORD.md：该文档用于记录你在开发过程中遇到的问题（如报错等）和对应的解决方案，同时也分三个阶段，对应PLAN.md的三个开发阶段，每个阶段的开发过程中将遇到的问题和解决方案写到对应位置，如果整个阶段都没有发生任何错误，就简短记录你在该阶段做了什么。
- 每个阶段开发过程中，除了写代码和同步更新RECORD.md，还需要进行git add+git commit -m提交小阶段性的成果。命名规范参考为"性质：成果描述"，如”docs：更新README.md“。

**输出格式要求**

- 仅需要在docs输出PLAN.md和RECORD.md这两份文档，PLAN.md写你的开发计划，RECORD.md写好对应标题和小标题即可，到时候在开发过程中在对应位置进行填充。
- 不要直接开始写代码，等我确认两份文档没问题后等我说开始才开始按照PLAN.md进行开发。

**严格约束**

- 不能依赖任何现有agent框架（langgraph/openhands/openclaw）
- 现在先输出两份文档，不要直接开始开发
- 注意代码规范写好注释，不能没有任何注释也不能一大段注释说一堆。
- 严格按照需求进行开发，不要加多余功能
- 不使用 OpenAI 原生 function calling/tools 参数；工具 Schema 由代码序列化注入 system prompt
- LLM 按约定的输出协议返回，解析器自行实现，需处理解析失败（重试+错误回灌+兜底）。
- 配置：OPENAI_API_KEY / OPENAI_BASE_URL / MODEL 仅从 .env 读取，提供 .env.example；
- 交互入口：命令行 REPL，支持 --session <id> 或 /new /switch /history；会话与 todo 状态持久化到磁盘。
- .gitignore 包含 .env、.venv、sessions、logs、__pycache__；任何代码、日志、trace 不得输出 Key。
- 阶段三产出根目录 README.md，必须含：运行方式、系统设计、memory 的召回时机与放置方式说明；

## 第二轮：确认无误后开始开发

文档无误，开始按计划文档进行开发。

## 第三轮：审查后提出修订

1.现在摘要是按照字符硬截断的，这会导致早期的目标会被丢弃并且会让句子从中间切开。问题位置在context.py中的_merge_summary函数，里面的逻辑是直接裸切字符串，且新摘要总是覆盖旧摘要的开头。建议改成:

- 摘要改为分段结构，包含用户目标、关键结论、已完成三段，各有字符上限，总长仍受控；   
- 分类规则：按现有消息 kind 和 _describe_message 的前缀映射（用户输入->用户目标，助手 final->关键结论，工具调用/工具结果->已完成或过程记录），在函数注释里写清楚；
- 用户目标段保留首条目标 + 最近 N 条（N 自行定合理值并在 README 说明），保证首个目标永不被挤掉；
- 合并时先 splitlines() 再按行从最早丢弃，不切半行；_describe_message 里的单项截断也改成在词/句边界截断并加省略号；
- 兼容旧格式 summary（无分段标题的历史 session 文件），读取时归入合适段落或整体保留；
- 补充测试：模拟 200 轮压缩后首条目标仍在、summary 每一行完整、总长不超上限、旧格式能兼容。

2.token预算没有包含system prompt。should_compress 只统计 session.messages导致压缩触发偏晚，建议将system prompt一起算进去

3.README.md和tests/README.md中的运行命令基本都是调用了虚拟环境的python和使用了uv包管理器，需要给使用者更多选择。所以建议新增一份requirements.txt，然后README.md的安装依赖部分同时说明pyproject.toml和requirements.txt的对应安装依赖的命令。在准备依赖前面新增一个小节，说明建立和激活虚拟环境的两条命令，并标注为小节标题为可选。剩下的其他命令开头均用常见的“python 文件名”命令。

以上就是我发现的问题，现在请你到项目代码里进行核实，如确认确实有缺陷就按照我的建议对项目进行完善。收尾要求：

- 不要动上述三项以外的功能
- 修改后确保pytest全通过并更新tests/README.md

- 注意进行git commit以及检查.gitignore，README.md，docs/RECORD.md等文件的更新，在docs/RECORD.md追加本次修订的问题和解决方案