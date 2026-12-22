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

import re

from .base import format_ros_duration


# --- Scripts globaux installés sur chaque routeur (/system script) -------------------------
# Ils sont appelés comme des fonctions : [:parse [/system script get <nom> source]] avec
# des arguments nommés. Les codes sont alphanumériques (générés par HitProSpot) : pas
# d'échappement nécessaire dans les chaînes.

SCRIPT_POLICY = "read,write,policy,test"

HPS_START = r""":local id [/ip hotspot user find where name=$u]
:if ([:len $id] > 0) do={
  :local c [/ip hotspot user get $id comment]
  :if ([:len $m] > 0) do={
    :if ([:find $c "|mac="] = nil) do={
      /ip hotspot user set $id mac-address=$m
      :set c ($c . "|mac=" . $m)
      /ip hotspot user set $id comment=$c
    }
  }
  :if ([:find $c "|xts="] = nil) do={
    :local synced true
    :do { :if ([/system ntp client get status] != "synchronized") do={ :set synced false } } on-error={}
    :local d [/system clock get date]
    :local t [/system clock get time]
    :if ([:find $c "|first="] = nil) do={ :set c ($c . "|first=" . $d . " " . $t) }
    :local tv [:tonum $v]
    :local ap [:find $c "|add="]
    :if ($ap != nil) do={
      :local r [:pick $c ($ap + 5) [:len $c]]
      :local e [:find $r "|"]
      :if ($e != nil) do={ :set r [:pick $r 0 $e] }
      :set tv ($tv + [:tonum $r])
    }
    :if ($tv = 0) do={
      /ip hotspot user set $id comment=$c
    } else={
      :if ($synced) do={
        :local now ([:tonsec [:timestamp]] / 1000000000)
        :local sn ("hps-exp-" . $u)
        :if ([:len [/system scheduler find where name=$sn]] = 0) do={
          :local ev (":local f [:parse [/system script get hps-expire source]]; \$f u=\"" . $u . "\"")
          /system scheduler add name=$sn start-date=$d start-time=$t interval=[:totime $tv] on-event=$ev policy=read,write,policy,test comment="hitprospot expiry"
        }
        /ip hotspot user set $id comment=($c . "|xts=" . ($now + $tv))
        :log info ("hitprospot: code " . $u . " active")
      } else={
        :if ([:find $c "|pend="] = nil) do={ :set c ($c . "|pend=" . $v . "/" . $vs) }
        /ip hotspot user set $id comment=$c
        :log warning ("hitprospot: horloge non synchronisee, demarrage differe pour " . $u)
      }
    }
  }
}
"""

HPS_EXPIRE = r""":local id [/ip hotspot user find where name=$u]
:if ([:len $id] > 0) do={
  :local c [/ip hotspot user get $id comment]
  :if ([:find $c "|expired="] = nil) do={ :set c ($c . "|expired=" . [/system clock get date] . " " . [/system clock get time]) }
  /ip hotspot user set $id disabled=yes comment=$c
}
/ip hotspot active remove [find where user=$u]
/ip hotspot cookie remove [find where user=$u]
/system scheduler remove [find where name=("hps-exp-" . $u)]
:log info ("hitprospot: code " . $u . " expire")
"""

HPS_GUARD = r""":local synced true
:do { :if ([/system ntp client get status] != "synchronized") do={ :set synced false } } on-error={}
:if ($synced) do={
  :local now ([:tonsec [:timestamp]] / 1000000000)
  :local fe [:parse [/system script get hps-expire source]]
  :local fs [:parse [/system script get hps-start source]]
  :foreach id in=[/ip hotspot user find where disabled=no and comment~"^hps"] do={
    :local c [/ip hotspot user get $id comment]
    :local n [/ip hotspot user get $id name]
    :local p [:find $c "|xts="]
    :if ($p != nil) do={
      :local r [:pick $c ($p + 5) [:len $c]]
      :local e [:find $r "|"]
      :if ($e != nil) do={ :set r [:pick $r 0 $e] }
      :if ($now >= [:tonum $r]) do={ $fe u=$n }
    } else={
      :local q [:find $c "|pend="]
      :if ($q != nil) do={
        :local r [:pick $c ($q + 6) [:len $c]]
        :local e [:find $r "|"]
        :if ($e != nil) do={ :set r [:pick $r 0 $e] }
        :local s [:find $r "/"]
        $fs u=$n v=[:pick $r 0 $s] vs=[:pick $r ($s + 1) [:len $r]] m=""
      }
    }
  }
}
"""

