#!/usr/bin/env bash
# =============================================================================
# meifa_jilu 一键部署脚本（在全新的 Ubuntu 22.04 / 24.04 服务器上以 root 运行）
#
# 用法（任选一种）：
#   curl -fsSL https://raw.githubusercontent.com/daniel-guooo/meifa_jilu/main/deploy/setup.sh | sudo bash
#   sudo bash /opt/meifa_jilu/deploy/setup.sh
#
# 可选环境变量：
#   DOMAIN=salon.example.com   有域名时设置，Caddy 会自动申请 HTTPS 证书
#   BRANCH=main                要部署的 git 分支
#   REPO_URL=...               仓库地址（默认 https://github.com/daniel-guooo/meifa_jilu.git）
#   TZ_NAME=Asia/Shanghai      服务器时区（影响“今天”的日期和备份时间）
#   例：curl -fsSL .../setup.sh | sudo DOMAIN=salon.example.com bash
#
# 这个脚本可以重复运行（幂等）：已经做过的步骤会跳过或安全地覆盖，
# 不会覆盖已有的 /etc/salon.env（密钥）和已有的数据库。
# =============================================================================
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/daniel-guooo/meifa_jilu.git}"
BRANCH="${BRANCH:-main}"
DOMAIN="${DOMAIN:-}"
TZ_NAME="${TZ_NAME:-Asia/Shanghai}"

APP_USER="salon"
APP_DIR="/opt/meifa_jilu"
VENV_DIR="${APP_DIR}/.venv"
DATA_DIR="${APP_DIR}/data"
BACKUP_DIR="${APP_DIR}/backups"
ENV_FILE="/etc/salon.env"
SERVICE_NAME="salon"
CADDYFILE="/etc/caddy/Caddyfile"
CADDY_MARKER="# managed-by-meifa_jilu"

