# Mise en service : MikroTik hAP ax² + Starlink + TP-Link EAP225 Outdoor

## Câblage

```
Starlink ──(câble Ethernet / adaptateur Starlink)──► ether1 (WAN) hAP ax²
hAP ax² ether2 ──► injecteur PoE du TP-Link EAP225 Outdoor ──► EAP225
hAP ax² ether3-5 / Wi-Fi du hAP : réseau d'administration (vous)
```

Starlink : en mode « bypass » le hAP reçoit une IP publique CGNAT ; sans bypass il est derrière le
routeur Starlink (double NAT). Les deux fonctionnent : c'est le MikroTik qui ouvre le tunnel
WireGuard vers le VPS, aucune redirection de port n'est nécessaire.

## 1. Préparer le routeur

1. Branchez-vous sur ether3 (ou le Wi-Fi par défaut du hAP), ouvrez **Winbox**.
2. **System > Packages > Check For Updates** : installez la dernière version stable RouterOS v7
   (**7.12 minimum** : les scripts d'expiration utilisent `:timestamp`).
3. **System > Users** : changez le mot de passe `admin`.
4. Gardez la configuration par défaut (ether1 = Internet, NAT et pare-feu déjà présents).

## 2. Relier le routeur au VPS (WireGuard + API)

1. Tableau de bord HitProSpot > **Routeurs > Ajouter** : nom, site, type *MikroTik RouterOS v7*.
   L'IP WireGuard (10.66.0.x), les clés et le mot de passe API sont générés automatiquement.
2. Cliquez **Script de provisionnement** et ouvrez le fichier `.rsc` téléchargé.
3. Winbox > **New Terminal** : collez tout le contenu, Entrée. Le script :
   * règle le fuseau `America/Port-au-Prince` et le client NTP (heure exacte = expiration exacte) ;
   * crée l'interface `wg-hps` et le pair vers le VPS (keepalive 25 s) ;
   * crée l'utilisateur API `hitprospot`, autorisé uniquement depuis `10.66.0.1` ;
   * active l'API REST (`www-ssl`) **seulement** sur le tunnel.
4. Vérifiez : `/interface wireguard peers print` → `last-handshake` récent.
5. Dans le tableau de bord : **Tester** → identité, version et heure du routeur s'affichent.
6. À cette 1re connexion, HitProSpot **épingle le certificat TLS** du routeur (empreinte SHA-256
   affichée sur la carte du routeur). Chaque connexion suivante vérifie que le routeur présente ce
   certificat exact : un autre certificat (interception, routeur remplacé) est refusé. Si vous
   régénérez volontairement le certificat `hps-api`, cliquez **Réinitialiser le certificat**.
   Comparez l'empreinte avec `/certificate print detail where name=hps-api` (champ `fingerprint`).

## 3. Créer le hotspot sur le port de l'EAP225

1. Retirez ether2 du bridge par défaut : `/interface bridge port remove [find interface=ether2]`
2. Tableau de bord > **Routeurs > Script hotspot** : interface clients `ether2`, Internet `ether1`,
   réseau `10.10.0.0/22` (≈ 1 000 clients). Téléchargez et collez le script dans le terminal.
3. Cliquez **Envoyer les forfaits** (profils `hps-…`) puis **Installer le portail**
   (le routeur télécharge lui-même les pages depuis le VPS).

## 4. Configurer le TP-Link EAP225 Outdoor

1. Mode **Standalone** (application Omada ou interface web), mot de passe administrateur changé.
2. SSID ouvert (sans mot de passe), par ex. `HitProSpot Wi-Fi` : c'est le portail captif qui
   contrôle l'accès.
3. Activez l'**isolation des clients** (option *Guest Network* / isolation selon le firmware) pour
   que les appareils ne se voient pas : ce trafic reste dans le point d'accès, le MikroTik ne peut
   pas le filtrer.
4. Laissez l'EAP225 en DHCP : il recevra une adresse du hotspot. Pour l'administrer ensuite,
   réservez son IP dans le DHCP et ajoutez-la en *IP Bindings* `type=bypassed` dans le hotspot.

## 5. Protéger le hotspot (fortement recommandé)

**Routeurs > Sécurité** :

1. **Lancer l'audit** : lecture seule de la configuration réelle (version RouterOS, NTP, scripts
   d'expiration, FastTrack, IPv6, services exposés, appareils exemptés du portail, MAC-Winbox).
2. **Script de protection des clients** : choisissez les options, téléchargez, relisez, collez
   dans le terminal. Il :
   * isole les clients des réseaux privés (antenne Starlink `192.168.100.1`, LAN d'administration,
     tunnel WireGuard, CGNAT) ;
   * ferme Winbox, SSH, API, FTP, Telnet et MAC-Winbox côté clients ;
   * bloque l'IPv6 sur l'interface clients (Starlink fournit de l'IPv6 : sans ce blocage un client
     contourne le portail captif, qui est IPv4) ;
   * désactive FastTrack (il contourne les limites de débit ; le hAP ax² supporte le débit Starlink
     sans FastTrack pour un hotspot) ;
   * limite les connexions TCP par client (abus, P2P) ;
   * détecte le partage de connexion (TTL 63/127 = paquets passés par un point d'accès mobile ou
     un routeur secondaire) : journalisé dans **Clients connectés > Tentatives refusées** ;
   * option : TTL = 1 vers les clients, qui empêche la plupart des repartages (peut gêner les VPN).
3. Relancez l'audit : tout doit être « Conforme ».

Le script n'est pas appliqué automatiquement à distance : une erreur de pare-feu poussée à travers
le tunnel pourrait couper l'administration.

### Codes liés à un appareil

Forfait > **Lier le code au 1er appareil** (avec 1 appareil par code) : à la 1re connexion, le
MikroTik enregistre l'adresse MAC dans le code (`mac-address`) ; tout autre appareil est refusé
et la tentative est journalisée. **Codes Wi-Fi > Délier l'appareil** libère le code (nouveau
téléphone). Les téléphones utilisent une adresse MAC privée **par réseau Wi-Fi**, stable sur ce
réseau ; seule l'option « adresse tournante » (certains Android/iOS récents) la change : demandez
au client de choisir « adresse fixe / privée » pour ce SSID.

