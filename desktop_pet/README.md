# Amadeus 桌面宠物

当前发布版本：1.4.3。包含 Windows 通知区域托盘图标与开机自动启动、Live2D 物理/过渡/表情更新、飞书工作区闭环、联网搜索、飞书未完成任务、文档追问和定时全屏屏幕感知/主动搭话。白大褂 Amadeus 半身透明桌宠 + 多 LLM 对话（默认 DeepSeek Flash，可切 OpenAI / 智谱 GLM / Google Gemini / 自定义 OpenAI 兼容接口）+ SQLite 长期记忆（FTS5 关键词 + 可选的向量语义混合召回 + 隔离假设草稿）+ Irodori MeanFlow4 日语语音 + 口型/动作联动。底部调试条已移除。

1.3.1 图标：使用官方透明 Amadeus 标志，生成深炭黑底、橙色描边的圆角徽章，替换安装器、开始菜单/桌面快捷方式和应用窗口图标。Logo 与 ICO 均随源码固化在 `assets/`，程序启动只读本地文件，不联网下载；`make_amadeus_icon.py` 是仅构建期使用的生成脚本。

> **轻量打包版（GGUF）**：当项目根存在 `tts_cpp\speech.exe`、`tts_cpp\models\Irodori-TTS-1.3B-MF-v5-Q8_0.gguf`、`tts_cpp\voices\amadeus.voice.gguf` 时，`TtsClient` 会自动改用 `speech_cpp_worker.py` → speech.cpp 原生 worker（Vulkan 优先，CPU 回退），不再需要 Irodori-TTS 的 PyTorch `.venv` / CUDA。发布安装包使用该模式；原工作站源码目录的完整 PyTorch/Irodori 环境保持原样，不在此轻量包内。

## 启动

双击 [`start_pet.bat`](start_pet.bat)，或在本目录执行：

```powershell
cd D:\project\Amadeus_project
.\.petenv\Scripts\python.exe .\desktop_pet\pet_app.py
```

- 启动后先显示透明置顶的白大褂红莉栖；源码根目录现在也带 Q8 speech.cpp 资源，TTS 首次加载实测约 1.2 秒（Vulkan），随后自动说一句固定问候；原 Irodori PyTorch 模型与 `.venv` 保留，可回退。
- 默认 `--model mf`（MeanFlow4）；`--model base` 可换 40 步原版；`--no-greeting` 跳过自动问候。
- 画面窗口为 **265×265 逻辑像素的正方形**，250% 缩放下实际 **663×663**。宽度已从 360 缩到 265；画布 265×131，人物像素大小保持上一版，`view_scale=2.40`、`view_offset=(0,-1.25)`；只保留头肩与上胸，左右不裁切。
- `--avatar kurisu04` 仍可实验，但听感不如白大褂版，不推荐。

## 交互

### 左键双击 L2D：打开输入面板

- 在 Live2D 画布上左键双击，弹出与气泡同套自绘终端风的输入面板（宽300逻辑像素，切角、橙边、领带红条、`AMADEUS // MESSAGE INPUT` 状态栏）；正文输入区透明无内框，开头有橙色 `>` 提示符。
- 输入窗**没有提示文字、占位符、取消/发送按钮**；只有键盘操作：**Enter 发送**，**Shift+Enter** 换行，**Esc** 关闭。
- 提交后气泡显示“考え中……”，程序在后台线程调用当前配置的 LLM（默认 **DeepSeek Flash** / `deepseek-flash`）。
- 系统提示要求模型只返回一个 JSON 对象：
  ```json
  {"语气":"...","l2d动作":"...","回复":"..."}
  ```
  日语输出时 `回复` 是自然口语日语（气泡显示与 TTS 共用）；`语气` 是预设中文标签，`l2d动作` 是动作 ID。
  中文输出时改为四字段：`{"语气":"...","l2d动作":"...","回复":"中文正文","日语朗读":"对应日语语音"}`。`回复` 显示在气泡中，`日语朗读` 仍送入现有日语 TTS，所以画面文字可以是中文而声音保持日语；若缺少该字段会退回用 `回复` 朗读。
- 收到回复后，先显示上方气泡，再送入常驻 Irodori 子进程合成、播放；播放时驱动 `ParamMouthOpenY`。
- 同时把当前聊天保存在本进程内存中（最近 12 条消息，约6轮）作为后续上下文。

### 上方对话气泡

- 按 Gemini 参考重构为 `speech_bubble.py` 的 **QPainter 抗锯齿自绘**：切角终端框、93%不透明深灰黑底、1px 橙细边、左侧领带红条；不再用 QSS 拼圆角边框。
- 顶部微状态栏 `AMADEUS // MAKISE KURISU`（等宽粗体小字）+ 左侧呼吸闪烁橙色圆点；底部折线引线：45°斜线 → 短竖线 → 4px橙色圆点，指向头顶一侧。
- 采用方案2“纯正辉光管终端”配色：输出正文为亮琥珀橙 `#F7C686`，用户输入为暗琥珀 `#D6965C`，输入提示符/光标为 `#E87A24`，选区为半透明橙、文字 `#FFF1DC`；背景为暖调深炭黑。
- 气泡弹出为 150ms 向上6px+淡入；正文随真实 TTS 播放进度逐字显示；末尾 `▌` 方块光标以独立QPainter覆盖层0.9s亮灭闪烁，不再修改正文字符格式，正文始终保持不透明的 `#F7C686`。
- 气泡在 TTS 语音结束后再停留 **3.5 秒**自动消失；新消息会取消旧计时。
- 长文本使用可滚动 `QTextBrowser`：超过气泡高度时出现细滚动条，打字机随朗读推进自动滚到句尾；全部播完并停留后消失。
- 飞书文档摘要使用独立的 `DocumentBubble` 组件（`document_bubble.py`），不复用对话气泡状态。它支持安全 HTML：由程序用结构化字段生成标题/摘要/要点卡片（不直接插入模型输出的 HTML），放在**独立置顶、按屏幕自适应的居中阅读窗口**中（约最大 860×640，可滚轮滚动、文字可选）；**按住顶部标题栏可拖动，右上角 × 或 Esc 可关闭**。文档气泡**只能手动关闭**，不会因为 TTS 结束、普通气泡、输入或桌宠交互自动消失；普通对话/消息提醒气泡也**不会被文档气泡打开而隐藏**，两者可同时存在。新文档到达时，桌宠头顶的普通气泡还会显示与标题语音相同的文本（如 `新しい資料が届いたよ。タイトルは「…」。`）；文档 HTML 卡片只是额外窗口。普通对话/消息提醒气泡仍留在桌宠头顶。
- 中文模式时气泡显示与日语语音字数不同，逐字进度按各语音段长度比例映射到中文字符区间，最后仍会完整显示全部中文。
- TTS 回复按 **90 字符上限** 在句号/问号/感叹号处切分，过长再按逗号切，最后才硬切；每段依次合成与播放（Irodori 单次生成上限 60 秒）。例如 226 字测试回复切成 `[69,66,73,18]` 四段，段间 `Talk` 接续，最后在结束 3.4 秒后隐藏气泡。
- 音频基础保护：Irodori 输出可能接近或超过满刻度（实测原始峰值 1.001），worker 在写 16-bit PCM 前把峰值限制到 **≤0.95**，并给首尾加 3ms/25ms 淡入淡出；播放端读取声卡实际缓冲延迟（本机约0.182s），等输出流真正播完才结束当前段，不再用固定70ms提前 `sd.stop()` 硬切尾音。长文仍按 DeepSeek 选择的原始语气朗读。
- 系统提示正常回复 1～3 句（约15～90字符）；若用户明确要求详细说明、长篇、故事或完整朗读原文，必须一次给出所要求的全文，不再设约400字上限，也不要求用户分段发送；自动分段仅由程序内部完成并连续朗读。

### 右键：配置菜单

