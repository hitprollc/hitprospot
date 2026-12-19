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
2. **System > Packages > Check For Updates** : installez la dernière version stable RouterOS v7.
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
3. Activez l'**isolation des clients** (Guest Network) pour que les appareils ne se voient pas.
4. Laissez l'EAP225 en DHCP : il recevra une adresse du hotspot. Pour l'administrer ensuite,
   réservez son IP dans le DHCP et ajoutez-la en *IP Bindings* `type=bypassed` dans le hotspot.

## 5. Premier test

1. Générez 5 codes (forfait 1 heure) et imprimez-les.
2. Connectez un téléphone au SSID : le portail s'ouvre. Entrez un code ou scannez le QR du ticket.
3. Dans **Clients connectés**, le téléphone apparaît. Après la synchro (≤ 60 s), le code passe
   « Actif » avec sa date d'expiration et la vente est enregistrée.
4. Sur le routeur : `/system scheduler print where name~"hps-exp"` montre l'échéance.

## Points importants

* **Heure** : l'expiration repose sur l'horloge du routeur. Le hAP ne garde pas l'heure sans
  alimentation ; au redémarrage il la récupère par NTP via Starlink. Vérifiez
  `/system ntp client print` → `status: synchronized`.
* **Le VPS peut tomber** : les clients continuent de se connecter avec leurs codes et sont coupés
  à l'échéance. Seules la génération de nouveaux codes à distance et les statistiques attendent
  le retour du VPS. Les codes générés pendant une coupure du routeur lui sont envoyés automatiquement
  dès qu'il revient.
* **Appareils par code** = `shared-users` du profil. **Vitesse** = `rate-limit` (montant/descendant).
* Ne renommez pas les profils `hps-…` ni les schedulers `hps-exp-…` sur le routeur.

## Dépannage

| Symptôme | Vérification |
|---|---|
| « connexion impossible » au test | `last-handshake` du pair WireGuard, UDP 51820 ouvert sur le VPS, `sudo wg show` sur le VPS |
| HTTP 401 | Mot de passe API différent : relancez le script de provisionnement |
| Portail non installé | Le routeur doit joindre l'URL publique du VPS ; `/tool fetch url=https://VOTRE_DOMAINE/api/health` |
| Expiration décalée | Fuseau horaire du routeur et NTP |
