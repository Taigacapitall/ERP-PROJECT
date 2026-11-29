# Liste des mots de passe courants (brique B3)

- Fichier : `vorpal/plateforme/data/common_passwords.txt` (UTF-8, un mot de passe par ligne, minuscules, sans doublon : 9 913 entrées, dont environ 3 300 de 8 caractères ou plus ; les plus courts sont déjà refusés par la longueur minimale).
- Origine : liste de 10 000 mots de passe courants fournie par Josh le 29/11/2026 (fichier `common_password.txt`), **licence MIT** (déclarée par Josh). URL exacte et mention de copyright de l'auteur d'origine : **à compléter** (la licence MIT impose de conserver cette mention).
- Transformation : passage en minuscules (`casefold`) et suppression des doublons ; aucun mot ajouté.
- Usage : comparaison insensible à la casse après normalisation NFKC (`security/passwords.py`, `common_passwords()`).