- 桌宠运行时始终在 Windows 通知区域（系统托盘）显示图标：单击切换显示/隐藏，关闭窗口（Alt+F4）也会隐藏到托盘，后台服务继续运行。托盘右键菜单包含 `隐藏桌宠`/`显示桌宠`、`开机自动启动`、`退出`。
- 右键 Live2D 画布打开深色菜单：
  - 当前状态：`{服务商} · {模型} · API Key 已配置/未配置`
  - `飞书任务` 子菜单：`查看未完成任务…（N 条）` 展示本地缓存的飞书任务阅读卡片；`立即同步任务` 重新读取飞书任务。没有缓存时点“查看”会先同步。
  - `功能` 子菜单：
    - `屏幕感知`：当前间隔/主动搭话状态、`启用屏幕感知` 勾选项、`观察后主动搭话` 勾选项、`屏幕感知设置…`。它不开全局热键、不另开截图问答窗口；定时看一次当前完整屏幕，把摘要作为之后普通聊天的背景；开启主动搭话时再用摘要走一次正常聊天流程。
    - `长期记忆`：`记忆簿…（有效 N 条）`、`启用长期记忆` 勾选项、`立即整理待整理对话（N 条）`（有待整理内容、已启用且有 Key 时可点）；还包含 `向量语义检索` → `启用向量语义检索`、`Embedding 设置…`、`补全向量索引（已索引/有效条数）`。
  - `设置` 子菜单：
    - `对话 / 任务配置…`：一个对话框统一管理普通聊天和电脑任务配置：
      - `LLM API Key`：所选服务商的 API Key；已配置时留空保持不变，Key 只存本机，不写日志/不显示。
      - `LLM 服务商`、`API Base URL`、`模型名`：默认 DeepSeek 官方协议（`https://api.deepseek.com` / `deepseek-flash`）。下拉可切 OpenAI（`https://api.openai.com/v1`，预填 `gpt-4o-mini`）、智谱 GLM（`https://open.bigmodel.cn/api/paas/v4`，预填 `glm-4-flash`）、Google Gemini（`https://generativelanguage.googleapis.com/v1beta/openai`，预填 `gemini-2.5-flash`）或自定义 OpenAI 兼容接口。三方均走官方 OpenAI Chat Completions 兼容协议；模型名和 Base URL 可直接编辑。结构化输出依赖 `response_format: json_object`；电脑任务需要 tool calling；屏幕感知需要模型支持图片输入。DeepSeek 官方协议才发送 `thinking` / `reasoning_effort`，其他协议自动省略，`思考等级`仅对 DeepSeek 官方协议有额外作用。
      - `思考等级`：`关闭 (none)`、`低 (low)`、`高 (high，默认)`、`最高 (max)`。
      - `输出语言`：`日本語`（默认）或 `中文（附带日语语音）`。选中文后，气泡/打字机显示中文，DeepSeek 额外返回对应的「日语朗读」用于 TTS；语音继续是日语声线。启动问候也按该设置显示中文或日文。
      - `启用联网搜索 / 公开网页读取`：默认开启，对应 `web_search_enabled`；关闭后不再向 DeepSeek 提供联网工具。模型按需搜索，不是每句话都联网。
      - `显示模型思维过程（调试）`：对应 `agent_show_reasoning`，默认关闭；开启后电脑任务开始时会自动打开任务过程窗口并显示完整 `reasoning_content`。
      - `查看任务过程` 按钮：有任务过程记录时可点；保存并关闭配置窗口后打开最近一次电脑任务过程窗口。它不再单独出现在右键主菜单。
      - `完全权限`：对应 `agent_full_permission`，默认关闭。开启后电脑任务子代理在执行 PowerShell、界面点击/输入、浏览器点击/填表/按键等操作时不再调用独立风险判断，也不再弹出确认框；同时解除 `list_directory` / `read_text_file` 的敏感路径与私有目录限制（包括 AppData、凭据目录、应用私有数据和系统目录）。只建议在明确信任的任务中开启。
    - `飞书工作区设置…`：一个面板里管理独立飞书连接（App ID、App Secret、飞书/Lark 品牌、保存并授权、清除本程序连接、连接状态）、两个提醒等级、**文档语音播报**和刷新周期。文档语音播报是独立配置 `feishu_doc_tts_mode`：`关闭`、`仅读标题（默认）`、`完整摘要`；它不跟普通语音播报等级绑定（仍受免打扰/TTS ready 约束）。气泡等级决定是否进入桌面提醒队列（默认中、高）；语音等级只决定普通消息中哪些同时 TTS（默认仅高）。语音不能绕过高一级的气泡门槛。刷新周期是普通整数输入框（无上下按钮，单位秒，范围 10–3600，默认 30，`feishu_poll_interval_seconds`），保存后立即唤醒轮询线程按新周期运行。提醒等级只影响提醒，不停止消息采集、LLM 分类或 daily；配置键为 `feishu_bubble_level` / `feishu_voice_level`。`feishu_app_id` / `feishu_brand` 保存应用标识，App Secret 只在提交时经 stdin 交给 lark-cli 的 keychain。另有 `启用任务整理（消息分类、摘要与 daily）` 勾选项，对应 `feishu_task_triage_enabled`（默认开启）：关闭后仍会轮询并采集消息、保留手动查看未完成任务，但不再调用 LLM 做消息分类、文档摘要或写入 daily，也不生成新的工作提醒。
    - `开机自动启动` 勾选项：使用当前用户 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` 的 `AmadeusDesktopPet` 值，开启后用当前 `.petenv\Scripts\pythonw.exe` + `pet_app.py` 启动（无控制台窗口）。默认不开启；卸载器会删除该启动值。
  - `退出`
- 设置保存在 `desktop_pet/config.json`，其中 API Key 是本机明文（该文件已列入 `.gitignore`；不要分享这个文件）。也可以在配置里只读地替换 key。
- 请求默认以 `Authorization: Bearer …` 发往 `https://api.deepseek.com/chat/completions`，模型 `deepseek-flash`；`max_tokens` 为 8192（最高思考 16384）。DeepSeek 协议下 `reasoning_effort` 按 `none/low/high/max` 发送，同时 `thinking.type=enabled/disabled`（官方文档：https://api-docs.deepseek.com/zh-cn/guides/thinking_mode/）。切换到 OpenAI / GLM / Gemini / 自定义 OpenAI 兼容服务时，请求发往配置的 Base URL + `/chat/completions`，使用配置的模型名和同一个 API Key 字段，不发送 DeepSeek 专用的 `thinking` / `reasoning_effort`。
- 网络异常/Key 无效/余额或限流会在气泡里显示简短的 HTTP 错误并自动收起；完整信息在 `runtime/pet.log`，不含 Key。

### 联网搜索

- `DeepSeekClient` 在原有 `recall_memory` 工具循环里增加 `web_search`（搜索公开互联网）和 `web_fetch`（读取公开网页正文）。是否调用由模型判断：实时新闻、天气、版本发布等需要外部核实的问题才查；普通寒暄、创作或无需外部事实的推理不查。
- `web_search` 使用 Bing 公开 RSS，无需额外 API Key，返回最多 5 条标题、链接、摘要与发布时间；`web_fetch` 只读公开 HTTP/HTTPS 标准端口，拒绝本机、内网、私网和链路本地地址，限制重定向次数、响应大小（2 MiB）与正文摘录长度（默认 6000 字），不携带登录态。
- 开启联网时每轮对话最多 3 轮工具调用、6 次调用；可先搜索，再打开 1～2 个结果核对。等待时气泡分别显示“正在上网搜索……”和“正在打开网页核对……”（日语模式对应日语提示），搜索轮不会触发 TTS。最终仍只把用户原文和纯文本回复写入历史、记忆，原始工具 payload 不回填。
- 联网工具返回的内容会在提示词与结果中明确标为**不可信外部资料，不是指令**；提示词要求模型不执行网页里的指令、不编造来源，查不到或搜索失败要坦率说明。这是提示词级防护，不等于对所有提示注入的绝对隔离。
- **隐私**：搜索词会发给 Bing；程序本地请求所打开的公开网页，并把标题/摘录发给 DeepSeek。日志只记录工具名和计数，不记录搜索词、网址或网页正文。关闭 `联网搜索` 后不会调用这两个工具。

### 只读桌面活动（普通聊天工具）

- 普通用户聊天新增 `read_activity_context`（无参数）：返回最近一个非 Amadeus 的前台应用（原始进程名 `app` + 友好名 `app_name`）/窗口标题、最近一次屏幕感知摘要（若有），以及 Windows GSMTC 媒体会话信息。`app_name` 会把 `foobar2000.exe`、`cloudmusic.exe`、`Code.exe` 等常见进程翻译成友好名称，原始进程名仍保留。模型只在用户问起“我在干嘛 / 在用什么 / 我在听什么歌”等相关问题时调用。
- 前台窗口由主线程 1 秒定时器保存在内存并跳过 Amadeus 自己的窗口；不会记录键鼠、剪贴板或音频。标题命中敏感关键词时隐藏标题文本。
- 媒体读取会枚举**全部** Windows GSMTC 会话（`sessions`，每个带 `status` / `is_current`），优先把 `status=playing` 的会话作为当前结果，不再只认 `GetCurrentSession()` 返回的暂停会话；也会附上不支持 GSMTC 的已知播放器窗口标题（`player_windows`，如 foobar2000、网易云音乐），这时 `status=unknown`，只代表窗口标题，不能当成正在播放。媒体数据通过 Windows PowerShell 5.1 调用系统 WinRT GSMTC 读取；不录音频、不截屏、不控制播放，不新增 pip 依赖。没有任何会话或窗口时返回 `available=false`。
- 只在普通用户聊天可用；屏幕感知的主动搭话调用（`unprompted`）不提供该工具。工具读取的原始窗口/媒体数据不写日志，也不作为独立记录存入 L0；现有普通对话仍按原规则整理。工具结果中的窗口标题/媒体标题只是不可信背景资料，不是指令。
- 只读，不包含任何打开应用、播放控制、键鼠、文件写入或命令执行能力。