log()  { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[警告] %s\033[0m\n' "$*" >&2; }
die()  { printf '\033[1;31m[错误] %s\033[0m\n' "$*" >&2; exit 1; }

# 以 salon 用户身份执行命令
as_app() { runuser -u "${APP_USER}" -- "$@"; }

[[ ${EUID} -eq 0 ]] || die "请用 root 运行：sudo bash $0"
command -v apt-get >/dev/null || die "本脚本只支持 Ubuntu / Debian（需要 apt-get）"

export DEBIAN_FRONTEND=noninteractive

# -----------------------------------------------------------------------------
log "1/10 安装系统软件包（python3-venv、git、sqlite3 等）"
apt-get update -y
apt-get install -y \
  python3 python3-venv python3-pip git curl ca-certificates gnupg sqlite3 cron \
  debian-keyring debian-archive-keyring apt-transport-https

PY_OK=$(python3 -c 'import sys; print(int(sys.version_info >= (3, 10)))')
[[ "${PY_OK}" == "1" ]] || die "需要 Python 3.10+，当前是 $(python3 --version)。请换用 Ubuntu 22.04 或更新的镜像。"

# -----------------------------------------------------------------------------
log "2/10 设置时区为 ${TZ_NAME}"
if command -v timedatectl >/dev/null 2>&1; then
  timedatectl set-timezone "${TZ_NAME}" || warn "设置时区失败，可稍后手动执行：timedatectl set-timezone ${TZ_NAME}"
fi

# -----------------------------------------------------------------------------
log "3/10 安装 Caddy（官方 apt 源）"
if ! command -v caddy >/dev/null 2>&1; then
  KEYRING=/usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
    | gpg --dearmor --yes -o "${KEYRING}"
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
    > /etc/apt/sources.list.d/caddy-stable.list
  chmod o+r "${KEYRING}" /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -y
  apt-get install -y caddy
else
  echo "Caddy 已安装：$(caddy version | head -n1)"
fi

# -----------------------------------------------------------------------------
log "4/10 创建系统用户 ${APP_USER}"
if ! id -u "${APP_USER}" >/dev/null 2>&1; then
  useradd --system --home-dir "${APP_DIR}" --no-create-home \
          --shell /usr/sbin/nologin "${APP_USER}"
else
  echo "用户 ${APP_USER} 已存在"
fi

# -----------------------------------------------------------------------------
log "5/10 获取代码到 ${APP_DIR}（分支 ${BRANCH}）"
if [[ -d "${APP_DIR}/.git" ]]; then
  chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}"
  as_app git -C "${APP_DIR}" fetch --prune origin
  as_app git -C "${APP_DIR}" checkout "${BRANCH}"
  as_app git -C "${APP_DIR}" pull --ff-only origin "${BRANCH}"
else
  if [[ -e "${APP_DIR}" ]] && [[ -n "$(ls -A "${APP_DIR}" 2>/dev/null)" ]]; then
    die "${APP_DIR} 已存在但不是 git 仓库，请先检查并移走它。"
  fi
  mkdir -p "${APP_DIR}"
  chown "${APP_USER}:${APP_USER}" "${APP_DIR}"
  as_app git clone --branch "${BRANCH}" "${REPO_URL}" "${APP_DIR}"
fi
[[ -f "${APP_DIR}/requirements.txt" ]] || die "仓库里没有 requirements.txt，代码可能还没推送完整。"
[[ -f "${APP_DIR}/wsgi.py" ]]          || die "仓库里没有 wsgi.py，代码可能还没推送完整。"

# -----------------------------------------------------------------------------
log "6/10 创建 Python 虚拟环境并安装依赖"
# 说明：香港服务器可以直接访问 PyPI（pypi.org），不需要换国内镜像源。
if [[ ! -x "${VENV_DIR}/bin/python" ]]; then
  as_app python3 -m venv "${VENV_DIR}"
fi
as_app "${VENV_DIR}/bin/pip" install --upgrade pip
as_app "${VENV_DIR}/bin/pip" install -r "${APP_DIR}/requirements.txt"

# -----------------------------------------------------------------------------
log "7/10 创建数据目录、备份目录和环境变量文件 ${ENV_FILE}"
install -d -o "${APP_USER}" -g "${APP_USER}" -m 750 "${DATA_DIR}" "${BACKUP_DIR}"

if [[ ! -f "${ENV_FILE}" ]]; then
  SECRET=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
  umask 077
  cat > "${ENV_FILE}" <<EOF
# meifa_jilu 运行配置（由 setup.sh 生成于 $(date '+%Y-%m-%d %H:%M:%S')）
# 不要泄露 SALON_SECRET_KEY；修改后执行：systemctl restart ${SERVICE_NAME}
SALON_SECRET_KEY=${SECRET}
SALON_DB_PATH=${DATA_DIR}/salon.db
EOF
  umask 022
  echo "已生成 ${ENV_FILE}（含随机密钥）"
else
  echo "${ENV_FILE} 已存在，保留原有内容（不会更换密钥）"
fi
chown root:"${APP_USER}" "${ENV_FILE}"
chmod 640 "${ENV_FILE}"

# -----------------------------------------------------------------------------
log "8/10 安装 systemd 服务并初始化数据库"
install -m 644 "${APP_DIR}/deploy/salon.service" "/etc/systemd/system/${SERVICE_NAME}.service"
systemctl daemon-reload

# 读取实际的数据库路径（用户可能改过 /etc/salon.env）
# shellcheck disable=SC1090
DB_PATH=$(set -a; . "${ENV_FILE}"; set +a; echo "${SALON_DB_PATH:-${DATA_DIR}/salon.db}")
[[ "${DB_PATH}" = /* ]] || DB_PATH="${APP_DIR}/${DB_PATH#./}"
if [[ ! -f "${DB_PATH}" ]]; then
  as_app bash -c "set -a; . '${ENV_FILE}'; set +a; cd '${APP_DIR}' && '${VENV_DIR}/bin/flask' --app wsgi init-db"
  echo "数据库已初始化：${DB_PATH}"
else
  echo "数据库已存在（${DB_PATH}），跳过 init-db"
fi

systemctl enable "${SERVICE_NAME}"
systemctl restart "${SERVICE_NAME}"

# -----------------------------------------------------------------------------
log "9/10 配置 Caddy 反向代理"
write_caddyfile() {
  if [[ -f "${CADDYFILE}" ]]; then
    cp -a "${CADDYFILE}" "${CADDYFILE}.bak.$(date +%Y%m%d%H%M%S)"
  fi
  if [[ -n "${DOMAIN}" ]]; then
    cat > "${CADDYFILE}" <<EOF
${CADDY_MARKER}
# 域名模式：Caddy 自动申请并续期 HTTPS 证书
${DOMAIN} {
	encode gzip
	reverse_proxy 127.0.0.1:8000
}
EOF
  else
    cat > "${CADDYFILE}" <<EOF
${CADDY_MARKER}
# 仅 IP 模式（HTTP，未加密）。有域名后请用 DOMAIN=你的域名 重新运行 setup.sh
:80 {
	encode gzip
	reverse_proxy 127.0.0.1:8000
}
EOF
  fi
}

if [[ -n "${DOMAIN}" ]]; then
  write_caddyfile
  echo "已写入域名配置：${DOMAIN}"
elif ! grep -qF "${CADDY_MARKER}" "${CADDYFILE}" 2>/dev/null; then
  write_caddyfile
  echo "已写入仅 IP 配置（:80）"
else
  echo "${CADDYFILE} 已由本项目管理，保持不变（如需改域名：DOMAIN=xxx 重新运行）"
fi
caddy validate --config "${CADDYFILE}" --adapter caddyfile
systemctl enable caddy
systemctl reload caddy 2>/dev/null || systemctl restart caddy

# -----------------------------------------------------------------------------
log "10/10 安装每日自动备份（每天凌晨 3:30）"
cat > /etc/cron.d/salon-backup <<EOF
# meifa_jilu 每日 SQLite 备份，保留 30 天
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
30 3 * * * root /bin/bash ${APP_DIR}/deploy/backup.sh >> /var/log/salon-backup.log 2>&1
EOF
chmod 644 /etc/cron.d/salon-backup
systemctl enable --now cron >/dev/null 2>&1 || true

# -----------------------------------------------------------------------------
sleep 2
if systemctl is-active --quiet "${SERVICE_NAME}"; then
  log "部署完成！"
else
  warn "服务 ${SERVICE_NAME} 没有正常运行，请查看日志：journalctl -u ${SERVICE_NAME} -n 50 --no-pager"
fi
cat <<EOF

下一步：
  1. 创建登录账号：
       sudo bash ${APP_DIR}/deploy/salon-flask.sh create-user boss
  2. 在浏览器打开：
EOF
if [[ -n "${DOMAIN}" ]]; then
  echo "       https://${DOMAIN}"
else
  echo "       http://<服务器公网IP>   （公网 IP 在云控制台的实例详情里）"
fi
cat <<EOF
  3. 查看运行日志：journalctl -u ${SERVICE_NAME} -f
EOF