# Renouvellement d'un code existant (appelé par le VPS via /execute) :
# - code expiré (|expired=) : réactivé « comme neuf », le décompte reprend à la prochaine connexion ;
# - code en cours (|xts=) : l'échéance est repoussée de v secondes (à partir de maintenant si déjà
#   dépassée) et le scheduler recréé ; refusé si l'horloge n'est pas synchronisée ;
# - code pas encore utilisé : le profil passe au nouveau forfait et la durée de l'ancien (ov) est
#   mise de côté (|add=) : à la 1re connexion, validité = nouveau forfait + durées déjà achetées.
# Le profil (vitesse) et les limites du nouveau forfait sont appliqués, les compteurs remis à zéro.
# Affiche le résultat : absent | reset | added | unsynced | extended=<epoch>
HPS_RENEW = r""":local res ""
:local id [/ip hotspot user find where name=$u]
:if ([:len $id] = 0) do={ :set res "absent" } else={
  :local c [/ip hotspot user get $id comment]
  :local base $c
  :local bp [:find $c "|"]
  :if ($bp != nil) do={ :set base [:pick $c 0 $bp] }
  :local mac ""
  :local mp [:find $c "|mac="]
  :if ($mp != nil) do={
    :local r [:pick $c ($mp + 5) [:len $c]]
    :local e [:find $r "|"]
    :if ($e != nil) do={ :set r [:pick $r 0 $e] }
    :set mac ("|mac=" . $r)
  }
  :local sn ("hps-exp-" . $u)
  :local xp [:find $c "|xts="]
  :if ([:find $c "|expired="] != nil) do={
    /system scheduler remove [find where name=$sn]
    /ip hotspot user set $id disabled=no profile=$p limit-uptime=$lu limit-bytes-total=$lb comment=($base . $mac)
    /ip hotspot user reset-counters $id
    :set res "reset"
  } else={
    :if ($xp != nil) do={
      :local synced true
      :do { :if ([/system ntp client get status] != "synchronized") do={ :set synced false } } on-error={}
      :if (!$synced) do={ :set res "unsynced" } else={
        :local now ([:tonsec [:timestamp]] / 1000000000)
        :local r [:pick $c ($xp + 5) [:len $c]]
        :local e [:find $r "|"]
        :if ($e != nil) do={ :set r [:pick $r 0 $e] }
        :local nx ([:tonum $r] + [:tonum $v])
        :if ($now > [:tonum $r]) do={ :set nx ($now + [:tonum $v]) }
        :local nc ([:pick $c 0 $xp] . [:pick $c ($xp + 5 + [:len $r]) [:len $c]] . "|xts=" . $nx)
        /system scheduler remove [find where name=$sn]
        :local ev (":local f [:parse [/system script get hps-expire source]]; \$f u=\"" . $u . "\"")
        /system scheduler add name=$sn start-date=[/system clock get date] start-time=[/system clock get time] interval=[:totime ($nx - $now)] on-event=$ev policy=read,write,policy,test comment="hitprospot expiry"
        /ip hotspot user set $id profile=$p limit-uptime=$lu limit-bytes-total=$lb comment=$nc
        /ip hotspot user reset-counters $id
        :set res ("extended=" . $nx)
      }
    } else={
      :local add [:tonum $ov]
      :local ap [:find $c "|add="]
      :local nc $c
      :if ($ap != nil) do={
        :local r [:pick $c ($ap + 5) [:len $c]]
        :local e [:find $r "|"]
        :if ($e != nil) do={ :set r [:pick $r 0 $e] }
        :set add ($add + [:tonum $r])
        :set nc ([:pick $c 0 $ap] . [:pick $c ($ap + 5 + [:len $r]) [:len $c]])
      }
      /ip hotspot user set $id profile=$p limit-uptime=$lu limit-bytes-total=$lb comment=($nc . "|add=" . $add)
      :set res "added"
    }
  }
}
:put $res
"""

ROUTER_SCRIPTS = {"hps-start": HPS_START, "hps-expire": HPS_EXPIRE, "hps-guard": HPS_GUARD, "hps-renew": HPS_RENEW}
GUARD_SCHEDULER = {"name": "hps-guard", "interval": "1m", "start-time": "startup",
                   "on-event": "/system script run hps-guard", "policy": SCRIPT_POLICY,
                   "comment": "hitprospot: expiration de secours"}


