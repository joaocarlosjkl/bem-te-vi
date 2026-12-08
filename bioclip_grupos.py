"""
Bem-te-vi: BioCLIP 2 com os outros grupos (mamíferos, répteis, insetos, plantas, fungos...).

Mesmo jeito do bioclip_aves.py: do arquivo de vetores de ~870 mil espécies (TreeOfLife-200M, CC0)
só entram os pedaços de cada grupo escolhido. Cada grupo fica em dados_grupos/<grupo>.npy
(float16, para caber: plantas e insetos têm centenas de milhares de espécies) + <grupo>.json.

Se o arquivo completo já estiver no computador (cache do huggingface), os pedaços são lidos dele;
senão, baixados aos pedaços (Range) do repositório oficial, na mesma revisão fixa do bioclip_aves.
"""

import json
from pathlib import Path

import numpy as np

from bioclip_aves import REVISAO, URL, _pedaco
from grupos import GRUPOS, grupo_do_taxon

PASTA = Path(__file__).parent / "dados_grupos"
CACHE_HF = (Path.home() / ".cache" / "huggingface" / "hub" / "datasets--imageomics--TreeOfLife-200M" / "snapshots"
            / REVISAO / "embeddings")


def _nomes_todos() -> list:
    local = CACHE_HF / "txt_emb_species.json"
    if local.exists():
        return json.loads(local.read_text(encoding="utf-8"))
    import tempfile
    import urllib.request

    with tempfile.TemporaryDirectory() as tmp:
        arq = Path(tmp) / "nomes.json"
        urllib.request.urlretrieve(URL + ".json", arq)
        return json.loads(arq.read_text(encoding="utf-8"))


def _blocos(indices: list[int]) -> list[tuple[int, int]]:
    """[3,4,5,9,10] -> [(3,6),(9,11)]"""
    out = []
    for i in indices:
        if out and out[-1][1] == i:
            out[-1] = (out[-1][0], i + 1)
        else:
            out.append((i, i + 1))
    return out


def preparar(grupo: str, nomes: list | None = None) -> None:
    """Guarda em dados_grupos/ os vetores e os nomes das espécies do grupo."""
    PASTA.mkdir(exist_ok=True)
    nomes = nomes or _nomes_todos()
    idx = [i for i, n in enumerate(nomes) if n[0][-1] and grupo_do_taxon(n[0]) == grupo]
    if not idx:
        raise RuntimeError(f"nenhuma espécie do grupo {grupo}")
    blocos = _blocos(idx)
    local = CACHE_HF / "txt_emb_species.npy"
    if local.exists():
        mm = np.load(local, mmap_mode="r")
        emb = np.concatenate([np.asarray(mm[:, a:b], dtype=np.float16) for a, b in blocos], axis=1)
    else:
        total = len(nomes)
        linhas = 768
        partes = []
        for a, b in blocos:
            dados = b"".join(_pedaco(URL + ".npy", 128 + (r * total + a) * 4, (b - a) * 4) for r in range(linhas))
            partes.append(np.frombuffer(dados, dtype="<f4").reshape(linhas, b - a).astype(np.float16))
        emb = np.concatenate(partes, axis=1)
    np.save(PASTA / f"{grupo}.tmp.npy", emb)
    (PASTA / f"{grupo}.tmp.npy").replace(PASTA / f"{grupo}.npy")
    (PASTA / f"{grupo}.json").write_text(json.dumps({"revisao": REVISAO, "nomes": [nomes[i] for i in idx]},
                                                    ensure_ascii=False), encoding="utf-8")
    print(f"  {GRUPOS[grupo]['nome']}: {len(idx)} espécies.")


def instalados() -> list[str]:
    """Grupos (além das aves) com os dados prontos."""
    return [g for g in GRUPOS if g != "aves" and (PASTA / f"{g}.npy").exists() and (PASTA / f"{g}.json").exists()]


