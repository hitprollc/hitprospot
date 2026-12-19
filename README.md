# HitProSpot

Plateforme professionnelle de gestion de hotspots Wi-Fi MikroTik : vente de codes d'accès
(vouchers) via Starlink, gestion multi-routeurs à distance depuis un VPS, revendeurs, portail
captif personnalisable et paiements mobiles (MonCash / NatCash). Indépendant de Mikhmon.

## Fonctionnalités

| Module | Détail |
|---|---|
| Routeurs | Multi-MikroTik (RouterOS v7, API REST) reliés au VPS par **WireGuard** ; test, synchro, état en direct (CPU, version, clients) |
| Sites | Points de distribution regroupant un ou plusieurs routeurs |
| Forfaits | Durée de validité, temps cumulé, quota de données, vitesse montante / descendante, nombre d'appareils par code, prix **HTG et USD** |
| Vouchers | Génération à l'unité ou en masse (jusqu'à 2 000 par lot), préfixe, longueur, jeu de caractères, export CSV, désactivation, suppression, renvoi automatique si le routeur était hors ligne |
| Expiration | **Contrôlée par le MikroTik lui-même** (script on-login + scheduler) : les clients sont coupés même si le VPS est indisponible |
| Clients connectés | Liste temps réel sur tous les routeurs, déconnexion en un clic |
| Tickets | Impression A4 de tickets avec **QR code de connexion automatique** |
| Ventes | Vente enregistrée à la 1re connexion (ou au paiement en ligne), filtres, totaux HTG / USD |
| Revendeurs | Stock de codes, commission %, solde dû, encaissements ; comptes revendeurs à accès limité |
| Portail captif | Pages login / status / logout générées et installées sur le routeur, FR / EN / Kreyòl, couleurs, logo, liste des forfaits, achat en ligne |
| Paiements | MonCash, Stripe, PayPal, Cash App (Square) automatiques ; Zelle avec validation manuelle ; NatCash (point d'intégration prêt) ; tous configurables dans le menu Intégrations |
| Sécurité | JWT, mots de passe bcrypt, secrets chiffrés (Fernet), anti-force brute, rôles admin / opérateur / revendeur, journal d'audit, API routeur accessible uniquement via le tunnel |
| Langues | Interface complète en français, anglais et créole haïtien |
| Démo | Routeur simulé + 30 jours d'historique pour tester avant de recevoir le MikroTik |

## Démarrage rapide

- **Production (VPS Ubuntu)** : [docs/INSTALLATION.md](docs/INSTALLATION.md) — clonage HTTPS depuis GitHub, puis `sudo bash deploy/install.sh` ; mises à jour : `sudo bash deploy/update.sh`. Si le dépôt est privé, le guide décrit aussi l'authentification en lecture seule
- **Configurer le MikroTik hAP ax² + EAP225** : [docs/MIKROTIK.md](docs/MIKROTIK.md)
- **Architecture et base de données** : [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- **Développement local** : [docs/DEVELOPPEMENT.md](docs/DEVELOPPEMENT.md)

## Pile technique

Python 3.13 · FastAPI · SQLAlchemy 2 · Alembic · PostgreSQL 16 · React 19 · TypeScript · Tailwind CSS 4 ·
Docker Compose · Caddy (HTTPS automatique) · WireGuard.

## Licence

Code propriétaire de HitProSpot. Tous droits réservés. La visibilité publique du dépôt, lorsqu'elle est activée, ne constitue pas une licence open source ni une autorisation de redistribution.
