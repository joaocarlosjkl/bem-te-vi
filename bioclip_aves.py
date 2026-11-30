"""
Bem-te-vi: BioCLIP 2 só com as aves.

O pybioclip baixa os vetores de texto de ~870 mil espécies (TreeOfLife-200M, licença CC0):
2,66 GB, e carrega tudo na memória. O Bem-te-vi só usa as aves (~11 mil, um bloco contínuo
do arquivo). Aqui baixamos do repositório oficial SÓ esse bloco (pedaços do arquivo, ~34 MB)
e os nomes das aves, e guardamos em dados/. As probabilidades entre as aves são exatamente as
mesmas (a normalização só entre as aves era o que o programa já fazia).

A revisão do repositório fica fixa (REVISAO): os vetores têm que ser da mesma versão do modelo.
"""

import ast
import json
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

PASTA_DADOS = Path(__file__).parent / "dados"
ARQ_EMB = PASTA_DADOS / "bioclip_aves.npy"
ARQ_NOMES = PASTA_DADOS / "bioclip_aves.json"
REPO = "imageomics/TreeOfLife-200M"
REVISAO = "5f2dc493b3dc0e544438a04038ab15faa646b749"
URL = f"https://huggingface.co/datasets/{REPO}/resolve/{REVISAO}/embeddings/txt_emb_species"


def _pedaco(url: str, inicio: int, tamanho: int) -> bytes:
    req = urllib.request.Request(url, headers={"Range": f"bytes={inicio}-{inicio + tamanho - 1}"})
    for tentativa in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                dados = r.read()
            if r.status == 206 and len(dados) == tamanho:
                return dados
        except OSError:
            if tentativa == 3:
                raise
    raise RuntimeError("o servidor não devolveu o pedaço pedido")


def baixar():
    """Baixa os nomes e os vetores só das aves para dados/."""
    PASTA_DADOS.mkdir(exist_ok=True)
    print("Baixando os dados das aves do BioCLIP (só as aves, ~120 MB)...")
    with tempfile.TemporaryDirectory() as tmp:
        arq = Path(tmp) / "nomes.json"
        urllib.request.urlretrieve(URL + ".json", arq)
        nomes = json.loads(arq.read_text(encoding="utf-8"))
    idx = [i for i, n in enumerate(nomes) if n[0][2] == "Aves"]
    i0, n = idx[0], len(idx)
    if idx != list(range(i0, i0 + n)):
        raise RuntimeError("as aves não estão num bloco contínuo nesta versão do arquivo")

    cab = _pedaco(URL + ".npy", 0, 128)
    if not cab.startswith(b"\x93NUMPY\x01\x00") or b"'<f4'" not in cab or b"False" not in cab:
        raise RuntimeError("formato inesperado do arquivo de vetores")
    texto = cab[10:].decode("latin-1")
    linhas, total = ast.literal_eval(texto[texto.index("(") : texto.index(")") + 1])  # (768, 867455)
    if total != len(nomes):
        raise RuntimeError("número de espécies diferente do arquivo de nomes")
    # Matriz (dimensões x espécies) em ordem C: em cada linha, as aves são n números seguidos
    with ThreadPoolExecutor(max_workers=16) as ex:
        partes = list(ex.map(lambda r: _pedaco(URL + ".npy", 128 + (r * total + i0) * 4, n * 4), range(linhas)))
    emb = np.frombuffer(b"".join(partes), dtype="<f4").reshape(linhas, n)
    tmp_emb = ARQ_EMB.with_suffix(".tmp.npy")
    np.save(tmp_emb, emb)
    tmp_emb.replace(ARQ_EMB)
    ARQ_NOMES.write_text(json.dumps({"revisao": REVISAO, "inicio": i0, "nomes": nomes[i0 : i0 + n]},
                                    ensure_ascii=False), encoding="utf-8")
    print(f"  {n} espécies de aves.")


def classificador():
    """TreeOfLifeClassifier do pybioclip, mas só com as aves (baixa na 1ª vez)."""
    import torch
    from bioclip import TreeOfLifeClassifier

    if not (ARQ_EMB.exists() and ARQ_NOMES.exists()):
        baixar()

    class SoAves(TreeOfLifeClassifier):
        def get_txt_emb(self):
            return torch.from_numpy(np.load(ARQ_EMB))

        def get_txt_names(self):
            return json.loads(ARQ_NOMES.read_text(encoding="utf-8"))["nomes"]

    return SoAves()