class Classificador:
    """Sugere a espécie entre os grupos escolhidos, com o mesmo modelo BioCLIP das aves.

    Os vetores ficam em float16 e a conta é feita aos pedaços em float32 (plantas e insetos
    juntos passam de 600 mil espécies: em float32 de uma vez seriam ~2 GB de memória)."""

    PEDACO = 50_000

    def __init__(self, clf, grupos: list[str]):
        import torch

        self.torch = torch
        self.clf = clf
        self.grupos, self.mats, self.nomes, self.grupo_de = [], [], [], []
        from bioclip_aves import ARQ_EMB, ARQ_NOMES

        for g in grupos:
            if g == "aves":  # as aves entram só para decidir o grupo (as sugestões delas seguem o caminho de sempre)
                arq_emb, arq_nomes = ARQ_EMB, ARQ_NOMES
            else:
                arq_emb, arq_nomes = PASTA / f"{g}.npy", PASTA / f"{g}.json"
            if not (arq_emb.exists() and arq_nomes.exists()):
                continue
            self.grupos.append(g)
            self.mats.append(torch.from_numpy(np.load(arq_emb).astype(np.float16)))
            n = json.loads(arq_nomes.read_text(encoding="utf-8"))["nomes"]
            self.nomes += n
            self.grupo_de += [g] * len(n)
        self.escala = float(clf.model.logit_scale.detach().exp())

    def __bool__(self):
        return any(g != "aves" for g in self.grupos)

    def vetor(self, img):
        with self.torch.no_grad():
            return self.clf.create_image_features([self.clf.ensure_rgb_image(img)], normalize=True)[0].float()

    def _massas(self, vetor, dica: str | None = None, sem=()):
        """Probabilidades entre todas as espécies e {grupo: (início, fim, massa)}. A massa do grupo é a
        soma das probabilidades das espécies dele; o tipo que o detector viu (`dica`) conta em dobro."""
        torch = self.torch
        with torch.no_grad():
            logits = []
            for m in self.mats:
                for a in range(0, m.shape[1], self.PEDACO):
                    logits.append(self.escala * (vetor @ m[:, a:a + self.PEDACO].float()))
            p = torch.softmax(torch.cat(logits), 0)
        massas, ini = {}, 0
        for g, m in zip(self.grupos, self.mats):
            if g not in sem:
                massas[g] = (ini, ini + m.shape[1], float(p[ini:ini + m.shape[1]].sum()) * (2 if g == dica else 1))
            ini += m.shape[1]
        return p, massas

    def grupo(self, vetor, dica: str | None = None) -> str:
        """O grupo mais provável (entre todos, aves incluídas se pedidas)."""
        _, massas = self._massas(vetor, dica)
        return max(massas, key=lambda x: massas[x][2])

    def sugerir(self, vetor, k: int = 3, dica: str | None = None) -> list[dict]:
        """Top-k do grupo mais provável, fora as aves. Primeiro o GRUPO, depois as espécies dele.
        Sem isso, um cachorro virava o ácaro do cão: uma espécie só com o nome parecido ganhava
        de muitos cães somados."""
        p, massas = self._massas(vetor, dica, sem=("aves",))
        if not massas:
            return []
        g = max(massas, key=lambda x: massas[x][2])
        a, b, _ = massas[g]
        # Certeza do grupo: parte das probabilidades (fora as aves) que ficou nele. Baixa = "Não identificados"
        bruto = {x: float(p[i:j].sum()) for x, (i, j, _) in massas.items()}
        certeza = bruto[g] / (sum(bruto.values()) or 1)
        top = p[a:b].topk(min(k, b - a))
        return [dict(self.item(a + int(i), float(s)), certeza_grupo=round(certeza, 3))
                for s, i in zip(top.values, top.indices)]

    def item(self, j: int, score: float) -> dict:
        t, comum = self.nomes[j]
        reino, filo, classe, ordem, familia, genero, epiteto = (t + [""] * 7)[:7]
        cientifico = f"{genero} {epiteto}".strip()
        from grupos import REINO_IGUAL

        return {"cientifico": cientifico, "nome": cientifico, "nome_en": comum, "nome_pt": False, "score": score,
                "grupo": self.grupo_de[j], "reino": REINO_IGUAL.get(reino, reino), "filo": filo, "classe": classe,
                "ordem": ordem, "familia": familia, "genero": genero}


if __name__ == "__main__":
    import sys

    todos = _nomes_todos()
    for g in (sys.argv[1:] or [g for g in GRUPOS if g != "aves"]):
        preparar(g, todos)
