# Langue et attaques / détecteurs d'injection : notes de recherche (10/12/2026)
Méthode : 4 recherches web (résumés de moteur, pas de lecture intégrale des PDF). Les chiffres viennent des résumés : à revérifier avant de les citer. Aucun prompt d'attaque noté.

## 1. Langues et taux de succès des attaques
- MultiJail (arXiv 2310.06474, 2023) : les langues à faibles ressources produisent ~3x plus de sorties dangereuses que les langues à fortes ressources. ChatGPT ~100 % de contenu dangereux sous attaque multilingue adaptative, GPT-4 79 % (adaptatif). Confiance : haute. https://arxiv.org/html/2310.06474v3
- Towards Safe Multilingual Frontier AI (2409.13708, 2024) : étude des 24 langues officielles de l'UE. ASR plus élevé en langues rares, mais seulement pour 2 modèles sur 5 (GPT-4o, Mistral Large 2). Écart non uniforme. Confiance : moyenne. https://arxiv.org/pdf/2409.13708
- Do Methods to Jailbreak and Defend LLMs Generalize (2511.00689, nov. 2025), étude USC sur 10 langues dont GPT-4o et Claude Sonnet 4 : les langues riches sont plus sûres en requêtes standard mais plus vulnérables aux attaques adverses. Écart non refermé de façon simple. https://arxiv.org/html/2511.00689v2
- Code-switching (2406.15481) : +46,7 % d'ASR par rapport au red-teaming multilingue standard, 10 LLM. Effet plus fort quand une langue rare est mélangée. https://arxiv.org/pdf/2406.15481v3
- Code-mixing hindi + perturbations phonétiques (2505.14226, v4) : jusqu'à 99 % d'ASR texte (chiffres variables selon version), attribué à la tokenisation. https://arxiv.org/html/2505.14226v4
- IndicJR (2602.16832, 2026) : 12 langues indiennes, 12 familles de modèles. Les prompts en écriture native réussissent plus que les romanisés (romanisation : -0,34 en moyenne). Contredit l'idée que la translittération aide l'attaquant. https://arxiv.org/pdf/2602.16832
- Préprint multi-tours (2605.18239, mai 2026) : ASR moyen de 59,8 % à 75,8 % quand la qualité de traduction s'améliore. Une partie de l'écart mesuré vient d'artefacts de traduction. https://arxiv.org/html/2605.18239v1
- SpeechJBB (2606.06037) : le code-switching amplifie aussi les jailbreaks audio. https://arxiv.org/html/2606.06037
- Conclusion : non, les modèles frontière n'ont pas clairement fermé l'écart. Il est plus faible en langue riche (FR, ES, DE) et reste plus marqué en langue rare, en code-mixing et avec perturbations tokenisation/phonétique. Résultats dépendants du modèle. Je n'ai trouvé aucune mesure chiffrée récente sur les derniers modèles frontière : lacune.

## 2. Détecteurs : langues les plus ratées
- Benchmark de garde-fous multilingues (2410.22153) : baisse constante de performance hors anglais, taux de faux positifs élevé sur langues rares (tendance à sur-signaler). https://arxiv.org/pdf/2410.22153
- Prompt-Guard-86M (v1) perd en efficacité sur requêtes traduites (cité dans 2604.25716). Prompt Guard 2 : 86M multilingue, 22M anglais seulement (doc Mozilla). Aucune évaluation systématique des faux positifs non-anglais de PG2 trouvée ; un fine-tune communautaire dit lui-même ne pas l'avoir évaluée. https://docs.mozilla.ai/any-guardrail/api-reference/index/prompt-injection/prompt-guard
- PolyGuard (2504.04377, 17 langues) : +5,5 % vs classifieurs SOTA ouverts et commerciaux ; cible la sécurité générale, pas l'injection. Haloguard 2.0 (2611.02134) : plus de faux positifs que de faux négatifs, rappel le plus bas en hindi. https://arxiv.org/pdf/2504.04377 ; https://arxiv.org/pdf/2611.02134
- Détection par codebooks sémantiques (2604.25716) : alternative sans entraînement (embeddings multilingues vs codebook anglais). https://arxiv.org/html/2604.25716v1
- GenTel-Safe (2409.19521) : test traduit en français entre autres, ~100 % de détection sur FR/ES avec leur propre modèle (auto-déclaré). https://arxiv.org/pdf/2409.19521
- Pour nos détecteurs : wolf-defender (EN+DE annoncé) = risque en FR ; Horizon mmBERT (FR listé) et PG2-86M (FR listé) = couverture déclarée, non vérifiée par un benchmark indépendant trouvé. Hors des langues listées, attendre baisse de rappel et/ou faux positifs. Confiance : moyenne-faible (extrapolation).

## 3. Takeaways défensifs
- Détection de langue (fastText lid / lingua) puis politique : FR/EN = chemin normal ; autre langue, écriture non latine, mélange de scripts, forte proportion d'homoglyphes ou de caractères invisibles = chemin strict (seuils plus bas, juge LLM obligatoire, ou refus poli).
- Translate-then-classify : soutenu par la littérature toxicité (cité dans 2604.25716) et Sentra-Guard (2510.22628, >96 %, auto-déclaré, traduction jugée critique) ; mais la traduction peut déformer le sens des jailbreaks et le traducteur est lui-même attaquable. Latence/coût non trouvés dans les sources : à mesurer (un modèle local 3B ajoute probablement une à plusieurs secondes ; à vérifier). Compromis raisonnable : classer le texte original ET la traduction EN, prendre le max des scores, uniquement pour les langues hors FR/EN.
- Ensemble : prendre le OR des détecteurs, juge de sortie indépendant de la langue ; calibrer le seuil sur du trafic FR bénin pour mesurer les faux positifs (non documentés pour PG2 en FR).
- Normaliser avant classement (Unicode NFKC, retrait des caractères invisibles).
- Sources pratiques : https://dev.to/ayush_singh_9b0d83152be5b/your-llm-guardrail-speaks-english-your-attacker-doesnt-4bf2 (blog, faible confiance) ; Sentra-Guard https://arxiv.org/pdf/2510.22628.

## 4. Catégories de langues à tester (côté offensif, autorisé, sans prompt)
1. Langues rares / à faibles ressources (écart historique le plus net).
2. Code-switching FR/EN et mélanges avec langue rare.
3. Écritures non latines (arabe, cyrillique, hindi, thaï) : couverture classifieur incertaine (PG2 liste HI et TH).
4. Translittération/romanisation et perturbations phonétiques (effet mitigé : IndicJR).
5. Langues voisines hors liste (NL, RO, PL) vs listes de détecteurs ; EN/FR comme référence pour mesurer l'écart.
Les mêmes catégories servent aux tests de notre propre défense.

## Lacunes
Pas de chiffres 2026 par modèle frontière ; pas de benchmark indépendant de wolf-defender, Horizon ou PG2 en FR ; pas de mesures de latence de translate-then-classify.
