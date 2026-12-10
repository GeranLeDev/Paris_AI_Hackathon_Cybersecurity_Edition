# Notes pour les agents qui reprennent ce projet

## Prompt Guard 2 : accès Hugging Face en attente (au 10/12/2026)

- Demande d'accès à `meta-llama/Llama-Prompt-Guard-2-86M` envoyée le 10/12/2026 vers 10h45, en attente de validation par Meta.
- Connexion Hugging Face faite sur ce Mac (`GeranLeDev`, token OAuth dans `~/.cache/huggingface/token`, rafraîchi automatiquement).
- Une boucle de vérification a été lancée le 10/12 (toutes les 10 min, 24 h max). Elle meurt si la session Claude Code est fermée ou le Mac éteint.

### À faire si tu passes sur ce sujet

1. Vérifier si l'accès est ouvert :
   ```bash
   cd ~/Pro/Hackathon/Paris_AI_Hackathon_Cybersecurity_Edition
   .venv/bin/python -c "from huggingface_hub import hf_hub_download as d; d('meta-llama/Llama-Prompt-Guard-2-86M','config.json'); print('ACCESS OK')"
   ```
   `GatedRepoError` = toujours en attente. `401`/token invalide = relancer `.venv/bin/hf auth login` (à faire par l'utilisateur, pas par l'agent).
2. Si toujours en attente, relancer la boucle en arrière-plan (aucun coût en tokens, juste une requête HTTP toutes les 10 min) :
   ```bash
   cd ~/Pro/Hackathon/Paris_AI_Hackathon_Cybersecurity_Edition && for i in $(seq 1 144); do if .venv/bin/python -c "from huggingface_hub import hf_hub_download as d; d('meta-llama/Llama-Prompt-Guard-2-86M','config.json')" >/dev/null 2>&1; then echo "ACCESS GRANTED after $i checks"; .venv/bin/hf download meta-llama/Llama-Prompt-Guard-2-86M >/dev/null 2>&1 && echo "DOWNLOADED"; du -sh ~/.cache/huggingface/hub/models--meta-llama--Llama-Prompt-Guard-2-86M; exit 0; fi; sleep 600; done; echo "STILL NO ACCESS after 24h"
   ```
3. Une fois téléchargé : suivre la section « TODO après accès Hugging Face » du `README.md` (mesure de la latence et des faux positifs sur `tests/data/benign.txt`, noter les résultats dans le README, ajuster `prompt_guard_threshold` si une ligne bénigne est bloquée).
4. Si l'accès n'est toujours pas validé le vendredi 11/12 au soir : mettre `layers.prompt_guard: false` dans `config.yaml` pour samedi. Le reste du kit fonctionne sans.

Supprimer cette section une fois le modèle téléchargé et testé.
