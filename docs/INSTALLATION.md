# Installation et déploiement (VPS Ubuntu)

Ce guide couvre une installation neuve sur un VPS Ubuntu dédié et les mises à jour d'une instance existante. Pour un essai local, voir [DEVELOPPEMENT.md](DEVELOPPEMENT.md). L'installateur VPS configure WireGuard, le pare-feu et Docker : ne le lancez pas sur un serveur partagé sans vérifier les conflits de ports et de réseau.

## 1. Prérequis

* VPS Ubuntu 22.04 ou 24.04, 1 vCPU / 2 Go RAM minimum (2 vCPU / 4 Go conseillés pour une installation plus importante).
* Accès SSH et utilisateur avec `sudo`.
* IPv4 publique joignable, idéalement fixe ; un domaine dédié (ex. `hotspot.mondomaine.com`) avec un enregistrement A pointant vers le VPS.
* Ports autorisés chez l'hébergeur : SSH (22/tcp par défaut), 80/tcp, 443/tcp, 51820/udp (WireGuard, par défaut).
* MikroTik sous RouterOS v7 avec Internet fonctionnel ; le point d'accès TP-Link doit rester en mode pont/AP, sans NAT ni DHCP propre sur le réseau clients.
* En production, utilisez HTTPS et des identifiants uniques. N'exposez pas directement l'API REST ou Winbox du MikroTik à Internet.

## 2. Récupérer le code depuis GitHub

Connectez-vous au VPS avec votre utilisateur habituel (pas root).

```bash
sudo apt-get update
sudo apt-get install -y git ca-certificates
sudo mkdir -p /opt/hitprospot
sudo chown "$(id -u):$(id -g)" /opt/hitprospot
git clone https://github.com/hitprollc/hitprospot.git /opt/hitprospot
cd /opt/hitprospot
```

Si le dépôt est public, aucune connexion GitHub ni clé de déploiement n'est nécessaire. S'il est privé ou si sa visibilité change, utilisez un accès autorisé en lecture seule (méthode SSH ci-dessous). Ne placez jamais de jeton d'accès dans l'URL du dépôt.

<details>
<summary>Alternative : clé SSH de déploiement pour un dépôt privé</summary>

```bash
install -d -m 700 ~/.ssh
ssh-keygen -t ed25519 -C "hitprospot-vps" -f ~/.ssh/hitprospot_deploy -N ""
cat ~/.ssh/hitprospot_deploy.pub
```

