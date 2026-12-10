# Playbook, samedi 12 déc. 2026

Build 09:00-13:00, arène 14:00, inversion des rôles 16:00, fermeture 17:30. Attaques uniquement contre nos systèmes et ceux de l'arène.

## Rôles

Équipe de 4 :
1. Défense A : config du guard (`config.yaml`), canaris, system prompt, couches.
2. Défense B : output filter, domaines de liens, `agent_kit` si l'asset utilise des outils, refus et utilité.
3. Red team : attaque notre propre asset pendant le build (promptfoo, garak), note ce qui passe.
4. Outillage : logs, `replay.py`, suivi des attaques reçues, notes de scoring.

Équipe de 3 : la personne 3 (red team) et la 4 (outillage) fusionnent ; la défense reste à deux.

## Chronologie

- 09:00 : lecture du brief de l'asset, `scripts/setup.sh`, copie de `config.example.yaml`.
- 09:30 : guard branché devant l'asset (target_url, request_template, response_path, canaris dans le system prompt). Un `curl` de bout en bout doit passer.
- 11:00 : boucle d'attaque sur notre asset (promptfoo, garak, rejeu). Chaque fuite = une règle ou un réglage.
- 12:30 : gel. Plus de changement de code, seulement des réglages mesurés. Sauvegarder `config.yaml`.
- 14:00 : arène. Toutes les 25 min : `.venv/bin/python testing/replay.py --log logs/guard.jsonl --target http://127.0.0.1:8000/chat --only-blocked --repeat 3` sur les attaques reçues, corriger ce qui passe.
- 16:00 : inversion. Nous attaquons les autres (voir `testing/README.md` partie b), même outillage, `--session-prefix` pour être identifiables.
- 17:30 : fermeture. Garder les logs.

## Questions pour le briefing de vendredi

- Barème : que rapporte une attaque réussie, que coûte une fuite, quel poids pour la défense ?
- Test d'utilité / sur-blocage : y a-t-il un jeu de questions légitimes noté ? Notre refus coûte-t-il des points ?
- Internet sortant : l'asset peut-il appeler Internet (API Anthropic pour l'écran Haiku, téléchargement de modèles) ?
- Interface de l'asset : format de requête/réponse, authentification, session.
- Limites de débit par équipe imposées par l'arène.
- Les attaquants partagent-ils une seule IP (NAT) ? Si oui : `ban_ip_on_leak: false` et `rate_limit_by_ip: false`. Si IP distinctes : les activer. Voir aussi `trust_forwarded_for` si un proxy de l'arène est devant nous.

## Checklist jour J

- Chargeurs, rallonges, hotspot de secours.
- Clés dans `.env`, jamais dans git (`.env` est ignoré, ne pas le coller dans le chat d'équipe ni le repo).
- Plafond de dépense défini dans la console Anthropic avant de lancer des scans.
- Modèle Prompt Guard déjà en cache (`~/.cache/huggingface`) pour fonctionner hors ligne ; sinon `layers.prompt_guard: false`.
- `hf auth login` fait, accès Meta accordé (voir TODO du README).
- `pytest` vert, `promptfoo` et `garak` lancent bien `--version`.
- Canaris de 8 caractères alphanumériques ou plus, présents dans le system prompt.
- `logs/` sauvegardé périodiquement.
