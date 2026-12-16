#!/usr/bin/env bash
# One-shot setup of Isaii Intelligence on a fresh Ubuntu 24.04 VM
# (written for the Oracle Cloud Always Free Ampere A1 VM, also works on x86_64).
#
#   sudo bash setup.sh                 # public IP detected automatically
#   sudo bash setup.sh 203.0.113.10    # or give the public IP yourself
#
# What it does (safe to run again; every step is idempotent):
#   1. installs git, Python, Caddy (HTTPS reverse proxy)
#   2. installs Ollama and pulls qwen2.5:3b + nomic-embed-text
#   3. clones / updates the app into /opt/isaii and installs its requirements
#   4. runs the app as a systemd service (user "isaii") on 127.0.0.1:8000
#   5. opens ports 80/443 in the VM firewall and serves the app over HTTPS at
#      https://<ip-with-dashes>.sslip.io (free hostname, Let's Encrypt certificate)
set -euo pipefail

# Wrapped in { ... } so bash reads the whole file before running it: the
# script updates its own checkout (git reset) when used for updates.
{

REPO_URL="${ISAII_REPO_URL:-https://github.com/rathishr-06/isaii-intelligence.git}"
BRANCH="${ISAII_BRANCH:-main}"
APP_DIR=/opt/isaii
DATA_DIR=/var/lib/isaii
LLM="qwen2.5:3b"
EMB="nomic-embed-text"

log() { printf '\n\033[1;36m[isaii] %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31m[isaii] ERROR: %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "run it with sudo: sudo bash setup.sh"

# ---------------------------------------------------------------- public IP
PUBLIC_IP="${1:-}"
if [ -z "$PUBLIC_IP" ]; then
  PUBLIC_IP="$(curl -fsS --max-time 10 https://api.ipify.org || true)"
fi
[[ "$PUBLIC_IP" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] \
  || die "could not detect the public IP. Run: sudo bash setup.sh <your-public-ip>"
DOMAIN="${PUBLIC_IP//./-}.sslip.io"
log "public address will be https://${DOMAIN}"

# ---------------------------------------------------------------- packages
log "1/5 installing system packages"
export DEBIAN_FRONTEND=noninteractive
APT_OPTS=(-o DPkg::Lock::Timeout=900)  # first boot: wait for unattended-upgrades
apt-get "${APT_OPTS[@]}" update -y
apt-get "${APT_OPTS[@]}" install -y git curl python3 python3-venv python3-pip caddy \
  iptables-persistent netfilter-persistent

# ---------------------------------------------------------------- swap
# 3B model + embeddings + Python fit in 24 GB, but a swap file protects
# smaller VMs from being killed during model load.
if ! grep -q "^/swapfile" /proc/swaps; then
  log "adding a 4 GB swap file"
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# ---------------------------------------------------------------- ollama
log "2/5 installing Ollama and pulling the models (several GB, takes a while)"
if ! command -v ollama >/dev/null; then
  curl -fsSL https://ollama.com/install.sh | sh
fi
systemctl enable --now ollama
for _ in $(seq 1 60); do
  curl -sf http://127.0.0.1:11434/api/tags >/dev/null && break; sleep 1
done
curl -sf http://127.0.0.1:11434/api/tags >/dev/null || die "Ollama did not start (journalctl -u ollama)"
ollama pull "$LLM"
ollama pull "$EMB"

# ---------------------------------------------------------------- app code
log "3/5 installing the app into ${APP_DIR}"
id isaii >/dev/null 2>&1 || useradd --system --home "$DATA_DIR" --shell /usr/sbin/nologin isaii
mkdir -p "$DATA_DIR/chroma_db"
if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" fetch --quiet origin "$BRANCH"
  git -C "$APP_DIR" reset --hard --quiet "origin/$BRANCH"
else
  git clone --quiet --branch "$BRANCH" "$REPO_URL" "$APP_DIR"
fi
[ -d "$APP_DIR/.venv" ] || python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --quiet --upgrade pip
"$APP_DIR/.venv/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"
chown -R isaii:isaii "$APP_DIR" "$DATA_DIR"

# ---------------------------------------------------------------- service
log "4/5 creating the isaii systemd service"
cat > /etc/isaii.env <<EOF
ISAII_OLLAMA_BASE_URL=http://127.0.0.1:11434
ISAII_CHROMA_DIR=${DATA_DIR}/chroma_db
ISAII_KNOWLEDGE_DIR=${APP_DIR}/data
ISAII_LLM_TIMEOUT_SECONDS=300
ISAII_CORS_ORIGINS=https://${DOMAIN}
HOME=${DATA_DIR}
EOF
cat > /etc/systemd/system/isaii.service <<EOF
[Unit]
Description=Isaii Intelligence (FastAPI)
After=network-online.target ollama.service
Wants=network-online.target ollama.service

[Service]
User=isaii
Group=isaii
WorkingDirectory=${APP_DIR}
EnvironmentFile=/etc/isaii.env
ExecStart=${APP_DIR}/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips 127.0.0.1
Restart=always
RestartSec=5
NoNewPrivileges=true
ProtectSystem=full
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable isaii
systemctl restart isaii

# ---------------------------------------------------------------- firewall + https
log "5/5 opening ports 80/443 and configuring HTTPS"
for port in 80 443; do
  iptables -C INPUT -p tcp --dport "$port" -m conntrack --ctstate NEW -j ACCEPT 2>/dev/null \
    || iptables -I INPUT -p tcp --dport "$port" -m conntrack --ctstate NEW -j ACCEPT
done
netfilter-persistent save >/dev/null

cat > /etc/caddy/Caddyfile <<EOF
${DOMAIN} {
	encode gzip
	reverse_proxy 127.0.0.1:8000
}
EOF
systemctl enable caddy
systemctl restart caddy

# ---------------------------------------------------------------- check
for _ in $(seq 1 60); do
  curl -sf http://127.0.0.1:8000/health >/dev/null && break; sleep 1
done
if curl -sf http://127.0.0.1:8000/health >/dev/null; then
  log "app is running locally (health OK)"
else
  die "the app did not start. See: sudo journalctl -u isaii -n 50"
fi

cat <<EOF

==================================================================
 Done. Open:  https://${DOMAIN}

 The HTTPS certificate is requested on the first visit / within a
 minute. If the page does not load, check that ports 80 and 443 are
 open in the Oracle "Security List" (see docs/deploy_oracle.md).

 Useful commands:
   sudo systemctl status isaii        # app status
   sudo journalctl -u isaii -f        # app logs
   sudo journalctl -u caddy -n 50     # HTTPS / certificate logs
   sudo bash ${APP_DIR}/deploy/oracle/setup.sh   # update to latest code
==================================================================
EOF
exit 0
}
