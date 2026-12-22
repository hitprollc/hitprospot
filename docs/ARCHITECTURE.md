# Architecture HitProSpot

## Vue d'ensemble

```
                         Internet
                            │
   ┌────────────────────────┴───────────────────────────┐
   │ VPS Ubuntu                                          │
   │  Caddy :443 ──► api (FastAPI + tableau de bord)     │
   │                  │        ▲                         │
   │                  ▼        │                         │
   │             PostgreSQL   worker (synchro 60 s)      │
   │                  │                                  │
   │  wg0 10.66.0.1 ◄─┘ (API REST des routeurs)          │
   └───────────▲─────────────────────────────────────────┘
               │ tunnel WireGuard (UDP 51820), initié par le routeur
               │ → fonctionne derrière le CGNAT de Starlink
   ┌───────────┴───────────┐
   │ MikroTik hAP ax²      │ wg-hps 10.66.0.x, API REST www-ssl (tunnel seulement)
   │ Hotspot + scripts     │── ether1 ─► Starlink
   │ d'expiration          │── ether2 ─► TP-Link EAP225 Outdoor ─► clients Wi-Fi
   └───────────────────────┘
```

* **api** : API REST `/api/*`, pages publiques du portail (`/portal/*`, `/buy/*`) et build React.
* **worker** : toutes les `HPS_SYNC_INTERVAL_SECONDS` interroge chaque routeur (état, utilisateurs,
  sessions) et réconcilie la base.
* **db** : PostgreSQL, migrations Alembic appliquées automatiquement au démarrage.
* **caddy** : HTTPS Let's Encrypt automatique.
* **WireGuard** tourne sur l'hôte. Le backend écrit `/etc/hitprospot/wg/peers.conf` ; l'unité systemd
  `hps-wg-sync.path` applique les pairs à chaud (`wg syncconf`).

## Qui décide de quoi

| Sujet | Source de vérité |
|---|---|
| Forfaits, vouchers, ventes, revendeurs, paiements | VPS (PostgreSQL) |
| Sessions, expiration effective, quotas, vitesse | MikroTik |

### Expiration autonome (sans VPS)

Chaque forfait devient un **profil hotspot** `hps-<code>` sur le routeur :

* `rate-limit` = vitesse montante / descendante, `shared-users` = appareils par code ;
* `limit-uptime` et `limit-bytes-total` posés sur chaque utilisateur = temps cumulé et quota (natifs) ;
* script **on-login** : à la 1re connexion d'un code il crée le scheduler `hps-exp-<code>`
  (intervalle = validité). À l'échéance, le scheduler coupe la session, supprime cookies,
  utilisateur et lui-même. Il écrit aussi `|first=…|exp=…` dans le commentaire de l'utilisateur.

Le worker lit ces commentaires pour marquer le code « actif », enregistrer la vente et connaître
l'expiration. Il sert de **filet de sécurité** : un code dont l'expiration ou le quota est dépassé
est supprimé si, pour une raison quelconque, il existe encore sur le routeur.

## Modules (backend/app)

| Dossier | Rôle |
|---|---|
| `api/` | Routes REST par domaine (auth, users, sites, routers, plans, vouchers, sessions, sales, resellers, payments, dashboard, settings, public) |
| `mikrotik/` | Interface commune des pilotes, pilote RouterOS REST, pilote démo, générateur de scripts RouterOS |
| `services/` | Logique métier : génération / envoi des vouchers, synchronisation, WireGuard, portail, paiements, réglages |
| `payments/` | Fournisseurs MonCash, NatCash, démo (interface `create` / `verify`) |
| `templates/portal/` | Pages du portail captif (variables MikroTik `$(...)`) et pages d'achat |
| `worker.py` / `cli.py` | Processus de synchronisation, commandes d'administration |

