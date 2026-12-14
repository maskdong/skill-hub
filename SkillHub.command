#!/bin/bash
# macOS Finder 双击启动脚本 — SkillHub
cd "$(dirname "$0")" || exit 1
export LANG="en_US.UTF-8"
export PYTHONUTF8=1
exec python3 ./skillhub.py "$@"
