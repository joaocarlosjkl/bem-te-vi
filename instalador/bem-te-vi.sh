#!/bin/sh
# Abre o Bem-te-vi (Linux)
AQUI="$(dirname "$(readlink -f "$0")")"
cd "$AQUI" && exec "$AQUI/python/bin/python3" "$AQUI/janela.pyw" "$@"
