#!/bin/zsh
cd -- "$(dirname -- "$0")/.." || exit 1
agentvault_python=/opt/homebrew/opt/python@3.13/bin/python3.13
if [[ ! -x "$agentvault_python" ]]; then
  agentvault_python="$(command -v python3)"
fi
print "这会停止自动保存聊天，并让新的 Codex 和 Claude Code 对话不再知道这个知识库。"
print "已经保存的内容不会删除。之后可以双击「启用定时采集」恢复。"
printf "确定停用请输入“停用”再按回车，直接按回车则取消："
read -r agentvault_confirm
if [[ "$agentvault_confirm" != "停用" ]]; then
  print "已取消，什么都没改。"
  exit 0
fi
"$agentvault_python" app/agentvault.py uninstall
agentvault_result=$?
printf "\n按回车关闭此窗口。"
read -r agentvault_reply
exit "$agentvault_result"
