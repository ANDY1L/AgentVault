# AgentVault Design

**English** | [中文](DESIGN.zh.md)

This document explains how AgentVault works, why it is built this way, and what it cannot do yet. It describes version 1.0.0 (2026-12-25). For setup and usage, see the [README](../README.md).

## 1. Problem

When you use several AI agents, each tool and account remembers only its own chats. Switching means explaining everything again, and an account that runs out of quota cannot hand over at all. The reasons behind past decisions get lost along with the chats.

AgentVault keeps one archive and knowledge base on your computer that every agent can use.

### Goals

1. **Keep the originals**: save local Codex and Claude Code chats automatically, and keep them after the source is deleted.
2. **Continue the work**: any agent can get the state of a subject, even if the previous agent never handed over.
3. **Stay checkable**: knowledge can be traced to the original text, and the user's words are kept apart from an AI's.
4. **Belong to the user**: data stays local in ordinary files. Archiving and searching call no model and use no tokens.

### Non-goals

- Restoring chats to another account's sidebar, or moving logins, subscriptions, or cloud permissions.
- Judging whether content is true, or rewriting knowledge in the background.
- Backing up project code, multi-user collaboration, or cloud sync.

## 2. Architecture

```mermaid
flowchart TD
    A["Local Codex and Claude Code files"] -->|"collect every 5 min"| B["Raw archive: raw/"]
    B -->|"parse"| C["Readable chats: transcripts/"]
    B -->|"parse"| D["Search index: index/"]
    W["Summaries from web-based AIs"] -->|"saved by the user"| E["Summaries: summaries/"]
    F["Topic pages and rules: knowledge/"]
    C --> G["resume and search"]
    D --> G
    E --> G
    F --> G
    G --> H["Codex, Claude Code"]
    H -->|"hand over, learn rules"| F
    E --> M["MCP and shared copy"]
    F --> M
    M --> N["Gemini, Muse"]
```

| File | Responsibility |
| --- | --- |
| `app/agentvault.py` | Collection, storage, parsing, retrieval, knowledge updates, backup, and the command line |
| `app/knowledge_mcp.py` | MCP server over standard input/output, for apps such as Gemini |
| `app/web_ui.py`, `app/web_ui.html` | Web page available only on this computer |
| `app/meaning.py`, `app/meaning.swift` | Optional search by meaning, with the language model built into macOS; its index can be deleted at any time |
| `app/people.py` | People, schools, companies and places for the map; an AI suggests, the user decides |
| `launchers/`, `app/launch.sh` | Double-click launchers for the programs above |
| `app/prompts/` | The summary prompt in English and Chinese |

The code uses only the Python standard library, plus the system `zstd` program to read `.jsonl.zst` sessions. The main program is a single file, and each external backup includes a copy, so restoring does not require installing AgentVault.

## 3. Data layers

The key distinction is between data that cannot be replaced and data that can be rebuilt.

| Data | Location | Can it be rebuilt? |
| --- | --- | --- |
| Versions of original files | `raw/` | No |
| Conversation summaries and their grouping | `summaries/` | No |
| Topic pages, rules, manual notes | `knowledge/topics/`, `rules.json`, `manual/` | No |
| Readable chats | `transcripts/` | Yes, from `raw/` |
| Search index | `index/search.sqlite` | Yes, from `raw/` |
| Handover material and candidate notes | `knowledge/generated/` | Yes, from the index |

When parsing rules change, raising the `PARSER` version makes the next collection reread chats from the raw archive. The raw data needs no migration.

Summaries and topic pages have separate jobs. A **summary** records what the user was thinking at the time: one per conversation, not changed by the program once saved. A **topic page** records where things stand now: one per subject, updated over time.

## 4. Collection and storage

### Collection

macOS launchd runs `collect` on a schedule. It holds a file lock throughout:

1. List files from an allowlist of source folders, skipping symbolic links and dedicated credential files.
2. Compare size, modification time, and inode, and skip unchanged files.
3. For SQLite databases, take a consistent snapshot with the online backup API and check its integrity.
4. Store the content as chunks in `raw/objects/` and write a version record.
5. Parse changed chats again and update the readable files, index, and generated pages.

An error in one source does not stop the run; it is reported on the status page. A file that changes while being read is collected again next time, because the recorded state is the one from before the read.

