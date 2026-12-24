#!/bin/zsh
cd -- "$(dirname -- "$0")" || exit 1
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8
agentvault_python=/opt/homebrew/opt/python@3.13/bin/python3.13
if [[ ! -x "$agentvault_python" ]]; then
  agentvault_python="$(command -v python3)"
fi
if agentvault_text="$("$agentvault_python" app/agentvault.py note-prompt)" && print -r -- "$agentvault_text" | pbcopy; then
  print "提示词已复制。到要保存的那个对话里粘贴并发送。"
  print "AI 回答后，复制它的回答，再双击「2 存入对话总结」。"
fi
printf "\n按回车关闭此窗口。"
read -r agentvault_reply