Ajouter un autre type de routeur (ex. RouterOS v6 via l'API binaire) = écrire un pilote qui
implémente `RouterDriverBase` et l'enregistrer dans `mikrotik/factory.py`.

## Base de données

| Table | Contenu |
|---|---|
| `users` | Comptes (admin, opérateur, revendeur), langue, lien revendeur, double authentification (secret TOTP chiffré, codes de secours hachés, dernier pas accepté) |
| `sites` | Points de distribution |
| `routers` | Connexion API (mot de passe chiffré), accès `wireguard` ou `lan` (mode local), WireGuard (IP, clés), hotspot, état synchronisé (`stats` JSON), surcharge du portail |
| `plans` | Validité, temps cumulé, quota, vitesses, appareils, prix HTG / USD, visibilité |
| `voucher_batches` | Lots générés (paramètres, routeur, revendeur, nombre envoyé) |
| `vouchers` | Code, mot de passe, statut (`new`, `active`, `expired`, `disabled`, `deleted`), prix figé, 1re connexion, expiration, consommation, dernière MAC |
| `sales` | Une vente initiale par code + une vente par renouvellement (canal, montants HTG / USD, commission, paiement) |
| `renewals` | Renouvellements (forfait, ancien état, nouvelle échéance, canal, paiement, revendeur, état d'application sur le routeur) |
| `resellers` | Commission % (par défaut et par forfait), mode prépayé / postpayé, portefeuille, crédit autorisé, solde dû, permissions |
| `reseller_transactions` | Historique de chaque mouvement revendeur (recharge, achat de codes, vente, règlement, ajustement, remboursement) avec solde après opération |
| `payments` | Commandes en ligne (tous fournisseurs), statut, référence fournisseur, code promo et rabais |
| `promo_codes` | Codes promo : % ou montant HTG/USD, forfaits, dates, utilisations max., compteur, renouvellements |
| `push_subscriptions`, `push_targets` | Application client : abonnements Web Push des téléphones et codes suivis (alerte avant expiration, une par échéance) |
| `expenses` | Dépenses d'exploitation (date d'Haïti, catégorie, montant HTG/USD, routeur) pour le bénéfice |
| `settings` | Réglages JSON (entreprise, devise et taux, portail, vouchers, paiements, `worker_heartbeat`) et `integrations` : clés API MonCash / NatCash, WireGuard, URL publique, secrets chiffrés (Fernet) |
| `notifications` | Journal des notifications WhatsApp (type, routeur, destinataire masqué, statut, erreur Meta) |
| `wan_links`, `wan_samples`, `wan_outages`, `speed_tests` | Liens Internet (Starlink) par routeur, relevés débit/latence/perte, coupures, tests de débit |
| `backup_runs` | Historique des sauvegardes chiffrées : statut, taille, SHA-256, fichier local, clé S3, erreurs |
| `audit_logs` | Journal des actions sensibles |
| `demo_state` | État du routeur simulé |

Les prix sont **figés sur le voucher** à la génération : modifier un forfait ne change pas les
ventes passées. Un forfait déjà utilisé n'est jamais supprimé, il est archivé.

## Sécurité

* API des routeurs : `www-ssl` restreint au sous-réseau WireGuard, utilisateur `hitprospot`
  dédié accepté uniquement depuis `10.66.0.1`. Rien n'est exposé sur Internet côté MikroTik.
* Secrets des routeurs (mot de passe API, clé privée WireGuard) chiffrés en base avec une clé
  dérivée de `HPS_SECRET_KEY`.
* Clés API des intégrations saisies dans le tableau de bord : chiffrées en base, jamais renvoyées
  par l'API (seul un indice `••••1234` est affiché), modifiables par les administrateurs uniquement ;
  le journal d'audit enregistre quels champs ont changé, jamais leur valeur.
* Le fournisseur de paiement « démo » est désactivé d'office hors mode démonstration.
* Limitation des tentatives de connexion (8 / 10 min) et des achats (20 / 10 min par IP).
