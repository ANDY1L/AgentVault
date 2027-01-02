# AgentVault

[English](README.md) | **中文**

把 Codex 和 Claude Code 的聊天自动存到你自己的 Mac 上，让不同的 AI 接着做同一件事。

- **自动存档**：每 5 分钟采集一次本机的 Codex 和 Claude Code 聊天，保留历史版本。
- **接着做**：换了 agent 或账号，说“继续某件事”，就能找到以前的进展。
- **共用知识**：主题页、对话总结和你的长期规则，所有 agent 都能读到。
- **搜索和浏览**：可以用本机网页界面，也可以用命令行。
- **网页版 AI**：ChatGPT 等网页里的对话，可以存一份总结进来，也可以把总结取出去。

这是个人项目，按现状提供，目前只支持 macOS，可在中文和英文之间切换。想了解它怎么工作、为什么这样做，见[设计文档](docs/DESIGN.zh.md)。

## 使用前请先了解

- **它会保存你的全部聊天。** 包括本机 Codex 和 Claude Code 的聊天、工具记录、附件和部分内部数据库。聊天里出现过的密码、密钥和私人信息，也会原样留在存档里；显示时会遮住像密钥的文字，但不保证全部认得出来。
- **存档没有加密。** 本机档案和外置备份都是这样。建议打开 FileVault，并使用加密的外置硬盘。
- **它会修改两个工具的全局指令。** 启用时，会在 Codex 的 `AGENTS.md` 和 Claude Code 的 `CLAUDE.md` 里加入一段说明，之后所有新对话都会看到。原有内容会保留，修改前的文件备份在 `config/original-guidance/`。
- **它会添加一个定时任务**，登录时启动，之后每 5 分钟运行一次。
- **程序自己不上传聊天，但 AI 读到的内容会发给它的服务商。** Codex、Claude Code、Gemini 或 Muse 读取知识库时，读到的文字会分别发送给对应的公司。
- **不要公开你的 AgentVault 文件夹。** `.gitignore` 默认挡住私人内容；不要用 `git add -f` 绕过它。提 Issue 时，不要贴真实聊天、`STATUS.md`、日志，或带 `#key=` 的网址。

## 安装

