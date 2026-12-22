# HitProSpot

[![CI](https://github.com/hitprollc/hitprospot/actions/workflows/ci.yml/badge.svg)](https://github.com/hitprollc/hitprospot/actions/workflows/ci.yml)

Plateforme professionnelle de gestion de hotspots Wi-Fi MikroTik : vente de codes d'accès
(vouchers) via Starlink, gestion multi-routeurs à distance depuis un VPS, revendeurs, portail
captif personnalisable et paiements mobiles (MonCash / NatCash). Indépendant de Mikhmon.

## Fonctionnalités

| Module | Détail |
|---|---|
| Routeurs | Multi-MikroTik (RouterOS v7, API REST) reliés au VPS par **WireGuard**, ou en **mode local** sur un mini-PC sans VPS ; test, synchro, état en direct (CPU, version, clients) |
| Sites | Points de distribution regroupant un ou plusieurs routeurs |
| Forfaits | Durée de validité, temps cumulé, quota de données, vitesse montante / descendante, rafale, priorité, débit garanti, usage raisonnable (FUP), nombre d'appareils par code, prix **HTG et USD** |
| Vouchers | Génération à l'unité ou en masse (jusqu'à 2 000 par lot), préfixe, longueur, jeu de caractères, export CSV, désactivation, suppression, renvoi automatique si le routeur était hors ligne |
| Expiration | **Contrôlée par le MikroTik lui-même** (script on-login + scheduler) : les clients sont coupés même si le VPS est indisponible |
| Clients connectés | Liste temps réel sur tous les routeurs, déconnexion en un clic |
| Renouvellement | Prolongation d'un code sans le changer (manuel, revendeur ou paiement en ligne), appliquée par script sur le MikroTik |
| Tickets | **PDF** A4 et imprimante thermique 58/80 mm, **QR code de connexion automatique**, logo, instructions FR/HT/EN |
| Ventes | Vente enregistrée à la 1re connexion (ou au paiement en ligne), filtres, totaux HTG / USD |
| Rapports | Recettes, commissions, dépenses, **bénéfice**, par forfait / revendeur / routeur / canal ; export **Excel** et **PDF** ; relevé de compte revendeur |
| Codes promo | Rabais en % ou montant fixe sur l'achat en ligne : forfaits, dates, nombre d'utilisations, statistiques |
| Revendeurs | Portefeuille prépayé ou postpayé, commission par forfait, permissions, historique des transactions, espace revendeur (vente, génération, renouvellement) |
| Starlink / multi-WAN | Débit, latence, perte, disponibilité, coupures et consommation par lien, tests de débit, script de secours automatique / répartition (PCC) |
| Bande passante | File de répartition équitable sur la capacité réelle, consommation par client en temps réel, gros consommateurs |
| Notifications | WhatsApp Business Cloud API (officielle) : routeur coupé / rétabli, saturation, rapport journalier, **envoi du code au client** après paiement ou par le vendeur |
| Surveillance | Heartbeat vers un service externe (Healthchecks.io, Uptime Kuma…) et `/api/health/full` : alerte si le serveur HitProSpot tombe |
| Sauvegardes | Quotidiennes, chiffrées AES-256 (base + configurations MikroTik), locales et S3, rétention, vérification, restauration en ligne de commande |
| Portail captif | Pages login / status / logout générées et installées sur le routeur, FR / EN / Kreyòl, couleurs, logo, liste des forfaits, achat en ligne |
| Paiements | MonCash, Stripe, PayPal, Cash App (Square) automatiques ; Zelle avec validation manuelle ; NatCash (point d'intégration prêt) ; tous configurables dans le menu Intégrations |
| Sécurité | **Double authentification (TOTP)** avec codes de secours, JWT, mots de passe bcrypt, secrets chiffrés (Fernet), anti-force brute, rôles admin / opérateur / revendeur, journal d'audit, API routeur accessible uniquement via le tunnel |
| Langues | Interface complète en français, anglais et créole haïtien |
| Mobile | Application installable (**PWA**) pour les revendeurs, Android et iPhone |
| Itinérance | Un code acheté sur un site marche sur les autres : transféré avec le temps et les données restants |
| Application client | `/app` : achat, connexion en un geste, temps et données restants, renouvellement, alerte avant la fin ; **gratuite sur le Wi-Fi** (walled garden) ; publiable sur le **Play Store** ([guide](docs/PLAY_STORE.md)) |
| Démo | Routeur simulé + 30 jours d'historique pour tester avant de recevoir le MikroTik |

## Démarrage rapide

- **Sans VPS (mini-PC sur le réseau du MikroTik)** : `sudo bash deploy/install.sh --local`, voir [docs/INSTALLATION.md](docs/INSTALLATION.md#mode-local--mini-pc-sans-vps)
- **Utilisation des modules** : [docs/UTILISATION.md](docs/UTILISATION.md)
- **Production (VPS Ubuntu)** : [docs/INSTALLATION.md](docs/INSTALLATION.md) — clonage HTTPS depuis GitHub, puis `sudo bash deploy/install.sh` ; mises à jour : `sudo bash deploy/update.sh`. Si le dépôt est privé, le guide décrit aussi l'authentification en lecture seule
- **Configurer le MikroTik hAP ax² + EAP225** : [docs/MIKROTIK.md](docs/MIKROTIK.md)
- **Architecture et base de données** : [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- **Développement local** : [docs/DEVELOPPEMENT.md](docs/DEVELOPPEMENT.md)

## Pile technique

Python 3.13 · FastAPI · SQLAlchemy 2 · Alembic · PostgreSQL 16 · React 19 · TypeScript · Tailwind CSS 4 ·
Docker Compose · Caddy (HTTPS automatique) · WireGuard.

## Licence

Code propriétaire de HitProSpot. Tous droits réservés. La visibilité publique du dépôt, lorsqu'elle est activée, ne constitue pas une licence open source ni une autorisation de redistribution.
