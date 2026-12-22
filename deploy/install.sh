#!/bin/bash
# =====================================================================
#  HitProSpot - installation sur VPS Ubuntu 22.04 / 24.04
#  Usage :  sudo bash deploy/install.sh        (depuis le dossier du projet)
#  Idempotent : peut être relancé sans casser une installation existante.
# =====================================================================
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)

[ "$(id -u)" = 0 ] || { echo "Lancez ce script avec sudo."; exit 1; }
. /etc/os-release
[ "$ID" = ubuntu ] || echo "Attention : testé sur Ubuntu uniquement ($PRETTY_NAME détecté)."

ask() { local v; read -r -p "$1 [$2] : " v; echo "${v:-$2}"; }

echo "==> Paquets système"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq ca-certificates curl wireguard wireguard-tools ufw openssl iptables >/dev/null
if ! command -v docker >/dev/null; then
  echo "==> Installation de Docker (dépôt officiel)"
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $VERSION_CODENAME stable" > /etc/apt/sources.list.d/docker.list
  apt-get update -qq && apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-compose-plugin >/dev/null
fi
systemctl enable --now docker >/dev/null

PUBLIC_IP=$(curl -fsS4 https://api.ipify.org || hostname -I | awk '{print $1}')

if [ ! -f .env ]; then
  echo "==> Configuration"
  DOMAIN=$(ask "Nom de domaine du VPS (vide = accès par IP, sans HTTPS)" "")
  ADMIN_EMAIL=$(ask "E-mail administrateur" "admin@hitprospot.local")
  ADMIN_PASS=$(ask "Mot de passe administrateur (8+ caractères)" "$(openssl rand -base64 12)")
  DEMO=$(ask "Activer le mode démonstration ? (true/false)" "true")
  cp .env.example .env
  if [ -n "$DOMAIN" ]; then HPS_DOMAIN=$DOMAIN; URL="https://$DOMAIN"; else HPS_DOMAIN=":80"; URL="http://$PUBLIC_IP"; fi
  sed -i \
    -e "s|^HPS_DOMAIN=.*|HPS_DOMAIN=$HPS_DOMAIN|" \
    -e "s|^HPS_PUBLIC_URL=.*|HPS_PUBLIC_URL=$URL|" \
    -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" \
    -e "s|^HPS_SECRET_KEY=.*|HPS_SECRET_KEY=$(openssl rand -hex 32)|" \
    -e "s|^HPS_ADMIN_EMAIL=.*|HPS_ADMIN_EMAIL=$ADMIN_EMAIL|" \
    -e "s|^HPS_ADMIN_PASSWORD=.*|HPS_ADMIN_PASSWORD=$ADMIN_PASS|" \
    -e "s|^HPS_DEMO_MODE=.*|HPS_DEMO_MODE=$DEMO|" .env
  if [ -z "$DOMAIN" ]; then
    # Sans domaine il n'y a pas de certificat HTTPS : l'administration passe en HTTP clair.
    echo "HPS_ALLOW_INSECURE_HTTP=true" >> .env
    echo "    ATTENTION : sans nom de domaine, le tableau de bord n'est pas chiffré (HTTP)."
    echo "    Ajoutez un domaine dès que possible (HPS_DOMAIN + HPS_PUBLIC_URL) puis retirez HPS_ALLOW_INSECURE_HTTP."
  fi
  chmod 600 .env
  echo "    Identifiants admin : $ADMIN_EMAIL / $ADMIN_PASS  (notez-les !)"
fi

echo "==> WireGuard (wg0, 10.66.0.1/24, UDP 51820)"
WG_NET=$(grep '^HPS_WG_NETWORK=' .env | cut -d= -f2); WG_NET=${WG_NET:-10.66.0.0/24}
WG_IP=$(grep '^HPS_WG_SERVER_IP=' .env | cut -d= -f2); WG_IP=${WG_IP:-10.66.0.1}
WG_PORT=$(grep '^HPS_WG_PORT=' .env | cut -d= -f2); WG_PORT=${WG_PORT:-51820}
if [ ! -f /etc/wireguard/wg0.conf ]; then
  umask 077
  PRIV=$(wg genkey)
  cat > /etc/wireguard/wg0.conf <<WG
[Interface]
Address = $WG_IP/${WG_NET#*/}
ListenPort = $WG_PORT
PrivateKey = $PRIV
# Les conteneurs Docker joignent les routeurs avec l'adresse du VPS dans le tunnel
PostUp = iptables -t nat -A POSTROUTING -o %i -j MASQUERADE
PostDown = iptables -t nat -D POSTROUTING -o %i -j MASQUERADE
# Les pairs (routeurs) sont ajoutés automatiquement par HitProSpot (/etc/hitprospot/wg/peers.conf)
WG
fi
echo "net.ipv4.ip_forward=1" > /etc/sysctl.d/99-hitprospot.conf && sysctl -q -p /etc/sysctl.d/99-hitprospot.conf
systemctl enable --now wg-quick@wg0 >/dev/null
WG_PUB=$(wg show wg0 public-key)
sed -i -e "s|^HPS_WG_SERVER_PUBLIC_KEY=.*|HPS_WG_SERVER_PUBLIC_KEY=$WG_PUB|" .env
grep -q '^HPS_WG_ENDPOINT=.\+' .env || sed -i "s|^HPS_WG_ENDPOINT=.*|HPS_WG_ENDPOINT=$PUBLIC_IP|" .env

mkdir -p /etc/hitprospot/wg && chown 1000:1000 /etc/hitprospot/wg && chmod 700 /etc/hitprospot/wg
mkdir -p /var/backups/hitprospot && chown 1000:1000 /var/backups/hitprospot && chmod 700 /var/backups/hitprospot
install -m 755 deploy/hps-wg-sync.sh /usr/local/bin/hps-wg-sync
install -m 644 deploy/hps-wg-sync.path deploy/hps-wg-sync.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now hps-wg-sync.path >/dev/null

echo "==> Pare-feu (SSH, HTTP, HTTPS, WireGuard)"
ufw allow OpenSSH >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ufw allow "$WG_PORT"/udp >/dev/null
ufw --force enable >/dev/null

echo "==> Sauvegarde quotidienne de la base (03:30, 14 jours conservés)"
install -m 755 deploy/backup.sh /usr/local/bin/hps-backup
echo "30 3 * * * root HPS_DIR=$ROOT /usr/local/bin/hps-backup >/dev/null 2>&1" > /etc/cron.d/hitprospot-backup

echo "==> Construction et démarrage des conteneurs"
docker compose up -d --build
sleep 8
docker compose exec -T api python -m app.cli wg-peers >/dev/null || true

URL=$(grep '^HPS_PUBLIC_URL=' .env | cut -d= -f2)
echo
echo "====================================================================="
echo " HitProSpot est installé : $URL"
echo " WireGuard VPS : $PUBLIC_IP:$WG_PORT  (clé publique $WG_PUB)"
echo " Étape suivante : Tableau de bord > Routeurs > Ajouter, puis collez le"
echo " script de provisionnement dans le terminal du MikroTik."
echo "====================================================================="
