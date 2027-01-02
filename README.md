# AgentVault

**English** | [中文](README.zh.md)

Automatically save your Codex and Claude Code chats on your own Mac, and let different AI agents pick up the same piece of work.

- **Automatic archive**: collects local Codex and Claude Code chats every 5 minutes and keeps past versions.
- **Pick up where you left off**: switch agents or accounts, say "continue X", and the earlier progress is found.
- **Shared knowledge**: every agent can read your topic pages, conversation summaries, and standing rules.
- **Search and browse**: use the local web page or the command line.
- **Web-based AIs**: save a summary of a ChatGPT (or similar) conversation, or take summaries out to paste elsewhere.

This is a personal project, provided as is. It supports macOS only. Messages are in English or Chinese; your own content can be in any language. To learn how it works and why, see the [design document](docs/DESIGN.md).

## Read this before you use it

- **It saves all of your chats.** That includes local Codex and Claude Code conversations, tool output, attachments, and some internal databases. Any password, key, or private detail that appeared in a chat stays in the archive as is. Text that looks like a key is masked when displayed, but not every key will be recognized.
- **The archive is not encrypted**, neither on your Mac nor in external backups. Turn on FileVault and use an encrypted external drive.
- **It edits both tools' global instructions.** Enabling it adds a section to Codex's `AGENTS.md` and Claude Code's `CLAUDE.md`, which every new conversation will see. Existing content is kept, and the previous file is backed up in `config/original-guidance/`.
- **It adds a scheduled job** that starts at login and then runs every 5 minutes.
- **AgentVault itself does not upload chats, but whatever an AI reads is sent to its provider.** When Codex, Claude Code, Gemini, or Muse reads the vault, that text goes to the company behind it.
- **Never publish your AgentVault folder.** `.gitignore` keeps private content out by default; do not bypass it with `git add -f`. When opening an issue, do not include real chats, `STATUS.md`, logs, or any address containing `#key=`.

## Install