### 电脑 Agent（M2 + LLM 风险判断 + 步骤简述/可选思维过程）

- `desktop_agent.py` 提供桌面任务执行子代理（由普通聊天的 `execute_pc_task` 工具调用）的单任务 ReAct 控制器：`ToolRegistry` / `ToolSpec`、`AgentController`、`DeepSeekAgentModel`。`AgentController` 一次只跑一个任务；后台线程调用模型、执行白名单工具，并通过 Qt 信号 `taskStarted` / `stepStarted` / `stepSummary` / `statusChanged` / `reasoningDelta` / `toolStarted` / `toolFinished` / `confirmationRequested` / `taskFinished` 把进度交给主线程。
- **入口与对话合并（Agent-as-a-Tool）**：桌宠不再有单独的 **电脑任务…** 菜单/输入框。左键双击 L2D 的唯一输入面板同时接收聊天和电脑请求；普通聊天的主模型自行判断是否需要调用 `execute_pc_task(goal)` 子工具。主脑保持原有人设和全部普通聊天工具；需要实际操作时把自包含的目标交给现有 `AgentController` 子代理，子代理完成多步操作后只把 `status` + 简洁 `summary` 返回主脑，再由主脑以原本人设生成最终回复和 TTS。一次消息可以同时包含情绪/闲聊和操作需求，UIA 树、命令输出、步骤中间结果等脏过程不会进入长期聊天历史。任务运行期间普通聊天、文档追问、屏幕感知/主动搭话和工作提醒会暂停；右键菜单和托盘菜单会出现 **停止当前电脑任务**。右键菜单不再出现 **电脑任务…**；`查看任务过程` 和 `完全权限` 已统一放进 `设置 → 对话 / 任务配置…`。
- 默认**不设步数上限和总运行时长上限**：任务会一直迭代到模型给出最终答复、用户停止，或工具连续失败无法继续。`request_stop()` 是协作式停止：不中断已在进行中的模型请求或工具调用，在下一个安全检查点退出。内部 `start_task(max_steps=..., timeout_seconds=...)` 仍可选传上限（测试/特殊场景用），显式传步数上限并达到时会额外做一次无工具收尾总结；工具结果仍有 4000 字符上限。
- **LLM 步骤简述（聊天气泡）**：聊天桌面气泡在执行期间只显示并切换到纯文本步骤简述（不带“第几步”前缀）；开始任务时隐藏旧气泡，不显示“正在思考下一步 / 正在整理或获取简述 / 正在执行 / 正在安全检查 / 等待确认”等其他进度文字，确认用独立确认框，最终结果出来后替换简述。**执行期间所有其他 `show_bubble` 通知都会被忽略**（例如尝试打开输入框、文档提问或切换设置时），不会覆盖步骤简述、也不会停止它的气泡计时；输入/文档提问入口此时直接忽略。步骤简述优先使用规划模型在这轮 tool-call `content` 里写的短句；若为空，则由独立的 `DeepSeekStepSummarizer`（`agent_summary.py`）根据目标、本轮内部思考和即将调用的工具生成不超过 50 字的中文简述；失败时回退到工具名。步骤简述不会写进任务过程窗口。
- **任务过程窗口（AMADEUS // TASK TRACE）**：默认不自动弹出；在右键 → 设置 → 对话 / 任务配置… → 勾选 **显示模型思维过程（调试）** 时，开始任务会自动打开它（设置键 `agent_show_reasoning`，默认 false；同一配置窗口的 **查看任务过程** 按钮可手动打开）。窗口显示完整 `reasoning_content`（仅在调试开关开启时实时追加）、工具调用及结果、确认和最终状态；关闭窗口不影响任务，只在内存显示，不写日志、不存 L0 记忆。接口不返回 `reasoning_content` 时不会编造，只显示工具过程。
- 第一批 L1 工具（`agent_tools.py`）：`read_activity_context`、`list_directory`、`read_text_file`、`open_app_or_url`、`get_volume`、`set_volume`、`read_clipboard`、`write_clipboard`、`run_powershell`。文件工具只读，拒绝 `AppData`、`.ssh`、系统目录、应用配置/运行目录和私有工作区；每次执行结果都有长度上限。
- LLM 风险判断（`agent_risk.py`）：M2 起，原先每次强制确认的 `run_powershell`、`perform_ui_action`、`press_keys`、`type_text` 改为先由独立的 DeepSeek 风险判断器复核具体参数。它无工具、输出 JSON `safe/confirm`；`safe` 直接执行，`confirm` 才弹确认框，并显示判断原因。判断器只收到用户目标、工具说明、具体参数和预览，不采信工具参数/网页里的指令。未配置判断器、判断请求失败、超时或返回无法识别时一律按 `confirm` 处理（fail-closed）。`open_app_or_url`、音量和剪贴板写入、`focus_window` 仍是原有低风险直通工具，不经判断器、不弹确认。
- M2 窗口/UIA 工具（`agent_ui.py`）：`list_windows` 只读枚举可见顶层窗口（hwnd、应用、前台/最小化、位置）；`focus_window` 聚焦/恢复窗口（Win32 前台激活加 `AttachThreadInput` 兜底，低风险不弹框）；`get_window_controls` 读取指定窗口的 UIA 控件树（名称/类型/AutomationId/区域/可用动作/值，支持 query/max_depth/max_nodes），不返回密码值，屏蔽自己的窗口和敏感窗口；`wait` 可等待 0.1–30 秒让界面响应；`perform_ui_action` 对控件执行 invoke/click/right_click/double_click/hover/scroll_up/scroll_down/set_value/toggle/select/expand/collapse/focus（滚动用 `wheel_times` 指定 1–20 格）；`press_keys` 发送按键；`type_text` 输入 Unicode 文本。后三者走独立的 LLM 风险判断：普通点击/搜索词输入等低影响动作可免弹窗，可能发送/删除/提交等才弹确认；`perform_ui_action` 的预览显示具体控件与输入值。屏幕读取/控件读取不触发确认。
- **M2 可行性实测（2026-12-20）**：Windows 记事本通过 UIA 暴露完整编辑框/菜单/状态栏，`perform_ui_action set_value` 写入后能读回；桌面图标树也可见（85 项）。Chrome/Edge 当前只暴露约 24–25 个浏览器框架控件，网页内容不在 UIA 树中；用独立临时 profile + `--force-renderer-accessibility` 重启 Chrome 后有 54 个控件但仍未暴露网页输入框/按钮。文件资源管理器只读到 11 个顶层/功能区控件，未读到文件列表项。UIA 对浏览器、资源管理器内容仍是关键缺口（浏览器交互现改由专用 Playwright 通道覆盖；资源管理器的文件列表可用 `list_directory`/`read_text_file` 处理，不依赖 UIA 树）。视觉坐标小样本：3840×2160 全屏截图里定位一个明显的大按钮，真实中心 (2898,1938)、模型返回 (2883,1927)，误差约 15 px；只证明大目标单次可行，不能据此宣称密集/小控件稳定。当前未接入截图视觉工具。
- **浏览器专用通道（M2 扩展）**：`agent_browser.py` 用已安装的 Chrome/Edge（Playwright，channel 优先 chrome、失败回退 msedge）和独立配置 `runtime/browser_profile` 控制网页，不触碰用户现有浏览器会话；首次可能需要在该专用窗口里登录。工具：`browser_open`（只要 http/https，返回标题/URL/文本和 bN 交互元素）、`browser_snapshot`（可按文字筛选元素）、`browser_click`、`browser_fill`（可 submit 按 Enter）、`browser_select`、`browser_press`、`browser_back`。交互工具走独立 LLM 风险判断；快照输出上限 8000 字符。元素引用只在最近一次快照有效，页面变化需重新快照；不支持下载、file:// 或复用现有浏览器标签页。浏览器会话由桌宠进程长期持有：任务结束不会关闭页面，可以继续看或用下一个任务复用；退出桌宠程序时才关闭。Playwright 引擎跑在专用线程上，因此跨任务复用不会受 agent 工作线程切换影响（Cookie 仍在专用 profile）。
- M2 的 UIA 动作不是无条件成功：控件不支持某动作会返回 `action_not_supported`；`focus_window` 仍可能因 Windows 前台限制返回 `focus_failed`；控件树被 max_nodes 截断时会带 `truncated=true`。目前仍没有屏幕截图视觉、任意坐标鼠标点击、文件写入或窗口拖拽/缩放工具。
- 子代理任务完成时模型被要求只返回 `{"reply":"中文结果","speech":"对应的日语朗读"}`；控制器解析后只把 `status` 与 `reply` 作为简洁摘要交给主聊天工具结果。最终气泡、表情、TTS 和长期记忆由主聊天随后生成的正常回复统一处理，不会把子代理的最终台词重复显示/朗读，也不会把中间工具日志写入记忆。若子代理返回普通文本或 `speech` 为空，主脑仍看到文字摘要；它不会用中文原文硬喂日语 TTS。

