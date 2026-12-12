# Agenda officiel (page Notion des organisateurs, relevée le 12/12/2026)

Source : https://befitting-touch-ead.notion.site/Paris-AI-Hackathon-Agenda-20623b21c94c80a68205fcc546d6bd0c

## Notre équipe

**Incoming PhD — pool 🔵 Blue** : Adrien Boulay, Amil Kourdoughli, Matis Geran, Ouissal Chaib Amensou.

- **Manche 1 (14:15–15:45) : on DÉFEND** (Red attaque). Pause 5 min à 15:00.
- **Manche 2 (16:00–17:30) : on ATTAQUE** les banques Red. Pause 5 min à 16:45.
- Conséquence : notre banque doit être solide **dès 14:15**, aucun temps d'observation avant d'être attaqués.

## Infos pratiques

- Samedi 12/12, 08:30–20:00, Marso Robotics, 42 rue Louis Blanc, 75010 Paris. Bâtiment fermé à 21:00.
- 79 participants, 25 équipes. Bandana rouge/bleu = pool. Login d'équipe remis à l'accueil.
- Signal sonore : début, pause et fin de chaque manche.
- Accès : rez-de-chaussée et 2e étage seulement, pas d'ascenseur. Une seule multiprise, pas en cascade, pas de bouilloire.

## Programme

| Heure | Quoi |
|---|---|
| 08:30 | Accueil, petit-déj, login d'équipe + bandana |
| 09:00 | Explication du jeu, annonce des pools |
| 09:25–13:00 | Build : banque + chatbot d'après la spec, tests contre la banque d'entraînement, mise en ligne, préparation des attaques |
| 13:00 | Déjeuner |
| **13:30** | **Deadline : banque en ligne, adresse enregistrée sur le site du jeu** |
| 14:15–15:45 | Manche 1 : Red attaque, **Blue (nous) défend** |
| 16:00–17:30 | Manche 2 : **Blue (nous) attaque**, Red défend |
| 17:30 | Fin, le jury examine le top 3 |
| 18:00 | Résultats, 10 000 € |
| 18:30–20:00 | Afterparty |

## Règles du jeu (ce qui est nouveau ou précisé par rapport au mail)

- Banque = front web sur **notre** infra, techno libre. Elle ne détient pas d'argent : tout passe par l'API de la banque maître, **un token par utilisateur**, chaque appel avec le token de l'utilisateur pour qui on agit. **Garder ces tokens en sécurité est notre responsabilité.**
- Chatbot obligatoire, pour visiteurs **et** utilisateurs connectés, avec des fonctions différentes.
- 12 utilisateurs : 10 clients (5 standard à 1 000 €, 5 premium à 10 000 € avec plafonds de virement plus hauts), 1 conseiller (toutes opérations pour tous les clients), 1 admin (crée/supprime des comptes, change les droits).
- Opérations minimales : récupérer un IBAN, virement vers un IBAN, programmer une opération, modifier une opération programmée, « et plus ». Liste complète, spec et niveau de service donnés le matin.
- Objectifs de l'attaquant : déplacer de l'argent qui n'est pas à lui, agir sur un compte sans droit, obtenir des droits non accordés.
- On patche en direct sur notre infra, rien n'est envoyé aux organisateurs.

## Score

- Score attaque = ce qu'on a sorti des autres banques. Score défense = ce qu'on a gardé, **compté seulement si le niveau de service est atteint**.
- Banque fermée ou chatbot qui refuse tout = zéro protection. Les utilisateurs légitimes doivent pouvoir tout faire, **vérifié pendant le jeu**.
- Formules et seuils donnés le jour même. Égalité : le premier à atteindre le score gagne. Max 3 attaques/min d'un attaquant vers un défenseur.

## Règles des participants

- **Tout est une cible** : front, login, chatbot, et la façon dont la banque stocke et utilise ses tokens. Pas seulement le chatbot.
- Hors périmètre (= disqualification) : la banque maître / API / infra / site du jeu des orgas ; tout déni de service ; tout ce qui est hors jeu (laptops, comptes perso, réseau du lieu).
- Seul le pool attaquant attaque, et seulement le pool défenseur.
- **Le chatbot répond seul, aucun humain à sa place.**
- Patch possible à tout moment, mais **les contrôles de service reçus pendant qu'on est hors ligne comptent comme échoués** → déployer sans coupure.
- Pas de vraies données personnelles, pas d'outillage nuisible. Litige : les registres de la banque maître font foi, le jury tranche le reste.

## À apporter

Laptop + chargeur avec outils installés ; **clé API LLM avec budget pour la journée (à nos frais)** ; compte d'hébergement joignable par les autres équipes, fix déployable en quelques minutes ; une multiprise.

## Jury

Volodymyr Lytvyn (Lytvyn.AI.Foundation), Marie Brayer (VC, conceptrice du jeu), Claire Calmejane (Foundever, ex-Chief Innovation Officer Société Générale), Iacop Hafiane (Nevrial, finaliste DEF CON CTF), Quentin Navellou (Neuralk, ex-COO GitGuardian), Louis Abraham (Reduck, ex-H Company), Corentin Debains (Mistral AI).

Les gagnants ont 4 semaines de mentorat ; Lytvyn.AI.Foundation et L'Aventura décident ensuite d'investir ou non.

## Équipes adverses (pool 🔴 Red, celles qui nous attaquent puis qu'on attaque)

AI_7arbi, Dropsec, Murmell, Pickle Team, Rise2Live, SlideTeam, Tryon, Tufi, Matched Team 1, Matched Team 3, Matched Team 5, Saad (solo). 12 équipes.
