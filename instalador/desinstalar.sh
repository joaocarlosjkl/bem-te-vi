#!/usr/bin/env bash
# Desinstala o Bem-te-vi (Linux). O catálogo (suas decisões) fica.
principal() {
  local dados prog r
  dados="${XDG_DATA_HOME:-$HOME/.local/share}"
  prog="$dados/bem-te-vi/programa"
  [ -f "$prog/montagem.txt" ] || { echo "O Bem-te-vi não está instalado em $prog."; exit 1; }
  if [ "${1:-}" != --sim ]; then
    read -r -p 'Desinstalar o Bem-te-vi? As fotos e o catálogo (suas decisões) ficam. [s/N] ' r
    case "$r" in [sS]*) ;; *) exit 0 ;; esac
  fi
  if pgrep -u "$(id -u)" -f "$prog/janela.pyw" >/dev/null; then
    echo 'O Bem-te-vi está aberto. Feche-o e tente de novo.'
    [ "${1:-}" = --sim ] || read -r -p 'Tecle Enter para fechar.' _
    exit 1
  fi
  cd "$HOME" || exit 1
  rm -rf "$prog" "$dados/bem-te-vi/QtWebEngine" "${XDG_CACHE_HOME:-$HOME/.cache}/bem-te-vi"  # e o temporário da janela
  rm -f "$dados"/applications/bem-te-vi{,-reparar,-desinstalar}.desktop "$dados/icons/hicolor/256x256/apps/bem-te-vi.png"
  update-desktop-database "$dados/applications" >/dev/null 2>&1
  echo "Pronto. O catálogo continua em $dados/bem-te-vi/catalogo."
  [ "${1:-}" = --sim ] || sleep 3
  exit 0
}
principal "$@"