Limites honnêtes : un appareil peut usurper l'adresse MAC d'un autre ; la détection TTL est une
probabilité, pas une preuve. Ces mesures découragent le partage, elles ne l'empêchent pas à 100 %.

## 6. Premier test

1. Générez 5 codes (forfait 1 heure) et imprimez-les.
2. Connectez un téléphone au SSID : le portail s'ouvre. Entrez un code ou scannez le QR du ticket.
3. Dans **Clients connectés**, le téléphone apparaît. Après la synchro (≤ 60 s), le code passe
   « Actif » avec sa date d'expiration et la vente est enregistrée.
4. Sur le routeur : `/system scheduler print where name~"hps-exp"` montre l'échéance.

## Expiration autonome (VPS non nécessaire)

HitProSpot installe sur le routeur quatre scripts (`/system script`) et un planificateur :

| Élément | Rôle |
|---|---|
| `hps-start` | appelé par le profil à la connexion : marque la 1re connexion, lie l'appareil si demandé, crée le planificateur `hps-exp-<code>` |
| `hps-expire` | à l'échéance : **désactive** le code (sans le supprimer), coupe la session, efface les cookies, note `expired=` |
| `hps-guard` (chaque minute + au démarrage) | filet de sécurité : expire tout code dont l'échéance est passée, et démarre les codes mis en attente |
| `hps-renew` | appelé par le VPS (`POST /rest/execute`) pour renouveler un code : repousse `xts=` et recrée le planificateur, réactive un code expiré, ou met de côté la durée (`add=`) d'un code pas encore utilisé |

Le commentaire de chaque code sert d'**historique persistant** (configuration du routeur, conservée
au redémarrage et après une coupure de courant) : `first=` (1re connexion), `xts=` (échéance,
secondes Unix), `mac=` (appareil lié), `expired=` (date d'expiration), `add=` (durée achetée en
renouvellement, ajoutée à la 1re connexion). Si le VPS est injoignable
pendant toute la validité d'un code, la vente et l'expiration sont enregistrées dès son retour,
puis le code est retiré du routeur. Aucun doublon : une vente par code.

**Heure** : le hAP ax² n'a pas de pile d'horloge. Après une coupure de courant il repart d'une date
fausse jusqu'à la synchronisation NTP. Tant que l'heure n'est pas synchronisée, un code qui se
connecte est mis **en attente** (`pend=`) au lieu de démarrer : il démarre (validité complète) dès
que NTP est synchronisé, et aucun code n'est expiré sur une heure fausse. Côté VPS, une date routeur
invraisemblable (avant 2024) est remplacée par l'heure du VPS. Vérifiez
`/system ntp client print` → `status: synchronized`.

## Points importants

* **Le VPS peut tomber** : les clients continuent de se connecter avec leurs codes et sont coupés
  à l'échéance. Seules la génération de nouveaux codes à distance et les statistiques attendent
  le retour du VPS. Les codes générés pendant une coupure du routeur lui sont envoyés automatiquement
  dès qu'il revient.
* **Appareils par code** = `shared-users` du profil. **Vitesse** = `rate-limit` (montant/descendant).
* Ne renommez ni ne supprimez les profils `hps-…`, les scripts `hps-start`, `hps-expire`,
  `hps-guard` ni les planificateurs `hps-exp-…` / `hps-guard` (le VPS les réinstalle toutes les 30 min).

## Dépannage

| Symptôme | Vérification |
|---|---|
| « connexion impossible » au test | `last-handshake` du pair WireGuard, UDP 51820 ouvert sur le VPS, `sudo wg show` sur le VPS |
| HTTP 401 | Mot de passe API différent : relancez le script de provisionnement |
| Portail non installé | Le routeur doit joindre l'URL publique du VPS ; `/tool fetch url=https://VOTRE_DOMAINE/api/health` |
| Expiration décalée | Fuseau horaire du routeur et NTP |
| Code « en attente » (`pend=`) | NTP non synchronisé : vérifiez l'accès Internet et `/system ntp client` |
| « certificat TLS différent du certificat épinglé » | Certificat `hps-api` régénéré ? Comparez l'empreinte puis **Réinitialiser le certificat**. Sinon, possible interception : n'acceptez pas |
