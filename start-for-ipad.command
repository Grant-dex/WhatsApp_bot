#!/bin/bash
# 让同一个 Wi-Fi 下的 iPad 或手机也能打开后台。其余和 start.command 一样。
exec bash "$(dirname "$0")/start.command" --ipad "$@"
