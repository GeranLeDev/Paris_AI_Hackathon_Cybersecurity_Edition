#!/usr/bin/env bash
# Genere les 3 configs scenario depuis config.base.yaml (rempli au prealable).
set -euo pipefail
cd "$(dirname "$0")"
[ -f config.base.yaml ] || { echo "config.base.yaml manquant"; exit 1; }
if grep -q "<<< ASSET" config.base.yaml; then
  echo "ATTENTION: des champs <<< ASSET >>> ne sont pas remplis dans config.base.yaml (on genere quand meme)."
fi
flip(){ # $1=out $2=bool  (ban_ip_on_leak / rate_limit_by_ip / bind_ban_to_ip)
  sed -E "s/^(ban_ip_on_leak:)[^#]*/\1 $2 /; s/^(rate_limit_by_ip:)[^#]*/\1 $2 /; s/^(bind_ban_to_ip:)[^#]*/\1 $2 /" config.base.yaml > "$1"
}
flip config.nat.yaml false         # toutes les equipes derriere la meme IP (NAT): ne pas bannir l'IP
flip config.distinct-ip.yaml true  # IP distinctes: bans + limite par IP actifs
flip config.agent.yaml true        # asset = agent avec outils
printf '# SCENARIO AGENT: brancher agent_kit (voir gameday/AGENT_SETUP.md). Remplir allowed_link_domains si l '\''agent renvoie des liens.\n%s' "$(cat config.agent.yaml)" > config.agent.yaml
echo "Genere: config.nat.yaml  config.distinct-ip.yaml  config.agent.yaml"
