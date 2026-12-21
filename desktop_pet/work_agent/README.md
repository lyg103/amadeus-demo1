# work_agent — 飞书工作区闭环

当前实现：

- `bin/lark-cli.exe` + `feishu_lark.py`：程序自带官方 `@larksuite/cli` 1.0.100（MIT），以**用户身份**只读查询消息。所有调用使用独立 USERPROFILE（默认 `desktop_pet/runtime/lark-cli-home`）和 `amadeus-work` profile，不再读取 DSH 的 CLI 路径/.dsh 登录。`AMADEUS_LARK_CLI` / `AMADEUS_LARK_HOME` 仅作测试覆盖。不会发消息、改已读状态或下载附件。
- `feishu_setup.py`：在右键 →「设置」→「飞书工作区设置…」面板中填写 App ID、App Secret、品牌；App Secret 通过 stdin 交给 lark-cli 的本机 keychain。负责 `profile add`、device-flow 用户 OAuth、状态检查和只清除本程序 profile（不动 DSH 的连接器）。App Secret 不写入 config.json。
- `feishu_docs.py`：每次轮询后扫描 inbox 中收到的 `feishu.cn / larksuite.com` 文档链接（`/docx/`、`/wiki/`、`/docs/`；当前**包括自己发的消息**，方便自测）；按文档 URL 去重，用 `lark-cli docs +fetch` 读取 Markdown，DeepSeek 输出标题、随内容展开的详细摘要和要点（**不设字数或要点数量上限**）、中文口播、日语口播，追加到 daily，并把全文缓存到 `docs/feishu/<类型>_<id>.md`（24 万字符上限）供追问。文档视图由独立的可拖动/可关闭 `DocumentBubble` 显示：程序生成安全 HTML 卡片（标题/摘要/要点），居中的自适应大窗口，可滚轮滚动、文字可选中；**只能手动点 × 或按 Esc 关闭**，不因 TTS 结束、普通气泡、输入或桌宠交互自动隐藏。状态在 `state/feishu_docs.json`；失败有指数退避，最长 30 分钟，不会永久封死重试。文档摘要按 `high` 提醒等级过门槛；带新文档摘要的原始消息不会再弹一条普通提醒。提示词升级时（`prompt_version`）会把旧摘要重新处理一次。
- `document_qa.py`：文档卡片「追问」的问答服务。已有缓存直接读，老文档首次追问时自动重新抓取；按 Markdown 章节和问题的词/二元组相关性选取约 2.8 万字符内的上下文，同文档最近 6 轮问答保存在本进程，DeepSeek 输出 `answer`（当前输出语言）、`tts_line`、`sources`；失败或找不到内容如实说明，不写回飞书。
- `feishu_tasks.py`：读取当前用户的未完成飞书任务（`task tasks list --completed=false --type my_tasks`），并递归读取本人任务中拥有的子任务。只有 `members` 中 role=assignee 且为当前登录用户的未完成任务才计入数量；无权访问的子任务或其他人的子任务直接跳过。对本人任务的 `parent_task_guid` 用 `task tasks get` 向上读取可访问的父级链（父任务即使不是本人任务也作为只读上下文显示，多级支持）；无权读取的父任务跳过但不能影响子任务显示。上下文父任务用 `is_mine=false` 标记、不计入数量。按 GUID 合并缓存，用 `updated_at` 避免旧响应覆盖新缓存。缓存为 `state/feishu_tasks.json`；启动自动同步后用 `DocumentBubble` 展示，不调用 TTS，右键 `飞书任务` 可查看缓存/手动同步。
- `feishu_watcher.py`：按「飞书工作区设置…」面板的刷新周期（`feishu_poll_interval_seconds`，10–3600 秒，默认 30 秒）轮询；每个来源先用短时间窗的 **1 条 / 1 页**轻量探针确认有没有新消息，只有命中才拉完整窗口。按 `message_id` 去重，写 `amadeus_workspace/inbox/YYYY-MM-DD.jsonl`，游标记在 `state/feishu_watch.json`。`FeishuWatchLoop.set_interval()` 会唤醒等待中的线程并立即按新周期运行。
- `pipeline.py`：从 inbox 找未处理消息，按会话分组调用 DeepSeek 输出结构化分级（urgency/category/summary/action_item/spoken_line/tts_line）；写 `daily/YYYY-MM-DD.md` 后把 message_id 记入 `state/work_pipeline.json`。失败不标记、下轮重试；每轮最多处理 3 组。
- `dnd_guard.py`：Windows `SHQueryUserNotificationState`；只有正常接收通知状态才允许 TTS，全屏/演示/专注时仍保留气泡和历史记录。
- `pet_app.main()` 启动 daemon 线程运行轮询；轮询完成后在同一个后台线程调用 pipeline，再通过 Qt Signal 把分级结果送到主线程。主窗口空闲时按配置门槛弹气泡；再通过语音门槛且不在免打扰状态、TTS 已就绪时才播报。退出时停线程；`lark-cli` 未配置/失败只写 `pet.log`，不影响桌宠。

