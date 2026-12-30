"""Monta o instalador do Linux: build/Bem-te-vi-instalador-linux.sh (um arquivo só: linux.sh + o programa compactado).

    python instalador/montar_linux.py        (roda no Windows ou no Linux; precisa do Git e do Pillow)

Leva: o código (arquivos do Git), o Python independente (python-build-standalone), o ExifTool e as listas
(ferramentas/listas_embutidas.py). As bibliotecas são baixadas na instalação; os modelos, pelo programa aberto.
"""
import gzip
import hashlib
import io
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
BUILD = RAIZ / "build"
CACHE = BUILD / "cache"
SAIDA = BUILD / "Bem-te-vi-instalador-linux.sh"

PY_TAG = "20261124"  # a mesma versão do instalador do Windows (montar.ps1)
PY_ARQ = f"cpython-3.13.18+{PY_TAG}-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"
BAIXAR = {
    PY_ARQ: (f"https://github.com/astral-sh/python-build-standalone/releases/download/{PY_TAG}/" + urllib.parse.quote(PY_ARQ),
             "b56ceb4fc1d8f0c49b7bd4dc91cd176bad7b86a88b9fc509bae6b10b3ee36692"),
    "Image-ExifTool-13.66.tar.gz": ("https://downloads.sourceforge.net/project/exiftool/Image-ExifTool-13.66.tar.gz",
                                    "be9c8de50a16c122b19737d3793db9c4b8846aaaa6443f75ad358e3b405e3acc"),
}
TEXTO = {".py", ".pyw", ".html", ".md", ".csv", ".json", ".txt", ".sh", ""}  # fim de linha do Linux


def baixado(nome: str) -> Path:
    arq = CACHE / nome
    url, sha = BAIXAR[nome]
    if not arq.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(url, arq)
    obtido = hashlib.sha256(arq.read_bytes()).hexdigest()
    if obtido != sha:
        arq.unlink()
        sys.exit(f"SHA-256 não confere: {nome} ({obtido})")
    return arq


class Pacote:
    def __init__(self, tar):
        self.tar = tar
        self.agora = int(datetime.now().timestamp())

    def por(self, nome: str, dados: bytes, executavel=False):
        t = tarfile.TarInfo(nome)
        t.size, t.mtime, t.mode = len(dados), self.agora, 0o755 if executavel else 0o644
        self.tar.addfile(t, io.BytesIO(dados))

    def arquivo(self, nome: str, origem: Path, executavel=False):
        dados = origem.read_bytes()
        if origem.suffix.lower() in TEXTO:
            dados = dados.replace(b"\r\n", b"\n")
        self.por(nome, dados, executavel)

    def de_outro(self, arq: Path, nome):
        """Copia de outro .tar.gz; nome(caminho) -> caminho novo ou None (não vai)."""
        with tarfile.open(arq) as origem:
            for m in origem:
                novo = nome(m.name)
                if not novo:
                    continue
                m.name = novo
                if m.islnk():
                    m.linkname = nome(m.linkname)
                m.uid = m.gid = 0
                m.uname = m.gname = ""
                self.tar.addfile(m, origem.extractfile(m) if m.isreg() else None)


def exiftool(n: str) -> str | None:
    p = n.split("/", 1)
    return "exiftool/" + p[1] if len(p) == 2 and p[1].split("/")[0] in ("exiftool", "lib", "README") else None


def icone() -> bytes:
    from PIL import Image

    im = Image.open(RAIZ / "bem-te-vi.ico")
    im.size = max(im.info["sizes"])
    s = io.BytesIO()
    im.convert("RGBA").resize((256, 256), Image.LANCZOS).save(s, "PNG")
    return s.getvalue()


def main():
    versao = re.search(r'(?m)^VERSAO = "([^"]+)"', (RAIZ / "confirmar.py").read_text(encoding="utf-8")).group(1)
    montagem = datetime.now().strftime("%Y%m%d-%H%M")
    listas = RAIZ / "ferramentas" / "listas_embutidas.py"
    subprocess.run([sys.executable, str(listas), "conferir"])
    bruto = io.BytesIO()
    with tarfile.open(fileobj=bruto, mode="w", format=tarfile.GNU_FORMAT) as tar, tempfile.TemporaryDirectory() as tmp:
        p = Pacote(tar)
        nomes = subprocess.run(["git", "-C", str(RAIZ), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                               capture_output=True, check=True).stdout.decode("utf-8").split("\0")
        for n in sorted(set(filter(None, nomes))):  # só o que é do programa
            if not n.startswith(("instalador/", ".git")) and not n.endswith(".bat") and (RAIZ / n).is_file():
                p.arquivo(n, RAIZ / n)
        p.arquivo("bem-te-vi", AQUI / "bem-te-vi.sh", True)
        p.arquivo("desinstalar.sh", AQUI / "desinstalar.sh", True)
        p.por("bem-te-vi.png", icone())
        p.por("montagem.txt", montagem.encode())
        p.de_outro(baixado(PY_ARQ), lambda n: n)
        p.arquivo("python/lib/python3.13/sitecustomize.py", AQUI / "sitecustomize.py")
        p.por("python/bem-te-vi-python.txt", PY_ARQ.encode())
        p.de_outro(baixado("Image-ExifTool-13.66.tar.gz"), exiftool)
        subprocess.run([sys.executable, str(listas), "copiar", tmp], check=True)
        for a in sorted(Path(tmp).rglob("*")):
            if a.is_file():
                p.arquivo(a.relative_to(tmp).as_posix(), a)
    pacote = gzip.compress(bruto.getvalue(), 9)
    texto = (AQUI / "linux.sh").read_text(encoding="utf-8").replace("\r\n", "\n")
    for k, v in {"VERSAO": versao, "PYTAG": PY_ARQ, "SHA": hashlib.sha256(pacote).hexdigest(),
                 "LINHAS": str(texto.count("\n") + 1)}.items():
        assert texto.count(f"@{k}@") == 1, k
        texto = texto.replace(f"@{k}@", v)
    SAIDA.parent.mkdir(exist_ok=True)
    SAIDA.write_bytes(texto.encode("utf-8") + pacote)
    print(f"{SAIDA}  {SAIDA.stat().st_size / 1e6:.1f} MB")
    print(f"SHA-256 {hashlib.sha256(SAIDA.read_bytes()).hexdigest()}")
    print(f"pôr nas notas da Release: <!-- montagem-linux: {montagem} versao: {versao} -->")


if __name__ == "__main__":
    main()
