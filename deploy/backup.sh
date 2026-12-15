#!/usr/bin/env bash
# =============================================================================
# meifa_jilu SQLite 每日备份（保留最近 30 天）
#
# 手动运行：   sudo bash /opt/meifa_jilu/deploy/backup.sh
# 自动运行：   setup.sh 已安装 /etc/cron.d/salon-backup，内容等同于：
#   30 3 * * * root /bin/bash /opt/meifa_jilu/deploy/backup.sh >> /var/log/salon-backup.log 2>&1
#
# 使用 SQLite 在线备份（sqlite3 .backup，没有 sqlite3 命令时用 Python 的 backup API），
# 服务运行中也可以安全备份，不需要停服务。
# 备份文件：/opt/meifa_jilu/backups/salon-YYYYmmdd-HHMMSS.db
# =============================================================================
set -euo pipefail

APP_DIR="/opt/meifa_jilu"
ENV_FILE="/etc/salon.env"
BACKUP_DIR="${BACKUP_DIR:-${APP_DIR}/backups}"
KEEP_DAYS="${KEEP_DAYS:-30}"
APP_USER="salon"

DB_PATH="${APP_DIR}/data/salon.db"
if [[ -r "${ENV_FILE}" ]]; then
  # shellcheck disable=SC1090
  DB_PATH=$(set -a; . "${ENV_FILE}"; set +a; echo "${SALON_DB_PATH:-${DB_PATH}}")
fi
# 相对路径以应用目录为基准（与服务的 WorkingDirectory 一致）
[[ "${DB_PATH}" = /* ]] || DB_PATH="${APP_DIR}/${DB_PATH#./}"

ts() { date '+%Y-%m-%d %H:%M:%S'; }

if [[ ! -f "${DB_PATH}" ]]; then
  echo "$(ts) [错误] 找不到数据库：${DB_PATH}" >&2
  exit 1
fi

mkdir -p "${BACKUP_DIR}"
OUT="${BACKUP_DIR}/salon-$(date +%Y%m%d-%H%M%S).db"
TMP="${OUT}.partial"
rm -f "${TMP}"

if command -v sqlite3 >/dev/null 2>&1; then
  sqlite3 "${DB_PATH}" ".timeout 10000" ".backup '${TMP}'"
else
  python3 - "${DB_PATH}" "${TMP}" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1], timeout=10)
dst = sqlite3.connect(sys.argv[2])
with dst:
    src.backup(dst)
dst.close()
src.close()
PY
fi

# 校验备份文件完整性
CHECK=$(python3 - "${TMP}" <<'PY'
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
print(con.execute("PRAGMA integrity_check").fetchone()[0])
con.close()
PY
)
if [[ "${CHECK}" != "ok" ]]; then
  echo "$(ts) [错误] 备份文件校验失败：${CHECK}" >&2
  rm -f "${TMP}"
  exit 1
fi

mv "${TMP}" "${OUT}"
chmod 640 "${OUT}"
if id -u "${APP_USER}" >/dev/null 2>&1; then
  chown "${APP_USER}:${APP_USER}" "${BACKUP_DIR}" "${OUT}"
fi

# 删除超过 KEEP_DAYS 天的旧备份
find "${BACKUP_DIR}" -maxdepth 1 -type f -name 'salon-*.db' -mtime +"${KEEP_DAYS}" -print -delete

echo "$(ts) 备份完成：${OUT}（$(du -h "${OUT}" | cut -f1)）"
