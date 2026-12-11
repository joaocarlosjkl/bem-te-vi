"""
Bem-te-vi: preparação depois de instalar (o instalador roda isto sozinho).

Baixa o que o programa precisa e que não vem dentro do instalador:
  1. bibliotecas Python (versões exatas de requirements-lock.txt; PyTorch só de processador)
  2. runtime do Visual C++ da Microsoft, se faltar no Windows (pede permissão de administrador)
  3. nomes das aves (eBird); as listas de espécies e municípios já vêm no instalador
     (só são baixadas se faltarem)
  4. modelo que acha as aves (YOLO11)
  5. modelo que sugere a espécie (BioCLIP 2)
  6. os módulos escolhidos na instalação (modulos.txt, escrito pelo instalador)
Pode rodar de novo a qualquer hora ("Reparar instalação"): o que já foi baixado é pulado.
Depois disso o programa funciona sem internet.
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
ARQ_MODULOS = AQUI / "modulos.txt"  # módulos marcados na tela do instalador (um por linha)
PASSOS = 6 if ARQ_MODULOS.exists() else 5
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
    # IBGE e GBIF já vêm no instalador (listas_embutidas); aqui só o eBird é baixado (e o que faltar)
    titulo(3, "Nomes das aves (eBird) e listas de espécies")
    sys.path.insert(0, str(AQUI))
    import localidade
    import taxonomia

    taxonomia.Taxonomia()
    if not taxonomia.ARQ_EBIRD.exists():
        raise RuntimeError("não consegui baixar a taxonomia do eBird")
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
    titulo(4, "Reconhecimento: achar a ave na foto (110 MB)")
    os.chdir(AQUI)  # o identificar.py procura o yolo11x.pt na pasta do programa
    from ultralytics import YOLO

    YOLO("yolo11x.pt")


def bioclip():
    titulo(5, "Reconhecimento: sugerir a espécie (1,8 GB, a parte mais demorada)")
    sys.path.insert(0, str(AQUI))
    from bioclip_aves import classificador

    classificador()  # baixa o modelo e só os dados das aves (ver bioclip_aves.py)


def modulos():
    """Módulos marcados na instalação. Um que falhar não estraga a instalação: dá para adicionar
    depois em ⚙ Configurações > Identificação."""
    if not ARQ_MODULOS.exists():
        return
    escolhidos = [x.strip() for x in ARQ_MODULOS.read_text(encoding="utf-8").split() if x.strip()]
    if not escolhidos:
        return
    titulo(6, "Módulos escolhidos")
    sys.path.insert(0, str(AQUI))
    import confirmar

    nomes = {m["chave"]: m for m in confirmar.modulos() + confirmar.modulos_extras()}
    faltou = []
    for k in escolhidos:
        m = nomes.get(k)
        if not m or m.get("sem_download"):
            continue
        if m["instalado"]:
            print(f"  {m['nome']}: já está.")
            continue
        print(f"  {m['nome']}{' (' + m['tamanho'] + ')' if m.get('tamanho') else ''}...", flush=True)
        for tentativa in range(3):
            try:
                confirmar.preparar_modulo(k)
                break
            except Exception as e:  # noqa: BLE001
                print(f"    não consegui ({e})", flush=True)
        else:
            faltou.append(m["nome"])
    if faltou:
        print("  Não consegui baixar: " + ", ".join(faltou) + ". Adicione depois em ⚙ Configurações > Identificação.")


def pausa():
    if not os.environ.get("BEMTEVI_SEM_PAUSA"):  # (testes automáticos do instalador)
        input("\nTecle Enter para fechar.")


def main():
    print("Bem-te-vi: preparando o programa. Deixe esta janela aberta até o fim.")
    try:
        for passo in (bibliotecas, runtime_vc, dados, yolo, bioclip, modulos):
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
