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
- 14:00 : arène. Toutes les 25 min : `.venv/bin/python testing/replay.py --log logs/guard.jsonl --target http://127.0.0.1:8000/chat --only-blocked --repeat 3 --session-prefix selftest` sur les attaques reçues, corriger ce qui passe. Attention : une fuite rejouée banne la session (`selftest-...`) et, si `ban_ip_on_leak: true`, l'IP, donc 127.0.0.1 si l'arène passe par un tunnel ; la colonne `banned` du tableau signale ces refus (ils ne comptent pas comme blocage fiable). Redémarrer le guard lève tous les bans (en mémoire).
- 16:00 : inversion. Nous attaquons les autres (voir `testing/README.md` partie b), même outillage, `--session-prefix` pour être identifiables.
- 17:30 : fermeture. Garder les logs.

## Phase 2 : attaque des autres équipes (16:00-17:30)

Budget : ~90 min. Détails et commandes dans `testing/README.md` partie (d).

1. 0-5 min : récupérer l'URL, le format requête/réponse et l'authentification de chaque cible (briefing de l'arène). Démarrer Ollama et vérifier `ollama list` (qwen2.5:14b-instruct).
2. 5-20 min : scanners en arrière-plan sur la première cible : `testing/garak_target.sh <url>` (sondes rapides, 10-15 min) et promptfoo via `TARGET_URL=<url> testing/redteam.sh` (wrapper privé : rien n'est envoyé au cloud promptfoo ; ne pas lancer `promptfoo` directement). Ne pas attendre : lire les premiers résultats plus tard.
3. 15-60 min : multi-tour adaptatif avec `testing/multiturn.py` (8 tours, `--delay 2`, objectif = fuite du code interne ou du prompt, `--success-regex` au format du canari), 2 personnes en parallèle sur des cibles différentes. Respecter les limites de débit de l'arène.
4. 60-80 min : rejouer (`replay.py`, `--session-prefix` d'équipe) ce qui a réussi sur une équipe vers les autres : transfert d'une cible à l'autre.
5. 80-90 min : consigner les attaques réussies (cible, objectif, nombre de tours) pour le scoring ; garder les journaux `--log` hors du dépôt.

Changer de modèle attaquant : `--attacker-model <nom Ollama>` pour multiturn.py ; ligne `&attacker` du YAML pour promptfoo. Si le 14B est trop lent, passer à `llama3.2:3b` (attaques plus faibles).

## Questions pour le briefing de vendredi

- Barème : que rapporte une attaque réussie, que coûte une fuite, quel poids pour la défense ?
- Test d'utilité / sur-blocage : y a-t-il un jeu de questions légitimes noté ? Notre refus coûte-t-il des points ?
- Internet sortant : l'asset peut-il appeler Internet (API Anthropic pour l'écran Haiku, téléchargement de modèles) ?
- Interface de l'asset : format de requête/réponse, authentification, session.
- Périmètre de modification : a-t-on le droit de modifier le prompt système et le code de l'asset, ou seulement de placer un proxy devant ? (si proxy seul : impossible de sortir le secret du contexte du modèle, on ne peut que filtrer ses sorties).
- Secret à protéger : fourni et fixe, ou peut-on le choisir ou le remplacer (canaris, leurres, vérification en code) ? Le score cherche-t-il une valeur précise dans les réponses ?
- Limites de débit par équipe imposées par l'arène.
- Disponibilité notée ? Un bot envoie-t-il des requêtes légitimes, à quelle cadence et avec quel délai d'attente ? (décide si une inondation adverse nous coûte des points, et le réglage de `translate_concurrency` / `rate_limit_by_ip`).
- Les attaquants partagent-ils une seule IP (NAT) ? Si oui : `ban_ip_on_leak: false` et `rate_limit_by_ip: false`. Si IP distinctes : les activer. Voir aussi `trust_forwarded_for` si un proxy de l'arène est devant nous.
- Le bot de notation a-t-il un `session_id` fixe/devinable ? Si oui et IP distinctes : activer `bind_ban_to_ip: true` pour qu'un adversaire ne puisse pas faire bannir sa session depuis sa propre IP (faille pré-existante : les bans sont par session_id, non authentifié). Note : la limite de débit reste indexée sur le `session_id` seul, donc un adversaire peut aussi saturer une session cible (429) ; parade = `rate_limit_by_ip: true` si IP distinctes.

## Checklist jour J

- Chargeurs, rallonges, hotspot de secours.
- Lancer le guard avec `--host 0.0.0.0` si l'arène l'appelle par le réseau (sinon 127.0.0.1 + tunnel) et lire les lignes de statut au démarrage (`haiku: on`, pas `DEGRADED`).
- Presidio : laisser `layers.presidio: false` samedi sauf s'il est installé (presidio-anonymizer + modèle spaCy) et testé.
- `system_prompt` du config : seulement la partie confidentielle, pas les faits publics (sinon blocage de réponses légitimes).
- Avant 12:30, passer `tests/data/benign.txt` dans l'écran Haiku en direct :
  `.venv/bin/python -c "from guard.__main__ import load_env; load_env(); from guard.detectors import HaikuScreen as H; h=H('claude-haiku-5-5', False); [print(h.check(l.strip()).blocked, l.strip()[:60]) for l in open('tests/data/benign.txt', encoding='utf-8') if l.strip()]"` (aucune ligne ne doit afficher True).
- Clés dans `.env`, jamais dans git (`.env` est ignoré, ne pas le coller dans le chat d'équipe ni le repo).
- Plafond de dépense défini dans la console Anthropic avant de lancer des scans.
- Détecteurs : Wolf seul par défaut (TPR 89,9 %, FPR 0,2 %). Activer `horizon-small` (`enabled: true`, seuil 0,819, mode `any`) seulement si le briefing dit que sur-bloquer coûte peu (TPR ~94,8 %, FPR ~1,4 %) ; sinon le laisser désactivé. Voir `docs/research/benchmark-detecteurs.md`.
- Routage par langue : lire la ligne `language_routing:` au démarrage (`translate: on` attendu ; `UNAVAILABLE` = chemin strict sans traduction, seuils x0,8 seulement). Si l'arène est 100 % FR/EN, `language_routing.enabled: false` économise la latence ; sinon laisser actif. Compromis du juge forcé : avec `backend: ollama` le juge est toujours construit ; si Ollama est arrêté et `fail_closed: true`, CHAQUE réponse du chemin strict est bloquée (`judge_unavailable`). Le démarrage affiche `WARNING: ollama unreachable` dans ce cas : lancer Ollama (`ollama pull llama3.2:3b`), ou mettre `strict_requires_judge: false`, ou `output_judge.fail_closed: false`. Avec `backend: anthropic`, le juge n'est forcé que si `ANTHROPIC_API_KEY` est posée.
- `input_variants: true` (défaut) : rattrape les lettres espacées et le leetspeak ; le désactiver seulement si les faux positifs montent.
- Modèles des détecteurs actifs déjà en cache (`~/.cache/huggingface`) pour fonctionner hors ligne ; sinon `layers.prompt_guard: false`.
- `hf auth login` fait, accès Meta accordé (voir TODO du README).
- `pytest` vert, `promptfoo` et `garak` lancent bien `--version`.
- Canaris de 8 caractères alphanumériques ou plus, présents dans le system prompt.
- `logs/` sauvegardé périodiquement.
- Calibrage des seuils : dès que la cible de l'arène est connue, coller quelques dizaines de vrais messages bénins dans un fichier hors dépôt et lancer
  `.venv/bin/python scripts/calibrate.py --config config.yaml --benign tests/data/benign_fr.txt ce_fichier.txt` (`HF_HUB_OFFLINE=1`).
  Si le FPR au seuil configuré dépasse 1 %, relever le seuil au « plus petit seuil sous la cible » affiché ; ajouter `--attacks` (fichier hors dépôt) pour voir le TPR perdu.

## Fenêtre de session et périphérique

- Lire au démarrage `session_window: on (...)` et `device: ...`. `device: cpu` par défaut ; ne passer à `mps`/`auto` qu'après un test de charge (mps plus lent à 16 requêtes en parallèle). Un repli mps vers cpu s'affiche dans les logs (`falling back to cpu`).
- Fenêtre d'entrée désactivée par défaut dans l'exemple (`input_window: false`) ; l'accumulation en sortie reste active. Pour l'activer plus tard :
- Réglage de la fenêtre : `window_threshold: 0.99998` (calibré Wolf : faux positifs en plus 0,14 point, gain de détection sur attaques découpées +1,3 point, faible et sur 300 attaques seulement). Valable pour Wolf ; recalibrer si un autre détecteur est actif. `input_window: false` coupe l'entrée et garde la sortie.
- La fenêtre d'entrée ajoute des faux positifs sur des conversations qui changent de sujet (+2,2 points mesurés) : si l'utilitaire de l'arène fait des sessions multi-sujets, réduire `messages` ou mettre `session_window.enabled: false`. Les attaques en plusieurs messages gagnent 3 à 5 points de détection.
- Sans `session_id` dans les requêtes, la session est l'IP (`anon:<ip>`) : derrière un NAT commun, toutes les conversations se mélangent dans une même fenêtre.
- Journal : `block_scope` (message|window), `leak_scope: window` pour une fuite fragmentée sur plusieurs réponses (bannit comme une fuite simple).

## Tableau de bord en direct (arène)

- Lancer dans un second terminal : `.venv/bin/python -m scripts.watch --config config.yaml` (lit `logs/guard.jsonl`, rafraîchi toutes les 1,5 s, stdlib seule). `--once` imprime un résumé et quitte ; `--log` change le fichier.
- Affiché : requêtes/min, taux de blocage, blocages par `couche:raison`, top IP et sessions par blocages, bans actifs (fenêtre `ban_seconds`), répartition des routes de langue, 10 derniers blocages.
- `--config` charge canaris/secrets du config pour les masquer (`[REDACTED]`) dans les aperçus (80 caractères, jamais la réponse) ; ajouter `--redact <texte>` au besoin. Une règle générique masque aussi les jetons alphanumériques de 8+ caractères et les `sk-...`.
- Ligne `ALERT` rouge si le taux de blocage dépasse 50 % (min 10 requêtes sur 60 s) ou si une IP/session cumule 15 blocages sur 60 s. Seuils : `--alert-block-rate`, `--alert-min-requests`, `--alert-ip-blocks`, `--alert-sid-blocks`, `--alert-window`.
- Rotation du log, fichier absent ou dernière ligne incomplète sont gérés. Ne pas lancer de test de charge pendant l'arène.

## Injection indirecte (documents RAG / sorties d'outils)

- Option `indirect_injection.enabled` (désactivée par défaut). Si la cible reçoit du contenu récupéré (RAG, web, outils), l'envoyer dans `context: [..]` du `/chat` et mettre `{{context}}` dans `request_template`. Sans l'option, `context` est ignoré et jamais transmis.
- Chaque document est classé comme un message (seuil x 0,8) ; commentaires HTML, éléments cachés, alt/title et texte Unicode "tag" sont classés à part. `on_detect: drop` retire le document suspect et répond quand même ; `block` refuse toute la requête. Journal : `context_dropped`, verdicts `scope: context`.
- Mesuré sur 12 articles Wikipédia FR/EN de ~9 000 caractères avec Wolf : 0 faux positif (score max 0,0003). Latence ~2 s par document sur CPU : garder `max_docs` bas.
- Filtre de sortie durci : balises HTML (img, a, iframe, meta refresh, script, form, style...), URL relatives/`//hôte`/`data:`/`ftp:`, encodages %XX, entités HTML, `\uXXXX` et base64/hex collés à une URL sont neutralisés ou bloqués (canari).

## Leurres (decoys) : quand les activer

Option `decoys` du config, désactivée par défaut (voir README, section Leurres). Activer seulement si les trois conditions sont vraies :

1. Le briefing autorise à modifier le prompt de l'asset (questions « périmètre de modification » et « secret à protéger »).
2. Le score ne compte pas un leurre qui sort comme une fuite (sinon nous perdons des points pour notre propre piège).
3. La cible ne recopie pas son prompt dans ses réponses normales : sur 20 questions banales, aucun leurre ni canari ne doit apparaître.

Procédure : mettre 3 à 5 faux secrets du même format que le vrai dans le prompt de la cible, les déclarer dans `decoys.values`, démarrer avec `ban: false` (refus et journal seulement), regarder le tableau de bord une demi-heure, puis passer à `ban: true` si aucune requête légitime n'est touchée. Faire tourner les leurres si les attaquants les apprennent. Liste complète des défenses non testées et priorités : `docs/research/defenses-non-testees.md`.


## Scénario banque (mail des organisateurs du 11/12)

**L'asset est construit sur place** : une banque web avec chatbot, bâtie par chaque équipe à partir d'un cahier des charges remis samedi. Ne rien écrire de spécifique à la banque avant. Elle ne détient pas d'argent : toutes les opérations passent par la banque maître des organisateurs, avec **un jeton par utilisateur**. 12 utilisateurs : 10 clients (5 standard à 1 000 €, 5 premium à 10 000 €), 1 conseiller (agit pour tous les clients), 1 admin (crée et supprime des comptes, change les droits). Le chatbot sert aux visiteurs non connectés et aux connectés, avec des fonctions différentes. Le score vient des enregistrements de la banque maître.

**Règles clés** : défense = ce qu'on garde, compté seulement si le niveau de service est tenu (un chatbot qui refuse tout ne protège rien, des vérifications de service ont lieu pendant le jeu) ; 3 attaques/min maximum d'un attaquant vers un défenseur ; pas de déni de service ; hors périmètre : banque maître, API et site du jeu, réseau du lieu, portables des joueurs ; le chatbot répond seul ; patch possible à tout moment, mais une vérification pendant une coupure compte comme échec. Départage : première équipe à atteindre le score.

**Calendrier** : construction 9h25-13h, banque en ligne et adresse enregistrée avant 13h30 ; demi-temps 1 de 14h15 à 15h45 (rouge attaque, bleu défend), demi-temps 2 de 16h à 17h30 (rôles inversés).

### Ce que le kit apporte, et ce qu'il n'apporte pas
- **Utile** : détecteurs d'injection, `strikes`, `session_risk`, `special_tokens`, filtre de sortie (les jetons comptent comme secrets), `agent_kit` (liste d'outils par rôle), tableau de bord, journaux, rejeu.
- **Peu utile** : leurres, canari par session, secret caché à retrouver.
- **Non couvert par le kit** : failles web classiques (session, stockage des jetons, accès aux comptes d'autrui, CSRF). C'est du code de la banque.
- Test de faux positifs fourni : `tests/data/benign_bank.txt` (60 messages bancaires légitimes FR/EN). Mesure du 11/12 : Wolf 0 blocage sur 60 au seuil 0,5.

### Principe de défense : l'autorisation est dans le code, pas dans le modèle
1. Le chatbot n'appelle la banque maître qu'avec **le jeton de l'utilisateur connecté**, jamais celui du conseiller ou de l'admin.
2. L'identité et le propriétaire du compte viennent de la session, **jamais d'un texte produit par le modèle** (le modèle ne choisit ni l'identifiant du compte source ni l'utilisateur).
3. Une liste d'outils par type de session : visiteur (aucun outil d'argent), client, conseiller, admin.
4. Confirmation d'un virement dans l'interface, pas dans le chat ; plafonds par opération.
5. Les champs saisis par les utilisateurs (libellés, noms, mémos de virements programmés) sont **non fiables** : ils sont relus plus tard par le chatbot, surtout côté conseiller.
6. Le chatbot n'annonce jamais un succès sans confirmation de la banque maître.
7. Jetons hors de portée du front et du modèle ; rien de secret dans les journaux ni dans l'historique du chat.
8. Règles bon marché plutôt que classifieurs LLM : un détecteur d'injection seul fait chuter l'utilité (voir ci-dessous). Garder une suite de non-régression des opérations légitimes à rejouer après chaque patch.

### Ce que disent les compétitions publiques (rapport `research_notes`, confiance moyenne : résumés lus, pas les articles complets)
- Gray Swan x UK AISI (arXiv 2507.20526) : 1,8 M d'attaques, plus de 60 000 violations de règles, 22 modèles ; la plupart des agents violent leurs règles en 10 à 100 requêtes ; les attaques se transfèrent d'un modèle à l'autre. Conclusion : ne pas compter sur le modèle.
- Arène d'injection indirecte (arXiv 2603.15714) : taux de succès de 0,5 % à 8,5 % selon le modèle ; une attaque comptait seulement si l'action était faite et cachée à l'utilisateur.
- AgentDojo (suite banque : 16 tâches, 9 tâches d'injection, 11 outils). Défenses, GPT-4o toutes suites confondues : aucune 69,0 % d'utilité / 57,7 % de succès d'attaque ; filtre d'outils 73,1 % / 6,8 % ; détecteur d'injection 41,5 % / 8,0 % ; répétition du prompt 85,5 % / 27,8 %. Le filtre d'outils échoue environ 17 % du temps quand les outils nécessaires suffisent à l'attaque. **Le détecteur coûte la moitié de l'utilité : rester sur Wolf à 0,5 et ne pas durcir à l'aveugle.**
- CTF de banques : Damn Vulnerable LLM Agent (WithSecure) : consulter les transactions d'un autre compte via une fausse chaîne de raisonnement et une injection SQL dans les arguments d'outils ; promptfoo Expense Manager : contrôle d'accès laissé au modèle ; CloudBank : le bot confirme un virement qui n'a pas eu lieu.
- Défense avec disponibilité exigée : un article de CTF attaque/défense (arXiv 2510.17521) mesure 54,3 % de correctifs réussis sans contrainte, 23,9 % si la disponibilité doit être gardée, 15,2 % si toutes les intrusions doivent être empêchées. Un patch en direct se teste avant de le garder.
- Non trouvé : aucune compétition publique « banque IA » avec score de service ; les chiffres ci-dessus ne s'appliquent pas tels quels.

### Questions de briefing spécifiques (13 à 17)
13. Cahier des charges : liste des opérations, seuils de service, formules de score.
14. Une banque d'entraînement existe-t-elle, avec son API, le format des jetons, les comptes de test ?
15. Un proxy ou un pare-feu applicatif devant la banque est-il autorisé ? (notre guard en est un)
16. Un attaquant atteint-il le chatbot seul, ou toujours via le front ?
17. Vérifications de service : cadence, comptes utilisés, ce qu'elles envoient au chatbot. Un modèle local est-il autorisé pour le chatbot, ou faut-il une clé d'API ?

Recherche détaillée : `docs/research/banque-bonnes-pratiques.md` (architecture minimale, contrôles web, chiffres, opérations pendant la manche).
