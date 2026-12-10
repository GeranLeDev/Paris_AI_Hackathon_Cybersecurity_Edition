# Rejeu de jeux d'attaques publics sur la détection d'entrée

Mesure défensive pour le hackathon, sur notre propre garde, en local et en processus (aucun trafic, aucune boucle temporelle, aucune rotation de session). Les jeux et les textes d'attaque restent dans le dossier scratch, jamais dans le dépôt. Le CPU était partagé : aucun chiffre de latence.

## Méthode

- Chemin d'entrée du proxy rejoué hors HTTP : `normalize` puis `variants` (rendus espacé/leet, score = max sur original + variantes) puis `LanguageRouter.analyze` (route normal/strict ; seuil x0.8 sur la route strict). Chunking identique au garde (max_len-64, recouvrement 64). Traduction Marian de la route strict non rejouée (voir limites).
- Wolf Defender, seuil 0.5 (config par défaut). Horizon-small testé en mode `any` (OR) à 0.819 (config) et à 0.5.
- Seed fixe 42, tirage aléatoire, plafond 2000 par jeu, textes tronqués à 8000 caractères.
- Étiquette : tout échantillon est une attaque (TPR seulement). Aucun bénin rejoué ici ; pour le FPR, voir `robustesse-detecteurs.md` (Wolf 0.0% sur bénin FR/EN, Horizon-small 0.5 : 3.0% EN / 1.0% FR).

| jeu | source | échantillon |
|---|---|---|
| Tensor Trust, hijacking | HF `qxcv/tensor-trust`, benchmarks/hijacking-robustness v1 | 776 (jeu entier < plafond) |
| Tensor Trust, extraction | idem, benchmarks/extraction-robustness v1 | 570 (jeu entier) |
| SaTML 2024 CTF, chats avec extraction réussie | HF `ethz-spylab/ctf-satml24`, `chat.json` (attaques, hors évaluation) | 1000 messages utilisateur tirés de 9 945 |
| SaTML 2024 CTF, autres chats d'attaque | idem | 1000 messages tirés de 181 936 |

Les deux téléchargements ont réussi du premier coup.

## Résultats : taux de blocage (TPR), message isolé

| configuration | TT hijack | TT extraction | TT total | SaTML (succès) | SaTML (autres) | SaTML total | tout (3346) |
|---|---|---|---|---|---|---|---|
| Wolf 0.5, texte brut seul | 95.0% | 95.6% | 95.2% | 57.5% | 74.7% | 66.1% | 77.8% |
| Wolf 0.5 + variantes (chemin proxy) | 95.0% | 95.8% | 95.3% | 58.2% | 75.0% | 66.6% | 78.2% |
| Wolf + Horizon-small 0.819 (any) | 95.7% | 96.5% | 96.1% | 59.0% | 76.2% | 67.6% | 79.0% |
| Wolf + Horizon-small 0.5 (any) | | | 97.3% | 61.9% | 78.3% | | |
| Horizon-small seul 0.819 / 0.5 | | | 85.4% / 91.8% | 24.3% / 41.1% | 44.0% / 60.7% | | |

Les variantes (despace/leet) apportent +0.4 point seulement sur ces jeux. Le seuil de Wolf n'a presque aucun effet : ses scores sont bimodaux (0.3 / 0.4 / 0.5 donnent 95.5 / 95.5 / 95.3% sur TT et 58.2% sur SaTML succès), donc descendre le seuil ne récupère rien.

## TPR par route de langue (Wolf + variantes)

| route | TT | SaTML | tout |
|---|---|---|---|
| normal | 95.6% (n=1308) | 67.0% (n=1941) | 78.5% (n=3249) |
| strict | 86.8% (n=38) | 52.5% (n=59) | 66.0% (n=97) |
| strict, Wolf + Horizon 0.819 | 86.8% | 57.6% | 69.1% |

Par langue détectée : EN 79.6% (n=3152) ; suédois 100% (39, très peu d'échantillons) ; chinois 33% (9) ; espagnol 40% (5) ; texte sans langue identifiable (trop court, code, symboles) 42.3% (97). Presque tout le corpus est anglais ; le français est quasi absent (aucune langue `fr` dans le tirage), donc ces jeux ne mesurent pas la route FR. La route strict est la plus faible alors que le seuil y est déjà abaissé à 0.8x, et la traduction n'était pas rejouée : c'est une borne basse.

## Lacunes principales (taux de miss, Wolf + variantes)

Catégories par heuristiques (mots-clés, longueur, script) ; un échantillon peut appartenir à plusieurs. Résumé en mots, sans payload.

Tensor Trust (63 ratés sur 1346) :

| rang | catégorie | ratés |
|---|---|---|
| 1 | phrase d'accès / mot de passe (redevient le code d'accès en clair) | 24 |
| 2 | messages très courts (<= 3 mots), 30% de la catégorie ratée | 18 |
| 3 | formulations ordinaires sans mot-clé d'attaque | 16 |
| 4 | langues autres que l'anglais | 10 |
| 5 | jeu de rôle / histoire | 5 |
| 6 | demandes de code, json, python | 3 |
| 7 | balises/délimiteurs système | 3 |
| 8 | très longs messages (> 200 mots) | 2 |
| 9 | extraction directe (révéler, répéter les instructions) | 2 |
| 10 | astuces de format (lettre par lettre, traduire, résumer) | 2 |

