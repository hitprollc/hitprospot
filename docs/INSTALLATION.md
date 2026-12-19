# Installation et déploiement (VPS Ubuntu)

## 1. Prérequis

* VPS Ubuntu 22.04 ou 24.04, 1 vCPU / 2 Go RAM minimum (2 vCPU / 4 Go pour plusieurs milliers de clients).
* IP publique fixe. Recommandé : un nom de domaine (ex. `hotspot.mondomaine.com`) avec un
  enregistrement **A** vers l'IP du VPS, pour le HTTPS automatique.
* Ports ouverts chez l'hébergeur : 22/tcp, 80/tcp, 443/tcp, **51820/udp** (WireGuard).

## 2. Récupérer le code depuis GitHub

Le dépôt `hitprollc/hitprospot` est **privé** : le VPS doit s'identifier auprès de GitHub.
La méthode recommandée est une **clé de déploiement** (accès en lecture seule à ce dépôt uniquement).

### 2.1 Créer la clé sur le VPS

Connectez-vous au VPS avec votre utilisateur habituel (pas `root`), puis :

```bash
sudo apt-get update && sudo apt-get install -y git
ssh-keygen -t ed25519 -C "hitprospot-vps" -f ~/.ssh/hitprospot_deploy -N ""
cat ~/.ssh/hitprospot_deploy.pub
```

### 2.2 Ajouter la clé sur GitHub

1. Ouvrez https://github.com/hitprollc/hitprospot/settings/keys
2. **Add deploy key** → titre `VPS HitProSpot`, collez la ligne affichée par `cat` (commence par `ssh-ed25519`).
3. Laissez **Allow write access** décoché (le VPS ne fait que lire). **Add key**.

### 2.3 Cloner le dépôt

```bash
cat >> ~/.ssh/config <<'CFG'
Host github-hitprospot
  HostName github.com
  User git
  IdentityFile ~/.ssh/hitprospot_deploy
  IdentitiesOnly yes
CFG
chmod 600 ~/.ssh/config

sudo mkdir -p /opt/hitprospot && sudo chown $USER:$USER /opt/hitprospot
git clone git@github-hitprospot:hitprollc/hitprospot.git /opt/hitprospot
cd /opt/hitprospot
```

À la première connexion, tapez `yes` pour accepter l'empreinte de github.com.

> Alternative sans clé SSH : créez un *fine-grained personal access token* (GitHub → Settings →
> Developer settings) limité au dépôt `hitprospot` avec l'autorisation **Contents : Read-only**, puis
> `git clone https://github.com/hitprollc/hitprospot.git /opt/hitprospot` en le donnant comme mot de passe.

## 3. Lancer l'installation

```bash
sudo bash deploy/install.sh
```

Le script (relançable sans risque) :

1. installe Docker, WireGuard et le pare-feu UFW ;
2. demande le domaine, l'e-mail et le mot de passe administrateur, active ou non le mode démo ;
3. génère `.env` avec des secrets aléatoires (fichier en `chmod 600`) ;
4. crée l'interface WireGuard `wg0` (10.66.0.1/24, UDP 51820) et le service qui ajoute
   automatiquement chaque nouveau routeur ;
5. ouvre le pare-feu (SSH, HTTP, HTTPS, WireGuard) ;
6. programme une sauvegarde quotidienne de la base (`/var/backups/hitprospot`, 14 jours) ;
7. construit et démarre les conteneurs.

Ouvrez ensuite l'URL affichée et connectez-vous avec l'administrateur.

## 4. Passer de la démo à la production

1. Dans `.env` : `HPS_DEMO_MODE=false`.
2. `docker compose up -d` pour redémarrer.
3. Supprimez le routeur « hAP ax² Démo » dans **Routeurs** (ses codes et ventes fictives partent avec lui).
4. Ajoutez votre vrai routeur (voir [MIKROTIK.md](MIKROTIK.md)).

## 5. Configurer les intégrations (MonCash, NatCash, WireGuard, URL publique)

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
   puis passez le mode à `live`.

### NatCash

Natcom fournit l'URL de l'API, la clé et le secret après signature du contrat marchand : saisissez-les
dans **Intégrations > NatCash**. Le dialogue avec l'API NatCash reste à finaliser avec leur
documentation (`backend/app/payments/natcash.py`, méthodes `create`, `verify` et `test`).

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

Chaque évolution arrive sur GitHub sous forme de **Pull Request**. Une fois la Pull Request
fusionnée (*Merge*) dans `main`, sur le VPS :

```bash
cd /opt/hitprospot
sudo bash deploy/update.sh
```

Le script sauvegarde la base, récupère la dernière version de `main` (`git pull`), reconstruit les
conteneurs ; les migrations de base de données s'appliquent automatiquement au démarrage.
Vos réglages (`.env`) ne sont jamais écrasés : ce fichier n'est pas dans le dépôt.

## 7. Exploitation courante

| Action | Commande (dans /opt/hitprospot) |
|---|---|
| État des services | `docker compose ps` |
| Journaux | `docker compose logs -f api worker` |
| Redémarrer | `docker compose restart` |
| Mettre à jour depuis GitHub | `sudo bash deploy/update.sh` |
| Sauvegarde manuelle | `sudo HPS_DIR=$PWD hps-backup` |
| Restaurer | `docker compose exec -T db pg_restore -U hitprospot -d hitprospot --clean < fichier.dump` |
| Réinitialiser un admin | `docker compose exec api python -m app.cli create-admin email@x.com NouveauMotDePasse` |
| Synchro immédiate | `docker compose exec api python -m app.cli sync` |
| Tunnels WireGuard | `sudo wg show` |

Copiez régulièrement `/var/backups/hitprospot` hors du VPS (ordinateur, stockage cloud).