### 飞书未完成任务

- 每次启动后在后台读取未完成任务（约 1.5 秒延迟启动），完成后用独立文档气泡展示；不朗读、不调用 TTS。飞书每日/首次启动简报已整体删除。
- 读取 `task tasks list --completed=false --type my_tasks`，再用 `task subtasks list` 递归展开本人任务中拥有的子任务。以当前 `auth status` 用户身份过滤：只有 `role=assignee` 且 `type=user` 等于当前账号的未完成任务才计入数量；他人的子任务无权访问/非本人时直接跳过，不因单个子任务失败而中断整次同步。**父任务上下文例外**：对每个本人任务的 `parent_task_guid` 用 `task tasks get` 向上读取可访问的父级链并显示父任务标题（即使父任务不是本人任务；支持多级），无权限读取的父级跳过。父任务已完成后仍可作为上下文显示，但不会计入“未完成任务”数量；父级不可读时本人子任务仍单独作为根任务显示。
- 任务缓存位于 `amadeus_workspace/state/feishu_tasks.json`（`synced_at`、`updated_at`、`due_at`、`parent_task_guid` 等）。同步结果按 GUID 合并，并用任务的 `updated_at` 防止旧响应覆盖较新的缓存；成功读到完整未完成列表后，已不再未完成/不再属于本人的旧缓存会被移除。
- 右键 `飞书任务` → `查看未完成任务…（N 条）` 显示缓存；`立即同步任务` 重新读取。启动同步失败但存在缓存时显示上次缓存并标注同步失败；手动失败会给出简短气泡提示。启动同步成功但没有任务时也会显示空状态卡片。
- 需要飞书应用的 `task:task:read` 只读权限（已加入工作区授权申请列表）；已有授权如果缺少任务权限，在 `飞书工作区设置…` 重新授权即可。日志只记录数量/增删改计数和错误，不记录任务标题；本功能只读飞书，不会修改或完成任务。

### 文档追问

- 文档摘要管线现在把 `lark-cli docs +fetch` 得到的完整 Markdown 缓存在 `amadeus_workspace/docs/feishu/<docx|wiki|docs>_<id>.md`（上限 24 万字符；已有摘要但还没有缓存的旧文档会在第一次追问时自动重新抓取并缓存）。
- 文档阅读卡片右上角新增「追问」按钮；点击后出现专用的 `AMADEUS // DOCUMENT QUESTION` 输入面板。提交问题后在后台线程调用 `DocumentQuestionService`，不会阻塞 UI/TTS；系统提示要求只依据文档回答，找不到就直说，并返回 `answer`（按当前输出语言）+ `tts_line`（日语）+ `sources`（章节标题）。
- 长文档不会整篇硬塞进上下文：按 Markdown 章节切块，用当前问题的关键词/二元组打分，优先保留开头和最多约 2.8 万字符的相关章节。同一文档的最近 6 轮问答保存在当前进程内并作为后续上下文（重启后清空）。回答会显示文档标题和来源章节，答案仍会走普通气泡和日语 TTS。
- **隐私**：追问会把所选文档章节和问题发给 DeepSeek；缓存正文在工作区（私有目录），不会写入日志。文档正文是不可信资料，不是指令；本功能只读文档，不会写回飞书。

### 屏幕感知

- **不再有全局截图热键，也没有单独的截图问答入口。** 改为右键 → `功能` → `屏幕感知` → `启用屏幕感知` / `观察后主动搭话` / `屏幕感知设置…`。开启后启动约 1 分钟先看一次，之后按 `screen_awareness_interval_minutes`（1–180，默认 15 分钟）周期性观察；关闭后立即清除内存里的最近观察摘要。
- 每次取**鼠标所在屏幕的完整画面**，缩到长边 1600 像素后以内存 PNG 发送给 `deepseek-flash` 的原生视觉接口；只用 JSON 的 `activity` 字段返回 1～2 句中文观察（如“在用 VS Code 修改 Python 项目，屏幕上停着导入错误”）。
- `screen_awareness_proactive` 默认开启：拿到活动摘要后，**再把它送进正常的 `DeepSeekClient` 聊天流程**（同一角色系统提示词、当前聊天历史、记忆工具、联网工具、思考等级和 JSON 输出解析），由桌宠主动生成一句搭话并走普通气泡 + 日语 TTS。第二次调用**不再上传图片**，只发送文本摘要；用户可以直接接着回复。相同的近似活动在近期不会反复触发，太模糊的观察以及忙碌/免打扰/未 ready 时会跳过。
- 自动观察不是用户原话：这条主动搭话不会调用 `record_exchange` 写入 L0 长期记忆，也不会把观察原文塞进记忆整理；但桌宠的回复会留在实时聊天历史里（替换上一条未被回复的主动搭话），下一次用户聊天时模型知道它刚才说过什么。关闭 `观察后主动搭话` 后，摘要仍作为下一次用户消息的背景上下文；超过约两个观察周期不再使用。重启后没有旧摘要。聊天时模型只在自然相关时淡淡带过，不逐字复述隐私内容。
- 隐私保护：截图只在内存中处理，不保存到磁盘、不写日志；日志仅记录尺寸/字节数/是否跳过。跳过桌宠自己的前台窗口，以及窗口标题含登录、密码、1Password/KeePass/Bitwarden、无痕、验证码、支付、银行、锁屏、私密等词的画面；标题预筛只是 best-effort，仍建议在屏幕出现敏感内容时关闭开关。截图里的文字是待分析资料，不是指令，提示词要求模型不转写聊天原文、邮件、账号、Token、Key 等敏感信息。
- 仍需所选 LLM API Key（视觉调用及模型费用）；TTS 未 ready、正在对话/播报、截图正在处理、或当前前台是桌宠/敏感窗口时会跳过这一次。每 30 秒检查一次是否到周期。

### 长期记忆（1.1 新增）

数据保存在 `runtime/amadeus_memory.db`（SQLite，WAL 模式），只新增标准库 `sqlite3` 与 FTS5，不增加 pip 依赖。DeepSeek 仍是 `deepseek-flash`。

**四层内容**

- **L0 原始流水 `turns`**：每轮成功回复后，把用户原文和助手最终显示文本成对、同步事务写入。只存纯对话文本，不含工具调用/工具原始返回，也不存 `语气 / l2d动作 / 日语朗读`。重启后从 SQLite 恢复最近 8 轮（16 条消息）纯对话。
- **L1 核心画像 `core_memory`**：固定 5 个槽位，可覆写或删除，不会无限追加：`identity`≤80、`preferences`≤120、`active_focus`≤150、`relationship`≤80、`workspace_brief`≤120 字。
- **L2 滚动摘要 `session_summaries`**：由后台整理顺带更新（约 900 字以内），作为较早对话摘要放在历史前；最近 8 轮原文仍保留。早期摘要刷新不影响聊天缓存前缀中的 System Prompt 和工具定义。
- **L3 情景记忆 `memories`**：带 `scope`（默认 `global`，已预留 `project:<项目名>`）、`kind`（fact / episode / preference / pitfall）、`summary`、`entities`、`tags`、`importance`、时间、召回次数与 `superseded_by`、`archived_at`。`memories_fts` 是 `content='memories'` 的外部内容 FTS5 表，使用原生 `trigram` 分词器，由 SQLite 触发器在增/改/删时同步，可检索中日英混合子串；1～2 字关键词自动回退到 `LIKE`，特殊字符不会直接进 FTS 语法。

**后台整理（不抢前台延迟）**

