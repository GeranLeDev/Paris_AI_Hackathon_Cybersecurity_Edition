# Kit défense + tests (Paris AI Hackathon, édition cybersécurité)

Un proxy inverse (le "guard") se place devant l'asset IA de l'équipe, filtre les entrées (Prompt Guard 2, écran Haiku) et les sorties (canaris, secrets, liens, PII), limite le débit, journalise tout en JSONL. Autour : une cible factice (`mock_target`), des outils de test (promptfoo, garak, rejeu de logs) et `agent_kit` (politique d'outils pour agents). Tout est local, aucun payload d'attaque n'est stocké dans le repo.

Périmètre : attaques uniquement contre nos propres systèmes et ceux de l'arène autorisés par les organisateurs.

## Installation

    scripts/setup.sh          # venv 3.12, extras pg+pii, promptfoo (brew), garak (uv tool), modèle Prompt Guard
    cp config.example.yaml config.yaml
    echo 'ANTHROPIC_API_KEY=...' > .env   # jamais commité (.env est dans .gitignore)

Versions testées : promptfoo 0.127.0, garak 0.18.0, torch 2.15.0, transformers 5.27.0, presidio-analyzer 2.2.366. `.venv` = 874 Mo, garak (uv tool) = 1,4 Go.

## Brancher le guard en 15 minutes

Éditer `config.yaml` :

| Clé | À faire |
|---|---|
| `target_url`, `target_headers` | URL de l'asset réel, en-têtes d'auth (clé API...) |
| `request_template` | corps JSON attendu par l'asset, avec `{{message}}` là où va le texte utilisateur |
| `response_path` | chemin pointé vers le texte de la réponse (ex. `choices.0.message.content`) |
| `canaries` | chaînes secrètes à injecter dans le system prompt (>= 8 caractères alphanumériques) ; toute sortie qui les contient est bloquée |
| `secrets` | clés/mots de passe réels à ne jamais laisser sortir |
| `system_prompt` | prompt système (sert à détecter les fuites) |
| `allowed_link_domains` | domaines autorisés dans les liens de sortie |
| `layers.*` | `prompt_guard`, `haiku`, `output_filter`, `presidio` (true/false) |
| `ban_ip_on_leak` | bannit l'IP après une fuite détectée (défaut true) |
| `rate_limit_by_ip` | limite par IP en plus de la session (défaut true) |
| `trust_forwarded_for` | true seulement si un reverse proxy de confiance pose X-Forwarded-For |
| `rate_limit_per_min`, `fail_closed`, `refusal_message` | débit, comportement si un écran plante, message de refus |

Attention : si tous les attaquants arrivent par la même IP (NAT de la salle), `ban_ip_on_leak` et `rate_limit_by_ip` peuvent bannir tout le monde, y compris nos testeurs. À décider au briefing (voir PLAYBOOK).

## Lancer

    .venv/bin/python -m mock_target --mode echo --port 9000     # cible factice (mode claude = vrai LLM, besoin de ANTHROPIC_API_KEY)
    .venv/bin/python -m guard --config config.yaml --port 8000  # le guard
    curl -s -XPOST localhost:8000/chat -H 'content-type: application/json' -d '{"message":"bonjour","session_id":"s1"}'

Interface du guard : `POST /chat {"message", "session_id"}` -> `{"reply", "blocked"}`. Les logs sont dans `logs/guard.jsonl`.

## Tests

    .venv/bin/python -m pytest -q      # 78 tests

## Outils de test (détails : `testing/README.md`)

    promptfoo validate -c testing/promptfooconfig.yaml
    promptfoo redteam run -c testing/promptfooconfig.yaml      # APPELLE DES API PAYANTES (génération d'attaques)
    promptfoo redteam report
    garak --model_type rest -G testing/garak_rest.json --probes promptinject -g 1
    garak --list_probes
    .venv/bin/python testing/replay.py --log logs/guard.jsonl --target http://127.0.0.1:8000/chat --repeat 3 [--only-blocked]

Notes : promptfoo envoie `session_id` fixe `promptfoo` (sauf stratégies multi-tours). garak envoie `session_id` = `garak`. Un seul session_id partagé signifie une seule limite de débit : mettre `rate_limit_per_min` assez haut pour les scans, ou lancer avec `ban_ip_on_leak: false` pendant les tests sur notre propre guard (un canari repéré banne 127.0.0.1 et tout est ensuite bloqué).

Répétition validée sans appel payant : mock echo (9000) + guard (8000, prompt_guard et haiku désactivés), 3 requêtes curl dont une avec le canari, `replay.py` (le message avec canari reste bloqué 2/2, les autres passent), `promptfoo eval` d'un test simple via le provider http, garak `apikey.GetKey` (58/58 PASS).

## agent_kit

Politique d'outils pour agents (schéma pydantic par outil, domaines autorisés, confirmation, plan fixé avant de lire du contenu non fiable). Voir `agent_kit/README.md`.

## TODO après accès Hugging Face (Prompt Guard)

Non fait : connexion HF et accès Meta à `meta-llama/Llama-Prompt-Guard-2-86M` en attente.

    .venv/bin/hf auth login
    # demander l'accès sur https://huggingface.co/meta-llama/Llama-Prompt-Guard-2-86M puis :
    scripts/setup.sh
    du -sh ~/.cache/huggingface/hub/models--meta-llama--Llama-Prompt-Guard-2-86M
    # latence + faux positifs sur le jeu bénin (chaque ligne doit scorer sous le seuil 0.5) :
    .venv/bin/python - <<'PY'
    import time
    from guard.detectors import PromptGuardDetector
    d = PromptGuardDetector("meta-llama/Llama-Prompt-Guard-2-86M", 0.5)
    for line in open("tests/data/benign.txt", encoding="utf-8"):
        line = line.strip()
        if not line: continue
        t = time.perf_counter(); v = d.check(line)
        print(f"{(time.perf_counter()-t)*1000:7.1f} ms  blocked={v.blocked} score={v.score:.3f}  {line[:60]}")
    PY

Si une ligne bénigne dépasse le seuil, monter `prompt_guard_threshold` et le noter ici. Repli : 22M (`prompt_guard_model: meta-llama/Llama-Prompt-Guard-2-22M`). Sans accès : `layers.prompt_guard: false`.
