#!/bin/zsh
# What the double-click launchers run: launch.sh ACTION
cd -- "$(dirname -- "$0")/.." || exit 1
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8
agentvault_python=/opt/homebrew/opt/python@3.13/bin/python3.13
if [[ ! -x "$agentvault_python" ]]; then
  agentvault_python="$(command -v python3)"
fi
vault() { "$agentvault_python" app/agentvault.py "$@"; }
agentvault_language="$(vault language)"
say() { if [[ "$agentvault_language" == zh ]]; then print -rn -- "$2"; else print -rn -- "$1"; fi; }
line() { say "$1" "$2"; print; }
agentvault_result=0

case "$1" in
  open)
    "$agentvault_python" -IB app/web_ui.py && exit 0
    agentvault_result=1 ;;
  search)
    vault search; agentvault_result=$? ;;
  prompt)
    if agentvault_text="$(vault note-prompt)" && print -r -- "$agentvault_text" | pbcopy; then
      line "The prompt is copied. Paste it into the conversation you want to save, and send it." "提示词已复制。到要保存的那个对话里粘贴并发送。"
      line "When the AI replies, copy the reply, then double-click \"2 Save summary\"." "AI 回答后，复制它的回答，再双击「2 Save summary」。"
    fi ;;
  save)
    pbpaste | vault save-note; agentvault_result=$? ;;
  recall)
    for agentvault_index in knowledge/topics/目录.md knowledge/topics/index.md 对话总结/目录.md summaries/index.md; do
      [[ -f "$agentvault_index" ]] && cat "$agentvault_index"
    done
    print
    say "Topic or keyword: " "输入主题或关键词："
    read -r agentvault_query
    say "How much background? 1 short, 2 standard (press Return), 3 full with what was said: " "给多少背景？1 简短，2 标准（直接回车），3 完整（带聊天原话）："
    read -r agentvault_level
    case "$agentvault_level" in
      1) agentvault_level=short ;;
      3) agentvault_level=full ;;
      *) agentvault_level=standard ;;
    esac
    say "Include About me? y or press Return for no: " "带上“关于我”吗？带请输入 y，直接回车则不带："
    read -r agentvault_about
    agentvault_flags=(--detail "$agentvault_level")
    [[ "$agentvault_about" == [yY]* ]] && agentvault_flags+=(--about-me)
    if [[ -n "$agentvault_query" ]] && agentvault_text="$(vault recall "$agentvault_query" $agentvault_flags)"; then
      print -rn -- "$agentvault_text" | pbcopy && line "Copied. Paste it into a new AI conversation." "已复制。到新的 AI 对话里粘贴即可。"
    else
      line "Nothing was copied." "没有复制任何内容。"
    fi ;;
  import)
    line "Choose the ZIP file from the data export of ChatGPT, Claude or Gemini (Google Takeout). If one export came as several files, select them all." "请选择 ChatGPT、Claude 或 Gemini（Google Takeout）官方导出的 ZIP；同一次导出如果有好几个文件，请一起选中。"
    say "Type c to check the export only, or press Return to import: " "只检查导出文件请输入 c，直接回车则导入："
    read -r agentvault_check
    say "Press Return to choose. If Safari already unpacked it into a folder, type f first: " "按回车开始选。如果 Safari 已经自动解压成文件夹，先输入 f 再按回车："
    read -r agentvault_reply
    if [[ "$agentvault_reply" == [fF]* ]]; then
      agentvault_text="$(osascript -e 'POSIX path of (choose folder)' 2>/dev/null)"
    else
      agentvault_text="$(osascript -e 'set chosen to ""' -e 'repeat with x in (choose file of type {"public.zip-archive", "public.json"} with multiple selections allowed)' -e 'set chosen to chosen & POSIX path of x & linefeed' -e 'end repeat' -e 'chosen' 2>/dev/null)"
    fi
    if [[ -n "$agentvault_text" ]]; then
      if [[ "$agentvault_check" == [cC] ]]; then
        vault check-export "${(@f)agentvault_text}"; agentvault_result=$?
      else
        line "Importing. Many chats can take a few minutes…" "正在导入，聊天多时需要几分钟……"
        vault import-chats "${(@f)agentvault_text}"; agentvault_result=$?
      fi
    else
      line "Cancelled. Nothing was imported." "已取消，没有导入。"
    fi ;;
  collect|backup|status|verify)
    vault "$1"; agentvault_result=$? ;;
  verify-backup)
    agentvault_backup="$("$agentvault_python" -c 'import json; print(json.load(open("config/config.json", encoding="utf-8"))["external_backup"]["destination"] or "")' 2>/dev/null)"
    if [[ -n "$agentvault_backup" ]]; then
      vault verify --backup-root "$agentvault_backup"; agentvault_result=$?
    else
      line "Nothing was checked: set the external backup folder in config/config.json first." "没有校验：请先在 config/config.json 里设置外置备份目录。"
      agentvault_result=1
    fi ;;
  clean)
    line "Checking. This is only a preview; nothing is deleted…" "正在检查，只预览，不删除……"
    agentvault_text="$(vault clean)"
    print -r -- "$agentvault_text"
    if [[ "$agentvault_text" =~ '([0-9a-f]{8})$' ]]; then
      agentvault_code="$match[1]"
      print
      say "To delete, type delete and press Return. To cancel, just press Return: " "确定删除请输入“清理”再按回车，直接按回车则取消："
      read -r agentvault_reply
      if [[ "$agentvault_reply" == "$(say delete 清理)" ]]; then
        vault clean --confirm "$agentvault_code"; agentvault_result=$?
      else
        line "Cancelled. Nothing was deleted." "已取消，什么都没删。"
      fi
    fi ;;
  enable)
    vault install; agentvault_result=$? ;;
  disable)
    line "This stops saving chats automatically. New Codex and Claude Code conversations will no longer know about this vault." "这会停止自动保存聊天，并让新的 Codex 和 Claude Code 对话不再知道这个知识库。"
    line "Nothing already saved is deleted. You can turn it on again with \"Enable collection\"." "已经保存的内容不会删除。之后可以双击「Enable collection」恢复。"
    say "To turn it off, type disable and press Return. To cancel, just press Return: " "确定停用请输入“停用”再按回车，直接按回车则取消："
    read -r agentvault_reply
    if [[ "$agentvault_reply" != "$(say disable 停用)" ]]; then
      line "Cancelled. Nothing was changed." "已取消，什么都没改。"
      exit 0
    fi
    vault uninstall; agentvault_result=$? ;;
  language)
    print "1  English"
    print "2  中文"
    say "Type 1 or 2, then press Return: " "输入 1 或 2，再按回车："
    read -r agentvault_reply
    case "$agentvault_reply" in
      1) vault language en; agentvault_result=$? ;;
      2) vault language zh; agentvault_result=$? ;;
      *) line "Cancelled. Nothing was changed." "已取消，什么都没改。" ;;
    esac
    agentvault_language="$(vault language)" ;;
  *)
    print -u2 "Unknown action: $1"; exit 2 ;;
esac

print
say "Press Return to close this window." "按回车关闭此窗口。"
read -r agentvault_reply
exit "$agentvault_result"
