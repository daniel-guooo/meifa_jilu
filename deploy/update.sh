#!/usr/bin/env bash
# =============================================================================
# meifa_jilu 更新脚本：拉取最新代码 → 安装依赖 → 重启服务
#
# 用法：sudo bash /opt/meifa_jilu/deploy/update.sh
# 可选：BRANCH=main（默认使用当前分支）
# =============================================================================
set -euo pipefail

APP_USER="salon"
APP_DIR="/opt/meifa_jilu"
VENV_DIR="${APP_DIR}/.venv"
SERVICE_NAME="salon"

as_app() { runuser -u "${APP_USER}" -- "$@"; }

[[ ${EUID} -eq 0 ]] || { echo "请用 root 运行：sudo bash $0" >&2; exit 1; }
[[ -d "${APP_DIR}/.git" ]] || { echo "${APP_DIR} 不是 git 仓库，请先运行 setup.sh" >&2; exit 1; }

BRANCH="${BRANCH:-$(as_app git -C "${APP_DIR}" rev-parse --abbrev-ref HEAD)}"

echo "==> 更新前先备份数据库"
bash "${APP_DIR}/deploy/backup.sh" || echo "[警告] 备份失败，继续更新" >&2

echo "==> 拉取最新代码（分支 ${BRANCH}）"
OLD_REV=$(as_app git -C "${APP_DIR}" rev-parse --short HEAD)
as_app git -C "${APP_DIR}" fetch --prune origin
as_app git -C "${APP_DIR}" checkout "${BRANCH}"
as_app git -C "${APP_DIR}" pull --ff-only origin "${BRANCH}"
NEW_REV=$(as_app git -C "${APP_DIR}" rev-parse --short HEAD)
echo "代码版本：${OLD_REV} -> ${NEW_REV}"

echo "==> 安装/更新 Python 依赖"
as_app "${VENV_DIR}/bin/pip" install -r "${APP_DIR}/requirements.txt"

echo "==> 更新 systemd 服务文件并重启"
install -m 644 "${APP_DIR}/deploy/salon.service" "/etc/systemd/system/${SERVICE_NAME}.service"
systemctl daemon-reload
systemctl restart "${SERVICE_NAME}"

sleep 2
if systemctl is-active --quiet "${SERVICE_NAME}"; then
  echo "==> 更新完成，服务运行正常。"
else
  echo "[错误] 服务未能启动，请查看日志：journalctl -u ${SERVICE_NAME} -n 50 --no-pager" >&2
  echo "       如需回退到旧版本：sudo -u ${APP_USER} git -C ${APP_DIR} reset --hard ${OLD_REV} && sudo systemctl restart ${SERVICE_NAME}" >&2
  exit 1
fi
