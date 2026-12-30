"""
Bem-te-vi: BioCLIP 2 com os outros grupos (mamíferos, répteis, insetos, plantas, fungos...).

Mesmo jeito do bioclip_aves.py: do arquivo de vetores de ~870 mil espécies (TreeOfLife-200M, CC0)
só entram os pedaços de cada grupo escolhido. Cada grupo fica em dados_grupos/<grupo>.npy
(float16, para caber: plantas e insetos têm centenas de milhares de espécies) + <grupo>.json.

Se o arquivo completo já estiver no computador (cache do huggingface), os pedaços são lidos dele;
senão, baixados aos pedaços (Range) do repositório oficial, na mesma revisão fixa do bioclip_aves.
"""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import numpy as np

from bioclip_aves import REVISAO, URL, _pedaco
from grupos import GRUPOS, grupo_do_taxon
from regioes import nome_popular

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


def preparar(grupo: str, nomes: list | None = None, progresso=None) -> None:
    """Guarda em dados_grupos/ os vetores e os nomes das espécies do grupo.
    progresso(fração 0–1), se dado, é chamado durante o download."""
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
        n_total, n_feito = len(blocos) * linhas, 0
        with ThreadPoolExecutor(max_workers=8) as ex:  # vários pedaços ao mesmo tempo (um por vez levava minutos)
            for a, b in blocos:
                pedacos = []
                for p in ex.map(lambda r: _pedaco(URL + ".npy", 128 + (r * total + a) * 4, (b - a) * 4), range(linhas)):
                    pedacos.append(p)
                    n_feito += 1
                    if progresso and n_feito % 16 == 0:
                        progresso(n_feito / n_total)
                dados = b"".join(pedacos)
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


_INDICE = None
_TRAVA_INDICE = __import__("threading").Lock()
NL = chr(10)  # fim de linha (o índice da busca é um texto só, uma espécie por linha)


def _indice():
    """Nomes de todos os grupos instalados (fora as aves), para a busca "Outra espécie". Montado na 1ª busca.
    Um texto só, uma linha por espécie ("Gênero epíteto|grupo|reino|classe|ordem|família|comum"), e os
    níveis (gênero, família, ordem) num dicionário: ocupa bem menos memória que uma lista de listas."""
    global _INDICE
    with _TRAVA_INDICE:  # montado em segundo plano ao abrir; a busca que chegar antes espera
        if _INDICE is None:
            _INDICE = _montar_indice()
    return _INDICE


def _montar_indice():
    if True:
        from grupos import REINO_IGUAL

        linhas, niveis = [], {}
        limpa = lambda x: (x or "").replace("|", " ").replace(NL, " ")
        for g in instalados():
            for t, comum in json.loads((PASTA / f"{g}.json").read_text(encoding="utf-8"))["nomes"]:
                r, _, c, o, f, ge, ep = map(limpa, (t + [""] * 7)[:7])
                l = "|".join((f"{ge} {ep}".strip(), g, REINO_IGUAL.get(r, r), c, o, f, limpa(comum)))
                linhas.append(l)
                for nivel, v in (("genero", ge), ("familia", f), ("ordem", o)):
                    if v and v.lower() not in niveis:
                        niveis[v.lower()] = (nivel, l)
        return NL + NL.join(linhas) + NL, niveis


_NOMES_GRUPOS = None


def _nomes_grupos() -> list:
    """[((nível, científico), nome em português)] dos gêneros, famílias e ordens (iNaturalist, no programa)."""
    global _NOMES_GRUPOS
    if _NOMES_GRUPOS is None:
        arq = Path(__file__).parent / "nomes_grupos_inaturalist.json"
        d = json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else {}
        _NOMES_GRUPOS = [((nivel, sci), pt) for nivel in ("genero", "familia", "ordem")
                         for sci, pt in (d.get(nivel) or {}).items() if "," not in pt]
    return _NOMES_GRUPOS


