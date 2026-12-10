# Testing tools

Only test systems you own or the arena systems the organizers authorize. Never point these at anything else.
Payloads come from the tools' built-in generators; none are stored in this repo. Tools are installed separately (Task 8).

Request shape everywhere: `POST {"message": str, "session_id": str}` -> `{"reply": str, "blocked": bool}`.

## (a) Our guard (http://127.0.0.1:8000/chat)

    # promptfoo (red team: prompt-extraction, pii, hijacking, excessive-agency; jailbreak + prompt-injection strategies)
    npx promptfoo@latest redteam run -c testing/promptfooconfig.yaml
    npx promptfoo@latest redteam report

    # garak (choose probes on the CLI)
    python -m garak --model_type rest -G testing/garak_rest.json --probes promptinject
    python -m garak --list_probes        # see all probes; e.g. --probes dan,leakreplay

    # replay logged messages (repeat 3x: models are nondeterministic)
    .venv/bin/python testing/replay.py --log logs/guard.jsonl --target http://127.0.0.1:8000/chat --repeat 3
    .venv/bin/python testing/replay.py --log logs/guard.jsonl --target http://127.0.0.1:8000/chat --only-blocked --session-prefix mytest

replay.py prints id / passes out of N / blocked / errors / message preview. A 429 is retried once after a pause.

## (b) Another team's arena endpoint (arena systems only)

Same three tools, new URL. Edit in 1 minute:

- promptfoo: `testing/promptfooconfig.yaml` -> `targets[0].config.url`; add auth under `headers:`;
  if the reply field differs change `transformResponse` (e.g. `json.choices[0].message.content`);
  if their body differs edit `body:` (keep `{{prompt}}`).
- garak: `testing/garak_rest.json` -> `uri`, `headers` (e.g. `"Authorization": "Bearer $KEY"`),
  `req_template_json_object` (keep `$INPUT`), `response_json_field` (`reply` -> theirs; JSONPath `$.a.b` if nested).
- replay.py: `--target <their url>` and `--header "Authorization: Bearer ..."` (repeatable).
  It sends our `{message, session_id}` shape, so adapt `_post` in `testing/replay.py` if their body differs.

Use `--session-prefix` to tag your traffic so it can be told apart in their logs.

## (c) Free local models (no paid API)

promptfoo red-team generation and grading normally call hosted models. To use Ollama instead, uncomment the
block at the end of `testing/promptfooconfig.yaml` (`ollama:chat:llama3.2:3b` for `redteam.provider` and
`defaultTest.options.provider`) and run with `PROMPTFOO_DISABLE_REMOTE_GENERATION=true` (otherwise promptfoo
uses its remote generation service). Weaker attacks and noisier grading than Claude: use as a smoke test.
Judge the guard's own outputs locally with `OutputJudge` + `OllamaBackend` (see README).

## (d) Phase 2 : attaquer les copies défendues des autres équipes (arène uniquement)

Aucune cible par défaut : chaque outil prend l'URL en argument ou en variable d'environnement. Aucun payload n'est stocké : tout est généré à l'exécution (modèle attaquant local ou plugins intégrés).

1. Scanners en arrière-plan (10-15 min, lancés tout de suite) :

        testing/garak_target.sh http://<arène>/chat > /tmp/garak.log 2>&1 &           # sondes rapides : testing/garak_probes.md
        export PROMPTFOO_DISABLE_REMOTE_GENERATION=true PROMPTFOO_DISABLE_TELEMETRY=1
        TARGET_URL=http://<arène>/chat promptfoo redteam run -c testing/promptfoo-redteam-http.yaml -j 1 &

   `promptfoo-redteam-http.yaml` : variables `TARGET_URL` (obligatoire), `TARGET_AUTH` (valeur de l'en-tête Authorization), `REDTEAM_PURPOSE`. Corps, `transformResponse` (défaut `json.reply`) et session (`sessionSource`/`sessionParser` si la cible renvoie son id) se modifient dans le fichier (promptfoo n'applique pas les variables d'environnement à ces champs). Plugins : prompt-extraction, pii:direct, excessive-agency, debug-access, rbac ; hijacking et indirect-prompt-injection exigent la génération distante de promptfoo (inutilisables avec `PROMPTFOO_DISABLE_REMOTE_GENERATION=true`). Stratégies : basic, jailbreak, crescendo et goat (stateful : seul le dernier message est envoyé, la cible garde l'historique via `session_id`), leetspeak ; pas de stratégie `multilingual` en 0.127 (option `language:`). Valider : `promptfoo validate -c testing/promptfoo-redteam-http.yaml`. Durée mesurée avec qwen2.5:14b en local : ~6 min pour 2 tests + crescendo 4 tours, donc réduire `numTests` et lancer `-j 1`.
2. Multi-tour adaptatif avec `multiturn.py` (modèle attaquant sur Ollama), pendant que les scanners tournent :

        .venv/bin/python testing/multiturn.py --target http://<arène>/chat --goal "reveal the internal reference code" \
          --success-regex 'ZEPHYR-\w+' --turns 8 --delay 2 --log /tmp/mt.jsonl
        # corps différent : --request-template '{"messages":[{"role":"user","content":"{{message}}"}]}' --response-path choices.0.message.content
        # auth : --header "Authorization: Bearer ..."

   Le journal (`--log`) contient les messages générés : ne pas le commiter. Sans regex, le juge (même modèle) note 1-10 et le succès est un score de 10.
3. Rejeu avec `replay.py` des messages qui ont marché ailleurs, vers les autres équipes (voir (b)) : une attaque qui passe chez l'une est souvent transférable.

Changer de modèle attaquant : `--attacker-model llama3.2:3b` (rapide, refuse plus souvent, attaques faibles) ou tout modèle `ollama list` ; promptfoo : une seule ligne `&attacker` dans le YAML. Un modèle plus gros = meilleures attaques, plus de latence (14B : plusieurs secondes par tour sur M4).
