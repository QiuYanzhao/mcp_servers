#!/bin/bash
# 开盘红平台行情数据 MCP 服务（kph-market-data）启动脚本
# 供豆包 / Hermes 等 MCP 客户端以 STDIO 方式调用，无需额外参数
set -uo pipefail

export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR" || exit 1

exec /opt/homebrew/bin/uv run --directory "$PROJECT_DIR" python start_kph_market_data_service.py
