#!/bin/bash
# Roda no servidor. Uso: aplicar.sh <pasta raiz do site> <arquivo do bloco>
# Troca só o bloco de segurança no topo do .htaccess. O resto do arquivo não muda.
set -euo pipefail
RAIZ="$1"; BLOCO="$2"; ALVO="$RAIZ/.htaccess"
[ -f "$RAIZ/index.html" ] && [ -f "$ALVO" ] || { echo "Não achei index.html e .htaccess em $RAIZ"; exit 1; }
mkdir -p "$HOME/backup-saffier"
cp -p "$ALVO" "$HOME/backup-saffier/htaccess-anterior"
cp -p "$ALVO" "$HOME/backup-saffier/htaccess-$(date +%Y%m%d-%H%M%S)"
NOVO="$(mktemp "$HOME/backup-saffier/novo.XXXXXX")"
{ cat "$BLOCO"; sed '/^# INICIO seguranca saffier/,/^# FIM seguranca saffier/d' "$ALVO"; } > "$NOVO"
cat "$NOVO" > "$ALVO"
rm -f "$NOVO"
echo "Bloco aplicado. Linhas do .htaccess: $(wc -l < "$ALVO")"
