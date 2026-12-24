#!/bin/zsh
cd -- "$(dirname -- "$0")/.." || exit 1
agentvault_python=/opt/homebrew/opt/python@3.13/bin/python3.13
if [[ ! -x "$agentvault_python" ]]; then
  agentvault_python="$(command -v python3)"
fi
print "正在检查，只预览，不删除……"
agentvault_text="$("$agentvault_python" app/agentvault.py clean)"
print -r -- "$agentvault_text"
if [[ "$agentvault_text" == *"确认码："* ]]; then
  printf "\n确定删除请输入“清理”再按回车，直接按回车则取消："
  read -r agentvault_reply
  if [[ "$agentvault_reply" == "清理" ]]; then
    "$agentvault_python" app/agentvault.py clean --confirm "${agentvault_text##*确认码：}"
  else
    print "已取消，什么都没删。"
  fi
fi
printf "\n按回车关闭此窗口。"
read -r agentvault_reply