### Content addressing

Files are split into 4 MiB chunks, named by SHA-256, and compressed with gzip. Identical chunks are stored once. Reads verify each chunk and the whole file.

Chats are append-only JSONL files, so a new version usually adds only a final chunk, which keeps frequent collection cheap. Databases change throughout the file: early on, a single Codex database accounted for about 90% of storage. Databases are therefore saved once a day by default.

### Safe writes

Ordinary files are written to a temporary file, flushed with `fsync`, and moved into place atomically with `0600` permissions. The index uses a savepoint per chat, so a parsing failure rolls back only that chat.

## 5. Parsing: who said it

Tools insert reminders, file contents, and messages from other agents into "user" messages. Taken at face value, an AI's words would become the user's requests. The parser therefore:

- Removes blocks added by tools and pasted content, leaving what the user typed.
- Keeps subtasks out of normal chat lists, because their "user" is another agent.
- Counts messages typed while the AI was working, and answers to its questions, as the user's words. The questions themselves do not count.
- Hides a duplicate Codex archive only if a longer copy contains all of it.

Each message keeps its original line number as `#m-line`, which topic pages and rules use to point to evidence.

## 6. Retrieval and continuation

### Confidence

`resume`, summary recall, MCP, and the web page all use the `closeness` function to find topic pages and summaries:

| Score | Meaning |
| --- | --- |
| 4 | Exact name or alias |
| 3 | The name contains the query, or the query contains the name |
| 2 | The name, summary line, and similar fields contain every query word |
| 0.5–1 | Similar wording |
| 0 | Unrelated, or mentioned only in the body |

Chinese text is compared by overlapping character pairs, so no dictionary is needed. Results that score 0 but mention the query are listed separately and marked "Not confident", so an agent does not mistake a passing mention for an answer.

Full-text search scans for substrings rather than using a tokenized index. This works directly for Chinese, code, and paths, but takes longer as the archive grows.

### resume

1. If the last collection was over 60 seconds ago, collect first to include chats that just ended. If that fails, continue with a warning that results may be out of date.
2. Find topic pages, summaries, and chats, leaving out the session that is asking.
3. Return topic pages first, then summaries, then excerpts from up to 3 chats.
4. Aim for about 24,000 characters in total. Chats that do not fit are listed by file location.

The reader does not need to know which agent or account was used before. `check-search` tests results against the user's own phrasing, and those test cases stay on the computer.

### Search by meaning

Word search comes first; meaning is only a second list, marked as a guess. On 50 questions phrased differently from the pages, the right topic page was among the first three for 34 (word search: 0 of the 24 tried). Adding whole summaries lowered this to 25, because long texts drown out short pages. So topic pages are ranked by themselves, and only the beginning of a summary without a topic page is indexed. `resume` mentions such a guess only when it found nothing sure, and it is not offered to other apps.

## 7. Rules for writing shared knowledge

### Topic pages: version checks

Each save must state which version it is based on. If that version is out of date, the save is rejected and the agent must read and merge again. This is optimistic concurrency control: an agent may spend minutes editing a page, so holding a lock is impractical.

- All older versions are kept, and entries missing from the new version are listed.
- Changes to or removal of the user's "My notes" section are rejected.
- Dates, source paths, quotes, and message numbers are checked. Problems produce warnings but do not block the save.

### Rules: quote required

`learn` accepts a rule only with a user quote found in the original chats. Summaries do not count as evidence because an AI wrote them. Replaced and retired rules stay on record. A new rule is not in force, and no agent is given it, until the user agrees to it on the web page.

The check proves that the user said the words, not that the agent interpreted them correctly. The rules page therefore shows the quote and its source.

### Other apps: add only

| Interface | Can read | Can write |
| --- | --- | --- |
| Codex, Claude Code | Local files, subject to the tool's own permissions | Expected to save through the command line |
| MCP | Summaries, topic pages, active rules | New summaries |
| Shared copy | The same content, as a copy with keys masked | Summaries placed in the `inbox` folder |
| Web page | All of the above plus original chats | New summaries, language setting |

### Two languages

Each message is written as an English and Chinese pair, side by side in the code: `L("English", "中文")`. This keeps the main program a single file, so the restore tool works in both languages, and a test checks that both halves use the same values. The cost is longer lines, and a third language would need a different approach.

