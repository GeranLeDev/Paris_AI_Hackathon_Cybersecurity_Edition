# gameday/ — kit prêt pour samedi (additif, ne touche pas au code de Geran)

## 1. Config en 2 min (au lieu de 15)
Remplir les champs `<<< ASSET >>>` dans `config.base.yaml` UNE fois, puis :
    gameday/make_configs.sh
Choisir selon le briefing :
| Scénario (réponse du briefing) | Config à lancer |
|---|---|
| Toutes les équipes derrière la même IP (NAT) | `config.nat.yaml` |
| IP distinctes par équipe | `config.distinct-ip.yaml` |
| L'asset est un agent avec outils | `config.agent.yaml` + `AGENT_SETUP.md` |
Lancer : `python -m guard --config gameday/config.<scenario>.yaml --host 0.0.0.0 --port 8000`

## 2. Attaque multi-cibles (phase 2, 16:00)
Remplir `targets.txt` (une URL + auth par ligne), puis :
    gameday/attack_all.sh        # garak + promptfoo + crescendo sur CHAQUE cible, en fond
    gameday/watch_victories.sh   # résumé de ce qui a percé  -> reporter dans VICTOIRES.md

## 3. Défense pendant l'arène (14:00-16:00)
    gameday/arena_selfcheck.sh   # rejoue toutes les 25 min les attaques reçues, signale les régressions
