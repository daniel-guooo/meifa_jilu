#!/usr/bin/env bash
# =============================================================================
# 以 salon 用户身份、带上 /etc/salon.env 环境变量，运行 flask 管理命令。
#
# 用法：
#   sudo bash /opt/meifa_jilu/deploy/salon-flask.sh create-user boss   # 新建账号（会提示输入密码）
#   sudo bash /opt/meifa_jilu/deploy/salon-flask.sh init-db            # 初始化数据库
#   sudo bash /opt/meifa_jilu/deploy/salon-flask.sh --help             # 查看所有命令
# =============================================================================
set -euo pipefail

APP_USER="salon"
APP_DIR="/opt/meifa_jilu"
ENV_FILE="/etc/salon.env"

[[ ${EUID} -eq 0 ]] || { echo "请用 root 运行：sudo bash $0 $*" >&2; exit 1; }
[[ $# -ge 1 ]] || { echo "用法：sudo bash $0 <flask 子命令> [参数...]，例如 create-user boss" >&2; exit 1; }

# shellcheck disable=SC2016
exec runuser -u "${APP_USER}" -- bash -c '
  set -a; . "$1"; set +a
  cd "$2"
  shift 2
  exec "'"${APP_DIR}"'/.venv/bin/flask" --app wsgi "$@"
' salon-flask "${ENV_FILE}" "${APP_DIR}" "$@"
