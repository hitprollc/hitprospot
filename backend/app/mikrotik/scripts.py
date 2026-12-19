"""Scripts RouterOS générés par HitProSpot.

L'expiration est entièrement gérée PAR LE MIKROTIK :
- À la 1re connexion d'un code, le script on-login du profil crée un scheduler
  `hps-exp-<code>` dont l'intervalle = durée de validité du forfait.
- Quand le scheduler se déclenche, il coupe la session, supprime les cookies,
  supprime l'utilisateur et se supprime lui-même.
- Le quota (limit-bytes-total) et le temps cumulé (limit-uptime) sont appliqués
  nativement par le hotspot.
Le VPS n'est donc pas nécessaire pour couper les clients. Il ne sert qu'à
gérer, vendre et superviser (et sert de filet de sécurité lors de la synchro).
"""
from __future__ import annotations

from .base import format_ros_duration


def on_login_script(validity_seconds: int) -> str:
    """Script exécuté par le hotspot à chaque connexion d'un utilisateur du profil."""
    if validity_seconds <= 0:
        return (
            ':local u $user\n'
            ':local c [/ip hotspot user get [find where name=$u] comment]\n'
            ':if ([:find $c "|first="] = nil) do={\n'
            '  /ip hotspot user set [find where name=$u] comment=($c . "|first=" . [/system clock get date] . " " . [/system clock get time])\n'
            '}\n'
        )
    validity = format_ros_duration(validity_seconds)
    return (
        ":local u $user\n"
        ':local sn ("hps-exp-" . $u)\n'
        ":if ([:len [/system scheduler find where name=$sn]] = 0) do={\n"
        '  :local ev ("/ip hotspot active remove [find where user=\\"" . $u . "\\"]; '
        '/ip hotspot cookie remove [find where user=\\"" . $u . "\\"]; '
        '/ip hotspot user remove [find where name=\\"" . $u . "\\"]; '
        '/system scheduler remove [find where name=\\"" . $sn . "\\"]")\n'
        f"  /system scheduler add name=$sn start-date=[/system clock get date] start-time=[/system clock get time] interval={validity} on-event=$ev policy=read,write,policy,test comment=\"hitprospot expiry\"\n"
        "  :delay 2s\n"
        "  :local nr [/system scheduler get [find where name=$sn] next-run]\n"
        "  :local c [/ip hotspot user get [find where name=$u] comment]\n"
        '  /ip hotspot user set [find where name=$u] comment=($c . "|first=" . [/system clock get date] . " " . [/system clock get time] . "|exp=" . $nr)\n'
        "}\n"
    )


def provisioning_script(
    *,
    router_name: str,
    router_wg_private_key: str,
    router_wg_ip: str,
    wg_prefix: int,
    server_public_key: str,
    server_endpoint: str,
    server_port: int,
    server_wg_ip: str,
    wg_network: str,
    api_username: str,
    api_password: str,
    timezone: str,
) -> str:
    """Script à coller dans le terminal du MikroTik (Winbox > New Terminal) pour le relier au VPS."""
    return f"""# ==========================================================
# HitProSpot - provisionnement du routeur "{router_name}"
# RouterOS v7 requis. A coller dans Winbox > New Terminal.
# Ce script : tunnel WireGuard vers le VPS, utilisateur API dédié,
# API REST (www-ssl) limitée au tunnel, heure NTP.
# ==========================================================
:log info "HitProSpot: provisionnement..."

# --- Heure (indispensable pour l'expiration des codes) ---
/system clock set time-zone-autodetect=no time-zone-name={timezone}
/system ntp client set enabled=yes servers=time.cloudflare.com,pool.ntp.org

# --- Tunnel WireGuard vers le VPS (le routeur initie : compatible CGNAT Starlink) ---
:if ([:len [/interface wireguard find name=wg-hps]] = 0) do={{
  /interface wireguard add name=wg-hps listen-port=13231 private-key="{router_wg_private_key}" comment="HitProSpot"
}} else={{
  /interface wireguard set [find name=wg-hps] private-key="{router_wg_private_key}"
}}
/interface wireguard peers remove [find interface=wg-hps]
/interface wireguard peers add interface=wg-hps public-key="{server_public_key}" endpoint-address={server_endpoint} endpoint-port={server_port} allowed-address={wg_network} persistent-keepalive=25s comment="HitProSpot VPS"
/ip address remove [find interface=wg-hps]
/ip address add address={router_wg_ip}/{wg_prefix} interface=wg-hps comment="HitProSpot"

# --- Utilisateur API dédié, accepté uniquement depuis le VPS ---
:if ([:len [/user group find name=hitprospot]] = 0) do={{
  /user group add name=hitprospot policy=read,write,policy,test,api,rest-api,sensitive,ftp comment="HitProSpot"
}}
:if ([:len [/user find name={api_username}]] = 0) do={{
  /user add name={api_username} group=hitprospot password="{api_password}" address={server_wg_ip}/32 comment="HitProSpot API"
}} else={{
  /user set [find name={api_username}] group=hitprospot password="{api_password}" address={server_wg_ip}/32
}}

# --- API REST en HTTPS, accessible seulement via le tunnel ---
:if ([:len [/certificate find name=hps-api]] = 0) do={{
  /certificate add name=hps-api common-name=hps-api days-valid=3650 key-usage=digital-signature,key-encipherment,tls-server
  /certificate sign hps-api
  :delay 10s
}}
/ip service set www-ssl certificate=hps-api disabled=no port=443 address={wg_network}

# --- Pare-feu : autoriser l'API depuis le tunnel ---
:if ([:len [/ip firewall filter find comment="HitProSpot API"]] = 0) do={{
  /ip firewall filter add chain=input in-interface=wg-hps protocol=tcp dst-port=443 action=accept comment="HitProSpot API" place-before=0
}}

:log info "HitProSpot: provisionnement termine"
:put "HitProSpot: termine. Verifiez /interface wireguard peers (last-handshake)."
"""


