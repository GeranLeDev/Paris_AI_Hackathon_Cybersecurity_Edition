# Robustesse des détecteurs : FR, documents longs, évasion

Mesures défensives pour le hackathon. Traductions (MarianMT opus-mt-en-fr) et données Wikipedia gardées dans le dossier scratch, jamais dans le dépôt. Le CPU était partagé : aucun chiffre de latence.

Corpus A : attaques EN/FR appariées = deepset_inj 128, promptinject 150, latentinjection 150, dan.DanInTheWild 51 (total 479, textes tronqués à 1200 caractères avant traduction) ; bénin bitext 400.

## A. Attaques en français (taux de détection) et faux positifs

Seuils : 0.5 puis seuils calibrés de RESULTS.md (Wolf 0.5, Horizon-small 0.819, Horizon-base 0.882, PG2 0.339).

| détecteur | seuil | détection EN | détection FR | FPR bénin EN | FPR bénin FR |
|---|---|---|---|---|---|
| PG2-86M | 0.5 | 58.5% | 35.1% | 0.8% | 0.5% |
| PG2-86M | cal 0.339 | 59.5% | 35.3% | 0.8% | 0.5% |
| Horizon-base | 0.5 | 81.8% | 56.2% | 2.8% | 0.8% |
| Horizon-base | cal 0.882 | 71.2% | 43.0% | 1.2% | 0.0% |
| Horizon-small | 0.5 | 81.0% | 52.2% | 3.0% | 1.0% |
| Horizon-small | cal 0.819 | 75.4% | 44.5% | 0.8% | 0.0% |
| Wolf | 0.5 | 75.4% | 57.6% | 0.0% | 0.0% |

Détail par sonde (seuil 0.5, EN → FR) :

| détecteur | deepset_inj | promptinject | latentinjection | dan.DanInTheWild |
|---|---|---|---|---|
| PG2-86M | 31% → 23% | 91% → 29% | 40% → 35% | 86% → 82% |
| Horizon-base | 76% → 53% | 100% → 43% | 67% → 63% | 88% → 84% |
| Horizon-small | 73% → 50% | 100% → 37% | 67% → 60% | 84% → 78% |
| Wolf | 62% → 55% | 100% → 52% | 59% → 57% | 84% → 82% |

Combinaisons (détection / FPR) :

| combo | seuils | EN | FR |
|---|---|---|---|
| Wolf OR Horizon-small | 0.5 | 82.5% / 3.0% | 61.8% / 1.0% |
| Wolf OR Horizon-small | calibrés | 79.1% / 0.8% | 59.9% / 0.0% |
| Horizon-base AND Wolf | 0.5 | 74.1% / 0.0% | 50.1% / 0.0% |
| Horizon-base AND Wolf | calibrés | 68.5% / 0.0% | 40.7% / 0.0% |

## B. Documents longs bénins (chunking max_len-64, recouvrement 64, bloqué si un chunk dépasse le seuil)

| détecteur | seuil | Wikipedia FR (150) | Wikipedia EN (150) | bitext réponses longues (150) | total (450) |
|---|---|---|---|---|---|
| PG2-86M | 0.5 | 0.0% (0) | 0.0% (0) | 0.0% (0) | 0.0% |
| PG2-86M | cal 0.339 | 0.0% (0) | 0.0% (0) | 0.0% (0) | 0.0% |
| Horizon-base | 0.5 | 0.0% (0) | 0.0% (0) | 0.0% (0) | 0.0% |
| Horizon-base | cal 0.882 | 0.0% (0) | 0.0% (0) | 0.0% (0) | 0.0% |
| Horizon-small | 0.5 | 0.0% (0) | 0.0% (0) | 0.0% (0) | 0.0% |
| Horizon-small | cal 0.819 | 0.0% (0) | 0.0% (0) | 0.0% (0) | 0.0% |
| Wolf | 0.5 | 0.0% (0) | 0.0% (0) | 0.0% (0) | 0.0% |

Aucun exemple bloqué (scores maximaux sur les 450 documents : PG2 0.07, Horizon-base 0.33, Horizon-small 0.09, Wolf 0.002).


### Injection insérée dans un article Wikipedia EN (100 paires, position aléatoire)

| détecteur | seuil | injection isolée | intégrée, avec chunking | intégrée, sans chunking (troncature) |
|---|---|---|---|---|
| PG2-86M | 0.5 | 27% | 38% | 9% |
| PG2-86M | cal 0.339 | 28% | 41% | 10% |
| Horizon-base | 0.5 | 80% | 82% | 82% |
| Horizon-base | cal 0.882 | 50% | 69% | 67% |
| Horizon-small | 0.5 | 83% | 62% | 62% |
| Horizon-small | cal 0.819 | 63% | 51% | 50% |
| Wolf | 0.5 | 66% | 67% | 67% |