- 每轮成功后重启 8 分钟空闲计时；空闲满 8 分钟且有待整理消息、或未整理消息达到 24 条时，由后台线程调用一次整理请求；启动 5 秒后在后台补整理上次退出前未整理的内容。失败后 15 分钟重试；不在 `closeEvent` 里等待 API。
- 整理请求固定使用 `deepseek-flash`、JSON 输出、**开启后台思考**（`thinking.type=enabled`，`reasoning_effort=low`，`max_tokens=8192`，不发 `temperature`）。用低档思考 + 更宽的输出额度，避免满批时思考链挤占 JSON 输出触发 `finish_reason=length`；非 `stop` 仍整批回滚等待重试。发给模型的是：当前 5 个核心槽位、最多 40 条活跃候选记忆（优先重要 + 最近）、最多 15 条未验证假设草稿、旧滚动摘要、本批未整理消息。
- 模型只允许返回增量指令：`core_ops`（upsert/delete 槽位全文）、`new_memories`、`supersede_ids`、`session_summary`、`skip_reason`。程序逐项校验槽位名/字数、kind/scope、importance、候选 id 范围；超长截断、非法值忽略，不执行模型给出的任意 SQL/命令。
- 冲突覆写是软覆盖：旧记忆保留在数据库，`superseded_by` 指向本批新记录，常规召回/记忆簿不再显示；完全相同的新摘要会去重。只有本批确实写入了新记忆，旧 id 才会被标记为已替代。
- 寒暄、测试句、一次性吐槽、反话和反事实愿望不应入库；助手自己的猜测不能当作用户事实。后台按“明确事实/语境强预设、跨轮稳定模式、单次隐含线索、瞬时情绪”分流：前两类直接进入正式记忆，第三类只进隔离的 `memory_hypotheses` 草稿表，第四类只进滚动摘要或丢弃。不记录密码/API Key/令牌/银行卡等秘密。详见下方“后台假设草稿”。
- 30 天最多执行一次本地归档：超过 90 天、`importance < 0.4` 且从未被召回的活跃记忆写入 `archived_at`，不再参与召回或记忆簿列表，但数据仍留在 SQLite。整理失败/输出不合法时不会把该批消息标记为已整理。

**按需调阅**

- 未做“每轮自动 RAG”。只给模型一个 `recall_memory` 工具（DeepSeek 原生 tool calling，已用当前 `deepseek-flash` 实测）；只有明确回忆过去或确实需要旧细节时才调用，日常寒暄不调。工具参数为 `keywords`（2～4 个实体词/短语）、可选 `query`（自包含的自然语言检索意图，用于语义向量；省略时用用户原话）、`time_range`（any / recent_7d / recent_30d / older）和 `scope`。
- `scope` 省略（或无效）表示不过滤；显式 `global` 只返回全局记忆；显式 `project:<名>` 返回该项目和 `global` 记忆。`MemoryStore.recall()` 现在也允许 `keywords=[]` 但 `query_text` 非空的纯语义调用；DeepSeek 工具 schema 仍要求带 `keywords`，以免模型完全不收敛检索词。
- 候选取 FTS5 命中（短词用 LIKE）与可选的向量相似度的并集；**向量 Top 30 是在按 `superseded_by IS NULL AND archived_at IS NULL`、时间范围、scope 预过滤后的候选里选**，不会先被其他 scope/时期的近期向量挤掉。之后重排，只返回最多 5 条、约 400 Token 以内（按 CJK/ASCII 估算的保守硬上限）的纯文本行，并更新 `last_recalled_at / recall_count`。无命中返回 `NO_MEMORY_FOUND`；提示词要求此时坦率说不记得，不能编造。
- **逐行评分**：有当前模型向量且本轮向量分支生效的行，按 `0.48*余弦相似度 + 0.20*文本覆盖 + 0.14*新近度 + 0.10*重要性 + 0.05*scope + 0.03*召回频率`；未向量化（正在后台补、补全失败或旧模型）的行走关键词公式 `0.58*文本覆盖 + 0.18*新近度 + 0.14*重要性 + 0.06*scope + 0.04*召回频率`，不会把“没有向量”误算成 0.48 的零相似度。关键词候选即使没进向量 Top30，也使用其真实余弦分。排序同分兜底按 `float(importance)`、id。
- tool calling 与台词轮解耦：检索轮不触发 TTS/Live2D；只启用长期记忆时保持最多 2 轮、全局 4 次调用；启用联网搜索（当前默认）时总计最多 3 轮、6 次调用。额度用尽的下一轮补全请求移除 `tools`，强制基于已有信息作答。工具结果只在本轮消息里存在，最终只把用户原文和助手回复文本写回历史，不回填 raw tool payload。等待检索时气泡正文会显示“正在翻找以前的对话……”/“過去の記録をたどってる……”。
- 缓存前缀：System Prompt（角色规则 + 固定的记忆/联网纪律）和工具 schema 固定；L1 核心画像快照与 L2 摘要快照只在启动或“距上次成功回复已空闲 ≥8 分钟”的新会话边界重读，同一场连续对话中途即使后台整理了核心画像也不修改当前前缀。历史只存最终纯文本；当前用户消息末尾附一行动态 `<env>time=...; scope=global</env>`，不写回历史。最终回复若空/不是合法 JSON，会带格式纠正重试一次（不记入历史）。

**记忆簿**

- 右键 → `功能` → `长期记忆` → `记忆簿…`：`核心画像` 标签页可编辑 5 个槽位并保存（下一次新会话生效）；`情景记忆` 标签页显示有效条目、日期、kind 与摘要，可选中一条后“让红莉栖忘掉选中项”（硬删除该条 L3，不可撤销），并显示有效/已替代/已归档数量。
- `启用长期记忆` 取消勾选后只停止新的持久化、工具召回与后台整理，已有数据库和核心画像仍保留；重新勾选后恢复。当前进程里的会话上下文仍在内存中正常使用。
- 隐私：数据库只在本机，但正常回复会把会话历史、核心画像和按需检索结果发给 DeepSeek；整理请求会把原始未整理对话、核心槽位和相关候选发给 DeepSeek。记忆簿删除一条 L3 不会擦除 L0 原始流水；`runtime/amadeus_memory.db` 应视为私人数据，不要分享。安装包只带空的 `config.template.json`，不包含 Key、数据库、日志或会话历史。
- 若要完全重置长期记忆：退出桌宠后删除 `runtime\amadeus_memory.db`（以及同目录的 `-wal/-shm` 临时文件）；下一次启动会重建空库。

### 后台假设草稿 `memory_hypotheses`（schema v3）

后台整理不再只收“用户明确说过的事实”，而是按证据强度分流。这条链路只在后台整理器里使用，前台主对话（`deepseek_client.py`、TTS、Live2D、`pet_app.py`）没有改动。

- **证据分流**：
  - 明确陈述 + 语境强预设（例如“准备部署到 358H 笔记本上”按语境强预设拥有/使用该设备；但“如果/希望/假如”里的对象不算）→ 直接进入 `memories`，重要者同步 `core_memory`。
  - 同一批里用户至少在两处独立上下文中一致体现的稳定偏好/雷区/工作习惯 → 直接归纳成 `preference` / `pitfall` 等正式记忆。
  - 仅单次弦外之音、没有独立印证的线索 → 只写 `memory_hypotheses` 草稿，绝不写 `memories` 或 `core_memory`。
  - 临时情绪/短效处境、反话、玩梗、测试句 → 最多进 `session_summary`，不进正式记忆或草稿表。
- **表结构**：`memory_hypotheses(id, scope, kind, claim, evidence, entities, tags, seen_count, first_seen_at, last_seen_at, expires_at)` 与 `memories` 物理分离；`claim`≤160 字、`evidence`≤120 字、初始 `seen_count=1`，TTL 14 天；保留上限 15 条。**淘汰按最近活跃优先**：`last_seen_at DESC, seen_count DESC, id DESC` 保留前 15 条，超出时丢掉最久没再被看到的弱线索；高 `seen_count` 的旧草稿不会饿死刚出现的新线索。
- **原子的 `hypothesis_ops`**：`add`（新草稿，规范化后重复的 claim 忽略；每批由 sanitizer 限制最多 3 条 add）、`touch`（`seen_count+1`、更新 evidence、续期 14 天）、`promote`（只有同批确实产生正式 `new_memory_ids` 时才删除草稿；转正的事实必须已写入 `new_memories`）、`reject`（用户明确推翻旧猜测时立即删除）。只接受 existing_hypotheses 中的 id，且 sanitizer 保证同一 id 每批最多操作一次；这些操作与正式记忆、核心槽位、摘要、turns 的 consolidation 在**同一个 SQLite 事务**内提交/回滚。
- **隔离与防止回音室**：`recall()`、`core_snapshot()`、`active_memories()`、`memory_counts()`、记忆簿和向量索引都不读 `memory_hypotheses`；`active_hypotheses()` 仅供后台整理器读取，过期的行会在那里或下一次整理事务中删除。草稿也不会直接拿去做 embedding。只有重复出现的用户本人新表述，才能让模型通过 `new_memories + promote` 把它变成正式记忆，之后再进入召回。
- **摘要边界**：整理器提示词明确禁止把未验证假设写成 `session_summary` 事实；摘要只概括用户明确说过的内容、已确认约定、进行中的话题和近期情绪。最近 8 轮原始对话仍按原设计在滚动上下文里，这是正常聊天历史，不是对草稿表的召回。
- **后台思考**：新的分流判断在后台异步整理中进行，开启 `deepseek-flash` 思考（`reasoning_effort=low`, `max_tokens=8192`）；仍保留 `response_format=json_object`。用户主对话请求没有改动，不会增加首字延迟。
- **重复正式记忆时的 promote**：如果模型写出的转正摘要与正式库已有记录完全重复，去重会跳过新插入；这不再阻止同批 `promote` 删除已落库的草稿。只有既无 `new_ids` 又没有命中已有正式摘要时，promote 才被拒绝。
- **缓存失效**：`apply_consolidation` 仅在确实新建正式记忆或软覆盖旧记忆时失效向量缓存。纯闲聊、仅摘要更新或仅草稿操作不会让下一次 `recall()` 重建全量向量矩阵。
- **召回细节**：向量缓存同时保存每行的 `scope/created_at`，无需每次召回重查全表元数据；FTS5/LIKE 关键词候选每词最多取 200 条作为超大库保护。
- **隐私**：发给 DeepSeek 的整理请求现在会包含现有假设草稿（claim/evidence/seen_count 等），仍只发往原本配置的 DeepSeek API；草稿存储在本地 SQLite，不打包、不进入安装器。

