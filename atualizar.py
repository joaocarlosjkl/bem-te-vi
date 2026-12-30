"""Ajuda → Verificar atualização: procura no GitHub um instalador mais novo, baixa e abre.

Cada instalador sabe quando foi montado (arquivo montagem.txt, escrito pelo instalador/montar.ps1,
ex.: 20261206-0937). As notas de cada Release no GitHub levam a mesma marca num comentário
(<!-- montagem: 20261206-0937 -->). Se a da Release for mais nova, há atualização.
Cópia que não veio do instalador (sem montagem.txt) não se atualiza.
Nada é enviado: só pergunta ao GitHub e baixa o arquivo público.
"""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
import urllib.request
from pathlib import Path

import sistema

AQUI = Path(__file__).parent
REPO = "joaocarlosjkl/bem-te-vi"
API = f"https://api.github.com/repos/{REPO}/releases?per_page=50"
CABECALHO = {"User-Agent": "Bem-te-vi", "Accept": "application/vnd.github+json"}
PASTA = Path(tempfile.gettempdir()) / "Bem-te-vi" / "atualizacao"
# O Linux tem arquivo e marca próprios (<!-- montagem-linux: ... -->): os dois podem ser montados em horas diferentes
FIM_ARQUIVO = "-instalador.exe" if sistema.WINDOWS else "-instalador-linux.sh"
MARCA = re.compile(("montagem" if sistema.WINDOWS else "montagem-linux")
                   + r":\s*(\d{8}-\d{4})(?:\s+versao:\s*([\w. ]+?))?\s*-->")
# Linha de versões que esta cópia acompanha: só Releases cuja tag começa com LINHA (v1, v1.0.3...).
# Pré-lançamentos (Beta) só valem se ACEITA_BETA.
LINHA = "v2"
ACEITA_BETA = False


def serve(rel: dict) -> bool:
    """A Release pertence à linha desta cópia?"""
    if rel.get("draft") or (rel.get("prerelease") and not ACEITA_BETA):
        return False
    return re.match(rf"{re.escape(LINHA)}(?![0-9])", rel.get("tag_name") or "") is not None


def montagem() -> str | None:
    try:
        m = (AQUI / "montagem.txt").read_text(encoding="utf-8").strip()
        return m if re.fullmatch(r"\d{8}-\d{4}", m) else None
    except OSError:
        return None


def data_legivel(m: str | None) -> str:
    return f"{m[6:8]}/{m[4:6]}/{m[:4]} {m[9:11]}:{m[11:13]}" if m else ""


def _ultima_release() -> dict | None:
    with urllib.request.urlopen(urllib.request.Request(API, headers=CABECALHO), timeout=15) as r:
        rels = json.loads(r.read().decode("utf-8"))
    for rel in rels:  # a mais nova primeiro
        if not serve(rel):
            continue
        exe = next((a for a in rel.get("assets") or [] if a.get("name", "").lower().endswith(FIM_ARQUIVO)), None)
        m = MARCA.search(rel.get("body") or "")
        if exe and m:
            return {"marca": m.group(1), "versao": m.group(2) or "", "exe": exe, "nome": rel.get("name") or rel.get("tag_name") or ""}
    return None


def verificar() -> dict:
    atual = montagem()
    try:
        rel = _ultima_release()
    except Exception:  # noqa: BLE001 — sem internet, site fora do ar...
        return {"ok": False, "erro": "Não consegui falar com o site das versões. Confira a internet e tente de novo."}
    base = {"ok": True, "instalado": bool(atual), "atual": data_legivel(atual)}
    if not rel:
        return {**base, "nova": False}
    nova = bool(atual) and rel["marca"] > atual
    return {**base, "nova": nova, "data_nova": data_legivel(rel["marca"]), "nome": rel["nome"], "versao": rel["versao"],
            "mb": round((rel["exe"].get("size") or 0) / 1e6)}


class Baixador:
    """Baixa o instalador em segundo plano; a tela acompanha pelo estado()."""

    def __init__(self):
        self.trava = threading.Lock()
        self.st = {"fase": "parado"}

    def estado(self) -> dict:
        with self.trava:
            return dict(self.st)

    def _poe(self, **kw):
        with self.trava:
            self.st = kw

    def comecar(self) -> dict:
        if self.estado()["fase"] == "baixando":
            return {"ok": True}
        if not montagem():
            return {"ok": False, "erro": "Esta cópia do programa não foi instalada pelo instalador: não se atualiza sozinha."}
        if (AQUI / "uso.json").exists():  # cópia de uso: só muda quando a pessoa pede (o instalador iria para a outra pasta)
            return {"ok": False, "erro": "Esta é a cópia de uso: ela não se atualiza sozinha. A versão nova fica para quando você pedir."}
        self._poe(fase="baixando", feito=0, total=0)
        threading.Thread(target=self._baixar, daemon=True).start()
        return {"ok": True}

    def _baixar(self):
        try:
            rel = _ultima_release()
            if not rel or rel["marca"] <= (montagem() or ""):
                return self._poe(fase="erro", erro="Não há versão nova para baixar.")
            exe = rel["exe"]
            total = exe.get("size") or 0
            PASTA.mkdir(parents=True, exist_ok=True)
            for velho in PASTA.glob("*" + Path(FIM_ARQUIVO).suffix):  # sobra de outra vez
                try:
                    velho.unlink()
                except OSError:
                    pass
            destino = PASTA / Path(exe["name"]).name
            parcial = destino.with_suffix(".parcial")
            h, feito = hashlib.sha256(), 0
            req = urllib.request.Request(exe["browser_download_url"], headers={"User-Agent": "Bem-te-vi"})
            with urllib.request.urlopen(req, timeout=60) as r, open(parcial, "wb") as f:
                while bloco := r.read(1 << 16):
                    f.write(bloco)
                    h.update(bloco)
                    feito += len(bloco)
                    self._poe(fase="baixando", feito=feito, total=total)
            esperado = (exe.get("digest") or "").removeprefix("sha256:").lower()
            if (esperado and h.hexdigest() != esperado) or (total and feito != total):
                parcial.unlink(missing_ok=True)
                return self._poe(fase="erro", erro="O arquivo chegou incompleto ou diferente do publicado. Tente de novo.")
            parcial.replace(destino)
            self._poe(fase="pronto", arquivo=str(destino))
        except Exception:  # noqa: BLE001
            self._poe(fase="erro", erro="O download parou. Confira a internet e tente de novo.")

    def instalar(self) -> str:
        """Abre o instalador baixado. Quem chama fecha o programa logo depois."""
        st = self.estado()
        if st["fase"] != "pronto" or not Path(st["arquivo"]).exists():
            raise ValueError("O instalador ainda não foi baixado.")
        if sistema.WINDOWS:
            sistema.abrir(st["arquivo"])  # abre como um clique duplo
        else:  # numa janela de terminal; sem terminal, por trás. No fim ele abre o programa de novo
            cmd = ["bash", st["arquivo"], "--atualizar"]
            if not sistema.abrir_em_terminal(cmd):
                with open(PASTA / "instalacao.log", "w") as log:
                    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        return st["arquivo"]