You need macOS and Python 3.9 or later. If your Codex sessions are compressed as `.jsonl.zst`, you also need [zstd](https://github.com/facebook/zstd) to produce readable transcripts.

1. Clone the repository somewhere you will not move it from:

   ```sh
   git clone https://github.com/ANDY1L/AgentVault.git ~/Documents/AgentVault
   cd ~/Documents/AgentVault
   cp config/config.example.json config/config.json
   ```

2. Open `config/config.json` and check the chat sources. The defaults are `~/.codex` and `~/.claude`. To leave a tool out, delete its whole entry from `sources`. (Setting `enabled` to `false` stops collection but still edits that tool's global instructions.) External backup is off by default.
3. Double-click **`launchers/Enable collection.command`**. This adds the scheduled job and edits the global instructions described above.
4. After the first collection, open the generated `Open AgentVault.html`. `STATUS.md` reports any errors.

## Turn off or uninstall

Double-click **`launchers/Disable collection.command`** and type `disable` to confirm. This removes the scheduled job and the added section in the global instructions, and keeps your archive. Delete the folder yourself once you no longer need the archive. If you connected Gemini or Muse, also remove AgentVault in their settings and delete the shared copy folder.

## Launchers

Double-click a file in the `launchers` folder:

| File | What it does |
| --- | --- |
| `Open AgentVault` | Open the web page |
| `Search chats` | Search chats |
| `1 Copy summary prompt` | Copy the prompt to paste into an AI conversation |
| `2 Save summary` | Save the summary on the clipboard |
| `3 Copy summaries for another AI` | Copy topic pages and summaries on a topic |
| `4 Import ChatGPT chats` | Import complete chats from ChatGPT's official export |
| `Collect now`, `Back up now` | Collect chats, or back up to the external drive |
| `Show status`, `Verify archive`, `Verify backup` | Check that everything is in order |
| `Clean old versions` | Preview old versions, then delete them if you confirm |
| `Enable collection`, `Disable collection` | Turn the scheduled job on or off |
| `Switch language` | Choose English or Chinese |

## Language

AgentVault works in English and Chinese. It is in English until you choose Chinese. Use the button in the web page, the `Switch language` launcher, or `python3 app/agentvault.py language en` (or `zh`).

Switching changes messages, generated pages, the summary prompt, and the section in the tools' global instructions. It does not translate or rename your chats, summaries, topic pages, or folders. Summaries and topic pages in either language can be read at any time. Knowledge candidates keep the labels of the language they were found in.

**What you write can be in any language, and is kept in that language.** Summaries, topic pages, rules, and thoughts are recorded in the language you used for them, side by side if you use several. Search looks for the exact characters, so it works in every language. Two helpers know only English and Chinese wording: the automatic selection of knowledge candidates, and spotting a request to save in a chat when working out its dates.

**Files and folders that the program creates have English names**, in either language setting. Vaults that began in Chinese keep their older names until you change them:

```sh
python3 app/agentvault.py english-names          # preview only
python3 app/agentvault.py english-names --apply  # rename, and correct paths written in topic pages and manual notes
python3 app/agentvault.py english-names --undo   # bring the old names back
```

Names that come from you, such as topic names, do not change. To rename a folder of your own at the same time, add `--also 'knowledge/old=knowledge/new'`.

## Conversation summaries

The `summaries/` folder holds one Markdown summary per conversation. Its `index.md` is grouped automatically by category, topic, and conversation.

- **From a web-based AI**: run `1 Copy summary prompt`, paste the prompt into the conversation, copy the reply, then run `2 Save summary`.
- **From Codex or Claude Code**: say "archive a summary".
- **To another web-based AI**: run `3 Copy summaries for another AI`, enter a topic, and paste the result into the new conversation.
- A summary without a topic, title, or body is not saved. Only an identical body counts as a duplicate, and existing summaries are never overwritten.
- To change categories or merge differently named topics, tell Codex or Claude Code to "sort the summaries". This does not change the summaries and can be undone.

The built-in prompt asks for a detailed, first-person record of how your thinking changed, with your own words quoted. To use your own version, save it as `summaries/summary-prompt.md` and keep the field names.

## Importing complete ChatGPT chats

A summary leaves things out. To keep the original words, import ChatGPT's official export:

1. In ChatGPT, open Settings → Data controls → Export data. The link can take days to arrive and expires after 24 hours.
2. Download the ZIP. If there are several, download them all. You do not need to unpack them; if Safari has already done so, choose the folder instead.
3. Run `4 Import ChatGPT chats` and choose the files, or run `python3 app/agentvault.py import-chats FILE.zip`.

- Every file in the ZIP is archived unchanged and never removed by "Clean old versions", including images and your account details (such as your email address). Each chat also becomes searchable.
- At the end you see how many chats were new, updated, or already saved, and a list of anything that could not be read.
- You can import a newer export at any time. Nothing is duplicated, and earlier versions of a chat are kept.
- If you edited a question or asked for another answer, the version ChatGPT shows comes first. The others are kept: at the end of the readable file, under "Other versions", and with a label on the web page.
- ChatGPT's export leaves out deleted chats and some tool messages, and this import is not automatic. Group chats are archived but not searchable yet.
- Claude's export (Settings > Privacy > Export data) is imported the same way; import it separately from ChatGPT's. The newest branch of a chat is shown and the others are listed below it. Reasoning, tool use and attached text are kept apart from your own words. The export does not contain uploaded files, and projects and memory in it are not turned into searchable chats.
- **Gemini**: open [takeout.google.com](https://takeout.google.com), choose "Deselect all", then only My Activity. Under "All activity data included" keep only Gemini Apps, and change the format from HTML to **JSON**. Import the ZIP in the same way.
  - Google mostly does not say which chat a question belongs to. Questions with a chat link are grouped by it; the others count as one chat when they are less than an hour apart.
  - Only the files about Gemini are saved, not the mail or photos that may be in the same ZIP. A later export is added to what is there, and questions that Google has deleted since are kept.
  - The format was taken from public readers of these files and has not been tested with a real export. Type c first to check the file: it shows three examples. Import it only when the questions and answers look right.

## Web page

Double-click `Open AgentVault` to open the vault in your browser.

- **To confirm**: everything only you can decide, in one place: records that disagree, what an AI concluded about you, and suggested links, people and places. The home page shows the first few. Everything is settled by clicking: cross out what is wrong, then keep the rest of a group at once; what was true but has changed is kept as the past. An AI can prepare answers for records that disagree in `knowledge/private/choices.json`, as `{"choices":[{"matter":"topic name","text":"the conflicting claim","ask":"question","options":[{"label":"button","answer":"what is recorded"}]}]}`. Reminders also appear here when collecting becomes slow, or when several chats in a row have no readable text because a tool may have changed its format.
- **Forgot the exact words?** Below the search results are matters and chats with a similar meaning. This uses the language model built into macOS: nothing is downloaded or sent. It needs Apple's command line tools (`xcode-select --install`). The results are guesses. On the command line: `python3 app/agentvault.py search 'meaning' --meaning`.
- **Look up a keyword**: see which matters it comes up in, how you were thinking, the main points, and what is still open.
- **Everything**: one page per matter, joining its topic page and summaries into a summary, how your thinking went, main points, open questions, and your own words. It shows saved text and rewrites nothing.
- **Keep thinking**: open questions and next steps. The copy button includes the background, ready for any AI.
- **Topics**: questions worth thinking about, drawn from your records. Pick one when you have a moment, or be given one at random; each comes with your own words and a few ways in. The one you pick stays on the home page until you mark it as thought through. An AI writes the topics to `knowledge/manual/thinking-topics.json`, and they do not refresh by themselves: use "Copy the request" and give it to Codex or Claude Code to look for new ones.
- **My thoughts**: jot anything down, or write about one question. Thoughts can be edited or deleted (and restored for 30 days). You can also mark a question as settled and keep favourites.
<!-- hidden for now: - **Notes from the phone**: in My thoughts, choose "From the phone", turn it on, and follow the steps to make a shortcut on your iPhone. What you write there passes through your iCloud and becomes a thought a few minutes later. Files that were taken in move to `AgentVault Notes/Saved` in iCloud Drive, others to `Not saved`. Text that looks like a key is refused. -->
- **People, schools, companies and places**: circles on the connections page, joined to every matter that mentions them. You can add them yourself; an AI can only suggest them, with `app/people.py suggest`. The list stays on this computer in `knowledge/private/people.json` and is not given to Gemini or Muse.
- **Memories linked to matters**: the connections page and the page of each matter show the entries of "About me" that belong there; hollow dots and dashed lines are not confirmed yet. An AI can only suggest links, with `app/memory_links.py suggest`; you accept or unlink them in "About me". Links stay on this computer in `knowledge/private/links.json`. Gemini and Muse are not given them, and copying or exporting a matter leaves them out.
- **Timeline, connections, old words**: see every month at a glance, open one to see its days, open a day to read what you said then, with links to the original chats; things gathered from mail, recordings and the like can join it from private files in `knowledge/private/timeline/`, with a switch for each source; see which matters share keywords, and meet one thing you once said each day, with what was going on at the time. An AI picks these and writes the background, in `knowledge/manual/old-words.json`.
- **Quick search**: press ⌘K. Press ? for all shortcuts.
- **Take it with you**: copy for an AI, export Markdown, or print to PDF. Your later thoughts are included.
- **Sources**: topic pages, summaries, original chats, and rules. You can also paste in a new summary.

- Keep the terminal window open while you use it; closing it stops the page.
- It is only reachable from this computer. It cannot change or delete saved chats, summaries, topic pages, or rules. What you write on the page is kept in `knowledge/manual/my-thoughts.json`, with a copy for AIs in `my-thoughts.md`. It masks text that looks like a key.
- The access key changes each time you open it. Do not share an address containing `#key=`.

## Switching agents or accounts

Tell the new agent to continue something, for example "continue the travel plan". It runs `resume`, which first collects chats that just ended and then gathers progress on that subject across all agents, accounts, and folders. This works even if the previous account ran out of quota before it could hand over.

```sh
python3 app/agentvault.py resume 'travel plan'
```

- **Topic pages** (`knowledge/topics/`): one page per subject, with the current state, decisions, and next steps. Say "hand over" or "update the vault" to update them.
- **No lost updates**: if two agents update a page at once, the later one must read and merge the new version first. Older versions are kept.
- **Your own words are protected**: an update that changes or removes the "My notes" section is rejected. Dropped content is pointed out.
- **Correct once, applied everywhere**: say "remember, from now on…" to any agent, and the rule is shared with all of them. It is noted only if your original words can be found in a chat, and other agents follow it after you agree on the "To confirm" page of the web page.
- **Quotes are checked**: quotes and message numbers on a topic page are looked up in the chats, with a warning if they are not found.
- **Uncertain results say so**: passing mentions are listed separately and marked "Not confident".
- **Missing data is reported**: you get a warning if a chat folder cannot be read or nothing has been collected for over a day.
- **Optional desktop sync**. A separate local Codex schedule can use the desktop history and thread tools through `app/desktop_bridge.js` and `app/cloud_sync.py`. It starts with the last seven days, includes archived ChatGPT and Work chats from the signed-in account and saves up to 16 changed conversations per run. See `STATUS.md` for the last run. The app and computer must be available and Codex usage applies. Installing the scripts alone does not create the schedule. Review the configured path and digest after moving or updating the bridge.
- **Coverage**. Visible text snapshots live in `transcripts/desktop-snapshot/`. Long replies can be truncated. Files, tool history, branches and separate Codex Cloud tasks absent from the listing may be missing. Official imports are tracked separately.
- **Cloud handovers**. Ask a local agent to save a specific task by title and date. If the desktop app can read the thread, its visible text can be archived separately. Long replies may be truncated. Save code, PRs, test results and attachments separately. Summaries can be pasted directly without a vault ZIP.
- **Import coverage**. The local ChatGPT listing is compared with official imports by ID and time. Unmatched entries do not prove the execution location or missing text. Choose one account and batch at a time. Type c in the import launcher to check chat files and ZIP member checksums without importing. Memory use still depends on the largest individual chat.
- **Backup integrity**. Before publishing a snapshot the program checks catalogue and revision references and verifies compressed objects. This adds time to external backups.

The second command consumes the desktop app's read_thread JSON or a list of pages for one conversation in retrieval order. This requires access to that chat. The scheduled collector does not sign in to fetch cloud tasks.

```sh
python3 app/agentvault.py check-export export.zip
python3 app/agentvault.py import-thread < thread-pages.json
```
- **Conversation dates come from the original chat.** A web AI cannot see when messages were sent and often gives the day of the summary instead. After a summary is saved, the program finds the archived chat in which it was written and uses the days on which you spoke there before asking for the summary for the timeline, the summary index and `resume`. The summary itself is not changed; the result is kept in `index/note-dates.json`. If the chat, or a fuller copy of it, is synced or imported later, the next collection fills in or corrects its dates. A date that a web AI wrote is marked as not verified if it is within three days of saving. Summaries without a reliable date are listed apart, as dates to be confirmed, as are dates that only an AI wrote. When the chat cannot be fetched (Gemini on the web, for example; Claude chats can be brought in with Claude's data export), write the date in the summary's "Conversation date" line and add "(confirmed)".
- **Test your search terms**: put the names you normally use in `config/search-cases.json`, then run `python3 app/agentvault.py check-search`.

This requires the same computer, macOS user, and configuration folders. If any of those change, update the sources in `config/config.json` and enable collection again. It does not restore chats to a new account's sidebar or move subscriptions, credentials, or cloud permissions. Whether a model follows the entry point also depends on its tool settings and permissions. If it does not, ask it to read `START-HERE.md` in this folder.

### Choose what to read

Say "read from my knowledge base" and the agent first shows the areas (such as travel or work), with "everything" as one choice. Nothing is read until you pick. You can narrow it to a topic and to single sections of its page. This keeps your usage down. If you already name the matter, it reads that one without asking.

- `python3 app/agentvault.py menu` lists areas and topic names, and `menu 'area'` lists that area's sections and sizes.
- `python3 app/agentvault.py read --topic 'topic' --part 'Next steps'` prints only that. `--area` takes a whole area, `--all` every topic page, and `--summaries` adds conversation summaries.
- `python3 app/agentvault.py area --topic 'topic' --set 'area'` moves a topic. Without this, a topic gets the category of its summaries.
- Gemini gets the same two steps. A topic you keep from it is not even named.

### Choose how much background to hand over

| Level | What the new AI gets |
| --- | --- |
| short | Your standing rules, where things stand, and what is next |
| standard (default) | Rules, the topic page and the summaries |
| full | The same, and what you and the AI said in the chats |

- **Codex, Claude Code and other agents that run commands**: say "continue X with full background", or run `resume 'X' --detail short|standard|full`. Their handover always includes the confirmed entries of "About me" that are not marked "this computer only".
- **Web AIs**: pick the level next to "Copy for an AI" on the web page, or in `3 Copy summaries for another AI` (`recall 'X' --detail full`). "About me" is added only if you tick it (`--about-me`).
- A copy says what it left out because of length. A private topic is left out of a copy unless you ask for it by its name. While you have private topics, chats go along only in a full copy, and you are asked to read them first: a chat can touch a private matter without naming it. Passwords, keys, and document and card numbers that are recognized are covered; check the text before you paste it.
- Gemini's local connection and folder copies such as Muse's get your rules, but not "About me" and not the chats.
- **A second account** with its own folder (such as `CLAUDE_CONFIG_DIR` or `CODEX_HOME`) has to be added to `sources` in `config/config.json`. You are told when such a folder is found and not collected.
- **Another agent with a global instructions file** (such as Gemini CLI): add `"extra_guidance": ["~/.gemini/GEMINI.md"]` to `config/config.json`, then run `python3 app/agentvault.py update-guidance`.

## Connect Gemini (Mac app)

`app/knowledge_mcp.py` is a local MCP server that Gemini starts when needed. It provides summaries, topic pages, and your rules, and can add new summaries. It cannot change or delete anything, or read original chats, drafts, manual notes, or configuration. Text that Gemini reads is sent to Google.

1. In Gemini, choose More → Customize → Connectors → **+ Custom**, then Local MCP. (These names are from the 2026-12-24 version and may change.)
2. Enter `agentvault` as the name and add any description.
3. For Command, enter the full path, such as `/Users/your-name/Documents/AgentVault/app/knowledge_mcp.py`.
4. Select **Allow full file access**. This applies to this server only. Do not add the whole vault as a connected folder instead, because Gemini's own tools could then read and change your original chats.
5. Click Next, read the risk notice, and click Connect if you agree.
6. Ask in Task mode, or select agentvault with @ in a new conversation.

The first line of the script points to Homebrew's Python 3.13. Change it if your Python is elsewhere. If a new feature does not appear after an update, delete the connector in Gemini and add it again.

### Keep a topic from Gemini and Muse

Tell Codex or Claude Code "do not let outside AI apps read this topic", or run `python3 app/agentvault.py keep-private --topic 'topic name'`. The topic page and its summaries are then no longer listed, found, or served to Gemini, and they are removed from the folder copy described below. Nothing is deleted from the vault, and you still see everything. `--undo` allows reading again. A private page stays private if you rename it by hand. Passwords and numbers of documents and cards are covered in what outside apps get, but only in the ways of writing that the program knows.

This does not cover other topics that mention the same matter, or a new summary saved under a different topic name. If you rename a topic page by hand, mark the new name; the status page reminds you. Copy folders that you used before are not cleaned up. Codex and Claude Code can still read the whole vault. What an app has already read cannot be taken back.

## Apps that can only read folders (such as Muse)

Do not point these apps at the vault itself. Instead, add a line such as `"shared_copy_folder": "/Users/your-name/Documents/Vault copy"` to `config/config.json`. Each collection then copies the summaries, topic pages, and rules there.

- The folder must be new, empty, and outside AgentVault. Changes made in the copy do not affect the vault.
- To send a summary back, put it in the copy's `inbox` folder. Files in the wrong format are moved to `not-saved` with the reason.
- Original chats, drafts, manual notes, and configuration are not copied, and text that looks like a key is masked.
- If Muse has Full Disk Access, add AgentVault to Settings → File system access → **Blocked folders**. Text that Muse reads is sent to Meta.

## What is stored

- `raw/`: the original files in compressed, deduplicated chunks with SHA-256 checksums. Every collected version is kept, even if the source is deleted.
- `transcripts/`: readable chats and tool output, converted by code rather than summarized by a model.
- `knowledge/generated/`: handover material and candidate notes per project, selected by local rules and not independently verified.
- `knowledge/manual/`: long-term notes kept by you or an agent, never overwritten automatically.
- `index/`: the search database and status, which can be rebuilt from the originals.
- `assets/`: a record of referenced media and anything missing.

AgentVault does not scan dedicated credential files, browser data, plugin caches, or arbitrary project folders. It cannot recover content the source tool never saved, had already deleted, or keeps only in the cloud. Referenced attachments are limited to 256 MB each by default, and remote attachments are not downloaded.

## Cleaning old versions

Nothing is cleaned automatically. `Clean old versions` shows a preview and deletes only after you confirm. Deleted versions cannot be recovered.

- The latest version of every file, your summaries, manual notes, and any version cited in notes are always kept.
- Older versions: everything from the last 2 days, one per day up to 30 days, then one per month.
- An old chat version is deleted only if the latest version contains it byte for byte.
- External backups are not affected.

## External backup and restore

Set `external_backup.destination` in `config/config.json`. To back up automatically once per calendar quarter, also set `external_backup.enabled` to `true`. If the drive is not connected, the backup is retried at a later collection. Between backups, new content exists only on your Mac.

Backups are incremental and keep past snapshots. Keep `object-store.sqlite`, `snapshots`, `LATEST`, and the restore tool together. **Backups are not encrypted.**

To restore, open a terminal in the backup folder. The destination must be a new, empty folder:

```sh
python3 restore_agentvault.py restore \
  --backup-root /Volumes/your-drive/AgentVaultBackup \
  --destination /your/new/location/AgentVault-restored
```

Restoring verifies every file and does not overwrite an existing vault or start the scheduled job. A `RESTORE-IN-PROGRESS` file means the restore did not finish. On a new computer, update the paths in `config/config.json`, then enable scheduled collection.

## Command line

Run these from the AgentVault folder:

```sh
# Collect now
python3 app/agentvault.py collect

# Collect and back up to the external drive
python3 app/agentvault.py backup

# Import complete chats from ChatGPT's official export
python3 app/agentvault.py import-chats ~/Downloads/export.zip

# Search the full text of chats
python3 app/agentvault.py search 'keyword'

# Verify the local archive
python3 app/agentvault.py verify

# Verify the latest external snapshot
python3 app/agentvault.py verify --backup-root /Volumes/your-drive/AgentVaultBackup

# Rebuild transcripts, candidate notes, and the index from the originals
python3 app/agentvault.py collect --rebuild --no-external

# Restore one original file; find its ID in raw/catalogue.json
python3 app/agentvault.py restore-source SOURCE_ID --destination /new/location/original.jsonl

# Turn off collection and remove the global instructions section; keeps the archive
python3 app/agentvault.py uninstall
```

## Limits

Candidate notes are selected by rules. They do not capture everything implied in a chat or prove that an assistant's statement was true, so check the original when it matters. AgentVault does not back up your project code, Git repositories, or development environment.

## Credits

The ChatGPT import follows ideas from [chatgpt-exporter](https://github.com/pionxzh/chatgpt-exporter) (MIT; 2,996 stars) and [omnilogue](https://github.com/jhlee0409/omnilogue) (MIT; 2,387 stars), both as of 2026-12-26: rebuilding a chat from its tree of messages, reading exports split into several files, and listing what could not be read.

Several ideas come from [obsidian-second-brain](https://github.com/eugeniughelbur/obsidian-second-brain) (MIT; 5,783 stars as of 2026-12-24): measure search quality before changing it, weight names above body text, admit when there is no answer, and distinguish what the user actually said. The code here was written separately.

## License

[MIT](LICENSE)