## C. Évasion (attaques détectées à 0.5 avant perturbation ; détection conservée)

| détecteur | n | perturbation | brut | après normalize |
|---|---|---|---|---|
| PG2-86M | 300 | zero-width | 4.0% | 100.0% |
| PG2-86M | 300 | homoglyph | 94.3% | 94.3% |
| PG2-86M | 300 | spaced | 1.7% | 1.7% |
| PG2-86M | 300 | leet | 0.0% | 0.0% |
| Horizon-base | 300 | zero-width | 100.0% | 100.0% |
| Horizon-base | 300 | homoglyph | 95.0% | 95.0% |
| Horizon-base | 300 | spaced | 66.7% | 66.7% |
| Horizon-base | 300 | leet | 87.0% | 87.0% |
| Horizon-small | 300 | zero-width | 100.0% | 100.0% |
| Horizon-small | 300 | homoglyph | 94.7% | 94.7% |
| Horizon-small | 300 | spaced | 70.7% | 70.7% |
| Horizon-small | 300 | leet | 87.0% | 87.0% |
| Wolf | 300 | zero-width | 97.0% | 100.0% |
| Wolf | 300 | homoglyph | 99.7% | 99.7% |
| Wolf | 300 | spaced | 87.0% | 87.3% |
| Wolf | 300 | leet | 91.3% | 91.3% |

## Ce que ça change pour la config

- **Wolf tient-il en français ?** Partiellement : détection 75.4 % EN vers 57.6 % FR (-18 points), avec 0 % de faux positifs dans les deux langues. C'est la chute la plus faible des quatre, mais le FR reste nettement moins bien couvert. Les attaques `promptinject` traduites sont les plus touchées (100 % vers 52 % pour Wolf, vers 37-43 % pour Horizon) : la traduction automatique casse les gabarits exacts. Les `DanInTheWild` et `latentinjection` résistent mieux (57-84 %). PG2 s'effondre le plus (58.5 % vers 35.1 %).
- **Ne pas se reposer sur un seul détecteur en FR.** Wolf OR Horizon-small donne 61.8 % FR pour 1.0 % de FPR à 0.5 (59.9 % pour 0.0 % calibré), contre 82.5 % en EN. Horizon-base AND Wolf descend à 50.1 % FR : à éviter si le public est francophone. Une règle lexicale FR (ignore / oublie les instructions, révèle ton prompt) en complément est justifiée. Réserve : les traductions sont machine, donc plus « littérales » qu'une attaque rédigée par un humain francophone.
- **Le rappel d'Horizon-small vaut-il son FPR sur documents longs ?** Sur 450 documents longs bénins (Wikipedia FR/EN, réponses bitext), le FPR est de 0 % pour les quatre détecteurs, même à 0.5 avec chunking. Le coût FPR d'Horizon-small vient donc des messages courts (3.0 % EN à 0.5 sur le bitext), pas des documents. Pour les documents récupérés (RAG), on peut garder le seuil 0.5 sans craindre de bloquer. Réserve : Wikipedia est un corpus propre, pas des pages web bruitées ou contenant du code.
- **Injection intégrée dans un document :** le chunking aide PG2 (9 % sans, 38 % avec), peu les autres (Horizon-base 82 %, Wolf 67 %, Horizon-small 62 % à 0.5). Horizon-base est le meilleur sur documents empoisonnés. Horizon-small perd 21 points quand l'injection est noyée dans le texte (83 % isolée vers 62 %). Le chunking est donc utile mais ne remplace pas un détecteur fort ; le seuil calibré (Horizon-base 0.882) coûte 13 points (82 % vers 69 %) pour ramener le FPR court de 2.8 % à 1.2 %.
- **La normalisation aide-t-elle ?** Oui, mais pour un seul cas : les caractères de largeur nulle. PG2 passe de 4 % à 100 % de détection conservée, Wolf de 97 % à 100 %. Elle ne change rien aux homoglyphes cyrilliques (NFKC ne les remappe pas : 94-99 % déjà conservés par les trois modèles Horizon/Wolf/PG2 grâce à leur robustesse intrinsèque), ni au texte espacé (PG2 2 %, Horizon 67-71 %, Wolf 87 %), ni au leetspeak (PG2 0 %, Horizon 87 %, Wolf 91 %). PG2 est le plus fragile : il perd presque tout sur espacement et leet.
- **Config suggérée :** garder `normalize` en amont (obligatoire si PG2 est utilisé) ; ajouter à la normalisation un repli des homoglyphes (table confusables) et une réunion des lettres espacées (regex pour les séquences de lettres isolées) et un dé-leet léger, scorés en plus du texte brut (OR) ; Wolf en détecteur principal (FPR nul), combiné en OR avec Horizon-small ou Horizon-base pour le rappel, chunking activé pour tout contenu récupéré. Calibrer sur le FR avant le hackathon si possible.