def buscar(q: str, limite: int = 10) -> list[dict]:
    """Espécies (pelo começo do nome científico) e níveis (gênero, família, ordem) dos outros grupos."""
    import re

    q = " ".join((q or "").split())
    if len(q) < 3:
        return []
    texto, niveis = _indice()
    out = []

    def item(l, nivel=None):
        nome, g, r, c, o, f, comum = l.split("|")
        ge = nome.split(" ")[0]
        pt = nome_popular(nome)
        d = {"cientifico": nome, "nome": pt or nome, "nome_en": comum, "nome_pt": bool(pt),
             "grupo": g, "reino": r, "classe": c, "ordem": o, "familia": f, "genero": ge}
        if nivel:
            corta = {"genero": (), "familia": ("genero",), "ordem": ("genero", "familia")}[nivel]
            v = {"genero": ge, "familia": f, "ordem": o}[nivel]
            d.update({k: "" for k in corta}, cientifico=v, nome=v, nome_en="", nome_pt=False, nivel=nivel)
        return d

    from regioes import nomes_por_texto

    # 1º o nome em português ("capivara", "quati"), depois os níveis e as espécies pelo nome científico
    for b in nomes_por_texto(q, limite // 2):
        m = re.search(NL + "(" + re.escape(b) + "[|][^" + NL + "]*)", texto)
        if m:
            out.append(item(m.group(1)))
    # nome em português do grupo ("efêmeras", "acácias", "guepardos"): gênero, família ou ordem
    from taxonomia import sem_acento

    qs = sem_acento(q).lower()
    for (nivel, sci), pt in _nomes_grupos():
        if len(out) >= limite // 2:
            break
        if any(p.startswith(qs) for p in sem_acento(pt).lower().replace("-", " ").split()) and sci.lower() in niveis \
                and niveis[sci.lower()][0] == nivel:
            d = item(niveis[sci.lower()][1], nivel)
            out.append(dict(d, nome=pt[:1].upper() + pt[1:], nome_pt=True))
    ja = {d["cientifico"] for d in out}
    ql = q.lower()
    n_niveis = 0
    for k, (nivel, l) in niveis.items():  # níveis (poucos), pelo começo do nome
        if k.startswith(ql):
            out.append(item(l, nivel))
            n_niveis += 1
            if n_niveis >= limite // 2 or len(out) >= limite:
                break
    for m in re.finditer(NL + "(" + re.escape(q) + "[^" + NL + "]*)", texto, re.I):
        if len(out) >= limite:
            break
        d = item(m.group(1))
        if d["cientifico"] not in ja:
            out.append(d)
    return out


_VETORES: dict = {}  # (arquivo, data) -> (vetores float16, nomes), carregados uma vez por processo


# Grupos em que a lista do Brasil não serve de reserva para a do estado: a do Brasil dos peixes é quase toda
# de peixes do mar (tubarão sugerido para rio do interior). Com o estado escolhido, fica a lista dele.
SO_DO_ESTADO = {"peixes"}
# Mamíferos do mar (focas, baleias, golfinhos do mar, peixe-boi marinho): fora das sugestões nos estados sem
# litoral (foca e orca apareciam em Minas). Boto e tucuxi (rios) continuam.
SEM_LITORAL = {"AC", "AM", "RO", "RR", "TO", "MT", "MS", "GO", "DF", "MG"}
FAMILIAS_DO_MAR = {"Phocidae", "Otariidae", "Odobenidae", "Balaenidae", "Balaenopteridae", "Eschrichtiidae",
                   "Neobalaenidae", "Delphinidae", "Phocoenidae", "Physeteridae", "Kogiidae", "Ziphiidae",
                   "Monodontidae", "Dugongidae"}
DO_RIO = {"Sotalia fluviatilis"}


class Juiz:
    """Confere se a marcação é mesmo de um dos grupos PEDIDOS, comparando com TODOS os grupos instalados.

    Sem isso, com só aves e répteis pedidos, a borboleta (que o detector de aves acha) era obrigada a
    escolher entre ave e réptil e virava "pica-pau-rei". Os grupos não pedidos entram por AMOSTRA
    (no máximo AMOSTRA espécies cada, com o peso de quantas representam): bem mais leve, e para
    decidir o GRUPO a amostra basta. Só tira a marcação quando um grupo não pedido leva a MAIOR parte
    (FORA_MIN) das chances: na dúvida (ave no meio das folhas, por exemplo), a marcação fica."""

    AMOSTRA = 20_000
    FORA_MIN = 0.6

    def __init__(self, clf, pedidos: list[str]):
        import torch

        from bioclip_aves import ARQ_EMB, ARQ_NOMES

        self.torch = torch
        self.escala = float(clf.model.logit_scale.detach().exp())
        self.clf = clf
        self.pedidos = set(pedidos)
        self.grupos, self.mats, self.pesos = [], [], []
        disponiveis = ["aves"] + instalados()
        for g in disponiveis:
            arq = ARQ_EMB if g == "aves" else PASTA / f"{g}.npy"
            if not arq.exists():
                continue
            chave = ("juiz", str(arq), arq.stat().st_mtime, g in self.pedidos)
            if chave not in _VETORES:
                mm = np.load(arq, mmap_mode="r")
                n = mm.shape[1]
                passo = 1 if g in self.pedidos else max(1, -(-n // self.AMOSTRA))
                _VETORES[chave] = (torch.from_numpy(np.asarray(mm[:, ::passo], dtype=np.float16)), float(passo))
            mat, peso = _VETORES[chave]
            self.grupos.append(g)
            self.mats.append(mat)
            self.pesos.append(peso)
        self.ativo = any(g not in self.pedidos for g in self.grupos) and any(g in self.pedidos for g in self.grupos)

    def __bool__(self):
        return self.ativo

    def vetor(self, img):
        with self.torch.no_grad():
            return self.clf.create_image_features([self.clf.ensure_rgb_image(img)], normalize=True)[0].float()

    def massas(self, vetor) -> dict:
        """{grupo: parte das chances (0–1)} entre todos os grupos instalados."""
        torch = self.torch
        with torch.no_grad():
            # log da soma das chances de cada grupo (amostra × peso), sem estourar o exp
            lse = [torch.logsumexp(self.escala * (vetor @ m.float()), 0) + float(np.log(w))
                   for m, w in zip(self.mats, self.pesos)]
            p = torch.softmax(torch.stack(lse), 0)
        return {g: float(x) for g, x in zip(self.grupos, p)}

    def fora(self, vetor) -> str | None:
        """O grupo NÃO pedido que levou a maior parte das chances (marcação a tirar), ou None."""
        if not self.ativo or vetor is None:
            return None
        ms = self.massas(vetor)
        g = max(ms, key=ms.get)
        return g if g not in self.pedidos and ms[g] >= self.FORA_MIN else None


class Classificador:
    """Sugere a espécie entre os grupos escolhidos, com o mesmo modelo BioCLIP das aves.

    Os vetores ficam em float16 e a conta é feita aos pedaços em float32 (plantas e insetos
    juntos passam de 600 mil espécies: em float32 de uma vez seriam ~2 GB de memória)."""

    PEDACO = 50_000

    def __init__(self, clf, grupos: list[str], uf: str | None = None, limiar: float = 0.05,
                 conf_fora: float = 0.80):
        """`uf`: estado das fotos (listas do estado -> Brasil -> todas, como nas aves; ver regioes.py).
        `limiar`: a lista vale se as espécies dela somarem pelo menos isso das chances do grupo."""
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
            chave = (str(arq_emb), arq_emb.stat().st_mtime)  # guardado: o processo residente reaproveita
            if chave not in _VETORES:
                _VETORES[chave] = (torch.from_numpy(np.load(arq_emb).astype(np.float16)),
                                   json.loads(arq_nomes.read_text(encoding="utf-8"))["nomes"])
            mat, n = _VETORES[chave]
            self.mats.append(mat)
            self.nomes += n
            self.grupo_de += [g] * len(n)
        self.escala = float(clf.model.logit_scale.detach().exp())
        self._p = []  # últimos vetores e as chances deles (a mesma marcação passa aqui várias vezes)
        self.limiar, self.conf_fora = limiar, conf_fora
        self.ultimo = {"lista": None, "alerta_fora": None}  # da última sugestão (lista usada, aviso)
        self.listas = {}  # grupo -> [(rótulo, posições na lista geral)]
        import regioes

        ini = 0
        for g, m in zip(self.grupos, self.mats):
            n = m.shape[1]
            if g != "aves" and regioes.tem_lista(g):
                from grupos import cientifico as _cient
                binomios = [_cient(t[5], t[6]) if len(t) > 6 else "" for t, _ in self.nomes[ini:ini + n]]
                for rotulo, u in ([(uf.upper(), uf)] if uf else []) + [("Brasil", None)]:
                    conj = regioes.lista(g, u)
                    pos = [ini + i for i, b in enumerate(binomios) if b in conj]
                    if pos:
                        self.listas.setdefault(g, []).append((rotulo, torch.tensor(pos)))
                        print(f"  Lista de {GRUPOS[g]['nome'].lower()} pronta: {rotulo} ({len(pos)} espécies)")
            ini += n
        # estado sem litoral: mamíferos do mar não entram
        self.do_mar = None
        if uf and uf.upper() in SEM_LITORAL:
            from grupos import cientifico as _cient
            pos = [i for i, (tx, _) in enumerate(self.nomes) if self.grupo_de[i] == "mamiferos" and len(tx) > 6
                   and tx[4] in FAMILIAS_DO_MAR and _cient(tx[5], tx[6]) not in DO_RIO]
            self.do_mar = torch.tensor(pos) if pos else None

    def __bool__(self):
        return any(g != "aves" for g in self.grupos)

    def vetor(self, img):
        with self.torch.no_grad():
            return self.clf.create_image_features([self.clf.ensure_rgb_image(img)], normalize=True)[0].float()

    def _massas(self, vetor, dica: str | None = None, sem=()):
        """Probabilidades entre todas as espécies e {grupo: (início, fim, massa)}. A massa do grupo é a
        soma das probabilidades das espécies dele; o tipo que o detector viu (`dica`) conta em dobro."""
        torch = self.torch
        if isinstance(vetor, (list, tuple)):  # várias fotos (sequência): média das probabilidades de cada uma
            p = sum(self._massas(v)[0] for v in vetor) / len(vetor)
        elif any(v is vetor for v, _ in self._p):  # a mesma marcação passa aqui várias vezes (grupo, certeza, espécie)
            p = next(q for v, q in self._p if v is vetor)
        else:
            with torch.no_grad():
                logits = []
                for m in self.mats:
                    for a in range(0, m.shape[1], self.PEDACO):
                        logits.append(self.escala * (vetor @ m[:, a:a + self.PEDACO].float()))
                p = torch.softmax(torch.cat(logits), 0)
            self._p = (self._p + [(vetor, p)])[-8:]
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

    def grupo_sem_aves(self, vetor, dica: str | None = None) -> str | None:
        """O grupo mais provável, fora as aves (o mesmo que o `sugerir` escolhe)."""
        _, massas = self._massas(vetor, dica, sem=("aves",))
        return max(massas, key=lambda x: massas[x][2]) if massas else None

    def certeza_grupo(self, vetor, dica=None) -> float:
        """Parte das probabilidades (fora as aves) que ficou no grupo mais provável."""
        _, massas = self._massas(vetor, dica, sem=("aves",))
        tot = sum(m for _, _, m in massas.values()) or 1
        return max((m for _, _, m in massas.values()), default=0) / tot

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
        q, self.ultimo = self._na_lista(p, g, a, b)
        top = q[a:b].topk(min(k, b - a))
        out = [dict(self.item(a + int(i), float(s)), certeza_grupo=round(certeza, 3))
               for s, i in zip(top.values, top.indices)]
        parcial = self.parcial(q, a, b, float(top.values[0]) if len(top.values) else 0.0)
        if parcial:
            out.append(dict(parcial, certeza_grupo=round(certeza, 3)))
        return out

    def _na_lista(self, p, g: str, a: int, b: int):
        """Como nas aves: a lista do estado vale se as espécies dela somarem pelo menos `limiar` das chances
        do grupo; senão a do Brasil; senão todas ("fora do esperado"). Dentro da lista as chances são
        reescaladas para somar o mesmo que o grupo inteiro. Espécie de fora da lista com chance muito alta:
        aviso (raridade?)."""
        if g == "mamiferos" and self.do_mar is not None:
            p = p.clone()
            p[self.do_mar] = 0
        listas = self.listas.get(g)
        if not listas:
            return p, {"lista": None, "alerta_fora": None}
        tot = float(p[a:b].sum()) or 1e-12
        rotulo, pos = "fora do esperado", None
        for r, idx in listas:
            if float(p[idx].sum()) >= self.limiar * tot or (g in SO_DO_ESTADO and r != "Brasil"):
                rotulo, pos = r, idx
                break
        if pos is None:
            return p, {"lista": rotulo, "alerta_fora": None}
        q = self.torch.zeros_like(p)
        q[pos] = p[pos] * (tot / float(p[pos].sum()))
        alerta = None
        j = a + int(p[a:b].argmax())
        if float(q[j]) == 0 and float(p[j]) / tot >= self.conf_fora:
            alerta = self.item(j, float(p[j]))
        return q, {"lista": rotulo, "alerta_fora": alerta}

    # IDENTIFICAÇÃO PARCIAL: sem certeza da espécie, o nível mais fundo (gênero > família > ordem) em que a soma
    # das probabilidades das espécies dele passa de PARCIAL_MIN vira uma opção a mais ("Gênero Nymphaea 73%").
    PARCIAL_MIN = 0.60
    NIVEIS = (("genero", 5), ("familia", 4), ("ordem", 3))  # posição na classificação do modelo

    def _codigos(self, pos: int):
        if not hasattr(self, "_cod"):
            self._cod = {}
        if pos not in self._cod:
            ids, cod = {}, []
            for t, _ in self.nomes:
                cod.append(ids.setdefault((t + [""] * 7)[pos], len(ids)))
            self._cod[pos] = (self.torch.tensor(cod), list(ids))
        return self._cod[pos]

    def parcial(self, p, a: int, b: int, melhor: float) -> dict | None:
        if melhor >= self.PARCIAL_MIN:
            return None  # a espécie já é bem provável
        for nivel, pos in self.NIVEIS:
            cod, nomes = self._codigos(pos)
            soma = self.torch.zeros(len(nomes)).index_add_(0, cod[a:b], p[a:b].float())
            j = int(soma.argmax())
            massa = float(soma[j]) / max(float(p[a:b].sum()), 1e-9)
            if massa >= self.PARCIAL_MIN and nomes[j]:
                # um exemplo do nível dá a classificação de cima
                k = a + int((cod[a:b] == j).nonzero()[0])
                base = self.item(k, massa)
                corta = {"genero": (), "familia": ("genero",), "ordem": ("genero", "familia")}[nivel]
                base.update({c: "" for c in corta}, cientifico=nomes[j], nome=nomes[j], nome_en="", nivel=nivel)
                import regioes

                base["nome_grupo"] = regioes.nome_do_grupo(base)
                return base
        return None

    def item(self, j: int, score: float) -> dict:
        t, comum = self.nomes[j]
        reino, filo, classe, ordem, familia, genero, epiteto = (t + [""] * 7)[:7]
        from grupos import REINO_IGUAL, cientifico as _cientifico

        cientifico = _cientifico(genero, epiteto)

        pt = nome_popular(cientifico)
        out = {"cientifico": cientifico, "nome": pt or cientifico, "nome_en": comum, "nome_pt": bool(pt), "score": score,
               "grupo": self.grupo_de[j], "reino": REINO_IGUAL.get(reino, reino), "filo": filo, "classe": classe,
               "ordem": ordem, "familia": familia, "genero": genero}
        if not pt:  # sem nome próprio: o do grupo mais próximo ("efêmeras"), só para mostrar
            import regioes

            out["nome_grupo"] = regioes.nome_do_grupo(out)
        return out


if __name__ == "__main__":
    import sys

    todos = _nomes_todos()
    for g in (sys.argv[1:] or [g for g in GRUPOS if g != "aves" and not GRUPOS[g].get("pessoa") and not GRUPOS[g].get("coisa")]):
        preparar(g, todos)
