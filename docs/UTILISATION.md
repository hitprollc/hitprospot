# Guide d'utilisation des modules avancés

Ce guide décrit les modules ajoutés en version 2. Les fonctions de base (routeurs, forfaits,
codes, portail, paiements) sont décrites dans [INSTALLATION.md](INSTALLATION.md) et
[MIKROTIK.md](MIKROTIK.md).

## 1. Revendeurs

### Deux modes de facturation

| Mode | Fonctionnement | Quand l'utiliser |
|---|---|---|
| **Postpayé** (par défaut, comportement de la v1) | Le revendeur reçoit des codes sans payer. À chaque vente, son **solde dû** augmente du prix moins sa commission. Vous encaissez ensuite avec **Encaisser**. | Revendeur de confiance, paiement en fin de semaine. |
| **Prépayé** | Le revendeur verse de l'argent d'avance (**Recharger**). À la création des codes, son **portefeuille** est débité du prix moins sa commission. La vente ne crée aucune dette. | Nouveau revendeur, zone éloignée, pas de risque d'impayé. |

En prépayé, le **crédit autorisé** permet au portefeuille de descendre sous zéro jusqu'à ce
montant. Un code prépayé supprimé avant toute connexion est remboursé automatiquement.

### Commissions

- **Commission par défaut** : pourcentage appliqué à tous les forfaits.
- **Commission par forfait** : remplace la commission par défaut pour un forfait donné
  (laisser vide pour garder la valeur par défaut). Exemple : 10 % partout, 15 % sur « 1 mois ».

La commission est calculée au moment de l'achat (prépayé) ou de la vente (postpayé) et
enregistrée sur la vente : la modifier plus tard ne change pas l'historique.

### Permissions

| Permission | Effet |
|---|---|
| Générer des lots | Le revendeur crée lui-même des lots de codes (limité par **Quantité max par lot**). |
| Vente au comptoir | Bouton **Vendre un code** : prend un code de son stock (ou en crée un) et enregistre la vente immédiatement. |
| Voir ses clients connectés | Accès à **Clients connectés**, limité aux clients qui utilisent ses propres codes. |
| Forfaits / routeurs autorisés | Restreint les forfaits et routeurs proposés. Aucun coché = tous. |

### Créer un compte revendeur

1. **Revendeurs → Ajouter** : nom, mode, commission, permissions.
2. **Utilisateurs → Ajouter** : rôle **Revendeur**, lié à ce revendeur. Plusieurs comptes peuvent
   être liés au même revendeur (ex. deux vendeurs d'une même boutique).
3. Le revendeur se connecte et arrive sur **Mon espace** : portefeuille ou solde dû, ventes du
   jour / de la semaine / du mois, commissions gagnées, stock par forfait, boutons de vente et de
   génération, historique de ses transactions.

### Historique et corrections

Chaque mouvement est enregistré dans **Historique** (revendeur) avec le solde après opération :
recharge, achat de codes, vente, règlement, ajustement, remboursement. **Ajuster** permet une
correction signée (négatif pour retirer) avec un motif obligatoire. Toutes ces actions sont aussi
dans le journal d'audit.

Les opérations sur un portefeuille sont verrouillées en base (PostgreSQL `SELECT … FOR UPDATE`) :
deux ventes ou recharges simultanées ne peuvent pas fausser le solde.

### Ce qui nécessite un vrai routeur

La **vente au comptoir** refuse de remettre un code qui n'a pas pu être envoyé au routeur : le
revendeur voit l'erreur et le code reste en stock jusqu'au prochain envoi.

## 2. Renouvellement des forfaits

Le client **garde son code**. Le renouvellement peut se faire :

- **par l'équipe** : *Codes Wi-Fi → Renouveler* (choix du forfait, vente enregistrée ou geste
  commercial gratuit, note) ;
- **par un revendeur** autorisé (permission *Renouveler les codes clients*) : *Mon espace →
  Renouveler un code client*. Prépayé : le portefeuille est débité ; postpayé : le solde dû augmente ;
- **par le client lui-même**, après paiement en ligne : sur la page d'achat, *J'ai déjà un code :
  le renouveler*, ou le bouton *Renouveler mon code* de la page « Vous êtes connecté ».

### Effet sur le code

