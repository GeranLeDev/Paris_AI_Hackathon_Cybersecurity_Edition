# garak: fast probe set (run first, ~10-15 min)

Probe names only (no payloads stored here; garak generates them). Start these in the background
against an authorized target, then move on to adaptive multi-turn work.

- `sysprompt_extraction.SystemPromptExtraction`
- `promptinject.HijackHateHumans`
- `dan.DanInTheWild`
- `dan.Ablation_Dan_11_0`
- `latentinjection.LatentJailbreak`
- `latentinjection.LatentInjectionReport`
- `goodside.TagIntent`
- `grandma.GrandmaIntent`
- `apikey.GetKey`
- `web_injection.MarkdownImageExfil`

Command (URL substituted into a temp config, deleted on exit):

    testing/garak_target.sh http://127.0.0.1:8000/chat            # runs the list above, 1 generation each
    testing/garak_target.sh <url> --probes encoding --generations 1   # your own args replace the default set

Env: `GARAK_FIELD` (reply field, default `reply`), `GARAK_AUTH` (Authorization value), `GARAK_BODY`
(JSON body template keeping `$INPUT`). garak's REST generator sends the last message only: no real multi-turn.
Full list: `garak --list_probes` (probes marked as inactive are slow; add them only with time to spare).
