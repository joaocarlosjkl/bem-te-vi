#!/usr/bin/env bash
# Bem-te-vi: instalador para Linux. Rode num terminal:   bash Bem-te-vi-instalador-linux.sh
#
# Instala só para o seu usuário, sem senha de administrador:
#   programa  ~/.local/share/bem-te-vi/programa   (trocado a cada versão)
#   catálogo  ~/.local/share/bem-te-vi/catalogo   (suas decisões: nunca é apagado, nem ao desinstalar)
# Opções: --atualizar (chamado pelo próprio programa)   --sim (não pergunta nada)
#
# Montado por instalador/montar_linux.py: depois da última linha deste texto vem o programa compactado.
VERSAO='@VERSAO@'
PYTAG='@PYTAG@'
SHA='@SHA@'
LINHAS=@LINHAS@

set -u
DADOS="${XDG_DATA_HOME:-$HOME/.local/share}/bem-te-vi"
PROG="$DADOS/programa"
MENU="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICONES="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps"
ATUALIZAR=0
PERGUNTAR=1
[ -t 0 ] || PERGUNTAR=0

diga() { printf '%s\n' "$*"; }
pausa() { [ "$ATUALIZAR" = 1 ] && [ -t 0 ] && read -r -p 'Tecle Enter para fechar.' _; return 0; }
pare() { diga "" "ERRO: $1"; pausa; exit 1; }
sim() {  # pergunta com resposta padrão "sim"
  [ "$PERGUNTAR" = 1 ] || return "$2"
  local r; read -r -p "$1 [S/n] " r
  case "$r" in [nN]*) return 1 ;; *) return 0 ;; esac
}

conferir_computador() {
  [ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ] || pare 'este instalador é para Linux de 64 bits (x86_64).'
  [ "$(id -u)" != 0 ] || pare 'não rode como administrador (sem sudo): o Bem-te-vi é instalado só para o seu usuário.'
  local g; g="$(getconf GNU_LIBC_VERSION 2>/dev/null | awk '{print $2}')"
  [ -n "$g" ] && [ "$(printf '%s\n2.34\n' "$g" | sort -V | head -1)" = 2.34 ] ||
    pare "este Linux é antigo demais para o Bem-te-vi (glibc ${g:-desconhecida}; precisa da 2.34 ou mais nova, como no Ubuntu 22.04 e no Debian 12)."
  local c; for c in tar gzip tail sha256sum awk; do command -v "$c" >/dev/null || pare "falta o comando $c neste Linux."; done
  [ "$(tail -n +"$LINHAS" "$ARQUIVO" | sha256sum | cut -d' ' -f1)" = "$SHA" ] || pare 'o arquivo chegou incompleto. Baixe de novo.'
  mkdir -p "$DADOS" || pare "não consegui criar a pasta $DADOS."
  if [ ! -f "$PROG/instalado.ok" ]; then
    local livre; livre="$(df -Pk "$DADOS" | awk 'NR==2{print int($4/1048576)}')"
    [ "$livre" -ge 5 ] || pare "há só $livre GB livres; o Bem-te-vi precisa de uns 5 GB."
  fi
}

apresentar() {
  cat <<FIM

Bem-te-vi $VERSAO: software livre e gratuito

 •  Você pode usar, copiar, modificar e redistribuir.
 •  Se redistribuir, mantenha a mesma licença e ofereça o código-fonte.
 •  Ele é oferecido sem nenhuma garantia.
 •  Suas fotos não saem do seu computador.
 •  O reconhecimento (1,9 GB, uma vez só) baixa depois, com o programa já aberto.
 •  Com tudo baixado, o programa funciona sem internet (offline).

© 2026 joaocarloslf. Licença GNU AGPL-3.0 (arquivo LICENSE, na pasta do programa).
Vai ser instalado em: $PROG

FIM
  sim 'Instalar?' 0 || { diga 'Nada foi instalado.'; exit 0; }
}

CHAVES=(mamiferos repteis anfibios peixes insetos aracnideos invertebrados plantas fungos pessoas objetos cenas estrelas)
NOMES=('Mamíferos (10 MB)' 'Répteis (14 MB)' 'Anfíbios (9 MB)' 'Peixes (36 MB)' 'Insetos (410 MB)' 'Aracnídeos (25 MB)'
  'Outros invertebrados (130 MB)' 'Plantas (540 MB)' 'Fungos (80 MB)' 'Pessoas, rostos (37 MB)' 'Objetos (1,6 GB)'
  'Cenas (1,5 GB, o mesmo de Objetos)' 'Estrelas automáticas (1,7 GB)')
