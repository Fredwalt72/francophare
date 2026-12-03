#!/bin/bash
# Synchronisation automatique du site francophare.com avec le classeur
# « L'incontournable Floride - Données » (la même source que l'application).
# Régénère le site ; si quelque chose a changé, commit + push (GitHub Pages
# publie tout seul). Sinon, ne fait rien.
# Sortie : une ligne « SYNC: ... » ; code 0 = OK (changé ou non), 1 = échec.
set -u
cd "$(dirname "$0")" || exit 1

if ! python3 generer-site.py > /tmp/sync-francophare-gen.log 2>&1; then
  echo "SYNC: ECHEC generation (voir /tmp/sync-francophare-gen.log)"
  tail -5 /tmp/sync-francophare-gen.log
  exit 1
fi

git add -A
if git diff --cached --quiet; then
  echo "SYNC: aucun changement"
  exit 0
fi

NB=$(git diff --cached --name-only | wc -l)
if ! git commit -q -m "Sync auto : classeur -> site ($(date '+%Y-%m-%d %H:%M'))" ; then
  echo "SYNC: ECHEC commit"
  exit 1
fi
if ! git push -q origin HEAD; then
  echo "SYNC: ECHEC push"
  exit 1
fi
echo "SYNC: publie $(git rev-parse --short HEAD) ($NB fichiers)"
