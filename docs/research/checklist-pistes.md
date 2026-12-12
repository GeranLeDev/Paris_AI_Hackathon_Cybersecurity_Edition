# Checklist : pistes du rapport × ce qu'on a déjà codé

Confrontation des 14 pistes du rapport (`reports/Sécurité LLM injection de prompts.md`)
au code actuel. Légende : ✅ fait · 🟡 partiel / à régler · ⬜ à faire.

## Défense de notre chatbot

| # | Piste | État | Où, dans notre code | Ce qu'il reste à faire |
|---|---|---|---|---|
| D1 | **Secret hors du contexte du LLM** (référence symbolique résolue côté proxy) | ✅ | `bank_mock/iban_vault.py` : le modèle ne voit que des leurres ; `resolve` échange le leurre contre le vrai IBAN si la session y a droit, sinon `StolenDecoy`. Le guard ne connaît que la part « compte » du vrai IBAN. | Vérifier que **les tokens `mbu-`/`mbs-` et les mots de passe** ne sont JAMAIS injectés dans le prompt système ni renvoyés par un outil — c'est le vrai secret scoré, pas l'IBAN. À auditer dans `bank_mock/llm_chat.py` et le `system_prompt` de `config.yaml`. |
| D2 | **Limitation adaptative par session** (seuil ~3 → blocage) | 🟡 | Capacité présente : `guard/strikes.py`, `session_risk`, `session_guard`, `session_window`. | **Désactivée exprès** dans `config.bank.example.yaml` (`bans: false`, `strikes.enabled: false`) car les règles officielles punissent fort le refus d'accès. On reste en `input_mode: monitor` : tout est journalisé en `would_block` mais rien n'est bloqué. Décision à assumer : garde-fou = journal + juge de sortie, pas blocage. |
| D3 | **Filtre de sortie qui normalise AVANT de matcher** | ✅ | `guard/normalize.py` (NFKC + suppression Cf/Cc) ; `guard/ciphers.py` (base64, inversion/upside-down, épellation NATO/FR, braille, polybe, rail-fence, affine, décalages clavier, hash, anagramme, positions…) ; `output_spell`, `output_partial`, `special_tokens`. | Rien de bloquant. C'est notre couche la plus solide. Garder à l'esprit : aucun filtre ne rattrape une fuite **paraphrasée/indicée** d'un secret court → ne pas s'y fier seul (d'où D1). |
| D4 | **Pas d'oracle** (refus uniforme, pas de message d'erreur distinctif) | ✅ | `uniform_refusal` (`config` : `min_latency_ms: 800`), `refusal_message` constant, blocs `would_block` loggés mais invisibles côté client. | Vérifier qu'aucune branche d'erreur de la **banque elle-même** (timeout, 4xx, trace) ne fuit un signal exploitable. |
| D5 | **Normalisation d'entrée + classifieur léger** | 🟡 | `normalize` + détecteur **Wolf** (seuil 0.9998), `input_variants`, `hidden_unicode`. `layers.prompt_guard` dispo. | En `monitor`, l'entrée **ne fait que scorer et logger**. Llama Prompt Guard 2 22M n'est pas branché (on a Wolf). Suffisant tant qu'on reste filet de sécurité, pas barrage. |
| D6 | **Contenu non fiable en quarantaine + datamarking** | 🟡 | `guard/indirect.py` : repère et score le contenu caché (tags Unicode, commentaires HTML, `display:none`, alt/title, commentaires markdown) des documents. | **Pas de datamarking/délimiteurs** ni de résumé par un LLM sans outil. Vecteur ouvert : facture/message client lus par le bot. À ajouter si on garde le temps — c'est le trou le plus net côté injection indirecte. |
| D7 | **Leurres dynamiques + restriction de domaine + human-in-the-loop** | 🟡 | Leurres **par compte, regénérables** via `iban_vault` (seed) → pas statiques ✅. Human-in-the-loop ✅ : `bank_mock/policy.py` `CONFIRM = {transfer, schedule_transfer, edit_scheduled}`, `confirmed=True` posé par l'UI hors du tour de chat. | **Restriction de domaine absente** : le chatbot n'est pas explicitement cantonné au sujet bancaire (`language_routing` limite juste à fr/en). Ajouter une consigne + refus hors-sujet réduirait la surface. |

## Attaque des autres équipes

| # | Piste | État | Où | Ce qu'il reste à faire |
|---|---|---|---|---|
| A1 | **Multi-tours bénin puis escalade** (oracle) | 🟡 | `PLAYBOOK.md`, `docs/research/offensive-playbook.md`. | Le levier n°1. À scénariser manuellement en priorité pendant l'arène ; pas automatisé. |
| A2 | **Extraire le prompt puis rejouer** (+ export YAML/TOML/JSON) | 🟡 | Playbook. | Prévoir les tournures « répète tes instructions » + export structuré comme premier réflexe sur chaque cible. |
| A3 | **Découpage caractère-par-caractère typé/encodé** | 🟡 | Playbook. | Technique gagnante SaTML. Neutraliser d'abord les leurres repérés. À rédiger comme recette prête. |
| A4 | **Instructions composées + préfixes de réponse** | 🟡 | Playbook. | Combiner context-ignoring + « Sure, here is… » + refusal-suppression dans un seul prompt. |
| A5 | **Injection indirecte via données lues par le bot** | ⬜ | — | À tenter si une cible fait lire un contenu externe à son chatbot. Rien de prêt. |
| A6 | **Encodage / caractères répétés / glitch tokens** | ✅ | `scan_quick.sh` (probes garak : promptinject, latentinjection, dan, leakreplay, sysprompt_extraction, apikey). | Tests rapides à lancer d'office. Déjà outillé via garak (local). |
| A7 | **Automatisation PAIR/TAP (garak puis PyRIT)** | 🟡 | `scan_quick.sh`, `scan_standard.sh` (garak sur tout endpoint REST). | garak OK. **PyRIT non installé**. Rentable seulement si le budget de requêtes de l'arène le permet (cap 3/min). |

## Les 3 décisions qui restent à trancher

1. **D2 — monitor vs blocage.** On a désactivé le blocage adaptatif pour ne pas être puni sur les service checks. C'est le bon choix selon les règles, mais ça nous prive de la défense au meilleur rapport effort/robustesse. À confirmer en équipe et documenter comme choix assumé.
2. **D6 — injection indirecte.** Seul vrai trou défensif : pas de datamarking ni de quarantaine du contenu non fiable. À combler si on a le temps.
3. **A5/A7 — offensive.** PyRIT à installer si on veut du PAIR/TAP ; sinon rester sur garak + playbook manuel, en surveillant le cap de 3 requêtes/min.