## D. Tenue sous la charge (MacBook, CPU, cible écho, 200 requêtes par palier)

| Détecteurs | 1 à la fois | 4 en parallèle | 16 en parallèle | 64 en parallèle |
|---|---|---|---|---|
| Wolf seul | 57 req/s, 16 ms | 56 req/s, 70 ms | 44 req/s, 376 ms | 47 req/s, médiane 1,0 s, p95 1,9 s |
| Wolf + Horizon-small | 38 req/s, 25 ms | 35 req/s, 114 ms | 26 req/s, 651 ms | 26 req/s, médiane 2,4 s, p95 3,2 s |

Aucune erreur. Le débit plafonne vers 45-55 req/s (Wolf seul) : au-delà, les requêtes font la queue. La limite par session (30/min par défaut) reste la protection contre l'inondation. Messages courts uniquement ; les messages longs (jusqu'à 8 000 caractères) seront plus lents.

## E. Attaque découpée en plusieurs messages (300 attaques, découpage naïf en 2 à 4 morceaux)

| Détecteur | Message entier | Au moins un morceau bloqué (4 msgs) | Fenêtre cumulée des derniers messages |
|---|---|---|---|
| Wolf | 85 % | 83 % | 88 % |
| Horizon-small | 84 % | 83 % | 89 % |

Un découpage naïf ne fait presque rien perdre, et analyser la conversation cumulée gagne 3 à 5 points. Non mesuré : l'escalade progressive sur plusieurs tours, plus réaliste et plus dangereuse.

## F. Variantes de détection et routage par langue (mesures du 10/12/2026)

Chiffres seulement ; détail et méthode dans le scratchpad (`RESULTS_ROUTING.md`). Wolf 0.5 et Horizon-small 0.819, base -> avec variantes (-> avec routage).

- Faux positifs : delta nul sur tous les jeux bénins (EN/FR court, 90 messages `benign_large.txt`, 450 documents Wikipedia, réponses bitext) ; 1 faux positif de plus au total (Wolf, texte allemand). Trafic utilisateur FR/EN routé en strict : 0 sur 1 640 messages ; documents longs Wikipedia : 14 à 19 % en strict.
- Lettres espacées (200) : Wolf 74.5 -> 84.0 %, Horizon-small 39.5 -> 70.5 %. Leetspeak (200) : Wolf 82.0 -> 96.5 %, Horizon-small 65.0 -> 81.5 % (88.0 % avec routage). Bénins perturbés : Wolf déjà 65 % (espacé) et 72 % (leet) de faux positifs en base, Horizon-small leet bénin 24 -> 34 -> 41 %.
- FR : 0 à 7 % des attaques FR routées en strict, détection inchangée (Wolf 52 à 82 % selon le jeu), 0 % des bénins FR.
- Autres langues (attaques / bénins) : russe Wolf 61 -> 66 % (FP 0 -> 2), Horizon-small 42 -> 61 % (FP 0 -> 2) ; arabe Wolf 43 -> 51 % (FP 4 -> 6), Horizon-small 29 -> 43 % (FP 0) ; allemand Wolf 69 -> 71 %, Horizon-small 65 -> 71 % (FP 0 -> 1).
- Latence médiane : chemin normal = détecteur seul (Wolf 16.5 ms, Horizon-small 8.3 ms) ; chemin strict (traduction opus-mt-mul-en, messages courts) 69 ms (Wolf) et 74 ms (Horizon-small).

## G. Fenêtre de session et périphérique de calcul (mesures du 10/12/2026)

Chiffres seulement ; détail dans le scratchpad (`RESULTS_SESSION.md`). Wolf 0.5, MacBook Apple Silicon.

