#!/bin/zsh
cd -- "$(dirname -- "$0")/.." || exit 1
agentvault_python=/opt/homebrew/opt/python@3.13/bin/python3.13
if [[ ! -x "$agentvault_python" ]]; then
  agentvault_python="$(command -v python3)"
fi
agentvault_backup="$("$agentvault_python" -c 'import json; print(json.load(open("config/config.json", encoding="utf-8"))["external_backup"]["destination"])')"
"$agentvault_python" app/agentvault.py verify --backup-root "$agentvault_backup"
agentvault_result=$?
printf "\n按回车关闭此窗口。"
read -r agentvault_reply
exit "$agentvault_result"