MODULOS=''
escolher_modulos() {
  [ "$PERGUNTAR" = 1 ] || return 0
  diga '' 'Módulos: o que o Bem-te-vi vai saber identificar, além das aves (que vêm sempre).' \
    'Baixam depois, com o programa aberto. Dá para adicionar outros em ⚙ Configurações.' ''
  local i n r; for i in "${!NOMES[@]}"; do printf '  %2d  %s\n' $((i + 1)) "${NOMES[$i]}"; done
  diga '   V  Todos os seres vivos (1 a 9)' ''
  read -r -p 'Números separados por espaço (Enter = só aves): ' r
  r="${r//,/ }"; r="${r//[vV]/ 1 2 3 4 5 6 7 8 9 }"
  for n in $r; do
    [[ "$n" =~ ^[0-9]{1,2}$ ]] && [ "$((10#$n))" -ge 1 ] && [ "$((10#$n))" -le 13 ] || continue
    n="${CHAVES[$((10#$n - 1))]}"
    case "$MODULOS" in *"$n"$'\n'*) ;; *) MODULOS+="$n"$'\n' ;; esac
  done
}

esperar_fechar() {  # o programa termina de gravar as fotos antes de fechar
  local avisou=0 n=0
  while pgrep -u "$(id -u)" -f "$PROG/janela.pyw" >/dev/null 2>&1; do
    [ "$avisou" = 1 ] || diga 'O Bem-te-vi está aberto. Feche-o para continuar (estou esperando)...'
    avisou=1; n=$((n + 1)); [ "$n" -lt 900 ] || pare 'o Bem-te-vi continua aberto. Feche-o e rode de novo.'
    sleep 1
  done
}

copiar_arquivos() {
  diga '' 'Copiando os arquivos...'
  rm -f "$PROG/instalado.ok"  # interrompido no meio: o programa termina a preparação ao abrir
  if [ -d "$PROG/python" ] && [ "$(cat "$PROG/python/bem-te-vi-python.txt" 2>/dev/null)" != "$PYTAG" ]; then
    rm -rf "${PROG:?}/python"  # Python de outra versão
  fi
  mkdir -p "$PROG" && tail -n +"$LINHAS" "$ARQUIVO" | tar -xzf - -C "$PROG" || pare 'não consegui copiar os arquivos (disco cheio?).'
  [ -z "$MODULOS" ] || printf '%s' "$MODULOS" > "$PROG/modulos.txt"
}

atalho() {  # arquivo, nome, comando, no terminal?, mais linhas
  cat > "$MENU/$1.desktop" <<FIM
[Desktop Entry]
Type=Application
Name=$2
Exec=$3
Icon=bem-te-vi
Terminal=$4
Categories=Graphics;Photography;
$5
FIM
}

criar_atalhos() {
  mkdir -p "$MENU" "$ICONES"
  cp "$PROG/bem-te-vi.png" "$ICONES/bem-te-vi.png"
  atalho bem-te-vi 'Bem-te-vi' "\"$PROG/bem-te-vi\"" false $'Comment=Catálogo de fotos: sugere a espécie das aves\nStartupWMClass=bem-te-vi'
  atalho bem-te-vi-reparar 'Bem-te-vi: reparar instalação' "\"$PROG/python/bin/python3\" \"$PROG/preparar.py\"" true ''
  atalho bem-te-vi-desinstalar 'Bem-te-vi: desinstalar' "bash \"$PROG/desinstalar.sh\"" true ''
  update-desktop-database "$MENU" >/dev/null 2>&1
  gtk-update-icon-cache -q -t "${ICONES%/256x256/apps}" >/dev/null 2>&1
  return 0
}

# Um Linux com área de trabalho já traz quase tudo; aqui só confere o que falta e diz como instalar.
o_que_falta() {
  local q="$PROG/python/lib/python3.13/site-packages/PyQt6/Qt6"
  { ldd "$q/lib/libQt6WebEngineCore.so.6" "$q/plugins/platforms/libqxcb.so" 2>/dev/null | awk '/not found/{print $1}'
    "$PROG/python/bin/python3" -c 'import cv2' >/dev/null 2>&1 || echo libGL
    [ -n "$("$PROG/exiftool/exiftool" -ver 2>/dev/null)" ] || echo perl
    if command -v fc-list >/dev/null; then [ -n "$(fc-list :charset=1f426 family)" ] || echo emojis; fi
    command -v wl-copy >/dev/null || command -v xclip >/dev/null || echo 'copiar-fotos'
  } | sort -u
}

