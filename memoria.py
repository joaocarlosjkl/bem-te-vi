"""
Bem-te-vi: memória das confirmações do usuário.

Cada ave que o usuário confirmou tem um "vetor" (a impressão do recorte no BioCLIP, guardada em
catalogo/pastas/<pasta>/vetores.npy). Numa foto nova, procuramos as fotos confirmadas mais
parecidas; as espécies delas ganham peso na sugestão. Assim o programa melhora com o uso,
principalmente nas espécies parecidas (fim-fim × cais-cais, guaracavas...).

Medido em 29/11 (157 aves): 1ª sugestão 81,5% -> 86% (outras sequências) / 83% (outras pastas),
com PESO = 0,3 e SEMELHANCA_MIN = 0,8. Peso maior piorou.
"""

import json
from collections import defaultdict
from pathlib import Path

import numpy as np

import catalogo

PESO = 0.3            # quanto a memória pesa na nota final (o modelo pesa 1 - PESO)
SEMELHANCA_MIN = 0.8  # só conta foto confirmada bem parecida (0 a 1)
VIZINHOS = 5          # quantas fotos parecidas olhar


class Memoria:
    def __init__(self, exclui_pasta: str | None = None):
        """`exclui_pasta`: deixa de fora as confirmações desta pasta (para o teste de acerto ser honesto)."""
        vets, self.especies, self.caminhos = [], [], []
        ex = catalogo.normalizar(exclui_pasta).lower() if exclui_pasta else None
        for area in (catalogo.PASTA_CATALOGO / "pastas").glob("*"):
            try:
                res = json.loads((area / "resultados.json").read_text(encoding="utf-8"))
                dec = json.loads((area / "confirmacoes.json").read_text(encoding="utf-8"))
                V = np.load(area / "vetores.npy")
            except Exception:
                continue
            if len(V) != len(res.get("fotos", [])) or (ex and catalogo.normalizar(res.get("pasta", "")).lower() == ex):
                continue
            for i, f in enumerate(res["fotos"]):
                d = dec.get(f["caminho"])
                n = float(np.linalg.norm(V[i]))
                if d and d.get("status") == "confirmada" and n > 0:
                    vets.append(V[i] / n)
                    self.especies.append(d)
                    self.caminhos.append(f["caminho"].lower())
            # Aves extras (2ª, 3ª... da foto) confirmadas: vetor em vetores_extras.json (identificações novas)
            try:
                ext = json.loads((area / "aves_extras.json").read_text(encoding="utf-8"))
                vx = json.loads((area / "vetores_extras.json").read_text(encoding="utf-8"))
            except Exception:
                continue
            for c, decs in ext.items():
                for k, d in (decs or {}).items():
                    v = (vx.get(c) or {}).get(k)
                    if not v or not isinstance(d, dict) or d.get("status") != "confirmada" or not d.get("cientifico"):
                        continue
                    v = np.asarray(v, dtype="float32")
                    n = float(np.linalg.norm(v))
                    if n > 0 and v.shape == V.shape[1:]:
                        vets.append(v / n)
                        self.especies.append(d)
                        self.caminhos.append(c.lower())
        if self.especies:  # decisões antigas, com nomes de antes da lista do CBRO
            from taxonomia import Taxonomia

            self.especies = [dict(d) for d in self.especies]
            Taxonomia().atualizar_nomes(self.especies)
        self.X = np.stack(vets).astype("float32") if vets else None

    def __len__(self):
        return 0 if self.X is None else len(self.X)

    def votos(self, vetores: list, ignorar: str | None = None) -> dict:
        """{cientifico: (peso 0 a 1, decisão de exemplo)} das fotos confirmadas parecidas com estes vetores
        (um vetor = uma foto; vários = uma sequência). `ignorar`: caminho da própria foto."""
        if self.X is None or not vetores:
            return {}
        soma, exemplo = defaultdict(float), {}
        for v in vetores:
            v = np.asarray(v, dtype="float32")
            n = float(np.linalg.norm(v))
            if n == 0:
                continue
            sims = self.X @ (v / n)
            for j in np.argsort(-sims)[: VIZINHOS + 1]:
                if sims[j] < SEMELHANCA_MIN:
                    break
                if ignorar and self.caminhos[j] == ignorar.lower():
                    continue
                c = self.especies[j]["cientifico"]
                soma[c] += float(sims[j])
                exemplo.setdefault(c, self.especies[j])
        tot = sum(soma.values())
        return {c: (s / tot, exemplo[c]) for c, s in soma.items()} if tot else {}


def misturar(sugestoes: list[dict], votos: dict, top: int) -> list[dict]:
    """Nota final = (1 - PESO) * modelo + PESO * memória. Espécies só da memória entram com nota do modelo 0.
    Marca em cada sugestão quanto veio da memória ("memoria")."""
    if not votos:
        return sugestoes[:top]
    por = {s["cientifico"]: dict(s) for s in sugestoes}
    for c, (peso, d) in votos.items():
        if c not in por:
            por[c] = {"cientifico": c, "nome": d.get("nome", c), "nome_en": "", "ordem": d.get("ordem", ""),
                      "familia": d.get("familia", ""), "score": 0.0, "nome_pt": True, "cientifico_modelo": c}
    for c, s in por.items():
        mem = votos.get(c, (0.0, None))[0]
        s["score_modelo"] = s.get("score", 0.0)
        s["score"] = (1 - PESO) * s["score_modelo"] + PESO * mem
        if mem:
            s["memoria"] = round(mem, 3)
    return sorted(por.values(), key=lambda s: -s["score"])[:top]