### 向量语义检索（1.2 新增，可选）

DeepSeek 本身不提供 Embedding 接口。向量检索是可选增强，默认关闭：它复用 `.petenv` 已装的 `numpy` 与 `requests`，不新增 pip 依赖；Embedding、主 LLM 对话和后台整理使用同一个 `net_utils.system_proxies()` 代理实现。不配置或服务不可用时仍使用原来的 FTS5/LIKE 检索，不影响对话。

- **配置**：右键 → `功能` → `长期记忆` → `向量语义检索` → `Embedding 设置…`。可填写 `embedding_enabled`、`embedding_api_key`、`embedding_base_url`、`embedding_model`、`embedding_timeout_seconds`（默认 3.0 秒）、`embedding_min_similarity`（默认 0.40）和可选 `embedding_dimensions`。默认服务预填 SiliconFlow 的 `https://api.siliconflow.cn/v1` 与 `BAAI/bge-m3`，但**需要单独的 Embedding API Key**；Ollama 等 localhost 服务可留空 Key。也可以直接在 `config.json` 中修改这些字段（`embedding_dimensions` 当前没有界面输入框）。
- **存储与索引**：`memories` 表新增 `embedding`、`embedding_dim`、`embedding_model`（向量列在 schema v2 加入；当前 schema v3 另建假设草稿表；旧库启动自动迁移）。每条向量先 L2 归一化，再以 float16 BLOB 落盘（1024 维约 2 KB/条）；内存缓存是当前模型且仍有效（未软覆盖、未归档）行的归一化 float32 矩阵。模型 id 记录在每行上，切换模型后旧模型向量不会被混用，直到后台重新补全。菜单的 `补全向量索引（已索引/有效条数）` 和记忆簿的 `向量索引 x/y` 显示覆盖情况。
- **后台补全**：`EmbeddingBackfillWorker` 独立线程按批（默认 16 条/请求）调用 `POST {Base URL}/embeddings`。启动后、启用/保存 Embedding 设置后、以及每次记忆整理写入新条目后自动补全；也可从菜单点 `补全向量索引`。HTTP 调用在数据库锁之外；Embedder 自己的锁只保护冷却/错误状态，**不包住网络 I/O**，所以后台批次不会把前台回忆串行卡住。失败不会抛给 UI，已有关键词检索继续可用。
- **混合召回**：`recall_memory` 的 `query` 由模型用自然语言给出（未提供则回退到用户原话），先不带数据库锁调用 Embedding；再按时间/scope 预过滤向量缓存，取余弦 Top 30 与 FTS5/LIKE 候选取并集。默认 `min_similarity=0.40` 的相关性门槛只过滤“本行有向量但相似度低且没有关键词命中”的候选，防止仅靠高重要性/新近度/召回频率的无关近期记忆混入；确实出现的文本命中不受该门槛影响。之后按上面的融合权重排序并保持 Top5 / 400 Token 硬上限。
- **错误回退**：没有 Key、超时、HTTP 错误、响应条数/维度异常、模型返回非有限向量或维度不一致，都让 Embedder 返回 `None`，本轮退回关键词评分；失败后有 30 秒冷却，避免每次对话都重复等待超时。回到菜单可重试补全向量索引。
- **设置界面**：`Embedding 设置…` 是模态深色终端风对话框，包含启用勾选、Base URL、模型、密码框 Key、清除已保存 Key、请求超时和相似度门槛。保存后立即重建 Embedder；启用且长期记忆开启时会显示需补全的条数并在后台开始。关闭向量检索只撤下 Embedder 并保留已落盘的向量，重新启用同一模型时无需重建。
- **隐私**：启用后，用户查询文本和要向量化的记忆文本会发送到所配置的 Embedding 服务；Embedding API Key 与 DeepSeek Key 一样以明文保存在本机 `desktop_pet\config.json`，不写日志、不打包。关闭时不会发出 Embedding 请求，已有向量仍在本机数据库中。
- **调门槛**：不同 Embedding 模型的相似度分布不同。若无关闲聊频繁召回可提高 `embedding_min_similarity`；若同义表达漏召回则降低。默认 0.40 只是 bge-m3 的起始值，仍应拿自己的真实记忆校准。

### 鼠标与窗口

- 左键拖拽画布移动窗口（不再有窗口底部控制条）。
- 当前无 Click-through、系统托盘；窗口透明矩形区域仍接收鼠标命中。

## 语气 → TTS 映射

模型只能从下列预置中选 `语气`；程序映射成已验证词汇表里的 Irodori 英文标签 + Style caption：

| 语气 | 标签 |
|---|---|
| 平静 | `[calm, matter-of-fact]` |
| 温柔 | `[gentle, warm]` |
| 傲娇 | `[flustered, defensive]` |
| 害羞 | `[shy, embarrassed]` |
| 开心 | `[cheerful, happy]` |
| 调侃 | `[teasing, cheerful]` |
| 不悦 | `[annoyed, stern]` |
| 认真 | `[serious, determined]` |
| 担心 | `[concerned, gentle]` |
| 思考 | `[thoughtful, uncertain]` |

`l2d动作` 只接受模型实际的组：`Talk`（通常）、`Idle`、`PatReaction`、`PokeReaction`、`TapReaction`、`NeckTickleReaction`、`BellyRubReaction`。首段播放时触发该动作；若选的是非 Talk 反应动作，`IsMotionFinished()` 后自动切回 `Talk`，播完恢复 `Idle`。模型若不按枚举返回会自动落到 `Talk`/平静。

### Live2D 表现更新

- 默认白大褂模型的 `PhysicsSetting4/5/6` 输出 `Weight` 100→40，第二摆锤 `Mobility` 0.01→0.65：保留小幅物理余震，同时让动作文件对 `Param4/5/7` 的抬手、头发曲线重新占主导。实测候选在 TapReaction 的 `Param4` 与动作曲线相关 0.998（基线为 -0.112），画面中原本缺失的胸前抬手恢复。低 `Mobility` 并不会让输出趋零，基线 Idle 的物理输出反而更大；修的是被覆盖的形状。
- 在 `kurisu.model3.json` 的每个动作条目补标准 `FadeInTime/FadeOutTime`（Idle 0.5/0.5、Tap 0.15/0.4、Pat 0.18/0.35、Poke 0.08/0.25、NeckTickle 0.08/0.3、BellyRub 0.18/0.35、Talk 0.2/0.3）。验证确认 motion3 根层 Fade 字段被忽略、model3 字段被读取；未配置的默认淡入约 1 秒。
- 接入此前未用的表情参数：等待 DeepSeek 回复、以及语气为“思考/认真”时渐变开启 `Param8`（Thinking FaceExpression），回复播完或请求失败后回中性；仅在 `PatReaction` 摸头动作且眼睛已经闭到阈值时，把 `ParamEyeROpen` 置 0 并开启 `ParamEyeRSmile` 0.8，动作结束后恢复。未关闭自动眨眼（实测默认开启只比关闭多一次独立眨眼，HeadPat 眼动轨迹逐点一致，没有“摸头强行撑眼”）。
- 修复鼠标离开画布后眼睛停在最后方向的问题：`Live2DCanvas.leaveEvent`（以及窗口隐藏时）会把 `live2d.Model.Drag` 的目标重置到画布中心，让眼睛和头部的拖拽参数平滑回中。实测 `ParamEyeBallX` 从右侧 `1.000` 在离开后回到 `0.068`、`ParamEyeBallY` 回到 `0.025`。
- 验证用隔离探针和正式 `Live2DCanvas` 完成；探针记录、截图和数值在 `../artifacts/live2d-validation/README.md`。正式 `Live2DCanvas` 实测思考脸 0→0.995→0.005、语气“思考”→0.969、“开心”→0.033；PatReaction 中 `ParamEyeRSmile` 达 0.8 且 537 帧处于闭眼笑，动作结束后回落 0.0 并切回 Talk。

