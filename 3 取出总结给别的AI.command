#!/bin/zsh
cd -- "$(dirname -- "$0")" || exit 1
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8
agentvault_python=/opt/homebrew/opt/python@3.13/bin/python3.13
if [[ ! -x "$agentvault_python" ]]; then
  agentvault_python="$(command -v python3)"
fi
[[ -f "knowledge/topics/目录.md" ]] && cat "knowledge/topics/目录.md"
cat "对话总结/目录.md"
printf "\n输入主题或关键词："
read -r agentvault_query
if [[ -n "$agentvault_query" ]] && agentvault_text="$("$agentvault_python" app/agentvault.py recall "$agentvault_query")"; then
  print -rn -- "$agentvault_text" | pbcopy && print "已复制。到新的 AI 对话里粘贴即可。"
else
  print "没有复制任何内容。"
fi
printf "\n按回车关闭此窗口。"
read -r agentvault_reply
