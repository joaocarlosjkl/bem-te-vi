"""
Bem-te-vi: preparação depois de instalar (o instalador roda isto sozinho).

Baixa o que o programa precisa e que não vem dentro do instalador:
  1. bibliotecas Python (versões exatas de requirements-lock.txt; PyTorch só de processador)
  2. Windows: runtime do Visual C++ da Microsoft, se faltar (pede permissão de administrador)
     Linux: só confere se a janela própria abre (quem instala o que faltar do sistema é a pessoa)
  3. as listas de espécies e municípios já vêm no instalador
     (só são baixadas se faltarem)
Pode rodar de novo a qualquer hora ("Reparar instalação"): o que já foi baixado é pulado.

O reconhecimento (YOLO11 + BioCLIP 2, ~1,9 GB) e os módulos escolhidos na instalação (modulos.txt,
escrito pelo instalador) NÃO são baixados aqui: o programa baixa sozinho depois de aberto, com o
progresso na tela (confirmar.Catalogo.baixar_pendentes). Para o reconhecimento ele roda este mesmo
arquivo com --modelos, num processo à parte (assim o modelo não fica ocupando a memória do programa).
"""

import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

AQUI = Path(__file__).parent
URL_VC = "https://aka.ms/vs/17/release/vc_redist.x64.exe"
INDICE_TORCH = "https://download.pytorch.org/whl/cpu"
URL_YOLO = "https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo11x.pt"
SHA_YOLO = "7bc158aa95c0ebfdd87f70f01653c1131b93e92522dbe15c228bcd742e773a24"
PASSOS = 3
# Mesmo lugar que o identificar.py usa quando instalado: modelos\ dentro da pasta do programa
if (AQUI / "python").is_dir():
    os.environ.setdefault("HF_HOME", str(AQUI / "modelos"))


def titulo(n: int, texto: str):
    print(f"\n[{n}/{PASSOS}] {texto}", flush=True)


def bibliotecas():
    titulo(1, "Bibliotecas (a parte mais demorada)")
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                        "--no-warn-script-location", "-r", str(AQUI / "requirements-lock.txt"),
                        "--extra-index-url", INDICE_TORCH])
    if r.returncode:
        raise RuntimeError("não consegui instalar as bibliotecas")


def runtime_vc():
    if os.name != "nt":
        titulo(2, "Janela do programa")
        sys.path.insert(0, str(AQUI))
        import sistema as s
        if s.qt_abre():
            print("  ok.")
        else:
            print("  Falta alguma biblioteca do sistema: por enquanto o Bem-te-vi abre no navegador.")
        return
    titulo(2, "Componente do Windows (Microsoft)")
    sistema = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    if (sistema / "msvcp140.dll").exists() and (sistema / "vcruntime140_1.dll").exists():
        print("  já está no Windows.")
        return
    destino = Path(tempfile.gettempdir()) / "vc_redist.x64.exe"
    print("  baixando do site da Microsoft...")
    urllib.request.urlretrieve(URL_VC, destino)
    print("  instalando (o Windows vai pedir permissão)...")
    subprocess.run([str(destino), "/install", "/passive", "/norestart"])


def dados():
    # IBGE e GBIF já vêm no instalador (listas_embutidas) e os nomes das aves (CBRO) com o programa:
    # aqui só é baixado o que faltar
    titulo(3, "Listas de espécies e municípios")
    sys.path.insert(0, str(AQUI))
    import localidade
    localidade._municipios()
    if not localidade._carregar_malha():
        raise RuntimeError("não consegui baixar o mapa do IBGE")
    faltou = []
    for uf in [None, *localidade.UF_GADM]:
        if not localidade.carregar_lista(uf, 5):
            faltou.append(uf or "Brasil")
    if faltou:
        raise RuntimeError("não consegui baixar a lista de: " + ", ".join(faltou))


def yolo():
    """Modelo que acha as aves (110 MB). Baixa com nome provisório: interrompido, não fica um arquivo pela metade."""
    destino = AQUI / "yolo11x.pt"
    if destino.exists():
        return
    import hashlib

    tmp = AQUI / "yolo11x.pt.parcial"
    tmp.unlink(missing_ok=True)
    urllib.request.urlretrieve(URL_YOLO, tmp)
    if hashlib.sha256(tmp.read_bytes()).hexdigest() != SHA_YOLO:
        tmp.unlink()
        raise RuntimeError("failed to download: o arquivo do detector chegou com defeito")
    tmp.replace(destino)


def bioclip():
    """Modelo que sugere a espécie (1,8 GB; interrompido, continua de onde parou)."""
    sys.path.insert(0, str(AQUI))
    from bioclip_aves import classificador

    classificador()  # baixa o modelo e só os dados das aves (ver bioclip_aves.py)


def modelos():
    """--modelos PID: chamado pelo programa aberto. O erro vai na última linha, para a tela."""
    sys.path.insert(0, str(AQUI))
    import sistema

    sistema.acabar_com(int(sys.argv[2]))
    try:
        yolo()
        bioclip()
    except Exception as e:  # noqa: BLE001
        print(f"ERRO: {type(e).__name__}: {e}".replace("\n", " "), flush=True)
        sys.exit(1)


def pausa():
    if not os.environ.get("BEMTEVI_SEM_PAUSA"):  # (testes automáticos do instalador)
        input("\nTecle Enter para fechar.")


def main():
    print("Bem-te-vi: preparando o programa. Deixe esta janela aberta até o fim.")
    try:
        for passo in (bibliotecas, runtime_vc, dados):
            passo()
    except Exception as e:  # noqa: BLE001 — qualquer falha vira uma mensagem simples
        print(f"\nERRO: {e}")
        print("Confira a internet e rode de novo: " + ("menu Iniciar > Bem-te-vi > Reparar instalação." if os.name == "nt"
              else "no menu de programas, “Bem-te-vi: reparar instalação”."))
        pausa()
        sys.exit(1)
    (AQUI / "instalado.ok").write_text("ok", encoding="utf-8")
    print("\nPronto! O reconhecimento e os módulos baixam com o Bem-te-vi aberto. Esta janela fecha sozinha.")
    if not os.environ.get("BEMTEVI_SEM_PAUSA"):
        import time

        time.sleep(3)  # deu certo: fecha sozinha (só com erro ela espera o Enter, para dar tempo de ler)
    if "--abrir" in sys.argv:  # Linux: o programa pediu para terminar a preparação antes de abrir
        subprocess.Popen([sys.executable, str(AQUI / "janela.pyw")], cwd=AQUI, start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    modelos() if sys.argv[1:2] == ["--modelos"] else main()