Changing the language never touches saved content. File and folder names are English in both languages, headers such as `Topic` and `主题` are both accepted, and what the user writes can be in any language. Vaults begun in Chinese had Chinese names; `english-names` renames them all or not at all, records it first so that it can be undone, and corrects only paths that lead to a renamed file. Internally the program uses the Chinese field names, because the first vaults were stored that way.

## 8. Security and privacy

**Main risks addressed:** publishing private content to GitHub by accident, websites or other users on the Mac reading the web page, apps changing the vault by mistake, and old instructions in chats being treated as new commands.

- **Git allowlist**: `.gitignore` ignores everything by default and allows only code and documentation.
- **Web page**: it listens only on `127.0.0.1`, checks the Host header, and requires a random key for data requests, which is new each time the page starts. The key is in the part of the address after `#`, which browsers do not send to the server. A strict content security policy also applies.
- **MCP**: it reads only documents in its own list, by ID, and does not accept arbitrary paths.
- **Keys**: topic pages, rules, and summaries from other apps are rejected if they contain text that looks like a key. The web page, MCP, excerpts, and shared copy mask such text.
- **Old instructions**: material given to agents is labeled as background, not instructions. This is a prompt, not enforced isolation.

**Not addressed:**

- Malicious software running as the same macOS user, which can already read these files.
- Someone obtaining the disk or backup drive. The archive is not encrypted, so use FileVault or an encrypted drive.
- Model providers seeing what an agent reads.
- Every key format. Masking relies on patterns, and the raw archive and readable chats keep the original text.

## 9. Backup, restore, and cleaning

An external backup stores all objects in one SQLite file, avoiding thousands of small writes on a hard drive. Objects are committed in one transaction, then the snapshot manifest is written, and `LATEST` is updated last. If the backup is interrupted, the previous snapshot is still valid.

A restore writes only to an empty folder and verifies each object and file. The `RESTORE-IN-PROGRESS` marker is removed only when everything is complete, and the scheduled job is not started.

Cleaning is the only operation that deletes from the raw archive. It requires a preview and then a confirmation code. An old chat version is deleted only if the latest version contains it byte for byte. The plan is recalculated before deletion, so only versions that were previewed and are still eligible are removed.

## 10. Main trade-offs

| Decision | Alternative | Reason and cost |
| --- | --- | --- |
| Local files and SQLite | Cloud database | Simple privacy and ownership; no sync between devices |
| Poll every 5 minutes | Watch files in real time | Simple, and a missed run is recovered by the next one; data can be a few minutes old, though `resume` collects first |
| Keep full originals | Keep only AI summaries | Can be checked and parsed again; uses more space and is more sensitive |
| Literal and character-pair matching | Vector search | Needs no model and is explainable; misses the same idea in completely different words |
| Update knowledge on request | Rewrite in the background | No extra tokens and errors are easier to notice; the user has to ask |
| Version checks | Long-held locks | An interrupted agent does not block others; conflicts must be merged again |
| Standard library only | Third-party frameworks | Easy to install and restore; some features are written by hand |

## 11. Known limits

- Collection and scheduling support macOS only.
- Only Codex and Claude Code are collected automatically. Web-based conversations need a manually saved summary.
- Parsing depends on the internal file formats of both tools. If a format changes, the originals are still saved, but readable content may be incomplete until the parser is updated.
- `resume` expands at most 3 chats and uses what the AI said to find chats only when nothing else matches. For important matters, try several names and check with `search`.
- Summaries and topic pages can still be wrong. The program checks sources and format, not conclusions.
- Scanning becomes slower as the number of chats grows.
- A source file that moves is treated as a new file. The old archive is kept.

## 12. Tests

The tests use Python's built-in `unittest` and temporary folders, and GitHub runs them on macOS for every pull request. They do not read real chats. They cover collection and restore, concurrent updates, quote checks, cleaning safeguards, MCP access limits, web page access control, and both languages.

```sh
python3 -m unittest discover -s app/tests
```

One test requires `zstd`. Installing the scheduled job and connecting to the real Gemini and Muse apps are not covered by automated tests.

## 13. Possible future work

None of these is decided:

- Add a search index if the archive grows large.
- Let `resume` make more use of what the AI said, while still showing its confidence.
- Offer built-in backup encryption.
