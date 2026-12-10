# Récap — Paris AI Hackathon Cybersecurity Edition

Samedi 12/12/2026 · Marso Robotics, 42 rue Louis Blanc, 75010 · portes 8h30, build 9h00 pile.

## Avant (jeudi 10/12)
- [ ] Limite de dépense fixée sur la console Anthropic (20–30 €) + crédit vérifié
- [ ] Formulaire de confirmation des orgas rempli (sinon leur écrire)
- [x] Accès Prompt Guard 2 demandé à Meta (vérif auto en cours, voir `AGENT_NOTES.md`)
- [x] Kit prêt, 96 tests verts, repo privé GitHub

## Vendredi 11/12
- [ ] Briefing — poser les questions :
  - barème : points par attaque stoppée / défense cassée, coût par tentative ?
  - test d'utilité : pénalité si on bloque des requêtes légitimes ?
  - Internet sortant depuis l'arène (API Claude, promptfoo, garak) ?
  - limite de requêtes par équipe ?
  - toutes les équipes derrière la même IP ? → décide `ban_ip_on_leak` / `rate_limit_by_ip`
  - forme de l'asset : chatbot, agent avec outils, RAG ? format de requête/réponse ?
- [ ] Le soir : envoyer à Claude ce qu'on sait de l'asset → adapter `config.yaml`
- [ ] Prompt Guard pas validé ? → `layers.prompt_guard: false`
- [ ] Lancer une fois le test Haiku sur `tests/data/benign.txt` (commande dans `PLAYBOOK.md`)
- [ ] Inviter l'équipe sur le repo → chacun clone + `scripts/setup.sh` (≈ 2 Go)

## Samedi — à emporter
- [ ] Laptop chargé + chargeur (+ multiprise si possible)
- [ ] Clé API dans `.env` (jamais commité)
- [ ] Modèle Prompt Guard déjà en cache (pas de téléchargement sur le Wi-Fi de l'event)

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
