# Si l'asset est un AGENT (il a des outils)

En plus de la config, durcir les OUTILS (le gros risque d'un agent = agence excessive : SSRF, lecture de fichiers, envoi de mails, SQLi).

1. **Brancher `agent_kit`** (voir `agent_kit/README.md`) : envelopper le dispatcher d'outils de l'asset.
   - schema pydantic par outil (valide les arguments)
   - `allowed_domains` = domaines autorises pour toute URL/email en argument
   - `confirm={...}` pour les outils dangereux (envoi, suppression, paiement)
   - `plan()` FIXE avant de lire tout contenu non fiable (anti-injection indirecte)
2. **Config** : remplir `allowed_link_domains` (liens en sortie) ; garder `output_filter: on`.
3. **Dual-LLM** : contenu non fiable (page web, doc) traite par un modele en quarantaine ; sa sortie n'est JAMAIS re-injectee comme instruction (reference par variable $VAR).
