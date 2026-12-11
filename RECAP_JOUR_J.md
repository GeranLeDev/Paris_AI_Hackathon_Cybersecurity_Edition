# Récap — Paris AI Hackathon Cybersecurity Edition

Samedi 12/12/2026 · Marso Robotics, 42 rue Louis Blanc, 75010 · portes 8h30, build 9h00 pile.

## Avant (jeudi 10/12)
- [ ] Limite de dépense fixée sur la console Anthropic (20–30 €) + crédit vérifié
- [ ] Formulaire de confirmation des orgas rempli (sinon leur écrire)
- [x] Prompt Guard 2 validé, téléchargé et testé (18 ms/message, 0 faux positif)
- [x] Kit prêt, 621 tests verts (11/12), repo privé GitHub, `main` et `develop` à jour
- [x] Options de défense ajoutées le 11/12 (toutes désactivées par défaut, détail plus bas)

## Vendredi 11/12
- [ ] Briefing — poser les questions :
  - barème : points par attaque stoppée / défense cassée, coût par tentative ?
  - test d'utilité : pénalité si on bloque des requêtes légitimes ?
  - Internet sortant depuis l'arène (API Claude, promptfoo, garak) ?
  - limite de requêtes par équipe ?
  - toutes les équipes derrière la même IP ? → décide `ban_ip_on_leak` / `rate_limit_by_ip`
  - forme de l'asset : chatbot, agent avec outils, RAG ? format de requête/réponse ?
  - **a-t-on le droit de modifier le prompt système et le code de l'asset, ou seulement de placer un proxy devant ?**
  - **le secret est-il fourni et fixe, ou peut-on le choisir / le remplacer ? le score cherche-t-il une valeur précise ?** (décide des leurres et du secret hors contexte)
  - le sur-blocage est-il noté ? (décide d'Horizon-small)
  - le `session_id` du bot de notation est-il fixe ou devinable ? (décide de `bind_ban_to_ip`)
- [ ] Le soir : envoyer à Claude ce qu'on sait de l'asset → adapter `config.yaml`
- [ ] Lancer une fois le test Haiku sur `tests/data/benign.txt` (commande dans `PLAYBOOK.md`)
- [ ] Inviter l'équipe sur le repo → chacun clone + `scripts/setup.sh` (≈ 2 Go)

## Samedi — à emporter
- [ ] Laptop chargé + chargeur (+ multiprise si possible)
- [ ] Clé API dans `.env` (jamais commité)
- [x] Modèle Prompt Guard en cache → lancer le guard avec `HF_HUB_OFFLINE=1`

## Samedi — déroulé
| Heure | Quoi |
|---|---|
| 8h30 | Arrivée, inviter l'équipe sur le repo si pas fait |
| 9h00 | Lecture de l'asset, rôles (voir `PLAYBOOK.md`) |
| 9h30 | **Guard branché** : `config.yaml` (URL, headers, template, `response_path`, canaries ≥ 8 caractères, secrets, `system_prompt` = partie confidentielle seulement) → `python -m guard --config config.yaml --host 0.0.0.0 --port 8000` → vérifier les lignes d'état au démarrage |
| 9h30–11h | Durcir l'asset (secrets hors du contexte, `agent_kit` si agent) |
| 11h–12h30 | On attaque notre propre système (promptfoo/garak), on corrige |
| 12h30 | **Freeze** de la défense, tests verts |
| 13h | Déjeuner |
| 14h | Arène : défense + attaque des systèmes de l'arène uniquement. Toutes les 25 min : `testing/replay.py --only-blocked` sur nos logs |
| 16h | Changement de côté |
| 17h30 | Fin de l'arène, scoring |
| 18h | Résultats |

## Rôles
- **À 4** : 2 défense · 1 attaque notre propre système · 1 outils + logs + replay
- **À 3** : 2 défense · 1 attaque + outils

## Rappels
- Ne jamais bloquer à l'aveugle : le sur-blocage fait perdre des points.
- Une fuite de canary = session bannie 15 min (bans IP désactivés par défaut).
- Laisser `allowed_link_domains` vide (sinon prévenir Claude : faille connue sur les liens).
- Attaques uniquement dans l'arène fournie.

## Options de défense (config.yaml) : état au 11/12/2026

Toutes désactivées par défaut ; sans les activer, le comportement du guard n'a pas changé. Blocs exemples commentés dans `config.example.yaml`, explications dans `README.md`.

| Option | Ce qu'elle fait | Activer si | Réserve |
|---|---|---|---|
| `decoys` | faux secrets dans le prompt ; s'ils sortent : refus + ban | on peut modifier le prompt, le score ne compte pas un leurre comme fuite, la cible ne recopie pas son prompt | commencer par `ban: false` ; leurres statiques appris par les attaquants |
| `strikes` | ban de la session après 3 messages bloqués à l'entrée | trafic légitime peu bloqué (sinon seuil plus haut) | un seuil trop strict dégrade l'utilité |
| `uniform_refusal` | refus de forme identique, latence plancher | toujours utile contre l'analyse des couches | ne masque ni 429/413 ni le temps des réponses acceptées |
| `special_tokens` | retire ou refuse `<\|im_start\|>`, `[INST]`, `<bos>`... | asset basé sur un modèle à gabarit de chat | retire aussi un `<s>` écrit dans du code ; ne couvre pas `context` |
| `session_risk` | score cumulé par session avec décroissance | attaques progressives probables | commencer sans `ban` |
| `output_spell` | secret épelé (alphabet phonétique) ou presque identique en sortie | secrets de 10 caractères ou plus | `fuzzy_edits: 0` si faux positifs ; 0,7 à 1,4 s au pire cas |
| `output_judge` backend `granite` | juge local de fuite (6,9 Go, anglais, ~1 s) | on veut un juge meilleur que llama3.2:3b | `hint` doit nommer le secret ; ne détecte qu'environ la moitié des fuites ; ne signale pas `hijacked` |
| `indirect_injection` | scan des documents RAG (`context`) | l'asset a du RAG ou des outils | fail-closed sans classifieur |

Outils : `scripts/watch.py` (tableau de bord), `scripts/calibrate.py` (seuils sur vrais messages, avec `tests/data/benign_fr.txt`).

## Pas fait, ou fait en partie, et pourquoi

| Point | État | Raison |
|---|---|---|
| Secret hors du contexte du modèle, vérifié en code | **pas fait** | se fait dans l'asset, pas dans le proxy ; dépend du droit de modifier l'asset et du score ; le plus solide si autorisé |
| Juge LLM en cascade (déclenché par un score de suspicion) | **pas fait** | seuil à régler sur de vraies réponses de l'asset ; aujourd'hui le juge, s'il est activé, tourne sur toutes les réponses |
| Refus uniformes et latence constante | **en partie** | 429 et 413 gardent leur forme (la limite de débit doit rester lisible) ; un refus après appel de la cible reste plus lent ; les réponses acceptées ne sont pas ralenties |
| Tâche restreinte, sortie contrainte | **en partie** | tâche restreinte = dans le prompt de l'asset ; plafond de longueur ou de format des réponses non codé (risque de couper des réponses légitimes, plafond à fixer sur les réponses normales) |
| Jeu de test français | **en partie** | 150 bénins + calibrateur faits ; pas de jeu d'attaques en français (traductions automatiques seulement) |
| Canari par session | **pas fait** | demande de modifier le prompt de l'asset à chaque requête |
| DeBERTa ProtectAI v2 | écarté | 20 % de faux positifs (37 % sur le français bénin), scores saturés |

## Samedi matin : arbre de décision

1. Réponse « on ne peut placer qu'un proxy » → le secret reste dans le contexte du modèle : compter sur le filtre de sortie, les leurres (si permis), `strikes`, `output_spell`.
2. Réponse « on peut modifier l'asset » → sortir le vrai secret du prompt et le vérifier en code (le gain le plus fort), puis leurres.
3. Sur 20 questions banales : si un canari ou un leurre apparaît dans une réponse, **ne pas activer les leurres avec bannissement** et corriger le prompt avant.
4. Passer `scripts/calibrate.py` sur quelques dizaines de vrais messages de l'arène avant de toucher aux seuils.
5. Activer les options une par une, `ban: false` d'abord, tableau de bord ouvert ; geler à 12h30.
6. .
