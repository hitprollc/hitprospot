# Sécurité et fiabilité (audit v1.1)

Ce document récapitule l'audit technique de décembre 2026 : problèmes corrigés, garanties,
risques restants et **protocole de validation sur un MikroTik physique**.

## 1. Problèmes corrigés

| # | Problème | Correction | Fichiers |
|---|---|---|---|
| P1 | Un paiement pouvait passer « payé » sans code (statut enregistré avant la création du code) | Statut payé + code + vente dans **une seule transaction** ; en cas d'erreur, rien n'est enregistré et l'erreur est journalisée | `services/payments.py`, `services/vouchers.py` |
| P2 | Deux retours fournisseur simultanés pouvaient créer deux codes | Verrou de ligne `SELECT … FOR UPDATE` + relecture ; contrainte unique `payments.voucher_id` (test réel PostgreSQL à 8 requêtes parallèles) | `services/payments.py`, migration |
| P3 | Une même transaction fournisseur pouvait valider deux commandes | Index unique (fournisseur, référence) + contrôle applicatif journalisé `reference_reused` | `models.py`, migration |
| P4 | Pas de rattrapage des paiements confirmés sans code | `reconcile()` exécuté par le worker à chaque cycle + écran **Réconciliation** + bouton | `services/payments.py`, `worker.py`, `api/payments.py`, `Payments.tsx` |
| P5 | Page de résultat publique : quiconque connaissant le n° de commande voyait le code | Jeton secret par commande (URL de retour + cookie HttpOnly) ; n° de commande à 64 bits aléatoires ; récupération par le n° de téléphone payeur, limitée en essais ; `Cache-Control: no-store`, `Referrer-Policy: no-referrer` | `api/public.py`, templates `buy_*` |
| P6 | Aucun journal des paiements | Table `payment_events` (création, retours, vérifications, erreurs, réclamations, rattrapages) + **Historique** | `models.py`, `Payments.tsx` |
| P7 | Paiement confirmé tardivement après annulation : code jamais émis | Une confirmation serveur du fournisseur émet le code même si la commande avait expiré | `services/payments.py` |
| S1 | Vente perdue si le VPS était injoignable pendant toute la validité (le routeur supprimait le code) | Le routeur **désactive** le code et l'annote (`first=`, `xts=`, `expired=`) : historique persistant relu au retour du VPS, vente enregistrée **avant** nettoyage | `mikrotik/scripts.py`, `services/sync.py` |
| S2 | Horloge du hAP ax² fausse après coupure (pas de pile) : expiration erronée | Démarrage différé (`pend=`) tant que NTP n'est pas synchronisé ; `hps-guard` (chaque minute et au démarrage) n'agit qu'avec une heure synchronisée ; dates routeur invraisemblables ignorées côté VPS | `mikrotik/scripts.py`, `services/sync.py` |
| S3 | Scripts d'expiration absents si le routeur est réinitialisé | Réinstallation automatique toutes les 30 min | `services/sync.py`, `services/vouchers.py` |
| M1 | NatCash proposé alors qu'il n'est pas implémenté | Fournisseur marqué **non opérationnel**, jamais proposé ; aucun endpoint inventé | `payments/natcash.py`, `payments/registry.py` |
| R1 | Vérification TLS désactivée vers RouterOS | **Épinglage** du certificat du routeur (TOFU à travers le tunnel) ; tout autre certificat refusé ; réinitialisation contrôlée et journalisée | `mikrotik/routeros.py`, `mikrotik/factory.py` |
| R2 | API RouterOS en HTTP possible | Refusée en production | `mikrotik/factory.py`, `api/routers.py` |
| R3 | Administration possible en HTTP clair | HTTPS exigé en production pour `/api/*` (sauf choix explicite `HPS_ALLOW_INSECURE_HTTP`) ; en-têtes de sécurité, HSTS ; documentation API masquée en production | `main.py` |
| R4 | Force brute : limite en mémoire par processus seulement | + limite par IP + **verrouillage du compte en base** (5 échecs, durée doublée à chaque récidive) ; temps de réponse constant (e-mail inconnu) | `api/auth.py`, `services/ratelimit.py` |
| R5 | Jetons valables après changement de mot de passe / rôle | Version de jeton : changement de mot de passe, de rôle ou désactivation = sessions révoquées | `security.py`, `deps.py`, `api/users.py` |
| R6 | Compte revendeur sans revendeur lié | Refusé | `api/users.py` |
| R7 | Démarrage possible avec la clé secrète par défaut | Refusé en production | `main.py` |
| A1 | Partage d'un code entre appareils | Option **Lier le code au 1er appareil** appliquée par le MikroTik ; **Délier l'appareil** ; tentatives refusées journalisées | `scripts.py`, `api/vouchers.py`, `Plans.tsx`, `Vouchers.tsx` |
| A2 | Partage de connexion (point d'accès mobile, routeur secondaire) | Détection TTL journalisée + option TTL = 1 | `mikrotik/security.py` |
| I1 | Clients non isolés ; accès possible à l'antenne Starlink, au LAN, à Winbox | Script de protection : isolation des réseaux privés, ports de gestion fermés, MAC-Winbox | `mikrotik/security.py` |
| I2 | Contournement du portail par IPv6, des limites par FastTrack | Blocage IPv6 sur l'interface clients, FastTrack désactivé ; **audit** qui le vérifie | `mikrotik/security.py`, `Routers.tsx` |
| Q1 | 16 avertissements de lint frontend | Corrigés (0 avertissement) | `frontend/src/**` |

## 2. Migration

`backend/alembic/versions/0222bca20697_…py`, appliquée automatiquement au démarrage :
tables `payment_events` et `security_events` ; colonnes `payments.access_token` (générées pour les
commandes existantes), `plans.lock_mac`, `vouchers.bound_mac`, `routers.tls_fingerprint` /
`tls_cert_pem`, `users.failed_logins` / `locked_until` / `token_version` ; contraintes uniques
`uq_payments_voucher_id` et `uq_payment_provider_ref`. Vérifiée sur PostgreSQL 16 :
montée, descente complète, remontée, `alembic check` sans écart.

## 3. Tests

`cd backend && python -m pytest -q` : 46 tests (dont 23 nouveaux de régression) ; 1 test
PostgreSQL réel des callbacks simultanés, lancé avec `HPS_TEST_PG_URL=…` sur une base jetable.
Frontend : `npm run lint` (0 avertissement) et `npm run build`.

Testé en simulation ou localement : flux de paiement complet (fournisseur démo + fournisseurs
simulés), concurrence PostgreSQL, synchro VPS absent, horloge fausse, verrou MAC (routeur simulé),
épinglage TLS contre un vrai serveur TLS auto-signé, scripts RouterOS (structure), audit RouterOS
(réponses simulées).

## 4. Nécessite une validation matérielle ou des identifiants

| Élément | Pourquoi |
|---|---|
| Scripts `hps-start` / `hps-expire` / `hps-guard` / `hps-renew`, appel `POST /rest/execute` | Syntaxe RouterOS (`:parse` avec arguments, `:timestamp`, `:tonsec`) vérifiée par la structure seulement |
| Verrou MAC (`mac-address` du code) et message du journal hotspot | Libellé exact des refus à confirmer pour le classement |
| Script de protection (IPv6, FastTrack, TTL, isolation) | Dépend de la configuration réelle du routeur |
| Épinglage du certificat `hps-api` RouterOS | Testé contre un certificat équivalent, pas contre RouterOS |
| MonCash sandbox puis live | Identifiants marchands requis |
| Stripe, PayPal, Cash App (Square) | Comptes de test requis |
| NatCash | Documentation marchande officielle Natcom requise |
| WhatsApp Business Cloud API | Compte Meta Business, numéro, jeton et modèle approuvé requis ; requêtes vérifiées par tests sans envoi réel |
| Ping par lien (`/rest/ping` avec `routing-table`), test de débit (`/tool/fetch`) | Format des réponses REST RouterOS vérifié par tests unitaires, pas sur routeur |
| File parente `hps-total`, `parent-queue` des profils, `rate-limit` complet (rafale, priorité, garanti), bascule FUP | Format RouterOS documenté, vérifié par tests sans routeur |
| Export `/export` via `/rest/execute` (sauvegardes) | Capture de la sortie par `as-string` à confirmer sur RouterOS |
| Image Docker avec `postgresql-client-16` (dépôt PGDG) | Construction de l'image non vérifiée dans cet environnement ; `pg_dump`/`pg_restore` testés sur PostgreSQL 16 local |
| Stockage S3 | Compte et compartiment requis ; envoi vérifié par tests avec un client simulé |
| Mode local : Caddy `tls internal` sur une IP, accès direct à l'API, exception portail du script Sécurité | Vérifié par tests (scripts générés) ; installation sur un vrai mini-PC non effectuée |
| Script multi-WAN (failover récursif, PCC) | Généré, jamais appliqué automatiquement ; à coller en Safe Mode et tester en débranchant un Starlink |

## 5. Protocole de validation sur MikroTik physique

Matériel : hAP ax² (RouterOS ≥ 7.12), Starlink, EAP225, deux téléphones (A et B), un ordinateur.
Notez pour chaque étape : OK / KO + capture.

**Préparation**
1. Mettre à jour RouterOS, provisionner, créer le hotspot (MIKROTIK.md §1-3).
2. **Routeurs > Tester** : l'empreinte TLS s'affiche. Comparer avec
   `/certificate print detail where name=hps-api`.
3. **Synchroniser**, puis sur le routeur : `/system script print` (3 scripts `hps-…`),
   `/system scheduler print` (`hps-guard`, intervalle 1 min).
4. **Sécurité > Lancer l'audit** : noter les points « À corriger ».
5. Télécharger et coller le script de protection ; relancer l'audit : tout « Conforme ».

**Expiration autonome**
6. Créer un forfait test de **10 minutes**, générer 3 codes.
7. Téléphone A : se connecter avec le code 1. Vérifier sur le routeur
   `/ip hotspot user print detail where name=<code>` → commentaire avec `first=` et `xts=`,
   et `/system scheduler print where name~"hps-exp"`.
8. **Arrêter le worker et l'API** sur le VPS (`docker compose stop api worker`).
9. Attendre 11 minutes : le téléphone A est coupé ; le code est `disabled=yes` avec `expired=` ;
   une reconnexion est refusée.
10. Redémarrer (`docker compose start api worker`) : en ≤ 1 min le code apparaît « Expiré » et
    la vente figure dans **Ventes** (une seule) ; le code a disparu du routeur.

**Coupure de courant / heure**
11. Connecter le code 2, puis débrancher le hAP 2 minutes et le rebrancher.
12. Avant la synchro NTP (`/system ntp client print` ≠ synchronized), connecter le code 3 :
    son commentaire contient `pend=` et aucun scheduler n'est créé.
13. Après synchronisation : en ≤ 1 min, `hps-guard` ajoute `xts=` au code 3 et crée son scheduler ;
    le code 2 expire à l'heure prévue (± 1 min).
14. Changer l'heure manuellement (`/system clock set time=…` +2 h) avec NTP désactivé : aucun code
    ne doit expirer tant que l'heure n'est pas resynchronisée (réactiver NTP ensuite).

**Anti-partage et isolation**
15. Forfait « lier au 1er appareil » : code utilisé sur A, puis essayé sur B → refusé ;
    **Clients connectés > Tentatives refusées** affiche « Code utilisé sur un autre appareil ».
16. **Délier l'appareil** puis connecter B → accepté.
17. Partager la connexion de A (point d'accès mobile) vers un ordinateur : l'événement
    « Partage de connexion probable » apparaît (sans TTL=1) ; avec TTL=1 l'ordinateur n'a plus
    d'Internet.
18. Depuis A connecté : `ping 192.168.100.1` (antenne Starlink), Winbox vers 10.10.0.1, ping d'un
    autre client → tout doit échouer. Vérifier qu'aucune adresse IPv6 globale n'est attribuée.
19. Vérifier que la limite de débit du forfait est respectée (test de vitesse sur A).

**Paiements (sandbox)**
20. MonCash sandbox : achat depuis le portail ; le code s'affiche ; fermer la page avant la fin et
    vérifier la récupération par numéro de téléphone ; **Historique** de la commande complet.
21. Rafraîchir plusieurs fois l'URL de retour : toujours un seul code.

**Renouvellement (module 2)**
22. Code en cours : **Renouveler** → `/ip hotspot user print detail where name=<code>` montre `xts=`
    repoussé de la durée du forfait ; `/system scheduler print where name~"hps-exp"` montre un
    intervalle égal au temps restant. Le code expire à la nouvelle échéance.
23. Code expiré : **Renouveler** → le code est réactivé sans `first=`/`expired=` ; la connexion
    fonctionne et l'échéance repart de cette connexion.
24. Code jamais utilisé, renouvelé avec un autre forfait : à la 1re connexion, `xts=` = maintenant
    + durée du nouveau forfait + durée de l'ancien.
25. Débrancher le tunnel WireGuard, renouveler : le renouvellement reste « En attente » ;
    rebrancher : appliqué à la synchro suivante.

**Starlink / multi-WAN (modules 5-6)**
26. *Internet / Starlink* > **Détecter** : chaque Starlink apparaît (interface + passerelle).
27. Après 2 cycles, débit ↓/↑ proche de *Interfaces* dans Winbox ; latence et perte cohérentes
    avec `/ping 1.1.1.1 routing-table=hps-wan1`.
28. **Test de débit** pendant une faible charge : résultat ≈ speedtest Starlink ; refusé si le
    lien est déjà chargé à plus de 50 %.
29. Script **Multi-WAN** en Safe Mode, débrancher le Starlink principal : les clients basculent
    en moins de 30 s, une coupure apparaît dans *Interruptions* ; rebrancher : retour au principal.

**Bande passante (module 7)**
30. *Bande passante* > **Activer** : `/queue simple print` montre `hps-total` (max-limit = capacité
    × 90 %) et les files `<hotspot-CODE>` avec `parent=hps-total`.
31. Forfait avec rafale 8M : `/tool bandwidth-test` ou un téléchargement montre ~8 Mb/s quelques
    secondes puis le débit du forfait.
32. Forfait FUP 0,1 Go : après 100 Mo, le code passe sur `hps-<forfait>-fup` et le débit baisse ;
    vérifier aussi que `bytes-in/out` de `/ip hotspot user` progressent pendant la session (sinon
    le seuil n'est vu qu'à la déconnexion).

**Mode local (module 9)**
33. `sudo bash deploy/install.sh --local` sur le mini-PC ; `https://<IP>` ouvre l'administration
    (certificat interne), `http://<IP>/buy/<id>` s'ouvre depuis un téléphone du hotspot.
34. Script de provisionnement local : *Tester* répond ; depuis une autre machine du LAN,
    `curl -k https://192.168.88.1/rest/system/resource` est refusé (www-ssl limité au mini-PC).
35. Éteindre le mini-PC pendant qu'un code est actif : le code expire quand même à l'heure prévue.

## 6. Risques restants

* Usurpation d'adresse MAC : un appareil peut copier la MAC d'un client connecté (limite de tout
  hotspot).
* La détection TTL peut se tromper (certains appareils ou VPN) : elle journalise, elle ne bloque pas.
* L'isolation entre clients d'un même point d'accès dépend du réglage du TP-Link EAP225.
* Le portail est téléchargé par le routeur avec `check-certificate=no` (contenu public, mais une
  interception pourrait le modifier) : à durcir quand les ancres de confiance RouterOS sont configurées.
* Épinglage « à la 1re connexion » : la toute première connexion doit se faire à travers le tunnel
  WireGuard (authentifié par clés) ; vérifiez l'empreinte affichée.
* Les clés privées WireGuard des routeurs et les mots de passe API sont chiffrés avec une clé
  dérivée de `HPS_SECRET_KEY` : protégez `.env` (chmod 600) et ses sauvegardes.
* Double authentification : facultative par compte (à activer sur tous les administrateurs). Les
  codes de secours sont le seul recours sans téléphone en dehors de `app.cli reset-2fa` sur le serveur.
* Le service worker (PWA) ne met en cache que l'interface ; `/api`, `/portal` et `/buy` ne passent
  jamais par le cache.
* Installation sans domaine : administration en HTTP (`HPS_ALLOW_INSECURE_HTTP=true`), à éviter.
* NatCash indisponible tant que Natcom n'a pas fourni sa documentation.