## 轻量探针

用户身份可用的消息是两个搜索选择器：

- `at_me`：`lark-cli im +messages-search --as user ... --is-at-me`
- `p2p`：同一搜索但 `--chat-type=p2p`

每轮对每个来源发一次 `page_size=1, page_limit=1`、窗口 `[checkpoint - 5分钟, now]` 的探针。没有结果时只花约 0.4–0.5 秒/来源，不拉正文；有结果时才拉该窗口全量。用 5 分钟重叠窗口防索引延迟，靠 `seen_message_ids` 去重。

没有全局“最近一条消息时间”字段：本机 `im +chat-list` 返回里没有时间；要拿某会话真正的最新消息时间，只能每会话调用 `im +chat-messages-list --page-size 1 --order desc`。本机当前 49 个会话（36 个私聊 + 13 个群），逐个查约 0.5 秒/会话、每轮约 25 秒，所以全量只做上面的 2 个来源探针；以后若给少数核心群/VIP 做白名单，可以对那几个会话再查真实最新时间。

`messages-search` 的结果顺序不是按时间排序（实测 30 天 @我结果混有 12/8、12/11、12/17），所以也不能把第一条的 `create_time` 当“最新时间”。检查点用的是探针窗口的 `end`，不是第一条消息的时间。

## 闭环规则

- 提醒门槛在右键 →「设置」→「飞书工作区设置…」面板里：`飞书气泡提醒等级`（配置键 `feishu_bubble_level`，默认 `medium`）和 `飞书语音播报等级`（`feishu_voice_level`，默认 `high`）。每个都可选 `全部（含低优先）`、`中、高优先`、`仅高优先`、`关闭`。只影响提醒，不影响采集、LLM 分类和 daily；改低气泡门槛不会重放已经处理的消息。旧配置的 `feishu_reminder_level` 会迁移到这两个键。
- 文档语音播报由独立的 `feishu_doc_tts_mode` 控制：`关闭`、`仅读标题（默认）`、`完整摘要`。默认只朗读“新文档 + 标题”，不跟普通语音播报等级绑定（仍受免打扰和 TTS ready 约束）；文档是否弹气泡仍由气泡提醒等级决定。新文档到达时，桌宠头顶的普通气泡也会显示与标题 TTS 相同的文本，独立的 DocumentBubble 同时打开。
- 先通过气泡门槛：`medium`（默认最低档）在桌宠空闲后弹一次气泡（约 12 秒后收起）。再通过语音门槛且 `tts_line` 非空、Windows 通知状态正常、TTS ready 时，用“认真”语气同步播一遍。两个门槛都设为“全部”时，low 也会弹气泡并播报；如果只调低气泡，语音仍按原门槛。
- 正在跟 DeepSeek 对话、播报回复或 TTS 未 ready 时，提醒留在主线程队列，等空闲再发；不会叠音。语音等级不能绕过高一级的气泡门槛。
- daily 保存客观摘要、分类、待办、message_id；`spoken_line` 是中文气泡口播，`tts_line` 是日语 TTS 台词。`rules/feishu_rules.json` 可选存在（如 vip_senders / core_chats / silent_keywords），当前只作为 LLM 判断上下文传入，不做确定性过滤。
- 提醒不发回飞书；不写长期记忆向量库。已有 `build_embedder_from_config` 可后续用于相似消息聚合/语义检索。

## 已知限制