def on_login_script(validity_seconds: int, lock_mac: bool = False) -> str:
    """Script on-login du profil : démarre l'horloge d'expiration À LA 1re CONNEXION.

    Tout se passe sur le MikroTik (aucun appel au VPS) :
    - marque le code (comment) : |first=<date> |xts=<expiration epoch> [|mac=<mac>] ;
    - crée le scheduler hps-exp-<code> qui désactivera le code à l'échéance (hps-expire) ;
    - si l'horloge n'est pas synchronisée (coupure de courant, pas de NTP), le démarrage est
      différé (|pend=) et le script hps-guard le lance dès que l'heure est fiable ;
    - avec lock_mac, le code est lié à l'adresse MAC du 1er appareil (champ mac-address).
    À l'expiration, le code est DÉSACTIVÉ (pas supprimé) et marqué |expired= : cet historique
    persistant (configuration du routeur, conservé au redémarrage) permet au VPS d'enregistrer
    la vente même s'il était injoignable pendant toute la validité.
    """
    validity = format_ros_duration(validity_seconds) if validity_seconds > 0 else "0s"
    mac = '$"mac-address"' if lock_mac else '""'
    return (
        ':do {\n'
        '  :local f [:parse [/system script get hps-start source]]\n'
        f'  $f u=$user v={max(int(validity_seconds), 0)} vs="{validity}" m={mac}\n'
        '} on-error={ :log error ("hitprospot: script hps-start absent ou en erreur pour " . $user) }\n'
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


def provisioning_script_lan(
    *,
    router_name: str,
    server_ip: str,
    api_username: str,
    api_password: str,
    timezone: str,
) -> str:
    """Mode local (sans VPS) : l'API REST n'est ouverte qu'au mini-PC HitProSpot du réseau local."""
    return f"""# ==========================================================
# HitProSpot (mode local) - provisionnement du routeur "{router_name}"
# RouterOS v7 requis. A coller dans Winbox > New Terminal.
# Ce script : utilisateur API dedie, API REST (www-ssl) limitee a l'IP
# du mini-PC HitProSpot ({server_ip}), heure NTP. Aucun tunnel WireGuard.
# Le mini-PC doit etre sur le reseau d'administration, PAS sur le hotspot.
# ==========================================================
:log info "HitProSpot: provisionnement (mode local)..."

# --- Heure (indispensable pour l'expiration des codes) ---
/system clock set time-zone-autodetect=no time-zone-name={timezone}
/system ntp client set enabled=yes servers=time.cloudflare.com,pool.ntp.org

# --- Utilisateur API dedie, accepte uniquement depuis le mini-PC ---
:if ([:len [/user group find name=hitprospot]] = 0) do={{
  /user group add name=hitprospot policy=read,write,policy,test,api,rest-api,sensitive,ftp comment="HitProSpot"
}}
:if ([:len [/user find name={api_username}]] = 0) do={{
  /user add name={api_username} group=hitprospot password="{api_password}" address={server_ip}/32 comment="HitProSpot API"
}} else={{
  /user set [find name={api_username}] group=hitprospot password="{api_password}" address={server_ip}/32
}}

# --- API REST en HTTPS, accessible seulement depuis le mini-PC ---
:if ([:len [/certificate find name=hps-api]] = 0) do={{
  /certificate add name=hps-api common-name=hps-api days-valid=3650 key-usage=digital-signature,key-encipherment,tls-server
  /certificate sign hps-api
  :delay 10s
}}
/ip service set www-ssl certificate=hps-api disabled=no port=443 address={server_ip}/32

# --- Pare-feu : autoriser l'API depuis le mini-PC ---
/ip firewall filter remove [find comment="HitProSpot API"]
/ip firewall filter add chain=input src-address={server_ip} protocol=tcp dst-port=443 action=accept comment="HitProSpot API" place-before=0

:log info "HitProSpot: provisionnement termine (mode local)"
:put "HitProSpot: termine. Testez la connexion depuis Routeurs > Tester."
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
    if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", walled_garden_host):  # mode local : serveur joint par son IP
        walled = (f'/ip hotspot walled-garden ip add dst-address={walled_garden_host} protocol=tcp dst-port=80,443 '
                  f'action=accept comment="HitProSpot portail (mode local)"')
    else:
        walled = f'/ip hotspot walled-garden add dst-host={walled_garden_host} comment="HitProSpot portail / paiement"'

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
{walled}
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