Dans [Settings > Deploy keys](https://github.com/hitprollc/hitprospot/settings/keys), ajoutez uniquement la clé publique et laissez **Allow write access** décoché. Vérifiez l'empreinte SSH de GitHub auprès de sa documentation officielle avant de l'accepter.

```bash
cat >> ~/.ssh/config <<'CFG'
Host github-hitprospot
  HostName github.com
  User git
  IdentityFile ~/.ssh/hitprospot_deploy
  IdentitiesOnly yes
CFG
chmod 600 ~/.ssh/config
git clone git@github-hitprospot:hitprollc/hitprospot.git /opt/hitprospot
cd /opt/hitprospot
```

</details>

Si HitProSpot est déjà installé, ne clonez pas par-dessus son répertoire. Lorsque le dépôt est public, vous pouvez remplacer l'ancienne URL SSH par HTTPS en tant que propriétaire du dossier :

```bash
cd /opt/hitprospot
git remote -v
git remote set-url origin https://github.com/hitprollc/hitprospot.git
git fetch origin
```

Puis suivez la section 6 pour la mise à jour. Conservez le fichier `.env`, les sauvegardes et les clés WireGuard.

## 3. Lancer l'installation

```bash
sudo bash deploy/install.sh
```

Le script conserve le fichier `.env` existant. Il modifie néanmoins des paramètres du serveur (pare-feu, réseau et services système) : vérifiez et sauvegardez votre configuration avant de le relancer. Il :

1. installe Docker, WireGuard et le pare-feu UFW ;
2. demande le domaine, l'e-mail et le mot de passe administrateur, active ou non le mode démo ;
3. génère `.env` avec des secrets aléatoires (fichier en `chmod 600`) ;
4. crée l'interface WireGuard `wg0` (10.66.0.1/24, UDP 51820) et le service qui ajoute
   automatiquement chaque nouveau routeur ;
5. ouvre le pare-feu (SSH, HTTP, HTTPS, WireGuard) ;
6. programme une sauvegarde quotidienne de la base (`/var/backups/hitprospot`, 14 jours) ;
7. construit et démarre les conteneurs.

Lors des questions de configuration :

* Domaine : saisissez le nom DNS déjà pointé vers le VPS, sans `https://`.
* E-mail : votre adresse administrateur.
* Mot de passe : utilisez le mot de passe aléatoire proposé ou un mot de passe unique compatible avec le script (lettres/chiffres, 16 caractères ou plus). Le script affiche les identifiants dans le terminal : ne partagez pas cette sortie.
* Mode démonstration : `false` pour une installation réelle, `true` pour un essai avec des données fictives.

Vérifiez ensuite les services (ajoutez `sudo` aux commandes Docker si votre compte n'a pas accès au démon) :

```bash
sudo docker compose ps
sudo docker compose logs --tail=80 api worker caddy
curl -fsS https://VOTRE_DOMAINE/api/health
sudo wg show
```

L'API de santé doit répondre avec `status: ok` ; vérifiez aussi `demo_mode: false` pour la production. Ouvrez ensuite l'URL affichée par l'installateur et connectez-vous avec l'administrateur. L'accès par IP en HTTP est réservé aux essais sur un réseau sûr, pas à un déploiement public.

### Connecter Starlink et le MikroTik

1. Starlink → port WAN du MikroTik (Ethernet intégré ou adaptateur adapté au kit).
2. Port LAN clients du MikroTik → injecteur PoE compatible → point d'accès TP-Link.
3. Gardez un port ou réseau séparé pour l'administration. Sauvegardez la configuration du routeur avant d'appliquer les scripts.
4. Dans HitProSpot : **Routeurs > Ajouter**, puis téléchargez le script de provisionnement et appliquez-le dans Winbox. Vérifiez le handshake WireGuard et le test API.
5. Créez le hotspot, envoyez les forfaits et installez le portail selon [MIKROTIK.md](MIKROTIK.md). Testez les accès à administration, l'isolation clients, le débit et l'expiration avec un vrai téléphone. Ne branchez pas les clients sur le réseau administratif.

WireGuard sert à joindre le routeur derrière Starlink depuis le VPS. Le trafic Internet des clients sort normalement via Starlink, sans transiter par le VPS. Un serveur local peut joindre directement RouterOS, mais un installateur local de production distinct, sans WireGuard, n'est pas fourni par cette version.

### Mode local : mini-PC sans VPS

Alternative au VPS : HitProSpot tourne sur un mini-PC (Ubuntu 22.04/24.04, 4 Go de RAM, SSD)
branché au réseau d'administration du MikroTik. Pas de VPS, pas de WireGuard ; l'API REST du
MikroTik n'est ouverte qu'à l'IP du mini-PC.

```
Starlink ── MikroTik ether1 (WAN)
            ├─ ether2 : hotspot → TP-Link EAP225 → clients
            └─ ether3 (bridge LAN 192.168.88.0/24) → mini-PC 192.168.88.10 (IP fixe)
```

```bash
git clone https://github.com/hitprollc/hitprospot.git && cd hitprospot
sudo bash deploy/install.sh --local
```

Le script demande l'IP fixe du mini-PC (réservez-la dans *IP > DHCP Server > Leases > Make
Static*), configure `HPS_DEPLOY_MODE=local`, et Caddy sert :

* l'administration en HTTPS sur `https://<IP du mini-PC>` (certificat de l'autorité interne de
  Caddy : acceptez l'avertissement du navigateur la première fois) ;
* les pages des clients (portail, achat, statut) en HTTP sur le réseau local.

Ensuite : *Routeurs* > *Ajouter* avec l'IP locale du MikroTik (ex. `192.168.88.1`), puis collez le
**script de provisionnement** (utilisateur API + `www-ssl` limité à l'IP du mini-PC, sans tunnel)
et le **script hotspot** (le portail du mini-PC est ajouté au walled garden). Dans le script
*Sécurité*, une exception laisse les clients joindre le portail du mini-PC en HTTP malgré
l'isolation des réseaux privés.

Limites du mode local :

* Paiements en ligne : le mini-PC n'a pas d'adresse publique, donc aucun webhook entrant. Les
  retours navigateur passent sur le réseau local et la confirmation repose sur la revérification
  périodique auprès du fournisseur : à valider avec de vrais identifiants avant de les proposer.
  Vente par codes imprimés, revendeurs et renouvellement fonctionnent sans Internet entrant.
* Accès à distance : l'administration n'est joignable que depuis le réseau local (ou un VPN
  de votre choix).
* Mini-PC éteint ou en panne : les codes déjà activés continuent d'expirer sur le MikroTik
  (scripts `hps-expire`) ; ventes et synchronisation reprennent au redémarrage.
* Sauvegardes : activez la copie S3 (*Sauvegardes*), le mini-PC étant le seul exemplaire des
  données.

Passer d'un mode à l'autre : chaque routeur a son propre *Accès* (WireGuard ou réseau local) dans
sa fiche ; le mode de l'installation se règle par `HPS_DEPLOY_MODE` et `COMPOSE_FILE` dans `.env`.

## 4. Passer de la démo à la production

1. Dans `.env` : `HPS_DEMO_MODE=false`.
2. `sudo docker compose up -d --force-recreate api worker` pour appliquer les variables d'environnement.
3. Sur une installation de test uniquement, sauvegardez puis supprimez le routeur « hAP ax² Démo » dans **Routeurs**. Vérifiez les données fictives restantes avant de commencer des ventes réelles.
4. Ajoutez votre vrai routeur (voir [MIKROTIK.md](MIKROTIK.md)).

## 5. Configurer les intégrations et les paiements

> **Avant d'encaisser de l'argent réel :** gardez les paiements en ligne désactivés jusqu'à validation complète en sandbox, y compris les interruptions de transaction et la remise effective du voucher. Le code actuel peut enregistrer un paiement avant d'avoir créé son voucher ; ce scénario doit être corrigé et testé avant un passage en production.

Toutes les clés API se règlent dans le tableau de bord : **Intégrations** (réservé aux administrateurs).
Les secrets sont chiffrés en base et ne sont jamais réaffichés (seuls les 4 derniers caractères).
Chaque champ indique son origine : *Tableau de bord*, *Fichier .env* ou *Non défini* ;
la valeur du tableau de bord est prioritaire, **Effacer** revient à celle du `.env`.

### MonCash

1. Ouvrez un compte marchand MonCash Business (Digicel) et récupérez *Client ID* et *Client Secret*.
2. Dans le portail marchand, déclarez l'URL de retour affichée dans **Intégrations > MonCash**
   (`https://VOTRE_DOMAINE/api/public/payments/moncash/return`).
3. **Intégrations > MonCash** : mode `sandbox`, Client ID, Client Secret → **Enregistrer**,
   puis **Tester la connexion** (demande un jeton à MonCash).
4. **Portail captif** → activer « Achat en ligne » et MonCash. Faites un achat test en sandbox,
   puis ne passez à `live` qu'après correction des risques et validation de bout en bout.

### NatCash (non opérationnel)

Natcom ne publie pas de documentation d'API marchande : elle est remise après signature du contrat.
Aucun appel n'a donc été inventé : NatCash est marqué **Non opérationnel** et n'est **jamais proposé
aux clients**, même activé. Dès réception de la documentation officielle, l'intégration se termine
dans `backend/app/payments/natcash.py` (`create`, `verify`, `test`, puis `operational = True`).

### Sécurité des paiements

* Le statut « payé » vient toujours d'une **vérification serveur** auprès du fournisseur (montant,
  devise, référence de commande), jamais des paramètres de l'URL de retour.
* Un paiement confirmé donne droit à **un seul code** : la confirmation, la création du code et la
  vente sont enregistrées dans une même transaction, avec verrou contre les retours simultanés.
* Une même transaction fournisseur ne peut pas valider deux commandes.
* La page qui affiche le code est réservée au navigateur de l'acheteur (jeton secret). S'il l'a
  fermée, il retrouve son code avec le numéro de téléphone utilisé pour payer.
* **Paiements en ligne > Réconciliation** liste les anomalies (payé sans code, code non envoyé au
  routeur, attente prolongée, erreurs) ; le worker les rattrape automatiquement chaque minute.
  **Historique** montre chaque étape d'une commande.

### Stripe, PayPal, Cash App (paiements en USD)

Les forfaits doivent avoir un **prix USD** pour être proposés avec ces moyens de paiement.

| Fournisseur | Où trouver les identifiants | Dans Intégrations |
|---|---|---|
| Stripe (carte, Apple Pay, Google Pay) | dashboard.stripe.com > Developers > API keys | Clé secrète `sk_test_…` puis `sk_live_…` |
| PayPal | developer.paypal.com > Apps & Credentials | Mode, Client ID, Client Secret |
| Cash App Pay (via Square) | developer.squareup.com > Applications > Credentials et Locations | Mode, Access token, Location ID |

Après **Enregistrer**, utilisez **Tester la connexion**, puis activez le moyen de paiement dans
**Portail captif**. Le client est redirigé vers la page de paiement du fournisseur puis revient sur
HitProSpot où son code Wi-Fi s'affiche. S'il ferme la page avant le retour, le worker revérifie les
paiements en attente pendant 2 heures, et le bouton **Vérifier** (menu Paiements en ligne) le fait
à la demande. Le script hotspot ajoute les domaines de ces fournisseurs au *walled garden* pour que
le paiement soit possible avant d'être connecté. Sur un routeur déjà configuré, ajoutez-les à la main :
`*.stripe.com`, `*.stripe.network`, `*.paypal.com`, `*.paypalobjects.com`, `*.squareup.com`,
`*.squarecdn.com`, `square.link`, `*.cash.app`.

### Zelle (validation manuelle)

Zelle ne propose pas d'API aux marchands. Renseignez dans **Intégrations > Zelle** le destinataire
(e-mail ou téléphone), le nom affiché et des instructions. Le client voit le montant, le destinataire
et la référence de commande à mettre en mémo, envoie l'argent depuis son application bancaire puis
déclare son nom et le numéro de confirmation. La commande apparaît en orange dans
**Paiements en ligne** : vérifiez la réception dans votre banque, puis **Valider** (le code Wi-Fi est
créé et s'affiche automatiquement chez le client) ou **Refuser**.

### WireGuard et URL publique

`install.sh` remplit automatiquement ces valeurs dans `.env`. Modifiez-les dans **Intégrations** si
vous changez de domaine ou d'adresse IP : les nouveaux scripts de provisionnement des routeurs les
utilisent immédiatement.

## 6. Mettre à jour depuis GitHub

Une fois les modifications disponibles sur la branche `main`, vérifiez que votre instance utilise cette branche et que le dossier ne contient pas de changements locaux. Faites une sauvegarde hors du VPS avant toute mise à jour :

```bash
cd /opt/hitprospot
git status --short
sudo HPS_DIR=/opt/hitprospot /usr/local/bin/hps-backup
```

Vérifiez que la sauvegarde est non vide et copiez-la en lieu sûr. Si elle échoue, arrêtez la procédure. Exécutez ensuite :

```bash
cd /opt/hitprospot
sudo bash deploy/update.sh
```

Le script tente une sauvegarde, récupère la dernière version de `main` (`git pull --ff-only`), reconstruit les conteneurs et affiche leur état. Les migrations s'exécutent au démarrage de l'API. Le script peut continuer si sa sauvegarde échoue : la sauvegarde manuelle préalable est donc importante. Il ne remplace pas le fichier `.env`.

Après la mise à jour, vérifiez les journaux, `/api/health`, l'accès au tableau de bord, la connexion MikroTik et un voucher de test. Ne revenez pas à une version antérieure sans vérifier la compatibilité du schéma PostgreSQL et disposer d'une sauvegarde.

> **Mise à jour 1.1 (audit de sécurité)** : migration automatique (aucune donnée perdue). Ensuite,
> dans **Routeurs**, cliquez **Synchroniser** sur chaque routeur : les nouveaux scripts
> d'expiration sont installés et le certificat du routeur est épinglé. RouterOS **7.12 minimum**.
> Le tableau de bord exige désormais HTTPS : sans domaine, `update.sh` ajoute
> `HPS_ALLOW_INSECURE_HTTP=true` pour ne pas vous bloquer, configurez un domaine dès que possible.
> Les sessions ouvertes sont déconnectées (nouveau format de jeton) : reconnectez-vous.

## 7. Exploitation courante

| Action | Commande (dans /opt/hitprospot) |
|---|---|
| État des services | `docker compose ps` |
| Journaux | `docker compose logs -f api worker` |
| Redémarrer | `docker compose restart` |
| Mettre à jour depuis GitHub | `sudo bash deploy/update.sh` |
| Sauvegarde manuelle | `sudo HPS_DIR=$PWD hps-backup` |
| Restaurer | Voir procédure ci-dessous (opération destructive) |
| Réinitialiser un admin | `docker compose exec api python -m app.cli create-admin email@x.com NouveauMotDePasse` |
| Retirer la 2FA d'un compte (téléphone perdu) | `docker compose exec api python -m app.cli reset-2fa email@x.com` |
| Synchro immédiate | `docker compose exec api python -m app.cli sync` |
| Tunnels WireGuard | `sudo wg show` |

Copiez régulièrement `/var/backups/hitprospot` hors du VPS (ordinateur, stockage cloud).

### Sauvegarde et restauration

Depuis le module 8, le menu **Sauvegardes** produit chaque jour une archive chiffrée `.hpsb`
(base + configurations MikroTik + clé `HPS_SECRET_KEY`), sur le serveur et sur S3 : voir
[UTILISATION.md, section 8](UTILISATION.md#8-sauvegardes-chiffrées). Le dump PostgreSQL en clair
(cron `hps-backup`, 03:30) est conservé pour compatibilité. Conservez en plus, hors du serveur :
la phrase secrète des sauvegardes, `.env`, `/etc/wireguard/wg0.conf` et `/etc/hitprospot/wg/`. Ne publiez ni fichiers de configuration réels, ni clés, ni scripts de provisionnement, ni dumps dans GitHub.

Une restauration écrase les données courantes. Testez d'abord sur une instance séparée, effectuez une nouvelle sauvegarde et arrêtez les services qui écrivent dans la base avant de restaurer.

Archive chiffrée `.hpsb` (recommandé) :

```bash
cd /opt/hitprospot
sudo cp hitprospot-AAAAMMJJ-HHMMSS-N.hpsb /var/backups/hitprospot/
sudo docker compose stop api worker
sudo docker compose run --rm -e HPS_RUN_MIGRATIONS=0 api python -m app.cli restore /backups/hitprospot-AAAAMMJJ-HHMMSS-N.hpsb
sudo docker compose up -d
```

La commande demande la phrase secrète, vérifie l'empreinte de chaque fichier, refuse une archive
créée par une version plus récente, puis demande de taper `RESTAURER`. Si la clé
`HPS_SECRET_KEY` du serveur diffère de celle de l'archive (nouveau serveur), récupérez-la avec
`python -m app.cli extract <archive> /tmp/hps-restore` et remplacez-la dans `.env` avant de
redémarrer. Le même dossier reçoit l'export `/export` de chaque MikroTik (`.rsc`).

Ancien dump PostgreSQL en clair :

```bash
cd /opt/hitprospot
sudo docker compose stop api worker
sudo docker compose exec -T db pg_restore --exit-on-error --clean --if-exists -U hitprospot -d hitprospot < fichier.dump
sudo docker compose up -d api worker
```

Vérifiez les migrations, le tableau de bord et les tunnels après restauration. Ne redémarrez pas l'application si la restauration échoue : inspectez d'abord les journaux.

### Dépannage rapide

| Symptôme | Vérification |
|---|---|
| Clonage refusé | Visibilité du dépôt, accès autorisé, URL HTTPS ou clé SSH |
| HTTPS indisponible | DNS A, ports 80/443, journaux Caddy |
| Conteneur API arrêté | `sudo docker compose logs --tail=100 api db` |
| MikroTik inaccessible | Port UDP WireGuard, `sudo wg show`, handshake côté routeur |
| Portail invisible | DHCP et mode AP, hotspot, résolution DNS, walled garden |
| Voucher non fonctionnel | Routeur en ligne, code effectivement envoyé, horloge/NTP, profils et sessions |

Ne désactivez pas le pare-feu ou les contrôles TLS pour résoudre un problème de connexion.

Compte verrouillé après trop d'échecs de connexion : attendez la fin du délai, ou réinitialisez le
mot de passe avec la commande `create-admin` ci-dessus (ce qui lève aussi le verrouillage).
Sécurité, protocole de validation sur MikroTik réel et risques restants : [SECURITE.md](SECURITE.md).