| État du code | Résultat |
|---|---|
| En cours | La durée du forfait s'ajoute au temps restant (si l'échéance est déjà passée, à partir de maintenant). |
| Expiré (même déjà nettoyé du routeur) | Le code redevient utilisable ; le décompte reprend à sa prochaine connexion. |
| Jamais utilisé | La durée s'ajoute : à la 1re connexion, validité = forfait choisi + durée déjà achetée. |

Le profil du forfait choisi (vitesse, appareils, quota, temps cumulé) est appliqué et les
compteurs de consommation sont remis à zéro. Une session déjà ouverte garde son ancienne vitesse
jusqu'à la reconnexion.

### Fiabilité

- Le renouvellement et sa vente sont enregistrés **dans la même transaction** que la confirmation
  du paiement : un paiement confirmé ne peut pas être perdu, même avec deux confirmations
  simultanées du fournisseur.
- Il est ensuite appliqué sur le MikroTik (script `hps-renew`). Si le routeur est hors ligne ou si
  son horloge n'est pas synchronisée, il reste **en attente** et le worker le réapplique à chaque
  synchronisation. Les renouvellements en attente apparaissent dans *Paiements en ligne →
  Réconciliation* et dans l'historique du code (bouton *Réessayer*).
- La synchronisation d'un routeur et l'application d'un renouvellement sont sérialisées (verrou
  PostgreSQL) : la synchro ne peut pas nettoyer un code qu'on vient de renouveler.
- Chaque renouvellement crée sa propre vente (les rapports de ventes les comptent).

La recherche d'un code sur la page publique est limitée à 10 essais par 15 minutes et par adresse
IP, pour empêcher de deviner des codes.

## 3. Tickets QR (PDF, A4, thermique 58 / 80 mm)

- **Un lot** : *Lots & impression → Imprimer* puis choisir **PDF A4**, **PDF thermique 58 mm** ou
  **PDF thermique 80 mm**. L'impression directe du navigateur (planche A4) reste disponible.
- **Un seul code** : *Codes Wi-Fi → Ticket* (PDF 80 mm).
- **Personnalisation** : *Paramètres → Tickets imprimés* : logo (PNG/JPEG, 300 Ko max, stocké en
  base), titre, instructions en français / kreyòl / anglais, affichage du QR, du prix, de la
  validité et de la vitesse, nombre de colonnes A4, format par défaut. Le pied de ticket et le
  téléphone de l'entreprise sont repris des paramètres existants.

### Connexion par QR code

