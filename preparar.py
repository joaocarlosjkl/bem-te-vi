"""
Bem-te-vi: preparação depois de instalar (o instalador roda isto sozinho).

Baixa o que o programa precisa e que não vem dentro do instalador:
  1. bibliotecas Python (versões exatas de requirements-lock.txt; PyTorch só de processador)
  2. runtime do Visual C++ da Microsoft, se faltar no Windows (pede permissão de administrador)
  3. listas de espécies (GBIF, todos os estados), nomes (eBird) e municípios (IBGE)
  4. modelo que acha as aves (YOLO11)
  5. modelo que sugere a espécie (BioCLIP 2)
Pode rodar de novo a qualquer hora ("Reparar instalação"): o que já foi baixado é pulado.
Depois disso o programa funciona sem internet.
"""

import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

AQUI = Path(__file__).parent
URL_VC = "https://aka.ms/vs/17/release/vc_redist.x64.exe"
INDICE_TORCH = "https://download.pytorch.org/whl/cpu"
PASSOS = 5
# Mesmo lugar que o identificar.py usa quando instalado: modelos\ dentro da pasta do programa
if (AQUI / "python").is_dir():
    os.environ.setdefault("HF_HOME", str(AQUI / "modelos"))


def titulo(n: int, texto: str):
    print(f"\n[{n}/{PASSOS}] {texto}", flush=True)


def bibliotecas():
    titulo(1, "Bibliotecas (cerca de 1 GB, pode demorar)")
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                        "--no-warn-script-location", "-r", str(AQUI / "requirements-lock.txt"),
                        "--extra-index-url", INDICE_TORCH])
    if r.returncode:
        raise RuntimeError("não consegui instalar as bibliotecas")


def runtime_vc():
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
    titulo(3, "Listas de aves e cidades (GBIF, eBird e IBGE)")
    sys.path.insert(0, str(AQUI))
    import localidade
    import taxonomia

    taxonomia.Taxonomia()
    if not taxonomia.ARQ_EBIRD.exists():
        raise RuntimeError("não consegui baixar a taxonomia do eBird")
    localidade._municipios()
    if not localidade._carregar_malha():
        raise RuntimeError("não consegui baixar o mapa do IBGE")
    # O GBIF às vezes recusa um pedido no meio de tantos: tenta de novo o que faltou. Se ainda assim faltar
    # alguma, a instalação segue (a lista é baixada na hora de identificar naquele estado).
    faltou = [None, *localidade.UF_GADM]
    for espera in (0, 15, 45):
        if faltou:
            time.sleep(espera)
            faltou = [uf for uf in faltou if not localidade.carregar_lista(uf, 5)]
    if faltou:
        print("  Ficaram para depois (baixam quando forem usadas): " + ", ".join(uf or "Brasil" for uf in faltou))


def yolo():
    titulo(4, "Reconhecimento: achar a ave na foto (110 MB)")
    os.chdir(AQUI)  # o identificar.py procura o yolo11x.pt na pasta do programa
    from ultralytics import YOLO

    YOLO("yolo11x.pt")


def bioclip():
    titulo(5, "Reconhecimento: sugerir a espécie (1,8 GB, a parte mais demorada)")
    sys.path.insert(0, str(AQUI))
    from bioclip_aves import classificador

    classificador()  # baixa o modelo e só os dados das aves (ver bioclip_aves.py)


def pausa():
    if not os.environ.get("BEMTEVI_SEM_PAUSA"):  # (testes automáticos do instalador)
        input("\nTecle Enter para fechar.")


def main():
    print("Bem-te-vi: preparando o programa. Deixe esta janela aberta até o fim.")
    try:
        for passo in (bibliotecas, runtime_vc, dados, yolo, bioclip):
            passo()
    except Exception as e:  # noqa: BLE001 — qualquer falha vira uma mensagem simples
        print(f"\nERRO: {e}")
        print("Confira a internet e rode de novo: menu Iniciar > Bem-te-vi > Reparar instalação.")
        pausa()
        sys.exit(1)
    (AQUI / "instalado.ok").write_text("ok", encoding="utf-8")
    print("\nPronto! O Bem-te-vi já funciona sem internet. Esta janela fecha sozinha.")
    if not os.environ.get("BEMTEVI_SEM_PAUSA"):
        import time

        time.sleep(3)  # deu certo: fecha sozinha (só com erro ela espera o Enter, para dar tempo de ler)


if __name__ == "__main__":
    main()
