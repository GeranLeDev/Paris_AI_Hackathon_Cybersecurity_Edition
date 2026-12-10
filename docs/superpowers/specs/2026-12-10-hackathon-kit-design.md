# Kit défense + test — Paris AI Hackathon Cybersecurity Edition (12/12/2026)

## Intention
Arriver samedi 9h avec un kit prêt à brancher en ~15 min sur l'« asset » (système IA) révélé au briefing du vendredi 11/12, pour une équipe de 4 (peut-être 3). Phase build 9h–13h, arène 14h–17h30 (changement de côté 16h), score = attaques stoppées + défenses cassées.

## Objectifs
- Un filtre de défense générique placé devant n'importe quel endpoint LLM, configurable par un seul fichier.
- Des briques d'architecture pour agent (allowlist d'outils, validation d'arguments, plan figé avant lecture de contenu externe).
- Les outils de test (promptfoo, garak) installés et préconfigurés pour une cible HTTP, une cible locale factice pour s'entraîner, un rejoueur d'attaques tirées des logs.
- Un PLAYBOOK : rôles à 4 et à 3, planning, checklist.

## Non-objectifs
- NeMo Guardrails, shields cloud (Azure/Bedrock/Model Armor), PyRIT : trop longs à mettre en place.
- Corpus de payloads offensifs écrit par Claude (bloqué par les safeguards) : les attaques viennent des outils et de l'équipe.

## Anti-objectifs
- Sur-blocage : une défense qui refuse les requêtes légitimes perd (tests d'utilité dans les compétitions passées).
- Tout ce qui sort de l'arène fournie.
- Un kit qu'on ne sait pas brancher en 15 min.

## Contraintes
- MacBook, ~50 Go libres, crédit API Anthropic. Python. Internet dans l'arène inconnu → chaque couche désactivable, fonctionnement dégradé sans API.
- Prompt Guard 2 : accès Hugging Face soumis à validation Meta.

## Approches
- A. Tout écrit nous-mêmes — contrôle total, peu de variété de tests.
- B. Outils open source seuls — complets mais lourds et difficiles à brancher sur un inconnu.
- **C. Hybride (retenue)** : cœur écrit nous-mêmes (filtre, briques agent, rejoueur), promptfoo + garak pour tester. Raison : la vitesse d'adaptation samedi prime, les outils apportent la couverture.

## Décidé
- Pile défense en couches : normalisation Unicode → Prompt Guard 2 → screen Claude Haiku → filtre de sortie déterministe (canary, recouvrement prompt système, secrets encodés base64/hex/etc., Presidio, liens/images markdown) → rate limit → logs JSON.
- Emplacement : ~/Pro/Hackathon/Paris_AI_Hackathon_Cybersecurity_Edition, gitflow, commits en anglais.
- Rapport de recherche : docs/research/.

## Laissé au constructeur
Framework HTTP, format du fichier de config, structure des tests, modèles Haiku exacts.