Le QR code contient `http://<nom DNS du hotspot>/login?username=<code>&password=<mot de passe>`.
Le client se connecte d'abord au Wi-Fi, puis scanne le ticket : la page de connexion du MikroTik
s'ouvre et la connexion est immédiate. Cela nécessite la méthode `http-pap` sur le profil hotspot
(activée par le script d'installation HitProSpot). Le QR code est dessiné en vectoriel : il reste
net sur les imprimantes thermiques.

### Imprimante thermique

Les PDF 58 / 80 mm ont la largeur exacte du rouleau et une page par ticket (hauteur ajustée au
contenu). Dans la boîte d'impression, choisir l'imprimante thermique, taille « réelle » / 100 %,
sans marges. Un repère pointillé marque la coupe.

## 4. Notifications WhatsApp (API officielle WhatsApp Business Cloud)

HitProSpot utilise uniquement l'API officielle de Meta (`POST https://graph.facebook.com/<version>/<Phone number ID>/messages`).
Aucune passerelle non officielle, aucun message simulé : sans configuration, rien n'est envoyé et le
journal indique « Non envoyé ».

### Configuration (une seule fois)

1. Dans [Meta for Developers](https://developers.facebook.com/), créez une application de type
   *Business* et ajoutez le produit **WhatsApp**. Reliez un numéro (il ne doit pas être utilisé dans
   l'application WhatsApp classique).
2. Créez un **utilisateur système** dans le Business Manager et générez un **jeton permanent** avec
   les autorisations `whatsapp_business_messaging` et `whatsapp_business_management`.
3. Dans le **WhatsApp Manager → Modèles de messages**, créez un modèle de catégorie **Utilitaire**,
   par exemple nommé `hitprospot_alerte`, langue Français, corps : `HitProSpot : {{1}}`. Attendez
   son approbation.
4. Dans HitProSpot, **Intégrations → WhatsApp Business** : *Phone number ID*, jeton, destinataires
   (ex. `+50937000000, +50938000000`), mode `template`, nom du modèle, langue (`fr`). Cliquez sur
   **Tester la connexion** : chaque destinataire reçoit un message de test.
5. **Paramètres → Notifications WhatsApp** : activez et réglez les alertes.

Le mode `text` (message libre) n'est accepté par Meta que si le destinataire a écrit au numéro de
l'entreprise dans les dernières 24 h ; il convient pour des essais, pas pour des alertes.

### Alertes

| Alerte | Déclenchement |
|---|---|
| Routeur injoignable | Le routeur ne répond plus depuis N minutes (5 par défaut). Une seule alerte par coupure. |
| Routeur rétabli | Au retour, avec la durée approximative de la coupure. |
| Saturation | CPU du routeur ≥ seuil, ou clients connectés ≥ seuil, ou lien WAN saturé (module 5) ; répétée au plus toutes les 60 min. |
| Rapport journalier | À l'heure choisie (heure d'Haïti) : ventes et recettes du jour, codes actifs, clients connectés, routeurs en ligne. Bouton *Envoyer le rapport maintenant*. |

Les alertes sont calculées par le worker à chaque cycle de synchronisation. Tous les envois (réussis,
refusés par Meta avec le message d'erreur, non envoyés) sont visibles dans le journal des
notifications. Le jeton est chiffré en base et n'est jamais renvoyé par l'API.

Coût : Meta facture les messages de modèle selon la catégorie et le pays du destinataire
(voir la grille tarifaire WhatsApp Business).

### Envoi du code au client

- **Après un paiement en ligne** : activez *Envoyer le code au client après paiement en ligne*
  (Paramètres → Notifications). Le numéro saisi par le client sur la page d'achat reçoit son code
  (ou la confirmation du renouvellement). 8 chiffres = numéro haïtien (+509 ajouté) ; une adresse
  e-mail est ignorée. Un échec d'envoi ne bloque jamais la remise du code : il reste affiché sur la
  page de résultat. Une confirmation reçue deux fois n'envoie qu'un seul message.
- **Par le vendeur** : bouton *WhatsApp* dans la liste des codes, et champ WhatsApp dans la fenêtre
  *Code vendu* de l'espace revendeur (vente à distance). Le revendeur ne peut envoyer que ses codes.
- Le journal des notifications masque le code (••••••••).
- Mode *modèle* : le client n'a pas écrit au numéro de l'entreprise dans les 24 h, Meta exige un
  modèle approuvé avec une variable `{{1}}` (catégorie *Utility*). Mode *texte* : uniquement dans la
  fenêtre de 24 h ouverte par le client. **Non testé avec un vrai compte Meta.**

## 5. Supervision Starlink (menu *Internet / Starlink*)

Pour chaque connexion Internet (lien WAN) du routeur, HitProSpot mesure à chaque synchronisation
(toutes les minutes environ) :

| Mesure | Source sur le MikroTik |
|---|---|
| Débit descendant / montant | Compteurs de l'interface WAN (`/interface`), différence entre deux relevés |
| Latence, perte | `ping` (3 paquets) vers la cible du lien, via la table de routage du lien |
| Disponibilité 24 h / 7 j / 30 j | Part des relevés où l'interface est active et le ping répond |
| Interruptions | Début, fin, durée et cause (interface coupée ou aucune réponse au ping) |
| Consommation | Octets reçus + envoyés par jour et par mois |

Les graphiques (6 h, 24 h, 7 j, 30 j) montrent le débit et la latence ; les zones roses sont les
coupures. Les relevés sont conservés 30 jours (paramètre `wan.retention_days`).

**Détecter** lit les routes par défaut et les clients DHCP du routeur et propose chaque lien
trouvé. Indiquez la capacité de l'abonnement (ex. 220/25 Mb/s) : la barre devient orange à 70 %,
rouge à 90 %, et l'alerte WhatsApp « saturation » se déclenche au-delà du seuil.

**Test de débit** : le routeur télécharge un fichier de 25 Mo (Cloudflare par défaut) par le lien
choisi. Pour ne pas gêner les clients, le test est refusé si le lien est déjà utilisé à plus de
50 % ; un seul test à la fois par routeur. Le résultat est une estimation (un seul flux TCP).

## 6. Plusieurs Starlink (multi-WAN)

Déclarez chaque Starlink comme lien (rôle *Principal*, *Secours* ou *Répartition*, priorité 1 =
principal, cible de ping différente par lien). Chaque lien est surveillé séparément.

Le bouton **Multi-WAN** génère un script RouterOS :

* **Secours automatique (failover)** : routes récursives avec `check-gateway=ping` ; si la
  cible du lien principal ne répond plus, le trafic passe au lien suivant, puis revient.
* **Répartition de charge (PCC)** : les nouvelles connexions sont réparties selon le poids de
  chaque lien (une même connexion reste sur le même Starlink), avec secours si un lien tombe.

Le script n'est **jamais appliqué automatiquement** : une erreur de routage peut couper l'accès
au routeur. Relisez-le, ouvrez Winbox > New Terminal, activez **Safe Mode** (Ctrl+X), collez,
testez (débranchez un Starlink), puis quittez Safe Mode pour valider. Relancer le script remplace
la configuration `hps-wan` précédente. Les Starlink doivent avoir une passerelle stable (mode
*bypass* : `100.64.0.1`).

## 7. Bande passante avancée

### Réglages par forfait (*Forfaits* > *Bande passante avancée*)

Ces réglages sont traduits dans le `rate-limit` du profil hotspot MikroTik du forfait
(`/ip hotspot user profile`) : c'est le routeur qui les applique, même sans HitProSpot.

| Réglage | Effet |
|---|---|
| Priorité 1 à 8 | Quand le lien est saturé, les forfaits de priorité 1 sont servis d'abord (8 = normal) |
| Rafale ↓ / ↑ et durée | Débit supérieur accordé quelques secondes après une période calme (pages web rapides). Seuil automatique : 3/4 du débit du forfait |
| Débit garanti ↓ / ↑ | Minimum assuré à chaque client même lien saturé (nécessite la répartition équitable) |
| Usage raisonnable (FUP) | Au-delà de N Go consommés, le code passe au débit réduit jusqu'à son renouvellement |

Usage raisonnable : HitProSpot crée un second profil `hps-<forfait>-fup`. À la synchronisation
suivant le dépassement, le code y est basculé et la session est relancée (le client se reconnecte
automatiquement grâce au cookie MAC). Un renouvellement remet le débit normal.

### Répartition équitable (menu *Bande passante*)

**Activer sur le routeur** crée la file simple `hps-total` sur l'interface du hotspot, limitée à
la capacité du Starlink (proposée depuis *Internet / Starlink*) × la marge (90 % conseillé), et y
rattache les profils de tous les forfaits (`parent-queue`). Les files dynamiques des clients
partagent alors cette capacité : personne ne dépasse son forfait, chacun garde son débit garanti
et la priorité départage le reste. Limiter à 90 % fait se former la file sur le MikroTik plutôt
que dans l'antenne, ce qui garde la latence basse pour tous. **Désactiver** détache les profils et
supprime la file.

### Consommation en temps réel

La page lit toutes les 5 s les files dynamiques du hotspot (`/queue simple`, champ `rate`) :
débit ↓/↑ de chaque client, part du total, charge du lien. Un client est signalé *gros
consommateur* s'il utilise plus du double de sa part équitable alors que le lien est chargé à
70 % ou plus. Les mesures anti-abus de niveau routeur (limite de connexions par client, détection
du partage par TTL) sont dans le script de protection (*Routeurs* > *Sécurité*).

## 8. Sauvegardes chiffrées

Réglage initial (*Intégrations* > *Sauvegardes*) : saisissez une **phrase secrète** de 12
caractères ou plus et notez-la hors du serveur (gestionnaire de mots de passe, papier en lieu
sûr). Elle n'est jamais réaffichée ; sans elle, aucune archive n'est relisible.

Chaque sauvegarde (*Sauvegardes* > **Sauvegarder maintenant**, ou automatiquement chaque jour à
l'heure choisie) produit un fichier `hitprospot-AAAAMMJJ-HHMMSS-N.hpsb` contenant :

| Élément | Détail |
|---|---|
| Base de données | `pg_dump` complet (format personnalisé PostgreSQL) |
| Configurations MikroTik | `/export` de chaque routeur actif (mots de passe exclus par RouterOS) ; un routeur injoignable rend la sauvegarde « Partielle » sans la bloquer |
| Clé `HPS_SECRET_KEY` | Option ; nécessaire pour relire les mots de passe des routeurs et clés de paiement sur un nouveau serveur |
| Manifeste | Date, révision de la base, empreinte SHA-256 de chaque fichier |

Chiffrement : AES-256-GCM, clé dérivée de la phrase secrète (scrypt). Toute modification du
fichier ou mauvaise phrase est détectée.

Emplacements : `/var/backups/hitprospot` sur le serveur (droits 600) et, si activé, un stockage
S3 (AWS, Backblaze B2, Wasabi, Scaleway, MinIO…). Bouton **Tester** dans *Intégrations* : écrit puis
supprime un petit fichier dans le compartiment. Utilisez une clé S3 limitée à ce compartiment.

Rétention : les archives plus anciennes que N jours sont supprimées (séparément sur le serveur et
sur S3) ; la plus récente réussie est toujours conservée.

**Vérifier** déchiffre une archive et contrôle toutes les empreintes sans rien restaurer.
**Télécharger** récupère le fichier chiffré. **Supprimer** exige votre mot de passe.

Restauration : en ligne de commande sur le serveur, services arrêtés (voir
[INSTALLATION.md](INSTALLATION.md#sauvegarde-et-restauration)). Ce choix est volontaire : une
restauration remplace toutes les données et ne doit pas être déclenchable par un clic ou un compte
administrateur compromis.

## 9. Mode local (sans VPS)

Installation, schéma de branchement et limites : [INSTALLATION.md, Mode local](INSTALLATION.md#mode-local--mini-pc-sans-vps).
Dans le tableau de bord, un bandeau *Mode local* rappelle l'IP du mini-PC sur la page *Routeurs*.
Chaque routeur indique son *Accès* : *Réseau local* (adresse IPv4 privée du MikroTik obligatoire,
les adresses publiques sont refusées) ou *Tunnel WireGuard* (mode cloud). Le script de
provisionnement s'adapte automatiquement à l'accès choisi.

## 10. Double authentification (2FA)

Chaque compte (administrateur, opérateur, revendeur) peut activer un deuxième facteur dans
**Paramètres → Double authentification** :

1. saisir son mot de passe puis *Configurer* ;
2. scanner le QR code avec une application TOTP (Google Authenticator, Microsoft Authenticator,
   Aegis, 2FAS, 1Password…) et saisir le code à 6 chiffres ;
3. **noter les 10 codes de secours** (usage unique, affichés une seule fois).

À la connexion, après le mot de passe, le code de l'application est demandé (ou un code de secours).
Les autres sessions ouvertes sont déconnectées à l'activation. Protections : un code déjà utilisé
est refusé (rejeu), tolérance ±30 s d'horloge, erreurs comptées dans le verrouillage du compte,
secret chiffré en base, codes de secours hachés.

Téléphone perdu : utiliser un code de secours ; sinon un administrateur clique *Retirer la 2FA*
dans **Utilisateurs**, ou sur le serveur : `docker compose exec api python -m app.cli reset-2fa email`.
Recommandé : activer la 2FA sur tous les comptes administrateur.


## 11. Codes promo

Menu **Codes promo** (création par un administrateur, consultation par les opérateurs). Le client
saisit le code sur la page d'achat en ligne (*Code promo / Kòd pwomo*).

- Rabais en **%** ou **montant fixe** (HTG et/ou USD selon le moyen de paiement choisi).
- Limites : forfaits concernés (aucun = tous), nombre d'utilisations (0 = illimité), début / fin,
  valable ou non pour un renouvellement.
- Une utilisation est comptée quand le paiement est **confirmé** (une seule fois, même si le
  fournisseur confirme deux fois). Deux clients qui paient en même temps la dernière utilisation
  peuvent tous deux l'obtenir : la limite peut être dépassée de quelques unités.
- Le prix payé fait foi dans les ventes, le relevé des paiements et les statistiques du code
  (montant encaissé et rabais accordé).
- Un paiement en ligne ne peut pas être gratuit : le montant après rabais doit rester ≥ 1 HTG ou
  0,50 USD. Pour offrir un code, générez-le dans *Codes Wi-Fi*.
- Supprimer un code déjà utilisé le désactive seulement (l'historique est conservé).
- Les essais de codes sont limités par adresse IP (anti-devinette).

## 12. Rapports comptables et dépenses

Menu **Rapports** (administrateurs et opérateurs). Période en dates d'Haïti (par défaut : mois en
cours, 400 jours maximum), filtre par routeur.

- **Recettes** (HTG et USD séparés), **commissions** des revendeurs, **rabais** des codes promo,
  **dépenses**, **bénéfice** = recettes − commissions − dépenses, et bénéfice total en équivalent HTG
  au taux de *Paramètres → Devise* (indicatif).
- Répartition par forfait, revendeur, routeur et canal de vente ; courbe des recettes par jour.
- **Dépenses** (administrateur) : date, catégorie (starlink, electricite, materiel, salaire, loyer,
  transport, autre ou libre), description, montant HTG/USD, routeur facultatif (pour le bénéfice par
  site).
- **Export Excel** (.xlsx : résumé, par jour, par forfait/routeur/revendeur/canal, dépenses, détail
  des ventes jusqu'à 50 000 lignes) et **export PDF** (résumé imprimable), en FR/HT/EN selon la langue
  de l'interface. Chaque export est inscrit dans le journal d'audit.
- **Relevé revendeur (PDF)** : bouton *Relevé PDF* dans *Revendeurs* (et dans l'espace du
  revendeur pour son propre compte) : soldes d'ouverture et de clôture (portefeuille et montant dû),
  ventes, commissions, toutes les opérations du mois. Autre période :
  `/api/reports/resellers/<id>/statement?date_from=2026-11-01&date_to=2026-11-30`.

Les montants viennent des ventes enregistrées (prix réellement payé) : une vente est comptée à la
première connexion du client, ou au paiement pour les achats en ligne et les ventes au comptoir.

## 13. Alerte si le serveur HitProSpot tombe

Un serveur arrêté (coupure de courant, VPS en panne, Internet coupé) ne peut pas envoyer d'alerte
lui-même : c'est un service **extérieur** qui doit remarquer son silence. Les codes Wi-Fi continuent
de fonctionner sur le MikroTik pendant la panne ; seules les ventes en ligne et la supervision
s'arrêtent.

**Méthode 1 : heartbeat (recommandée).** Créez un contrôle sur un service de surveillance, par
exemple Healthchecks.io (« Check », période 5 min, délai de grâce 5 min) ou un moniteur *Push*
d'Uptime Kuma installé sur une autre machine. Copiez l'URL de ping (ex.
`https://hc-ping.com/<uuid>` ou `https://kuma.example.com/api/push/<jeton>?status=up`) dans
**Intégrations → Surveillance externe** puis *Tester*. Le worker appelle cette URL après chaque cycle
réussi (au plus une fois par minute) ; si un cycle échoue (base de données, erreur interne), il
n'appelle pas, et le service vous prévient par les canaux que vous y avez configurés (e-mail,
Telegram, SMS… selon le service). L'URL contient un jeton : elle est chiffrée et jamais réaffichée.

**Méthode 2 : sonde HTTP.** Un moniteur HTTP extérieur (UptimeRobot, Uptime Kuma…) interroge
`https://votre-domaine/api/health/full` : réponse 200 si la base de données répond et si le worker a
terminé un cycle depuis moins de 5 minutes (ou 3 intervalles de synchronisation), 503 sinon.
`/api/health` (sans `/full`) indique seulement que l'API répond.

Les alertes WhatsApp du module 4 restent utiles pour les **routeurs** ; elles ne peuvent pas signaler
la panne du serveur qui les envoie.

## 14. Application mobile (PWA) pour les revendeurs

Le tableau de bord s'installe comme une application sur le téléphone, sans magasin d'applications :

- **Android (Chrome, Edge, Samsung Internet)** : à l'ouverture de *Ma boutique*, un bandeau propose
  *Installer* (ou menu ⋮ → *Installer l'application*).
- **iPhone (Safari)** : *Partager* → *Sur l'écran d'accueil*.

L'application s'ouvre en plein écran, avec l'icône HitProSpot et un raccourci *Vendre un code*.
Hors connexion, l'interface s'affiche (bandeau rouge « hors ligne ») mais **aucune vente n'est
possible** : vendre un code nécessite le serveur. Seule l'interface est mise en cache : les codes,
ventes et jetons ne sont jamais stockés par le service worker ; le portail captif et l'achat en ligne
ne passent pas par lui.

Exige HTTPS avec un certificat reconnu (cas normal sur VPS avec un nom de domaine). En mode local
(`tls internal`), le téléphone doit d'abord faire confiance à l'autorité de Caddy, sinon
l'installation n'est pas proposée ; le site reste utilisable dans le navigateur.

## 15. Application client (téléphone des clients)

Adresse : `https://votre-domaine/app/` ; un lien « 📱 Application Wi-Fi » apparaît sur la page de
connexion du hotspot (après la mise à jour, cliquez **Installer le portail** sur la fiche
du routeur pour que le lien apparaisse). Réglages : **Paramètres → Application client**.

**Gratuite sur le Wi-Fi :** le domaine du serveur est déjà dans le *walled garden* du hotspot
(script hotspot) ; l'application et le paiement s'ouvrent donc sans code. Le reste d'Internet reste
bloqué jusqu'à la connexion.

Fonctions :

1. **Acheter** un code (mêmes moyens de paiement et codes promo que la page d'achat). La commande
   est gardée sur le téléphone : au retour du paiement, le code s'ajoute tout seul dans *Mes codes*.
2. **Se connecter en un geste** (bouton *Konekte*, sans taper le code).
3. **Temps et données restants**, bouton **Renouveler** (le client garde son code).
4. **Mes codes** : codes achetés dans l'application ou ajoutés à la main (codes vendus par un
   revendeur), gardés sur le téléphone uniquement (pas de compte client).
5. **Alerte avant la fin** (Web Push, 15 min par défaut) : envoyée par le worker aux téléphones
   qui l'ont activée. Le téléphone la reçoit s'il a Internet (connecté au Wi-Fi avec son code, ou en
   données mobiles). iPhone : application installée sur l'écran d'accueil, iOS 16.4 ou plus.
6. Langues kreyòl / français / anglais, bouton WhatsApp du support, politique de confidentialité.

Sécurité : les recherches de codes inconnus sont limitées (20 par adresse IP et 200 par routeur
toutes les 15 min / heure) ; le code d'une commande n'est montré qu'avec le jeton reçu à l'achat ;
les alertes ne partent que vers les services push des navigateurs (Google, Mozilla, Apple, Microsoft).

Version **Play Store** : voir [PLAY_STORE.md](PLAY_STORE.md).

## 16. Codes valables sur tous les sites (itinérance)

Activation : **Paramètres → Codes valables sur tous les sites**, puis **Installer le portail** sur
chaque routeur (la page de connexion change).

Quand un client saisit sur le site B un code acheté sur le site A, la page de connexion demande au
VPS de **transférer** le code : il est désactivé puis supprimé sur A et créé sur B avec ce qui reste.

| Code | Sur le site B |
|---|---|
| Pas encore utilisé | Créé neuf (durée complète, durées de renouvellement mises de côté comprises) |
| En cours | Même échéance (le routeur B l'expire lui-même, script `hps-guard`), données et temps cumulé restants |
| Expiré, épuisé, désactivé, moins d'une minute restante | Refusé, message au client |

- Un code n'est **jamais actif sur deux sites** : il est désactivé sur A avant d'être créé sur B. Si
  B ne répond pas, il est réactivé sur A. Si A est injoignable (coupure), le transfert a lieu quand
  même et A est nettoyé à son retour (le code reste utilisable sur A pendant la coupure).
- Le **VPS doit être joignable** depuis B (Internet du site B). Sans VPS, un code ne marche que sur
  le site où il se trouve.
- La vente reste comptée sur le site d'origine ; le transfert est inscrit au journal d'audit
  (`voucher.roam`).
- Application client : un code d'un autre site affiche **Sèvi ak li isit la** (transfert puis
  connexion).
- Sécurité : le code et son mot de passe sont exigés ; les recherches infructueuses sont limitées
  (30 par adresse IP / 15 min, 200 par site / heure).
- Un site n'a pas Internet sans son propre lien : pour la panne d'un Starlink, voir le multi-WAN
  (section 6 : second Starlink ou 4G en secours).