- `lark-cli` 的 IM 实时事件 `im.message.receive_v1` 等在当前 CLI 只接受 `bot` 身份，用户身份不能订阅个人消息推送；所以是轮询，不是 WebSocket 实时。
- 目前监听 `@我` 的群消息和私聊；没有做全量群消息、附件下载、联系人名字补齐（私聊 `chat_label` 是“私聊”）。
- 文档自动摘要目前覆盖消息文本中直接出现的飞书 Docx/Wiki/旧版 docs 链接；不处理表格、Base、附件和没有出现在被监听消息里的文档。原文最多送入 60,000 字（当前文档 12,832 字已完整送入）；超过时只总结可见部分。消息只包含 doc 链接时不会再弹普通消息提醒。需要应用具备 docs/docx/wiki 只读权限（`WORK_SCOPES` 已包含）；未完成任务需要 `task:task:read`（也已加入 `WORK_SCOPES`）。
- 未完成任务每次同步会读取全部本人未完成项并展开可访问的子任务；任务数量很大时受 500 条/80 次子任务调用的安全上限限制。仅把任务摘要、时间、父 GUID、链接等写入本地缓存，不改写飞书任务；需要 `task:task:read` 权限，未授权/权限不足时只记日志并保留上次缓存。
- 30 秒轮询间隔是保守值；一轮真实无命中探针实测约 0.9 秒。允许调到 10 秒或更长，但过短可能触发飞书接口限流。

## 验证

- `at_me`/`p2p` 实际读取通过：用户身份 `ready`、token 有效；30 天窗口能返回 @ 消息，7 天 p2p 窗口有 6 个会话结果。
- 合成事件测试通过：首轮只发 1 条探针；新消息出现后发全量、写 3 条 inbox 且跨来源按 message_id 去重；重复轮询不重复写入；另一来源失败时只保留该来源旧游标。
- 临时工作区真实 poll_once 通过：两类探针约 0.9 秒，无消息时不建 inbox 文件，但写 `state/feishu_watch.json`。
- 真实飞书自测：用户发一条 `@刘士博 飞书测试`，探针命中 1 条，inbox 1 行、`seen_message_ids` 记录且后续不重复。
- pipeline 合成测试通过：按会话分组、DeepSeek payload 含 message_id、daily 追加不覆盖、processed 去重、网络失败不标记并可重试、非法字段回退。
- 用临时工作区复制真实测试消息调用真实 DeepSeek：约 1 秒返回合法 JSON，分类为 `low / 公告噪音`，生成 daily 并记录 processed；真实工作区未提交这次临时结果。
- 提醒分支 dummy-window 测试通过：high 生成气泡并调用 TTS、medium 只气泡、low 丢弃；当前工作站的 `SHQueryUserNotificationState=5`（允许发声）。
- 独立连接验证通过：自带 CLI 在独立 USERPROFILE 下可新增/读取/清除 `amadeus-work` profile；无配置时不会落到 DSH 的 `cli_abade9fb17389bb6`。假 profile 可被识别为“已配置、未完成用户授权”。OAuth 响应解析和面板保存提醒等级有单测；真实浏览器授权需要用户在面板输入 App Secret 后完成。
- 文档摘要单测通过：链接识别（docx/wiki；排除 applink/sheets/外部）、`docs +fetch` 参数、本人消息也处理、URL 去重、每日归档、失败退避状态、气泡文字与 TTS 调用；真实飞书文档拉取需要收到含文档链接的消息后实测。
- 文档追问：合成测试覆盖缓存缺失自动抓取、章节选择、历史与来源过滤；真实 DeepSeek 完成一篇真实飞书文档的追问（约 3 秒、2 个来源章节、缓存约 2 万字符）。
- 飞书任务：真实 profile 读取当前用户 98 条未完成项和 4 个有子任务的任务，并向上补出 52 个可访问父级上下文（8 个无权父级跳过），最终 150 条全部渲染，约 12 秒；本人/他人过滤、父链归属、权限不足跳过、`updated_at` 合并、层次 HTML、缓存读写与后台 worker 有单测。正式缓存为 `amadeus_workspace/state/feishu_tasks.json`。

后续：Embedding 语义聚合、规则硬过滤、重试退避、daily 与长期记忆联动。
