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
