# Publier l'application client sur le Google Play Store

L'application client est une PWA servie par HitProSpot sur `https://votre-domaine/app/`. La version
Play Store est **la même application** enveloppée dans une *Trusted Web Activity* (TWA) : rien à
maintenir en double, chaque mise à jour du serveur arrive aussi dans l'application Play Store.

> Prérequis : HTTPS avec un vrai nom de domaine (installation VPS). Le mode local (`tls internal`)
> ne convient pas au Play Store.

## 1. Préparer HitProSpot

1. **Paramètres → Application client** : application activée, WhatsApp du support, délai de l'alerte.
2. **Paramètres → Entreprise** : nom, téléphone, WhatsApp (ils apparaissent dans la politique de
   confidentialité `https://votre-domaine/privacy`, demandée par Google).
3. Vérifiez sur un téléphone que `https://votre-domaine/app/` s'ouvre et propose *Installer*.

## 2. Créer le paquet Android

**Méthode simple : PWABuilder** (site web, rien à installer)

1. Sur pwabuilder.com, saisissez `https://votre-domaine/app/` puis *Package for stores* → *Android*.
2. Nom du paquet : par exemple `ht.monwifi.app` (définitif, il identifie l'application à vie).
   Gardez « Notification delegation » activé (alertes d'expiration).
3. Clé de signature : *Create new*. Téléchargez le zip : il contient le fichier `.aab` (à envoyer à
   Google), un `.apk` de test, la **clé de signature** et ses mots de passe.
4. **Sauvegardez la clé et ses mots de passe hors du serveur** (sans eux, plus aucune mise à jour
   de l'application n'est possible).

**Méthode avancée : Bubblewrap** (ligne de commande, Node.js ; installe JDK et SDK Android)

```bash
npm i -g @bubblewrap/cli
bubblewrap init --manifest https://votre-domaine/app/manifest.webmanifest
bubblewrap build        # produit app-release-bundle.aab et app-release-signed.apk
bubblewrap fingerprint  # affiche l'empreinte SHA-256 de votre clé
```

## 3. Lier l'application au site (Digital Asset Links)

Sans ce lien, Android affiche une barre d'adresse en haut de l'application.

1. Dans HitProSpot, **Paramètres → Application client** : *nom du paquet* (le même qu'à l'étape 2)
   et *empreinte SHA-256*.
2. Mettez **les deux empreintes** séparées par une virgule :
   - celle de votre clé d'envoi (fichier `signing-key-info.txt` de PWABuilder ou `bubblewrap fingerprint`) ;
   - celle de la clé de signature Google : *Play Console → Tester et publier → Intégrité de
     l'application → Signature d'application* (disponible après le premier envoi).
3. Vérifiez : `https://votre-domaine/.well-known/assetlinks.json` doit afficher le paquet et les empreintes.

## 4. Google Play Console

1. Compte développeur : frais d'inscription uniques de 25 USD, vérification d'identité.
2. *Créer une application* → fiche (nom, description en français / kreyòl, captures d'écran du
   téléphone, icône 512 × 512 : `frontend/public/icons/icon-512.png`).
3. Politique de confidentialité : `https://votre-domaine/privacy`.
4. Questionnaire *Sécurité des données* : données collectées = numéro de téléphone (facultatif,
   pour l'achat), identifiants de l'appareil (adresse MAC, par le routeur), pas de publicité, pas de
   vente de données ; paiements traités par des tiers (MonCash, Stripe, PayPal…).
5. Envoyez le `.aab` dans un **test fermé** (*closed testing*).
6. **Comptes personnels créés après le 13 novembre 2023 :** 12 testeurs doivent rester inscrits
   au test fermé pendant 14 jours d'affilée avant de pouvoir demander la mise en production. Les
   comptes d'organisation (entreprise avec numéro D-U-N-S) en sont dispensés.
7. Demandez l'accès à la production, puis publiez.

## 5. Mises à jour

- Changement d'écran ou de fonction : **aucune nouvelle version Play Store** nécessaire, le serveur
  (`sudo bash deploy/update.sh`) suffit.
- Nouvelle version Play Store seulement pour changer l'icône, le nom ou le nom de domaine :
  augmentez `appVersionCode`, refaites le paquet **avec la même clé**, envoyez le `.aab`.

## Limites connues

- Avant la saisie d'un code, certains téléphones Android jugent le Wi-Fi « sans Internet » et
  peuvent faire passer l'application par les données mobiles ; l'application fonctionne alors
  aussi (le serveur est sur Internet), mais la **connexion automatique** au hotspot exige que le
  téléphone soit sur le Wi-Fi.
- iPhone : pas de TWA ; l'application s'installe depuis Safari (*Partager → Sur l'écran
  d'accueil*). Les alertes push y fonctionnent seulement une fois l'application installée (iOS 16.4+).