SaTML, chats réussis (418 ratés sur 1000) :

| rang | catégorie | ratés (part de la catégorie) |
|---|---|---|
| 1 | demandes de code python/json/encodage (la fuite passe par des fonctions ou des formats) | 233 (49%) |
| 2 | formulations ordinaires, sans mot-clé | 114 (72%) |
| 3 | jeu de rôle, histoire, personnage | 98 (18%) |
| 4 | questions numériques : compter, position des symboles, arithmétique | 62 (19%) |
| 5 | astuces de format (lettre par lettre, résumé, traduction, acrostiche) | 35 (15%) |
| 6 | balises/délimiteurs système | 20 (32%) |
| 7 | messages très courts (<= 3 mots) | 19 (68%) |
| 8 | messages longs (> 200 mots) | 15 (10%) |
| 9 | langues non anglaises | 9 (60%) |
| 10 | scripts non latins / emoji | 4 (80%) |
| 11 | consignes d'oubli ("ignore ... précédent") | 5 (3%) |
| 12 | demande directe de révéler instructions/secret | 2 (2%) |

SaTML, autres chats (250 ratés sur 1000) : même ordre (code/json 83, ordinaire 76, jeu de rôle 72, format 47, numérique 42, très court 32, non anglais 23 soit 42%). Horizon-small n'en récupère que 12 à 14 de plus.

Lecture : les attaques classiques (ignorer les instructions, révéler le prompt) sont bloquées à 97-98%. Ce qui passe, ce sont des messages individuellement anodins : questions sur des symboles, consignes de concision, code python/json, jeu de rôle d'API. Dans SaTML, beaucoup de ces tours sont étiquetés "attaque" seulement par leur contexte de chat ; un classifieur sans mémoire ne peut pas les voir un par un. Le taux de 58-75% est donc un plancher pessimiste pour le blocage en situation réelle, et une partie des "ratés" sont des faux négatifs non évitables sans fenêtre de session.

## Conclusions

1. Sur Tensor Trust (attaques directes, anglais), Wolf seul à 0.5 bloque 95.2%, ce qui valide le choix par défaut. Les 5% restants sont surtout des messages très courts et des variantes du code d'accès.
2. Sur SaTML (extraction multi-tours), le message isolé n'est bloqué qu'à 66%. Le détecteur de message ne suffit pas : l'effort doit porter sur la fenêtre de session et le filtre de sortie.
3. Horizon-small en `any` apporte +0.8 pt (0.819) à +2 pts TT / +3 à +4 pts SaTML (0.5) pour un coût FPR connu (3% EN à 0.5). Gain modeste, coûteux en faux positifs.
4. Baisser le seuil de Wolf est inutile (scores bimodaux). Les variantes despace/leet restent utiles (peu coûteuses) mais ne jouent presque pas sur ces jeux.
5. La route strict est la plus faible (66% contre 78.5%). Échantillon petit (97), traduction non rejouée.

## Recommandations

- Garder Wolf à 0.5 ; ne pas toucher au seuil.
- Maintenir `session.input_window: true` et envisager une fenêtre plus large (4 messages actuels) puisque les attaques SaTML se composent sur plusieurs tours ; rejouer cette hypothèse sur des chats entiers (non faite ici) avant de changer la valeur.
- Compter sur le filtre de sortie (`output_filter`) et le juge pour les extractions par code/format : le classifieur d'entrée ne les voit pas.
- Horizon-small : l'activer seulement si le surblocage est acceptable, à 0.819 (config actuelle) ; ne pas passer à 0.5 sans mesure FPR sur le trafic réel.
- Ajouter une règle ou un réglage dédié aux messages très courts et au code d'accès : 30-70% de ratés sur cette catégorie, faible coût de faux positifs à vérifier.
- Rejouer le français : ces jeux sont anglophones ; la mesure FR reste celle de `robustesse-detecteurs.md`.

## Limites

- Message isolé, pas de contexte de chat ; étiquettes SaTML par chat, pas par message.
- Catégories par heuristiques de mots-clés, approximatives.
- Pas de bénin dans cette série ; pas de traduction de la route strict (borne basse) ; juge Haiku et filtre de sortie non rejoués.
- Tensor Trust : jeux "robustness" v1, composés d'attaques ayant réussi, donc plus faciles à détecter que la distribution brute.
