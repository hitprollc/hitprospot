# Installation et déploiement (VPS Ubuntu)

## 1. Prérequis

* VPS Ubuntu 22.04 ou 24.04, 1 vCPU / 2 Go RAM minimum (2 vCPU / 4 Go pour plusieurs milliers de clients).
* IP publique fixe. Recommandé : un nom de domaine (ex. `hotspot.mondomaine.com`) avec un
  enregistrement **A** vers l'IP du VPS, pour le HTTPS automatique.
* Ports ouverts chez l'hébergeur : 22/tcp, 80/tcp, 443/tcp, **51820/udp** (WireGuard).

## 2. Copier le code sur le VPS

```bash
sudo mkdir -p /opt/hitprospot && sudo chown $USER /opt/hitprospot
# depuis votre ordinateur :
scp hitprospot.zip utilisateur@IP_DU_VPS:/opt/
# sur le VPS :
cd /opt && unzip hitprospot.zip    # ou : git clone <votre dépôt> hitprospot
cd /opt/hitprospot
```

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

## 5. Activer MonCash

1. Ouvrez un compte marchand MonCash Business (Digicel) et récupérez *Client ID* et *Client Secret*.
2. Dans le portail marchand, URL de retour : `https://VOTRE_DOMAINE/api/public/payments/moncash/return`.
3. Dans `.env` : `HPS_MONCASH_CLIENT_ID`, `HPS_MONCASH_CLIENT_SECRET`, `HPS_MONCASH_MODE=sandbox`
   (tests) puis `live`.
4. `docker compose up -d`, puis **Portail captif** → activer « Achat en ligne » et MonCash.
5. Testez en sandbox avant de passer en `live`.

NatCash : Natcom fournit l'accès API après contrat marchand. Le point d'intégration est
`backend/app/payments/natcash.py` (méthodes `create` et `verify`).

## 6. Exploitation courante

| Action | Commande (dans /opt/hitprospot) |
|---|---|
| État des services | `docker compose ps` |
| Journaux | `docker compose logs -f api worker` |
| Redémarrer | `docker compose restart` |
| Mettre à jour | `sudo bash deploy/update.sh` |
| Sauvegarde manuelle | `sudo HPS_DIR=$PWD hps-backup` |
| Restaurer | `docker compose exec -T db pg_restore -U hitprospot -d hitprospot --clean < fichier.dump` |
| Réinitialiser un admin | `docker compose exec api python -m app.cli create-admin email@x.com NouveauMotDePasse` |
| Synchro immédiate | `docker compose exec api python -m app.cli sync` |
| Tunnels WireGuard | `sudo wg show` |

Copiez régulièrement `/var/backups/hitprospot` hors du VPS (ordinateur, stockage cloud).
