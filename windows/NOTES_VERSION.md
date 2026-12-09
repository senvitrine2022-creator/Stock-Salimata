## StockSalimata 1.5.0 — Sécurité renforcée

**Installation** : téléchargez `StockSalimata_Setup_1.5.0.exe` ci-dessous et lancez-le (pas besoin d'être administrateur).
Vos données, votre code PIN et votre licence sont conservés.

### Sécurité
- **Licence infalsifiable** : les clés d'activation sont désormais des signatures numériques (Ed25519). Le logiciel ne contient plus de quoi fabriquer une clé. Les ordinateurs déjà activés restent activés.
- **Code PIN protégé contre les essais** : après 5 codes faux, blocage de 1 min, puis 5 min, 15 min et 1 h. Les codes trop simples (1234, 0000…) sont refusés.
- **Journal d'audit** (Paramètres > Journal d'audit, réservé au gérant) : modifications de prix, suppressions, sorties manuelles de stock, annulations, encaissements, paiements fournisseurs, paramètres, restaurations, essais de PIN… Chaque ligne est chaînée à la précédente : toute retouche ou suppression est détectée. Export CSV/Excel.
- **Connexion Google chiffrée** : le jeton d'accès est chiffré avec la protection de Windows et ne fonctionne pas s'il est copié sur un autre ordinateur.
- **Sauvegardes vérifiées** : chaque sauvegarde a une empreinte, contrôlée avant toute restauration (fichier modifié ou abîmé = alerte).
- **Sauvegarde chiffrée par mot de passe** (.ssbk, AES-256) pour la clé USB ou l'envoi, et **restauration** d'une sauvegarde depuis Paramètres.
- **Période d'essai** : elle ne peut plus être relancée en effaçant des fichiers ou en reculant la date de l'ordinateur.

Assistance : WhatsApp +221 77 760 65 88 · ya2prod1993@gmail.com