需要 macOS 和 Python 3.9 以上。如果 Codex 会话是 `.jsonl.zst` 压缩格式，还需要 [zstd](https://github.com/facebook/zstd) 才能生成可读记录。

1. 把仓库下载到一个以后不会移动的位置：

   ```sh
   git clone https://github.com/ANDY1L/AgentVault.git ~/Documents/AgentVault
   cd ~/Documents/AgentVault
   cp config/config.example.json config/config.json
   ```

2. 打开 `config/config.json`，检查聊天来源。默认是 `~/.codex` 和 `~/.claude`；不想接入的工具，把它在 `sources` 里的那一段整个删掉（只把 `enabled` 改为 `false` 会停止采集，但仍会修改它的全局指令）。外置备份默认关闭。
3. 双击 `launchers` 文件夹里的 **Switch language.command**，输入 2 选择中文。下面说的双击文件都在 `launchers` 文件夹里，文件名是英文。
4. 双击 **Enable collection.command**。这一步会添加定时任务，并修改上面说的全局指令。
5. 第一次采集完成后，打开文件夹里自动生成的`Open AgentVault.html` 页面；`STATUS.md` 会写明有没有出错。

## 切换语言

默认显示英文，选择中文后才显示中文。在网页界面点 **English / 中文** 按钮，双击 **Switch language.command**，或运行 `python3 app/agentvault.py language zh`（或 `en`）。

- 会改变：提示文字、自动生成的页面、总结提示词，以及两个工具全局指令里的那段说明。
- 不会改变：聊天、总结、主题页的内容，以及文件夹的名字。中文和英文的总结、主题页都能读取。
- **你写的内容可以是任何语言，并按原来的语言保存。** 总结、主题页、规则和想法都用你当时使用的语言记录，几种语言可以并存。搜索按原字查找，任何语言都能用。只有两处辅助功能目前只认识中英文说法：自动挑选知识候选，以及核对日期时识别“请帮我存档”这类话。
- **程序建立的文件和文件夹都用英文名**，和界面语言无关。早期的中文知识库保留原来的中文名，想改时运行：

```sh
python3 app/agentvault.py english-names          # 只预览
python3 app/agentvault.py english-names --apply  # 改名，并更正主题页和手写笔记里的路径
python3 app/agentvault.py english-names --undo   # 改回来
```

主题名等由你起的名字不变。想同时改自己建的文件夹，加 `--also 'knowledge/旧名=knowledge/new'`。

## 停用与卸载

双击 **Disable collection.command**，会移除定时任务和全局指令里的那段说明，已有档案会保留。确定不再需要档案时，再自己删除整个文件夹。如果接入过 Gemini 或 Muse，还要在它们的设置里移除，并删除“知识库副本”文件夹。

## 对话总结：存入与取出

`summaries/` 存放每次对话结束后的 Markdown 总结，`summaries/index.md` 自动按“类别 → 主题 → 每次对话”归类。

- **网页版 AI**：双击 **1 Copy summary prompt.command** → 粘贴到对话里 → 复制 AI 的回答 → 双击 **2 Save summary.command**。
- **Codex / Claude Code**：直接说“总结存档”。
- **换到别的网页版 AI**：双击 **3 Copy summaries for another AI.command**，输入主题，再粘贴到新对话。
- 内容缺少主题、标题或正文时不会保存；只有正文一字不差才算重复，主题或标题相同、内容不同的总结都会保留；已有总结不会被覆盖。手动放进该文件夹的 Markdown 会在下次采集时列入目录。
- 搜索聊天会同时搜索总结，并排在前面。粘贴过的总结提示词不会混进结果。
- 想换类别，或把名字不同的同一件事放到一起，对 Codex 或 Claude Code 说“归类总结”。归类记在 `summaries/groups.json`，不改总结原文，可以撤销。

## 导入 ChatGPT 的完整聊天

总结会漏掉内容。想留下原话，就导入 ChatGPT 官方导出的文件：

1. 在 ChatGPT 里打开 设置 → Data controls → Export data。下载链接可能要等几天，收到后 24 小时内有效。
2. 下载 ZIP，有好几个就都下载，不用解压。如果 Safari 已经自动解压，选那个文件夹也可以。
3. 双击 **4 Import ChatGPT chats.command**，按提示选中文件；有好几个就一起选。

- ZIP 里的每个文件都会原样存档，“清理旧版本”也不会删它们，包括图片和你的账号资料（如邮箱）；每个聊天都能搜索。
- 最后会告诉你新存了多少、更新了多少、哪些没读到。
- 以后可以再导入新的 ZIP，不会存成两份，聊天的旧版本也会保留。
- 改过的问题、重新生成的回答：先显示 ChatGPT 页面上的那个版本，其他版本也留着，在可读文件里放在最后的“其他版本”，在网页界面里会有标注。
- ChatGPT 的官方导出不包含已删除的聊天，也会略去部分工具消息。导入不会自动进行。群聊会存档，但还不能搜索。
- Claude 的导出文件（设置 → 隐私 → 导出数据）用同样的方法导入，请和 ChatGPT 的分开导入。先显示聊天最新的分支，其他分支列在后面；思考过程、工具记录和附带的文字会和你自己说的话分开。导出里没有你上传的文件，其中的项目和记忆也不会变成可搜索的聊天。
- **Gemini**：打开 [takeout.google.com](https://takeout.google.com)，先点“取消全选”，只勾“我的活动记录”；点“包含所有活动数据”，里面只勾 Gemini Apps；再把格式从 HTML 改成 **JSON**，然后创建导出。下载的 ZIP 用同样的方法导入。
  - Google 多半不写一个问题属于哪个聊天。有聊天链接的按链接分；没有的，间隔不到一小时的问题算同一个聊天。
  - 只存和 Gemini 有关的文件，压缩包里的邮件、照片等不会存。以后再导入会接在后面，Google 那边已经删掉的旧问题也不会丢。
  - 格式是参考公开的读取工具写的，还没用真实的导出文件验证过。导入时先输入 c 检查，会显示三段示例；问题和回答都对，再正式导入。

## 用网页界面浏览

双击 **Open AgentVault.command**，浏览器会打开“我的知识库”。

- **待处理**：集中列出只有你能决定的：说法对不上的地方、AI 总结的“关于我”、AI 提议的关联和人物地点。首页会先给出几条。都能点着处理：同一组先点掉不对的，再一键留下其余的；过去对、现在变了的点“以前是，现在变了”。说法对不上的地方，AI 可以在 `knowledge/private/choices.json` 里备好答案，写成 `{"choices":[{"matter":"主题名","text":"冲突原文","ask":"问题","options":[{"label":"按钮","answer":"点了之后记下的话"}]}]}`。采集变慢、连续几个聊天读不出文字（可能是工具换了格式）时，提醒也在这里。
- **查关键词**：输入一个词，看它出现在哪些事情里、当时怎么想的、重点是什么、还有什么可以继续想。
- **记不清原词也能找**：搜索结果下面有“意思相近的”。它用 macOS 自带的语言模型在本机计算，不下载、不上传；需要苹果的命令行工具（`xcode-select --install`）。结果是猜的，请自己核对。命令行里用 `python3 app/agentvault.py search '意思' --meaning`。
- **所有事情**：每件事一页，把主题页和相关总结拼在一起，分成总结、思考流程、重点、继续想和我的原话。内容都来自已存的文件，没有重新改写。
- **继续想**：列出每件事没想清楚的问题和下一步。点“复制给 AI 接着想”，会连同背景一起复制。
- **选题**：从你的记录里提炼的、值得想一想的问题。有空时挑一个，或让它随便给一个；每个都附上你当时的原话和几个入手的小问题。选中的会留在首页，想完可以标“想过了”。选题由 AI 写在 `knowledge/manual/thinking-topics.json`，不会自动更新；点“复制请求”交给 Codex 或 Claude Code，就会从新的记录里再找。
- **我的想法**：随手记，或针对某个问题写。可以修改、删除（30 天内能恢复），也能给问题标上“想清楚了”、收藏常看的事。
<!-- hidden for now: - **手机随手记**：在“我的想法”里点“用手机记”，打开后按页面上的步骤，在 iPhone 上建一个快捷指令。手机上写的文字经过你的 iCloud，几分钟后变成“我的想法”。处理过的文件移到 iCloud 云盘 `AgentVault Notes/Saved`，存不了的在 `Not saved`。像密钥的文字会被拒绝。 -->
- **人物、学校、公司、地点**：关联图上的圆圈，连着提到它的每件事。可以自己加；AI 用 `app/people.py suggest` 只能提议，由你留下或去掉。名单只在本机的 `knowledge/private/people.json`，不给 Gemini、Muse。
- **记忆连到事情**：关联图和每件事的页面里，会显示“关于我”中相关的记忆；空心点和虚线表示还没确认。AI 用 `app/memory_links.py suggest` 只能提议，由你在“关于我”里点“对”或“去掉”。关联只存在本机的 `knowledge/private/links.json`，不给 Gemini、Muse，也不会随“复制给 AI”或导出带出去。
- **时间线、关联图、旧话重现**：时间线先看每个月的疏密，点进某月看每一天，再点进某天看当时说了什么，并能跳到原聊天；从邮件、录音等整理出的事放在只留本机的 `knowledge/private/timeline/`，也会出现在时间线里，可按来源开关；看哪些事有共同的关键词；首页每天出现一句你以前说过的话，并写明当时的情况。这些话和背景由 AI 挑选整理，存在 `knowledge/manual/old-words.json`。
- **快速搜索**：按 ⌘K。按 ? 可以看全部快捷键。
- **带走**：复制给 AI、导出 Markdown，或打印成 PDF，都会带上你后来写的想法。
- **原始资料**：主题页、对话总结、聊天原文和规则。也能粘贴存入新总结。

- 用的时候不要关弹出的文字窗口；关掉它，界面就停止。
- 只在这台电脑上能打开，不联网。界面不会修改或删除已有的聊天、总结、主题页和规则；你在网页上写的内容单独存在 `knowledge/manual/my-thoughts.json`，旁边的 `my-thoughts.md` 是给 AI 读的副本；像密钥的文字会遮住。
- 访问密钥每次打开都会更换；请不要把带 `#key=` 的网址发给别人。

## 换 agent 或换账号时接着做

在新的 agent 里直接说“继续某件事”，例如“继续旅行计划那件事”。它会运行 `resume`，先采集刚结束的聊天，再汇总这件事在所有 agent、账号和文件夹里的进展。即使上一个账号突然用完额度、没来得及交接，也能从聊天原文接上。

- **主题页** `knowledge/topics/`：每件事一页，写现状、决定和下一步，所有 agent 共用。对 agent 说“交接”或“更新知识库”就会更新。
- 两个 agent 同时更新时，后保存的一方必须先读取新版本再合并，不会互相覆盖；旧版本留在 `knowledge/topics/history/`。
- 像密钥的文字会被拒绝保存。
- 每页开头有“一句话”和“适用”，方便 AI 判断该不该看；也能互相关联。
- 保存时会指出旧版有、新版却不见了的内容；“我的补充”是你自己写的部分，AI 改写或删除时会被拒绝保存。
- 每次更新记在 `knowledge/topics/更新记录.md`。说“整理知识页”，AI 会检查矛盾、过时和缺来源的内容，你同意后才改。
- **纠正一次，全体遵守**：对任何一个 agent 说“记住，以后……”，它会记进 `knowledge/my-rules.md`，其他 agent 读入口时都会看到。程序会到聊天里核对你的原话，找不到就不保存。AI 写的总结、别的 agent 转来的消息、子任务里的指令和你粘贴的文章都不算你的原话。你在 AI 忙的时候插的话、对选择题的回答都算。不想要了，说“不要这条规则了”。新规则要你在网页的“待处理”页点同意后，其他 agent 才会照做。
- **原话会核对**：主题页里用「」引用的话和消息编号，保存时会到聊天里查，查不到就提醒。
- **只说“更新知识库”**：agent 会先列出还没整理过的新聊天，让你选，不会全部重做。
- **说法不用很准**：“旅行的计划”也能找到叫“旅行计划”的主题页。搜索可以输入几个词，用空格隔开；对话排在工具记录前面。
- **不确定会直说**：名字对得上的排在前面；只是顺带提到的，会单独列出，并写明“没有把握”，不会当成答案。
- **没存全会提醒**：聊天文件夹读不到、换了位置，或超过一天没有采集时，`resume`、`STATUS.md` 和`Open AgentVault.html` 页面都会写出来。
- **可选的云端聊天同步**。本机 Codex 的独立计划任务可以调用桌面应用的聊天列表和会话读取工具，通过 `app/desktop_bridge.js` 和 `app/cloud_sync.py` 将当前账号可读的 ChatGPT、Work 对话存到本机。首次从最近七天开始，后续按更新时间补存，每轮最多 16 条，包含归档列表。运行中的聊天留待后续同步。到 `STATUS.md` 查看上次检查时间和截断统计，在 Codex 的计划任务里暂停或调整频率。此任务要求电脑和应用可用，可能消耗 Codex 额度。仅部署程序不会创建计划。迁移设备或修改桥接脚本后需重新核对计划的路径与脚本校验值。
- **覆盖范围**。可见文字快照保留在 `transcripts/desktop-snapshot/`。单条长消息可能被截断，附件、工具执行记录、分支和未列出的独立 Codex Cloud 任务不保证具备。官方导入另行核对，状态页上的待核对数不会因有了可见文字而消失。
- **云端任务交接**。在能访问这台 Mac 的 Codex 中说“把昨天关于某主题的云端聊天补存到 AgentVault”。能读到对应会话时，助手可以把桌面应用读到的可见文字存成独立快照。长回复可能截断，附件和工具执行记录要另外保存。需要多人接续开发时，保留提交、PR 和测试结果。只要一份总结时，使用「1 Copy summary prompt」和「2 Save summary」，无需旧知识库压缩包。
- **导出核对**。状态页把本机 ChatGPT 聊天目录与官方导入的编号和时间对照。未匹配条目可能有其他副本，也无法据此判断运行地点。使用「4 Import ChatGPT chats」时输入 c 可核对聊天分片和 ZIP 内文件校验码，跳过导入。每次选择同一账号同一批导出，单独一条超长聊天仍可能需要较多内存。
- **备份校验**。现在发布快照前会检查目录、历史版本和实际数据块的对应关系，并校验压缩块内容。首次或大批量备份会多花一些时间。外置备份开关和任务间隔仍由本机配置决定。

供本机助手使用的命令如下。第二条读取桌面应用 read_thread 返回的单页 JSON，或同一会话按读取顺序组成的页面数组。只有助手能访问对应会话时才能用此方式补存，定时任务不会登录账号抓取云端聊天。

```sh
python3 app/agentvault.py check-export export.zip
python3 app/agentvault.py import-thread < thread-pages.json
```
- **对话日期来自原聊天**。网页 AI 看不到消息的发送时间，常把总结当天写成对话日期。存入总结后，程序会在本机存档里找到写出这份总结的原聊天，用你在请求总结之前发消息的日子排时间线、目录和 `resume`。总结原文不改，结果放在 `index/note-dates.json`。原聊天或更完整的版本晚些才同步或导入的，下次采集时自动补上或更正。网页 AI 写的日期如果离存入不到三天，会标成“日期待核对”。还对不上的，以及只有 AI 写过、没核对过的日期，单独列在“日期待确认”里，不进时间线，不会冒充当天。Gemini 网页版等取不到原聊天的（Claude 的聊天可以用官方数据导出补上），可在总结文件的“对话日期”里写上日期，后面加“（已确认）”。
- **检查找得准不准**：把你平时的叫法写进 `config/search-cases.json`（只留在本机），再运行 `python3 app/agentvault.py check-search`，它会告诉你哪几个叫法找错了。
- 显示的时间都是这台电脑的本地时间；聊天原文里的时间保持原样，是 UTC。
- 网页版 AI 读不到本机文件，仍用 **3 Copy summaries for another AI.command**，取出的内容包含主题页。
- 前提是使用同一台电脑、同一个 macOS 用户和原来的配置目录。

```sh
python3 app/agentvault.py resume '旅行计划'
```

### 读取前先选读哪一块

对 agent 说“从知识库读取”，它会先列出大类（如旅行、求职），并带一个“全部”选项；你选好之前不读任何内容。还可以再缩小到某个主题、某页里的某几个小节，这样省额度。如果你已经说出是哪件事，它直接读那一项。

- `python3 app/agentvault.py menu` 列出大类和主题名；`menu '大类'` 列出这一类各页的小节和字数。
- `python3 app/agentvault.py read --topic '主题' --part '下一步'` 只输出这一部分。`--area` 读整个大类，`--all` 读全部主题页，`--summaries` 连同对话总结。
- `python3 app/agentvault.py area --topic '主题' --set '大类'` 把主题换到别的大类。没设过的主题沿用它的总结类别。
- Gemini 也是先选再读；不给它读的主题，连名字都不会列出。

### 选择交给新 AI 多少背景

| 级别 | 新 AI 能拿到什么 |
| --- | --- |
| short 简短 | 你的长期规则、现状和下一步 |
| standard 标准（默认） | 规则、主题页和对话总结 |
| full 完整 | 上面这些，加上聊天里你和 AI 的原话 |

- **Codex、Claude Code 这类能运行命令的 agent**：直接说“带完整背景接着做某某事”，或运行 `resume '某某事' --detail short|standard|full`。接力资料总会带上“关于我”里已确认、且没有标“只留本机”的内容。
- **网页版 AI**：在网页的“复制给 AI”旁边选级别，或在 `3 Copy summaries for another AI` 里选（`recall '某某事' --detail full`）。“关于我”只有勾选（`--about-me`）才带上。
- 因为太长没带上的内容会写明。不公开的主题不会混进复制内容，除非你直接用它的名字去取。设了不公开主题时，只有“完整”级别才带聊天原文，并会提醒你先看一遍：聊天里可能不提名字就谈到不公开的事。能识别出来的密码、密钥、证件号和卡号会被遮住；粘贴前请自己再看一眼。
- Gemini 的本地连接和 Muse 这类文件夹副本能拿到规则，但拿不到“关于我”和聊天原文。
- **第二个账号**如果用单独的文件夹（如 `CLAUDE_CONFIG_DIR`、`CODEX_HOME`），要把它加到 `config/config.json` 的 `sources` 里。发现有这样的文件夹没被采集时会提醒你。
- **其他有全局指令文件的 agent**（如 Gemini CLI）：在 `config/config.json` 里加 `"extra_guidance": ["~/.gemini/GEMINI.md"]`，再运行 `python3 app/agentvault.py update-guidance`。

## 让 Gemini 读写知识库（Mac 版）

`app/knowledge_mcp.py` 是一个连接程序，Gemini 需要时会自己启动它。它提供对话总结、主题页和你的长期规则，也能存入新的总结；不能修改或删除已有内容，聊天原文、草稿、手工笔记和配置都读不到。Gemini 读到的文字会发送给 Google。

1. 打开 Gemini，点左侧 More → Customize，再点上方 Connectors → 右上角 **+ Custom**，选 Local MCP（2026-12-24 的版本；以后名称可能不同）。
2. Name 填 `agentvault`，Description 填 `我的个人知识库`。
3. Command 填这个文件的完整路径，例如 `/Users/你的用户名/Documents/AgentVault/app/knowledge_mcp.py`。
4. 勾选 **Allow full file access**。Gemini 默认只让连接程序读“已连接的文件夹”。这个勾选只针对这一个程序；不要改为把整个知识库加入“已连接的文件夹”，那样 Gemini 自己的工具也能读写聊天原文。
5. 点 Next，读完风险说明，同意后勾选并点 Connect。
6. 在 Task 模式里直接问，或在新对话里用 @ 选择 agentvault。

聊完后说“总结这次对话，存进 agentvault”，就会存成一份新总结，其他 agent 都能读到。主题页仍由 Codex 或 Claude Code 更新：对它们说“更新知识库”。程序增加了新功能而 Gemini 没有出现时，只断开再连接没有用：在 agentvault 页面点 ⋯ → Delete，再按上面的步骤重新添加（不影响知识库）。不想用了，在同一个页面移除即可。程序第一行写的是 Homebrew Python 3.13 的位置，换电脑后如果不同，需要修改。

### 不让 Gemini 和 Muse 读某个主题

对 Codex 或 Claude Code 说“这个主题不给外部 AI 读”，或运行 `python3 app/agentvault.py keep-private --topic '主题名'`。之后 Gemini 的目录和搜索里不再有这个主题页和它的总结，也读不到；下面说的副本文件夹里也会去掉。知识库里的内容不会删除，你照样能看到全部。加 `--undo` 可以撤销。手工给私密主题页改名后，它仍然不对外。给外部应用的内容里，密码和证件号、卡号会遮掉，但只认得程序知道的写法。

它管不到其他主题里顺带提到的内容，也管不到以后用别的主题名存入的总结。手动改了主题页的名字后，要给新名字再加标记，状态页会提醒。以前用过的副本文件夹不会自动清理。Codex 和 Claude Code 仍能读整个知识库。应用以前已经读过的内容收不回来。

## 给 Muse 等只能读文件夹的应用

Muse 打开文件时没有只读选项，所以不要让它直接用 AgentVault 文件夹。在 `config/config.json` 里加一行 `"shared_copy_folder": "/Users/你的用户名/Documents/知识库副本"`，每次采集时就会把对话总结、主题页和长期规则复制到那里。

- 应用在副本里改或删，都不影响知识库，下次采集会恢复。
- 要存回新内容，把总结放进副本里的`inbox` 文件夹，几分钟内会自动收进知识库；格式不对的会移到`not-saved`，旁边写明原因。对 Muse 说“总结这次对话，按‘00-read-me-first’的说明存回知识库”即可。
- 聊天原文、草稿、手工笔记和配置不会复制过去；像密钥的文字会遮住。
- 副本文件夹必须是空的新文件夹，而且在 AgentVault 外面。不想用了，删掉这一行，再删除副本文件夹。
- 如果 Muse 开着 Full Disk Access，它能读写整台电脑的文件。请在 Muse 的 设置 → File system access → **Blocked folders** 里加入 AgentVault 文件夹。
- 对 Muse 说：“先读 ‘文稿/知识库副本/00-read-me-first.md’，再回答……”。Muse 读到的内容会发给 Meta。

## 技术说明

这是保存在你硬盘上的 Codex / Claude Code 聊天档案和共享知识库。所有处理在本机进行，不调用模型、不联网上传聊天、不需要 API key。重要知识使用本地规则筛选带来源的原文摘录，没有伪装成语义总结。

## 日常怎么用

- 本机每 **5 分钟**自动采集一次聊天；Codex 内部数据库体积大、变化频繁，每天只存一次；登录时也会启动。电脑休眠或关机时不执行，醒来后由系统继续调度。不需要一直打开 Codex 或 Claude Code。
- 外置备份位置：见 `config/config.json` 的 `external_backup.destination`。
- 季度自动备份默认关闭。如要启用，将 `config/config.json` 中 `external_backup.enabled` 改为 `true`，无需重新安装定时任务。启用后每个自然季度（1、4、7、10 月进入新季度）第一次成功的采集时做一次；硬盘没连接时记录待补做，接回后下一次采集重试。
- 切换账号前，建议双击 **Collect now.command**。如希望同时更新外置副本，双击 **Back up now.command**。手动操作不改变自动采集间隔；季度内手动成功备份也计入本季度已完成。
- 搜索历史：双击 **Search chats.command**，输入任何语言的关键词。结果显示原文摘录、来源和消息编号。
- 查看情况：打开 `STATUS.md` 或双击 **Show status.command**。这里显示成功时间、错误和已完成外置备份时间。

## 换账号或换 agent

安装程序会给当前配置目录下的 Codex `AGENTS.md` 与 Claude Code `CLAUDE.md` 加入本知识库的简短入口，保留已有内容。新建会话后，agent 可按任务读取相关项目资料。

也可以直接告诉 agent：

> 请读取这个 AgentVault 文件夹里的 START-HERE.md，按当前项目找到 HANDOFF.md，核对最新用户要求与项目文件，再继续工作。

如果切换账号时仍使用相同的本地配置目录，入口继续有效。如果切换了 macOS 用户、设置了新的 CODEX_HOME / CLAUDE_CONFIG_DIR，或换电脑，需要修改 `config/config.json` 的来源目录，再重新安装。多个配置目录可在 sources 中各加一条，保留工具名称为 `codex` 或 `claude-code`。

这是跨账号读取本地知识，不会把聊天恢复到新账号的侧栏，也不会迁移订阅、登录凭据、云端权限或项目开发环境。首次接入后用新会话说出入口位置最稳妥；模型是否主动遵循入口仍受工具配置、项目指令和访问权限影响。

## 清理旧版本

双击 **Clean old versions.command**，或对 agent 说“清理知识库”。先预览，你确认后才删除；不会自动清理。

- **永远保留**：每个文件的最新版本（即使来源已删除）、对话总结、knowledge/manual，以及笔记里按 SHA 引用过的版本。
- **旧版本**：最近 2 天全部保留；2–30 天每天留最后一份；30 天以上每月留最后一份。
- **聊天的旧版本**：只有逐字节确认已完整包含在最新版本里，才允许删除。
- 不影响外置硬盘上的备份。删除后无法找回，删完会校验剩余档案。

## 保存了什么

- **raw/objects + raw/revisions + raw/catalogue.json**：分块、无损压缩、带 SHA-256 校验的原始档案。保留每次内容变化的版本，重复块复用；来源删除不会删除历史档案。
- **transcripts/**：聊天及工具文字的程序转换视图，按原始 JSONL 行号标记消息位置，没有让模型压缩聊天。媒体编码、加密字段、请求元数据及其他非聊天事件在原始档案中保留。
- **knowledge/generated/**：按项目分组的接手资料和知识候选。规则关注明确记忆、纠正偏好、决策依据、限制要求、进展待办；用户原话和助手未验证表述分开标记。
- **knowledge/manual/**：你或 agent 维护的长期知识，不自动覆盖。建议让 agent 写入已确认的决策、状态和来源。
- **index/**：搜索数据库、采集状态、附件引用及外置备份状态。可读记录和搜索索引可以从原始档案重建。
- **assets/REFERENCES.json**：外部引用媒体的归档来源 ID 与缺失报告；媒体原件以原始对象形式保存，可用 restore-source 还原。

Codex 采集 sessions、archived_sessions（含 `.jsonl.zst`）、attachments、memories、rules、会话相关 SQLite 数据库、sqlite 子目录以及全局指令/历史索引；SQLite 使用在线备份 API 生成一致性快照。

Claude Code 采集 projects（包括子 agent 会话及 memory）、file-history、plans、paste-cache、downloads、rules、agents、全局指令与历史索引。日志中明确标记的、仍可访问的本地媒体引用也尝试归档，单个外部引用附件默认限 256 MB；源附件目录中的文件不受这个引用限制。没有下载远程附件。

不扫描专用认证文件、浏览器数据、插件缓存或任意项目代码目录；源聊天里已经包含的敏感文字仍可能存在，因此整个档案按私人资料保管。原始日志的保存范围取决于源工具实际写入的内容，不保证恢复未记录/已删除/已截断内容或云端独有聊天。符号链接不跟随，避免越界采集。

## 外置备份与恢复

外置盘上的 `AgentVaultBackup` 是带历史快照的增量备份，不是普通聊天文件夹。原始对象与可恢复文件统一打包在 `object-store.sqlite` 中，减少机械硬盘写入大量小文件的开销；其中的块仍有独立校验和、按内容去重。请将它与 `snapshots`、`LATEST`、恢复工具一起保留。程序不会同步删除盘上其他文件，不自动清理历史版本；磁盘空间不足会报告错误。备份完成后再弹出硬盘。

本机的完整 AgentVault 文件夹也可以直接备份到别处；直接复制时先停止采集或确保没有任务正在运行，避免复制到写入一半的索引。推荐使用提供的外置备份命令，它会持有采集锁并为索引做一致性快照。

外置副本包含私人聊天，**没有额外设置加密密码**。如需要加密，请使用加密外置卷或对整个备份目录做加密备份；不要把它提交到公开 Git 仓库。每季度备份意味着本机硬盘损坏时，可能损失季度内新增的数据；重要里程碑可以手动再备份一次。

恢复时，在外置备份文件夹打开终端，执行（恢复目标必须是新的空目录）：

```sh
python3 restore_agentvault.py restore \
  --backup-root /Volumes/你的硬盘/AgentVaultBackup \
  --destination /你选择的新位置/AgentVault-restored
```

备份里的 `restore_agentvault.py` 是独立的恢复工具，只依赖 Python 3.9 或更新版本。恢复会校验文件和原始对象，不覆盖现有知识库、不写回原应用、不自动启动旧定时任务。如果看到 `RESTORE-IN-PROGRESS`，说明恢复没有完整结束。

换电脑后，修改恢复目录 `config/config.json` 中的来源路径和外置盘路径，再双击 **Enable collection.command**。若恢复的是较早快照，可先建立 `logs` 子文件夹再启用。请保持知识库位置稳定；移动或重命名之后也要在新位置重新启用。外置开关会沿用配置文件的值，启用本机定时采集不会主动打开已暂停的外置计划。

## 终端命令

在这个 AgentVault 目录打开终端。`python3` 使用本机可用的 Python 3；压缩 Codex 会话的可读导出还需 zstd。

```sh
# 立即采集；新季度自动尝试外置备份
python3 app/agentvault.py collect

# 立即采集并外置备份，不受季度限制
python3 app/agentvault.py backup

# 导入 ChatGPT 官方导出的完整聊天
python3 app/agentvault.py import-chats ~/Downloads/导出文件.zip

# 搜索完整聊天中的文字
python3 app/agentvault.py search '你要找的关键词'

# 校验本机所有原始版本
python3 app/agentvault.py verify

# 校验外置最新快照
python3 app/agentvault.py verify --backup-root /Volumes/你的硬盘/AgentVaultBackup

# 从已备份原件重建可读记录、知识候选和索引
python3 app/agentvault.py collect --rebuild --no-external

# 还原一个原始文件；来源 ID 在 raw/catalogue.json 中查找
python3 app/agentvault.py restore-source 来源ID --destination /新的位置/原始文件.jsonl

# 停用定时采集并移除本库的全局指令段落，保留档案
python3 app/agentvault.py uninstall
```

如来源文件后来被清理，`--rebuild` 仍会处理 raw/catalogue.json 中最后保存的会话版本；旧版本原件可按 revisions 里的 SHA 另行恢复。程序不自动把旧档案写回 Codex/Claude 的内部数据库。

## 目前的边界

自动知识整理是可追溯的候选筛选，不会理解全部隐含语义、自动判定助手说法真实，也不会把历史偏好强行变成当前指令。复杂的跨会话总结可由你正在使用的 agent 阅读相关档案后完成，并写到 manual；原文始终可回查。

项目接手资料展示最近会话与原文片段，不声称代码已经完成或测试通过。继续开发还需要独立备份项目代码、Git 仓库、交付文件和必要环境说明。

## 借鉴了谁

ChatGPT 导入功能借鉴了 [chatgpt-exporter](https://github.com/pionxzh/chatgpt-exporter)（MIT 许可，2,996 Star）和 [omnilogue](https://github.com/jhlee0409/omnilogue)（MIT 许可，2,387 Star）的思路，Star 数查询于 2026-12-26：把分叉的聊天排回正确顺序、读完拆开的多个文件、列出没读到的内容。

“先量一量找得准不准，再改”、名字比正文更重要、没有答案时要承认、怎样分清一句话是不是用户说的，这些做法借鉴自 [obsidian-second-brain](https://github.com/eugeniughelbur/obsidian-second-brain)（MIT 许可，2026-12-24 查询时 5,783 Star）。只借鉴思路，代码是按本项目的数据重新写的。

## GitHub 上有什么

仓库只包含程序、英文双击文件、总结提示词和说明文档。`.gitignore` 采用白名单：聊天原文、对话总结、个人笔记、搜索索引、日志和个人配置都不会上传，所以 **GitHub 不是聊天和总结的备份**。

## 许可证

[MIT](LICENSE)