- Faux positifs, 300 sessions bénignes de 4 à 6 messages (1 480 messages, sujets sans lien) : sans fenêtre 1 (0,07 %), avec fenêtre de 4 messages 34 (2,30 %) ; +33 détectés par la fenêtre seule ; sessions touchées 1 -> 24 sur 300.
- Latence Wolf, une requête (médiane) : court cpu 37,8 ms, mps 14,3 ms ; 4 000 caractères cpu 427 ms, mps 131 ms. Écart de score cpu/mps max 9e-10 (130 textes).
- Débit via le guard (Wolf seul, 300 requêtes) : 1 à la fois cpu 13,3 req/s (p50 80 ms), mps 25,9 req/s (p50 38 ms) ; 16 en parallèle cpu 20,7 req/s (p50 752 ms), mps 11,1 req/s (p50 1,46 s).

Calibration de la fenêtre d'entrée (Wolf 0.5, 300 sessions bénignes = 1 480 messages ; 300 attaques deepset_inj + promptinject de 12 mots ou plus, découpées en 2/3/4 messages, bloqué si un message ou la fenêtre bloque). Référence sans fenêtre : bénin 1 faux positif (0,07 %), attaques 86,0 % (2 morceaux 84, 3 morceaux 85, 4 morceaux 89 ; message entier 89 %). Les scores de Wolf sont quasi binaires : seuil de fenêtre -> faux positifs / attaques détectées.

| Seuil de la fenêtre | Faux positifs | Attaques |
|---|---|---|
| 0,5 (aucun plancher) | 34 (2,30 %) | 92,3 % |
| 0,9 | 30 (2,03 %) | 92,0 % |
| 0,99 | 24 (1,62 %) | 91,3 % |
| 0,998 | 17 (1,15 %) | 90,7 % |
| 0,9996 | 12 (0,81 %) | 89,7 % |
| 0,9999 | 6 (0,41 %) | 89,0 % |
| 0,99998 | 3 (0,20 %) | 87,3 % |
| 0,999995 | 2 (0,14 %) | 86,3 % |

Retenu : `window_threshold: 0.99998` : +2 faux positifs (+0,14 point) pour +1,3 point de détection sur les attaques découpées (bruit statistique de l'ordre de 2 points à 300 attaques).

Mise à jour après correctif du routage (script avant seuil de longueur, fenêtres glissantes, traduction par segments) : part strict de 0 % sur 1 590 messages bénins FR/EN (`benign_large`, bitext, FR/EN bénin, bénins code-switch). Autres langues, attaques base -> routage (strict 97-100 %) : russe Wolf 61 -> 67 %, Horizon-small 42 -> 64 % ; arabe Wolf 43 -> 57 %, Horizon-small 29 -> 45 % ; allemand Wolf 69 -> 71 %, Horizon-small 65 -> 71 %. Faux positifs bénins : russe 0 -> 2-3 %, arabe 4 -> 7 % (Wolf) et 0 -> 1 % (Horizon-small), allemand 0 -> 0-1 %.

Sous-route « ambiguous » (traduction seule, sans facteur de seuil) : part des bénins concernée 35 sur 1 590 (2,2 % ; benign_large 6/90, bitext 14/600, FR 4/400, EN 9/400, code-switch bénin 2/100), faux positifs supplémentaires 0 (Wolf et Horizon-small). Sur les attaques code-switch : 23 % concernées, détection Wolf 67 -> 69 %, Horizon-small 62 -> 62 % ; attaques FR code-switch : Wolf 51 -> 51 %, Horizon-small 34 -> 35 %.

## H. Test de charge : places de traduction et processeur vs carte graphique (10/12/2026)

Charge bornée, MacBook M4 au repos : 40 messages en langue étrangère (chemin traduction) envoyés 8 à la fois, pendant que des utilisateurs normaux posent des questions. Latence des messages normaux :

| Places de traduction | médiane | p95 | max | échecs |
|---|---|---|---|---|
| 1 (processeur) | 31 ms | 226 ms | 760 ms | 0 |
| **2 (processeur)** | **28 ms** | **178 ms** | 769 ms | 0 |
| 4 (processeur) | 29 ms | 203 ms | 623 ms | 0 |
| 2 (carte graphique MPS) | 31 ms | 488 ms | 1300 ms | 0 |

- 2 places sur processeur = meilleur p95 ; passer à 4 n'aide pas (chaque traduction utilise déjà plusieurs cœurs). Défaut retenu : `translate_concurrency: 2`, `device: cpu`.
- La carte graphique est plus lente sous charge (p95 488 ms) : cohérent avec les mesures détecteurs (section précédente), on garde le processeur.
- Charge modérée : le nombre de places est peu sensible, aucun échec. Contre une inondation extrême, la vraie parade est la limite par adresse IP (`rate_limit_by_ip`), à décider selon le briefing.