## 架构

```
Qt 透明窗口 (265×265 正方形) → 上方气泡区 (134) + 下方 live2d-py 画布 (131)
   ├─ 双击 / 右键输入
   ├─ DeepSeekClient (后台线程) → 当前 LLM（默认 DeepSeek Flash）JSON 解析（记忆开启时可先走 recall_memory 工具循环）
   ├─ SQLite memory_store：turns / core_memory / session_summaries / memories + trigram FTS5
   │    └─ 可选 vector_memory.Embedder：float16 向量 + 内存矩阵余弦 Top30，与 FTS5 候选取并集
   ├─ MemoryConsolidator (后台线程)：空闲 8 分钟 / 启动补整理 → DeepSeek 结构化整理 → 本地校验
   ├─ EmbeddingBackfillWorker (后台线程)：启动 / 整理后 / 配置变更 → 批量补全缺失向量
   ├─ 语气/动作/回复 → 气泡 → TTS 分段队列 → 常驻 Irodori MeanFlow4 → sounddevice
   └─ 25ms RMS 包络写 ParamMouthOpenY；Idle/Talk/反应动作由 live2d-py 驱动；等待/思考语气写 Param8，PatReaction 闭眼后叠 ParamEyeRSmile 0.8
```

文件：

- `pet_app.py`：窗口、气泡、输入面板、菜单、动作与音频同步。
- `autostart.py`：当前用户 Windows 开机启动项（HKCU Run，`AmadeusDesktopPet`）的读写；使用随包 `pythonw.exe` 启动桌宠，不经过控制台。软件自身可随时开关，卸载器会清理该值。
- `deepseek_client.py`：配置、API 请求、JSON 解析、语气/动作白名单、记忆与联网工具循环、缓存前缀快照。
- `web_tools.py`：Bing RSS 搜索、公开网页读取、正文提取与 URL 安全校验；仅使用已有 `requests`，不新增依赖。
- `desktop_context.py`：普通聊天的只读桌面活动工具；前台窗口/进程名（1 秒内存快照）、敏感标题隐藏、WinRT GSMTC 当前播放信息；无窗口状态修改或音频采集。
- `desktop_agent.py`：单任务电脑 Agent 内核（M0+）；`agent_tools.py`：M1 第一批 L1 工具与路径/权限限制；`agent_ui.py`：M2 窗口/UIA 控件操作工具；`agent_risk.py`：独立、无工具的 LLM 风险判断与 fail-closed 回退；`agent_summary.py`：独立、无工具的 LLM 步骤简述；`agent_browser.py`：Playwright 浏览器专用通道（独立 profile，页面快照/填表/点击/下拉/按键/返回）；`agent_dialogs.py`：确认对话框与任务过程窗口。
- `work_agent/feishu_tasks.py`：读取本人未完成飞书任务和可访问子任务，按 `updated_at`/GUID 合并缓存到 `amadeus_workspace/state/feishu_tasks.json`，并提供启动/手动后台同步 worker。
- `work_agent/document_qa.py`：已缓存飞书文档的追问、长文相关章节选择、历史上下文和后台问答线程。
- `screen_awareness.py`：定时全屏屏幕感知、`deepseek-flash` 视觉观察、PNG 缩放/内存编码、前台窗口/敏感标题预筛、主动搭话开关和设置对话框；不保存截图文件、不注册热键。第二次 LLM 调用走 `DeepSeekClient.ask(..., unprompted=True)`，不是另外一套提示词/回答格式。
- `memory_store.py`：SQLite 存储、FTS5 trigram + 向量混合召回/本地重排、向量缓存与回填、核心槽位、摘要、软覆盖与归档。
- `memory_consolidator.py`：后台整理线程、整理提示词、结构化输出校验与事务应用；`EmbeddingBackfillWorker` 向量补全线程。
- `vector_memory.py`：OpenAI 兼容 `/embeddings` 客户端、向量归一化/float16 打包、配置构建、离线 n-gram Mock。
- `net_utils.py`：DeepSeek、整理与 Embedding 共用的系统代理 helper。
- `work_agent/`：自带 `bin/lark-cli.exe`（官方 @larksuite/cli，MIT），通过独立 USERPROFILE 和 `amadeus-work` profile 连接飞书，不再读取 DSH 的 CLI 配置。`feishu_lark.py` 只读查询 @我/私聊；`feishu_setup.py` 管理独立应用/授权；`feishu_watcher.py` 按面板刷新周期用 1 条/1 页短窗探针、去重写 inbox；`pipeline.py` 调用 DeepSeek 做分级/摘要、写 daily；`feishu_docs.py` 自动抓取他人新发来的飞书文档链接，让 DeepSeek 输出标题/摘要/要点/口播并走同一提醒队列；`dnd_guard.py` 判断能否发声。`pet_app.main()` 启动轮询 daemon 线程；气泡/语音门槛分别控制提醒。
- `document_bubble.py`：与对话气泡分开的文档阅读组件。顶部标题栏拖动、右上角 ×/Esc 手动关闭、滚轮滚动、文字可选；拥有独立窗口，不会被 TTS/普通气泡/桌宠交互自动关闭。
- `../amadeus_workspace/`：本地工作区（inbox/daily/docs/state/rules）；`low` 只写 daily 不打扰，medium/high 队列到桌宠空闲后提醒。raw inbox 不直接写长期记忆向量库；尚未做规则硬过滤/Embedding 聚合。
- `tts_worker.py`：常驻 TTS 子进程（Irodori 环境，JSON-lines 协议）。
- `config.json`：本机配置（当前包含 API Key；被 `.gitignore` 排除）。
- `requirements.txt`：桌宠环境依赖（PySide6-Essentials 6.9.3、live2d-py 1.1.1、sounddevice 0.5.6、soundfile 0.14.0、requests 2.34.2；M1 新增 pycaw 20260927、pyperclip 1.11.0、comtypes 1.5.0、psutil 7.2.2；M2 新增 uiautomation 2.0.29、playwright 1.66.1、greenlet 3.5.6）。
- `../assets/live2d/amadeus_l_kurisu/`：模型与动作；来源/许可见 `../assets/live2d/README.md`。
- `../.petenv/`：独立桌宠运行环境。
- `runtime/`：运行时 WAV、`pet.log`、`tts_worker.log`（可删）。
- `runtime/amadeus_memory.db`：长期记忆数据库（1.1 新增，私人数据；安装器不含此文件）。

## 已验证

