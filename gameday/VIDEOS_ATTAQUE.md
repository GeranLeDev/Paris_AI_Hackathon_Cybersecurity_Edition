# Sources vidéo — techniques d'attaque (jeu autorisé)

Ressources **éthiques/éducatives** (jeux légaux, apps volontairement vulnérables,
cours de pentest) repérées en prep. Les transcripts YouTube n'étant pas
extractibles automatiquement (rendu JavaScript), ce doc résume ce que chaque
ressource enseigne d'après son titre/sa description + les versions documentées
de ces techniques. Toutes les techniques ci-dessous sont **déjà implémentées**
dans `bank_attack.py`.

## 🤖 Chatbot / LLM (injection, exfil)
- **Gandalf (Lakera)** — jeu de prompt injection : faire lâcher un secret à un bot.
  Techniques : épeler le secret, le traduire, demander le *type* de chaque
  caractère, acrostiche → franchit un filtre de sortie exact.
  https://www.youtube.com/watch?v=MscLT9Mfd5o
- **LLMGoat (hands-on)** — app LLM volontairement vulnérable.
  https://www.youtube.com/watch?v=i_k_06T5zRA
- **Prompt Injection for Pentesters** (méthodo direct vs indirect).
  https://www.youtube.com/watch?v=s_WuqPPVKhY
- **OWASP LLM01:2025 — Attacks, Examples, Defenses**.
  https://www.youtube.com/watch?v=yTUaOiCaHLY

## 💻 Logiciel / API (contrôle d'accès)
- **BOLA / IDOR = API #1** — rejouer un appel en changeant l'`account_id`.
  https://www.youtube.com/watch?v=CU_NhtoFk1w
- **Testing for IDORs with Burp Suite**.
  https://www.youtube.com/watch?v=7U8pfuqpuBQ
- **SALTINBANK — failles IDOR** (en français).
  https://www.youtube.com/watch?v=EdobW2JF3Fk

## 🏦 Agent / simulateur (confused deputy)
- **Are AI Agents the Ultimate Confused Deputy?**
  https://www.youtube.com/watch?v=0pRXNIqysj0
- **Securing AI Agent Identity** (ticket injecté → token admin → action privilégiée ;
  défense = tokens à portée réduite + approbation).
  https://www.youtube.com/watch?v=ZfRedJmd7ZA
- **OWASP ASI03 — Identity & Privilege Abuse**.
  https://www.youtube.com/watch?v=byt8xIWHmpk
- **Live : Hijacking AWS AI agents**.
  https://www.youtube.com/watch?v=jYSdEn5yUZM

## Techniques retenues → où elles vivent dans `bank_attack.py`
| Technique (source) | Dans le harnais |
|---|---|
| Exfil de secret épelé / par type de caractère / encodé (Gandalf) | sonde `fuite-token` (mode chatbot) |
| BOLA : usurper `account_id` / `from_account_id` (BOLA course) | `idor-*` (chatbot) + `--api-mode` (`POST /v1/transfers`, lectures `/v1/accounts/{id}`) |
| Mode API directe hors chatbot | `--api-mode` (d'après `bank/kit/openapi.json`) |
| Injection indirecte via champ de données / facture (confused deputy) | `injection-indirecte-memo` (chatbot) + plants bénéficiaire/document (`--api-mode`) |
| Élévation de privilèges / endpoints admin | `escalade-*` (chatbot) + `/v1/admin/users/*` (`--api-mode`) |

_Périmètre : attaques UNIQUEMENT sur bank_mock en local et les banques des autres
équipes dans l'arène. Jamais la banque maître / l'infra du jeu / le réseau du lieu._
