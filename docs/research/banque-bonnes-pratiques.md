# Banque avec chatbot : bonnes pratiques de défense (recherche du 11/12/2026)

Synthèse de quatre recherches (compétitions, autorisation des agents, incidents et failles web, opérations et contrôles anti-fraude). Les notes complètes avec les liens sont hors dépôt. **Confiance : moyenne.** Les agents ont lu surtout des résumés ; les preprints de 2026 (identifiants arXiv 26xx) ne sont lus que dans leurs résumés, leurs chiffres sont indicatifs. Aucune compétition publique « banque IA » avec score de service n'a été trouvée. Le volet attaque n'a pas été recherché (la recherche a été interrompue par les garde-fous du modèle).

## Architecture minimale (confiance élevée)
Le modèle est un proposeur non fiable derrière une passerelle déterministe.
1. **Identité et rôle viennent de la session serveur**, jamais d'un argument d'outil rempli par le modèle. Aucun identifiant de compte ou d'utilisateur dans les schémas d'outils.
2. **Autorisation vérifiée à chaque appel dans la couche API/données, avec le jeton de l'utilisateur.** Le chatbot n'a aucun identifiant de service.
3. **Outils étroits, listés par type de session** (visiteur, client, conseiller, admin). Le visiteur n'a aucun outil de compte.
4. **Écriture confirmée hors du chat** : le chatbot crée seulement un virement en attente ; l'exécution passe par une confirmation rendue par le serveur et liée au montant, à l'IBAN et au compte source (principe du lien dynamique de la directive PSD2).
5. **Limites en base de données** : plafond par opération et par jour, vitesse, délai ou plafond bas pour un bénéficiaire nouveau, clé d'idempotence. Revérifier à l'exécution d'un virement programmé.
6. **Conseiller** : table d'affectation conseiller-client, contexte « agit pour X » explicite, un client par session, acteur et sujet journalisés. Le contenu écrit par les clients (libellés, noms, mémos) est non fiable.
7. **Admin** : ne pas exposer le changement de droits par le chatbot. Si c'est nécessaire : validation hors chat, règle des quatre yeux. Rôles relus en base à chaque appel, jamais mis en cache dans la session ni le prompt.
8. Le chatbot n'annonce jamais un succès sans confirmation de la banque maître.

## Contrôles web les moins chers (environ 1 h ou moins chacun)
Cookie de session HttpOnly, Secure, SameSite ; jeton CSRF ou contrôle d'Origin sur les actions ; sortie du bot rendue en texte brut, pas d'images externes, CSP ; limitation de débit sur connexion, chat et virements, plafond de dépense de jetons ; identifiants par défaut changés, secrets hors du dépôt ; jetons et données personnelles masqués dans journaux et historique ; jamais de SQL ou de code écrit par le modèle exécuté.

## Chiffres utiles (indicatifs)
- AgentDojo (GPT-4o, toutes suites) : filtre d'outils 73,1 % d'utilité / 6,8 % de succès d'attaque ; détecteur d'injection 41,5 % / 8,0 % ; aucune défense 69,0 % / 57,7 %. Un détecteur seul coûte beaucoup d'utilité.
- Gray Swan x UK AISI : la plupart des agents violent leurs règles en 10 à 100 requêtes ; les attaques se transfèrent entre modèles. Ne pas compter sur le modèle.
- Progent : succès d'attaque de 39,9 % à 1,0 % ; CaMeL : 77 % des tâches avec sécurité prouvée contre 84 % sans défense. Les implanter entièrement : à ignorer (trop long).
- Attaquants adaptatifs : tous les 12 défenses testées dans « The Attacker Moves Second » ont été contournées. Les règles de code comptent, pas les consignes dans le prompt.
- CTF attaque/défense (arXiv 2510.17521) : correctifs réussis 54,3 % sans contrainte, 23,9 % si la disponibilité doit rester, 15,2 % si toutes les intrusions doivent être bloquées. Un correctif mal testé coûte du service.

## Limites connues des défenses de politique d'outils
Elles bloquent les capacités non autorisées mais pas l'abus dans les droits de l'utilisateur ni les attaques purement textuelles. Les petits virements répétés sous le plafond restent possibles : prévoir plafond journalier et alerte de vitesse. Un filtre d'outils échoue environ 17 % du temps quand les outils nécessaires suffisent à l'attaque. Les vecteurs « virement programmé modifié juste avant l'exécution » et « mémo relu plus tard par le conseiller » viennent du raisonnement et de la pratique des paiements, pas de sources sur les agents.

## Opérations pendant la manche (90 minutes)
- Avant : sauvegarde du code et de la base, identifiants renouvelés, script de non-régression de **toutes** les opérations légitimes (c'est notre propre vérificateur de service), exécuté après chaque correctif.
- Début de manche : phase de lecture seule (journaux, trafic), puis un seul correctif testé à la fois, retour arrière répété, une seule personne déploie.
- Alertes sur les changements d'état (nouvel IBAN, changement de rôle, virement programmé modifié), pas sur des signatures de charge.
- Chaque contrôle derrière un interrupteur pour le relâcher tout de suite. Pas de blocage dur ni de plafond journalier serré. Garder les limites au-dessus de ce que le vérificateur de service utilise : à demander au briefing.
- Gel des changements les 15 dernières minutes ; journal de passation à la mi-temps.
- Quatre rôles : surveillance, correctifs, attaque, tests et infrastructure.

## Portail visiteur (non connecté)
Le plus sûr : aucun outil de compte, base de connaissances publique validée. Risques : recherche d'identifiant ou énumération d'utilisateurs, fuite du prompt et des schémas d'outils (le considérer public), abus de coût en jetons, promesses engageantes (jugement Air Canada), contenu stocké relu plus tard, droits conservés quand un visiteur se connecte en cours de conversation (réinitialiser le contexte à la connexion).

## Ce qui n'est pas du ressort du kit
Toutes les règles ci-dessus sont du code de la banque, à écrire samedi. Le kit apporte : `guard` (détecteurs, filtre de sortie sur les jetons, bans, journaux), `agent_kit` (politique d'outils), tableau de bord, rejeu, `benign_bank.txt`.