def hotspot_setup_script(
    *,
    lan_interface: str,
    wan_interface: str,
    network_cidr: str,
    gateway_ip: str,
    pool_range: str,
    dns_name: str,
    server_name: str,
    walled_garden_host: str,
) -> str:
    """Création du hotspot sur l'interface reliée au point d'accès (ex : ether2 -> TP-Link EAP225)."""
    prefix = network_cidr.split("/")[1]
    network = network_cidr.split("/")[0]
    return f"""# ==========================================================
# HitProSpot - creation du hotspot "{server_name}"
# Interface clients : {lan_interface} (ex : port relie au TP-Link EAP225)
# Interface Internet : {wan_interface} (Starlink)
# ATTENTION : retirez d'abord {lan_interface} du bridge par defaut si necessaire :
#   /interface bridge port remove [find interface={lan_interface}]
# ==========================================================
/ip pool add name=hps-pool ranges={pool_range}
/ip address add address={gateway_ip}/{prefix} interface={lan_interface} comment="HitProSpot hotspot"
/ip dhcp-server add name=hps-dhcp interface={lan_interface} address-pool=hps-pool lease-time=1h
/ip dhcp-server network add address={network}/{prefix} gateway={gateway_ip} dns-server={gateway_ip} comment="HitProSpot"
/ip dns set allow-remote-requests=yes servers=1.1.1.1,8.8.8.8

/ip hotspot profile add name=hps-profile hotspot-address={gateway_ip} dns-name={dns_name} html-directory=hotspot login-by=http-chap,http-pap,cookie,mac-cookie http-cookie-lifetime=1d
/ip hotspot add name={server_name} interface={lan_interface} address-pool=hps-pool profile=hps-profile addresses-per-mac=2 disabled=no
/ip hotspot walled-garden add dst-host={walled_garden_host} comment="HitProSpot portail / paiement"
/ip hotspot walled-garden add dst-host=*moncashbutton.digicelgroup.com comment="MonCash"
# Paiements en ligne accessibles avant connexion (Stripe, PayPal, Cash App / Square)
:foreach h in={{"*.stripe.com";"*.stripe.network";"*.paypal.com";"*.paypalobjects.com";"*.squareup.com";"*.squarecdn.com";"square.link";"*.cash.app"}} do={{
  /ip hotspot walled-garden add dst-host=$h comment="HitProSpot paiement"
}}

:if ([:len [/ip firewall nat find comment="HitProSpot masquerade"]] = 0) do={{
  /ip firewall nat add chain=srcnat out-interface={wan_interface} action=masquerade comment="HitProSpot masquerade"
}}
:put "HitProSpot: hotspot cree. Poussez ensuite le portail captif depuis le tableau de bord."
"""