pacotes() {
  local p
  if command -v apt-get >/dev/null; then
    for p in libnss3 libnspr4 libasound2t64 libasound2 libpcsclite1 libpulse0 libva2 libva-drm2 libxcb-cursor0 libxcb-icccm4 \
      libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-shape0 libxcb-util1 libxcb-xkb1 libxkbcommon-x11-0 libxkbfile1 \
      libgl1 libegl1 libopengl0 perl fonts-noto-color-emoji wl-clipboard xclip; do
      # só os que existem nesta versão da distribuição (o nome do libasound2 mudou)
      LC_ALL=C apt-cache policy "$p" 2>/dev/null | grep -q 'Candidate: [^(]' && printf ' %s' "$p"
    done | sed 's/^/sudo apt-get install -y/; s/ libasound2t64 libasound2 / libasound2t64 /'
  elif command -v dnf >/dev/null; then
    printf %s 'sudo dnf install -y nss nspr alsa-lib pcsc-lite-libs pulseaudio-libs libva xcb-util-cursor xcb-util-wm xcb-util-image xcb-util-keysyms xcb-util-renderutil xcb-util libxkbcommon-x11 libxkbfile mesa-libGL mesa-libEGL libglvnd-opengl perl google-noto-color-emoji-fonts wl-clipboard xclip'
  elif command -v pacman >/dev/null; then
    printf %s 'sudo pacman -S --needed --noconfirm nss nspr alsa-lib pcsclite libpulse libva xcb-util-cursor xcb-util-wm xcb-util-image xcb-util-keysyms xcb-util-renderutil xcb-util libxkbcommon-x11 libxkbfile libglvnd perl noto-fonts-emoji wl-clipboard xclip'
  elif command -v zypper >/dev/null; then
    printf %s 'sudo zypper install -y mozilla-nss mozilla-nspr libasound2 libpcsclite1 libpulse0 libva2 libva-drm2 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxkbcommon-x11-0 libxkbfile1 perl noto-coloremoji-fonts wl-clipboard xclip'
  fi
}

conferir_sistema() {
  local falta cmd; falta="$(o_que_falta)"
  [ -n "$falta" ] || return 0
  diga '' 'Faltam componentes deste Linux (o programa abre, mas pode ir para o navegador, ou ficar sem emojis ou sem copiar fotos):'
  diga "$falta" | sed 's/^/   /'
  cmd="$(pacotes)"
  if [ -z "$cmd" ]; then diga 'Instale-os pelo gerenciador de pacotes da sua distribuição.'; return 0; fi
  diga '' 'Para instalar:' "   $cmd" ''
  if sim 'Instalar agora? (pede a sua senha)' 1; then
    $cmd || diga 'Não deu certo. O Bem-te-vi funciona assim mesmo; tente o comando acima depois.'
  fi
}

abrir() { cd "$PROG" && setsid "$PROG/bem-te-vi" </dev/null >/dev/null 2>&1 & }

principal() {
  ARQUIVO="$(readlink -f "$0")"
  local a; for a in "$@"; do
    case "$a" in
      --atualizar) ATUALIZAR=1 ;;
      --sim) PERGUNTAR=0 ;;
      *) sed -n '2,8p' "$ARQUIVO" | sed 's/^# \{0,1\}//'; exit 0 ;;
    esac
  done
  local nova=1; [ -f "$PROG/montagem.txt" ] && nova=0
  if [ "$ATUALIZAR" = 1 ]; then diga "Atualizando o Bem-te-vi para a versão $VERSAO."; fi
  conferir_computador
  if [ "$ATUALIZAR" = 0 ]; then apresentar; [ "$nova" = 0 ] || escolher_modulos; fi
  esperar_fechar
  copiar_arquivos
  criar_atalhos
  # O que é temporário fica junto do programa (a /tmp de muitos Linux é pequena, na memória) e sai no fim
  mkdir -p "$DADOS/.instalando"
  TMPDIR="$DADOS/.instalando" PIP_CACHE_DIR="$DADOS/.instalando/pip" BEMTEVI_SEM_PAUSA=1 \
    "$PROG/python/bin/python3" "$PROG/preparar.py" ||
    pare 'a preparação não terminou. Confira a internet e rode este instalador de novo (o que já baixou é aproveitado).'
  rm -rf "${DADOS:?}/.instalando"
  conferir_sistema
  diga '' "Pronto! O Bem-te-vi $VERSAO está no menu de programas."
  if [ "$ATUALIZAR" = 1 ]; then abrir; sleep 1
  elif sim 'Abrir agora?' 1; then abrir; sleep 1; fi
  exit 0
}

principal "$@"
exit 1
