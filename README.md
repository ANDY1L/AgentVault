# AgentVault 本地第一版

存放位置：“文稿”（Documents）里的 `AgentVault` 文件夹。

它是你和所有 AI 共用的笔记本：Codex 和 Claude Code 的聊天自动存进来；ChatGPT 等网页版的对话，由你存一份总结进来。日常只需要“存”和“取”，看下面这一节就够了，其余是技术说明。

## 对话总结：存入与取出

`对话总结/` 存放每次对话结束后的 Markdown 总结，`对话总结/目录.md` 自动按主题归类。

- **网页版 AI**：双击 **1 复制总结提示词.command** → 粘贴到对话里 → 复制 AI 的回答 → 双击 **2 存入对话总结.command**。
- **Codex / Claude Code**：直接说“总结存档”。
- **换到别的网页版 AI**：双击 **3 取出总结给别的AI.command**，输入主题，再粘贴到新对话。
- 内容缺少主题、标题或正文时不会保存；相同内容不会重复保存；已有总结不会被覆盖。手动放进该文件夹的 Markdown 会在下次采集时列入目录。
- “搜索聊天”会同时搜索总结，并排在前面。

## 换 agent 或换账号时接着做

在新的 agent 里直接说“继续某件事”，例如“继续训记那件事”。它会运行 `resume`，先采集刚结束的聊天，再汇总这件事在所有 agent、账号和文件夹里的进展。即使上一个账号突然用完额度、没来得及交接，也能从聊天原文接上。

- **主题页** `knowledge/topics/`：每件事一页，写现状、决定和下一步，所有 agent 共用。对 agent 说“交接”或“更新知识库”就会更新。
- 两个 agent 同时更新时，后保存的一方必须先读取新版本再合并，不会互相覆盖；旧版本留在 `knowledge/topics/历史版本/`。
- 像密钥的文字会被拒绝保存。
- 网页版 AI 读不到本机文件，仍用 **3 取出总结给别的AI.command**，取出的内容包含主题页。
- 前提是使用同一台电脑、同一个 macOS 用户和原来的配置目录。

```sh
python3 app/agentvault.py resume '训记'
```

## 技术说明

这是保存在你硬盘上的 Codex / Claude Code 聊天档案和共享知识库。所有处理在本机进行，不调用模型、不联网上传聊天、不需要 API key。重要知识使用本地规则筛选带来源的原文摘录，没有伪装成语义总结。

首次使用打开 [打开知识库.html](打开知识库.html) 或 [START-HERE.md](START-HERE.md)，检查 [STATUS.md](STATUS.md)，按 [项目索引](knowledge/INDEX.md) 查找接手资料。

**当前状态：按用户最新要求，先搭建本地版。每 5 分钟本机采集已启用，外置自动备份已暂停。搭建期间已写成的一份初始外置快照保留，后续不会自动写入外置盘。**

## 日常怎么用

- 本机每 **5 分钟**自动采集一次聊天；Codex 内部数据库体积大、变化频繁，每天只存一次；登录时也会启动。电脑休眠或关机时不执行，醒来后由系统继续调度。不需要一直打开 Codex 或 Claude Code。
- 外置备份位置：见 `config/config.json` 的 `external_backup.destination`。
- 季度计划当前暂停。以后如要恢复自动执行，将 `config/config.json` 中 `external_backup.enabled` 改为 `true`，无需重新安装定时任务。启用后每个自然季度（1、4、7、10 月进入新季度）第一次成功的采集时做一次；硬盘没连接时记录待补做，接回后下一次采集重试。
- 切换账号前，建议双击 **维护工具/立即采集.command**。如希望同时更新外置副本，双击 **维护工具/立即外置备份.command**。手动操作不改变自动采集间隔；季度内手动成功备份也计入本季度已完成。
- 搜索历史：双击 **搜索聊天.command**，输入中文或英文关键词。结果显示原文摘录、来源和消息编号。
- 查看情况：打开 [STATUS.md](STATUS.md) 或双击 **维护工具/查看状态.command**。这里显示成功时间、错误和已完成外置备份时间。

## 换账号或换 agent

安装程序会给当前配置目录下的 Codex `AGENTS.md` 与 Claude Code `CLAUDE.md` 加入本知识库的简短入口，保留已有内容。新建会话后，agent 可按任务读取相关项目资料。

也可以直接告诉 agent：

> 请读取这个 AgentVault 文件夹里的 START-HERE.md，按当前项目找到 HANDOFF.md，核对最新用户要求与项目文件，再继续工作。

如果切换账号时仍使用相同的本地配置目录，入口继续有效。如果切换了 macOS 用户、设置了新的 CODEX_HOME / CLAUDE_CONFIG_DIR，或换电脑，需要修改 `config/config.json` 的来源目录，再重新安装。多个配置目录可在 sources 中各加一条，保留工具名称为 `codex` 或 `claude-code`。

这是跨账号读取本地知识，不会把聊天恢复到新账号的侧栏，也不会迁移订阅、登录凭据、云端权限或项目开发环境。首次接入后用新会话说出入口位置最稳妥；模型是否主动遵循入口仍受工具配置、项目指令和访问权限影响。

## 清理旧版本

双击 **维护工具/清理旧版本.command**，或对 agent 说“清理知识库”。先预览，你确认后才删除；不会自动清理。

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

换电脑后，修改恢复目录 `config/config.json` 中的来源路径和外置盘路径，再双击 **维护工具/启用定时采集.command**。若恢复的是较早快照，可先建立 `logs` 子文件夹再启用。当前电脑请保持知识库位置稳定；移动或重命名之后也要在新位置重新启用。外置开关会沿用配置文件的值，启用本机定时采集不会主动打开已暂停的外置计划。

## 终端命令

在这个 AgentVault 目录打开终端。`python3` 使用本机可用的 Python 3；压缩 Codex 会话的可读导出还需 zstd（本机已存在）。

```sh
# 立即采集；新季度自动尝试外置备份
python3 app/agentvault.py collect

# 立即采集并外置备份，不受季度限制
python3 app/agentvault.py backup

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

## 第一版的边界

自动知识整理是可追溯的候选筛选，不会理解全部隐含语义、自动判定助手说法真实，也不会把历史偏好强行变成当前指令。复杂的跨会话总结可由你正在使用的 agent 阅读相关档案后完成，并写到 manual；原文始终可回查。

项目接手资料展示最近会话与原文片段，不声称代码已经完成或测试通过。继续开发还需要独立备份项目代码、Git 仓库、交付文件和必要环境说明。

## GitHub 上有什么

仓库只包含程序、小程序、总结提示词和这份说明。`.gitignore` 采用白名单：聊天原文、对话总结、个人笔记、搜索索引、日志和个人配置都不会上传，所以 **GitHub 不是聊天和总结的备份**。

在新电脑上使用（需要 macOS 和 Python 3.9 以上）：把仓库下载到“文稿”里，将 `config/config.example.json` 复制为 `config/config.json`，按自己的情况修改路径，再双击 **维护工具/启用定时采集.command**。