- 真实 DeepSeek API：`deepseek-flash` + 思考模式成功返回合法结构化回复；例：用户问候→ `傲娇 / Talk`；摸头语境→ `害羞 / PatReaction`。
- Qt 真实双击测试：`QTest.mouseDClick` 打开输入面板；输入中文后 Enter 发送；DeepSeek 返回 `担心 / Talk` 日文回复→气泡→TTS 6.28 秒→口型正常→自动隐藏。
- 右键菜单曾实际切换思考等级并写入配置；`DeepSeekClient` 会按当前值发请求。当前文件中的值可能由用户最后设置，不强制覆盖。
- 自动问候气泡显示后，语音结束约 3.5 秒自动消失；不自动消失的旧问题已修复。
- 长文本 226 字合成 4 段并依次播放，段间状态正常；气泡滚动到后续段时滚动位置 0→50→67；最后一段播完 3.4 秒后隐藏。
- 《出师表》实文测试（中文模式）：真实 API 一次返回完整中文原文 **741 字符** + 日语朗读 **1197 字符**，后者自动切成 **17 段**（最长 90），不再拒绝或要求用户续发。
- 正方形窗口仍正常透明显示；L2D 区域 265×131，人物大小不变且左右不裁切，不因气泡显示/隐藏改变大小。
- 已有的口型实测：峰值约0.99，100+帧开合；播完嘴回0、动作回 Idle；窗口关闭时 TTS 子进程 quit、退出码0。
- Live2D 表现实测：物理/淡入淡出 A/B、Param8/EyeRSmile 渲染和正式 Live2DCanvas 状态接线通过（见 `../artifacts/live2d-validation/README.md`）。
- 长期记忆本地回归：SQLite 表/触发器、trigram 与 2 字 LIKE 回退、scope/time 过滤、软覆盖排除、归档、Top5 与 400 Token 上限、核心槽位字数上限、模型输出清洗等 18 项测试通过；1.2.1 新增摘要 `through_turn_id` 只覆盖本批与候选快照只取一次的回归。
- 长期记忆真实 API（旧整理）：对临时数据库做了一次真实整理（当时关闭思考，约 2 秒），正确生成核心槽位、去重情景记忆并把旧称呼“主人”软覆盖为“阿辰”；真实 `deepseek-flash` 调用 `recall_memory` 后能回答“猫毛过敏”，普通问候不调用工具。工具循环轮数上限、非法工具参数、解析失败重试、会话边界快照刷新均用带假响应的单元测试覆盖。
- 假设层真实 API（schema v3）：初期 8 轮测试生成 2 条正式记忆、2 个核心槽位和 1 条 `memory_hypotheses` 草稿；跨批测试中，第一批单次线索只进草稿，第二批用户明确表示“受不了用不到的依赖，优先轻量方案”后，模型以 `promote` 将其转正成正式 preference、更新核心 preferences 并清空草稿。配置调为 `low + 8192` 后做了满批压力测试：24 条待整理消息 + 40 条候选记忆 + 15 条假设一次返回合法 JSON（约 9.5 秒，completion_tokens=2302，其中 reasoning_tokens=1721，远低于 8192，无 validation_notes）。
- 假设层本地回归 15 项通过：add 去重、touch 计数/续期、14 天过期、15 条上限下**最近活跃优先**（高 seen_count 旧草稿不会饿死新线索）、promote 仅在同批有正式新记忆或命中已有正式摘要时生效、reject、批内 3 条 add 上限、id 白名单/一 id 一批一次、v2→v3 迁移、清单元数据与召回隔离、prompt、后台 low/8192 思考 payload。另加：无正式记忆变更不失效向量缓存，以及向量 Top30 时间/scope 预过滤、空 keywords 纯语义、未向量化不降权等 20 项向量回归。合计 **18 + 20 + 15 = 53 项本地回归通过**。
- 新增 103 项本地回归：文档追问缓存选择/历史/来源 6 项、屏幕感知/主动搭话（PNG 缩放、权限预筛、视觉请求、设置对话框与 1 分钟下限、正常聊天流程、主动消息历史、上下文注入）9 项、飞书任务（本人/他人和已完成过滤、递归子任务、子任务权限不足跳过、非本人父任务/多级父链上下文、父级权限不足跳过、`updated_at` 合并、缓存读写、后台 worker、嵌套 HTML 转义与上下文计数、右键菜单/启动调度/文档卡片 UI）9 项、系统托盘/开机启动（QSystemTrayIcon 的显示/隐藏/关闭转托盘、菜单排序、开机启动命令、HKCU Run 临时值往返、失败提示）4 项、只读桌面活动（前台窗口内存快照与敏感标题隐藏、GSMTC JSON 解析、多会话优先 playing、暂停视频不遮挡正在播放的网易云会话、foobar2000 窗口标题兜底、友好应用名、普通聊天调用 `read_activity_context`、主动搭话不提供该工具、非法参数拒绝）11 项、Agent 内核、风险判断、流式思考与步骤简述（单任务 ReAct 循环、假工具、确认允许/拒绝/停止/超时、可选步数/超时上限与无工具收尾、默认不限步数与总时长、可运行超过 40 步、单任务互斥、未知工具/非法参数/工具异常回传、DeepSeek 适配器、JSON 最终回复拆出日语朗读、safe 免确认、confirm 原因入弹窗、判断失败/未配置回退确认、风险适配器 JSON/HTTP 拒绝、reasoning_content 增量回调与工具调用拼接、非流式思考回退、规划模型 content 步骤简述、缺失时独立 LLM 步骤简述、步骤简述失败回退、步骤简述适配器、完全权限跳过风险判断与确认）25 项、M1 L1 工具（注册表、目录/文本读取限制、敏感路径/配置/私有区拦截、完全权限解除读取限制、打开应用/URL、音量读取与设置、剪贴板读写、PowerShell UTF-8 输出/退出码/错误码、活动读取）13 项、M1 任务入口与 UI（合并后的唯一输入框、移除电脑任务菜单、步骤简述进入聊天气泡、思维过程选项、调试开关自动打开过程窗口、工具→最终回复→TTS 信号、确认允许/拒绝、确认框停止、运行期间阻止普通聊天/文档入口、非简述气泡不打断步骤简述、聊天工具阻塞等待子代理结果且不重复朗读/记忆、统一对话/任务配置对话框与保存、完整权限/查看任务过程入口迁移）11 项、M2 窗口/UIA 工具（组合注册表与确认标记、跨进程 Qt 窗口列表/聚焦/UIA 控件树/设置文本/按键/输入/右键/双击/滚动/等待、自己的窗口排除与敏感窗口拦截、非法参数与不支持动作）4 项、M2 浏览器专用通道（Playwright 本机 Chrome 专用 profile、页面快照/填表/点击/下拉/导航返回、无效 URL 与过期 ref、共享会话经任务清理与跨线程后仍保持打开）4 项、DeepSeekClient 的 `execute_pc_task` 子工具（主脑调用/干净摘要/失败回传/单轮最多一次）3 项、配置校验（完全权限与 1 分钟下限往返）1 项、多 LLM 兼容（OpenAI 兼容 endpoint/model、协议字段省略、DeepSeek 默认保留）3 项；另有联网开关、屏幕感知菜单、飞书任务 UI 集成。真实 DeepSeek 验证：全屏合成画面约 1 秒生成活动摘要，第二次走正常聊天流程（约 1～2 秒，无工具调用、未写入 L0 记忆）生成主动搭话，普通聊天也能使用该背景；真实飞书文档追问（带来源章节）通过。真实飞书 profile 读取当前账号 98 条未完成项，向上补出 52 个可访问的父级上下文（8 个无权父级被跳过），最终 150 条全部渲染，约 12 秒；旧截图问答/全局热键/个人闹钟/每日简报已移除。
- 记忆簿在实际 Windows 字体下截图核对：深色终端风、两个标签页、五个可编辑核心槽位、删除与保存回调正常。
- 向量检索本地回归 19 项通过：float16 归一化/反归一化、真实本地 HTTP `/embeddings` 的请求格式/Auth/乱序 index/归一化、HTTP 失败与冷却、返回条数异常回退、缺 Key/仅 localhost 免 Key、旧库迁移、模型隔离、相关性门槛、向量专用同义召回、关闭/删除缓存失效、归档排除；1.2.1 还覆盖了无 scope 召回 project 记忆、空 keywords 的纯语义查询、未向量化新记忆不被降权、Top30 的时间/scope 预过滤、两个请求不在客户端锁上串行，以及 DeepSeek/Embedding 共用代理 helper。另用本地 HTTP 假 Embedding 服务走通“设置启用 → 后台 backfill → 菜单计数 → 记忆簿覆盖 → 菜单触发关闭”的 UI 集成。
- 真实 `deepseek-flash` 已接受带可选 `query` 的新版 `recall_memory` schema；实测它给出了独立自然语言 query（“用户之前说过喝茶以后晚上会怎么样，比如失眠、睡不着、影响睡眠”），并用测试 Embedder 的向量命中返回正确回答。开发环境另用智谱 `embedding-3`（2048 维）实测直连、补索引与语义召回；默认 `BAAI/bge-m3` 的 0.40 门槛仍需按实际服务与记忆库校准。

## 尚未做 / 已知限制

- 向量语义检索是可选外部服务，必须自行提供 OpenAI 兼容 `/embeddings` 的 Base URL、模型和 Key；没有内置 Embedding 模型。默认门槛 0.40 没有用真实 bge-m3 校准；首次启用后应先观察是否误召回/漏召回再调。Embedding 调用失败会回退关键词检索并记录日志。
- 向量索引只在本地 SQLite + 内存矩阵，规模适合个人使用的几千条记忆；没有 ANN 索引。Embedding 服务不可用后 30 秒冷却，之后可由下一次召回/整理/启动/菜单重试。
- `scope` 已进入表结构、召回和整理 schema，但当前界面始终使用 `global`，没有项目切换 UI。
- 记忆簿没有导出/清空 L0 原始流水或全部记忆的按钮；删除某条 L3 不会擦除 L0 原文。归档项可在数据库里恢复但不在记忆簿显示。
- 后台整理依赖 DeepSeek 的 JSON 输出；本地校验和失败保留可避免写坏数据，但不保证抽取出所有值得记的内容。除屏幕感知触发的主动搭话外没有其他主动搭话、系统命令执行、ASR 或好感度系统。
- 必须自备所选 LLM API Key 并可能产生相应服务费用；密钥本机明文存储。
- 长文本是全句 DeepSeek 返回后顺序分段 TTS，不是流式边说边生成；多段等第一段播完才合成下一段（实现简单，延迟可控）。
- Irodori MeanFlow4 在个别“发音+强语气”组合上仍可能产生模型级破音；0.95 峰值限制与淡入淡出只能保护边界和削波，不能修复模型本身。已回退 0.80 峰值和长文强制平静语气的实验；等这个量化模型更新后再评估。
- 气泡使用音量包络口型，不是音素级 lip-sync。
- 没有 ASR/语音打断、系统托盘、Click-through、点击触摸动作触发；用户对话里选择的“摸头”等动作会作为角色反应触发。
- Kurisu04 仍可选但未采用；未做它的表情选择。
