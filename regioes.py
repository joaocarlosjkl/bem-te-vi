"""
Bem-te-vi: espécies esperadas por região para os OUTROS grupos (as aves seguem em localidade.py).

Mesma ordem das aves: espécies do ESTADO -> do BRASIL -> qualquer uma ("fora do esperado").
  - Plantas e fungos: Flora e Funga do Brasil (Jardim Botânico do Rio de Janeiro, CC BY), que diz em
    que estados cada espécie ocorre (nativa, naturalizada ou cultivada) e traz os nomes populares.
  - Animais: Catálogo Taxonômico da Fauna do Brasil (Jardim Botânico do Rio de Janeiro, CC BY), lista
    feita por especialistas com os estados de cada espécie e os nomes populares. Espécie que o catálogo
    não conhece (nome que ele não tem): registros públicos do GBIF no estado / no Brasil.
  - Nomes em português: animais, só o iNaturalist (nomes_inaturalist.json, vai junto com o programa);
    plantas e fungos, Flora e Funga do Brasil > iNaturalist > Wikidata.
As listas são baixadas uma vez para dados_grupos/listas/ e reaproveitadas depois. Sem internet e
sem a lista guardada, o grupo fica sem lista (procura entre todas as espécies, como antes).
"""

import csv
import io
import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from localidade import API, UF_GADM, facet

PASTA = Path(__file__).parent / "dados_grupos" / "listas"
URL_FLORA = "https://ipt.jbrj.gov.br/jbrj/archive.do?r=lista_especies_flora_brasil"
ARQ_FLORA = PASTA / "flora_funga_brasil.json"
URL_FAUNA = "https://ipt.jbrj.gov.br/jbrj/archive.do?r=catalogo_taxonomico_da_fauna_do_brasil"
ARQ_FAUNA = PASTA / "fauna_brasil.json"
ARQ_INAT = Path(__file__).parent / "nomes_inaturalist.json"
ARQ_INAT_GRUPOS = Path(__file__).parent / "nomes_grupos_inaturalist.json"  # gênero, família, ordem, classe

# Chaves das classes no GBIF (conferidas na API). Répteis: no GBIF cada ordem é uma classe.
CHAVES_GBIF = {
    "mamiferos": [359],
    "repteis": [11592253, 11418114, 11493978],  # Squamata, Testudines, Crocodylia
    "anfibios": [131],
    "peixes": [121, 238, 120],  # Elasmobranchii, Sarcopterygii, Holocephali (+ as ordens: ver _chaves)
    "insetos": [216],
    "aracnideos": [367],
    "invertebrados": [225, 229, 137, 361, 360, 255, 136, 206, 214, 221, 352, 205],
}
DA_FLORA = {"plantas": "Plantae", "fungos": "Fungi"}

_BINOMIO = re.compile(r"^([A-Z][a-z-]+) ([a-z][a-z-]+)\b")
_TRAVA = threading.Lock()
_CACHE: dict = {}


def binomio(nome: str) -> str | None:
    """'Tapirira guianensis Aubl.' -> 'Tapirira guianensis'; gênero, família ou híbrido -> None."""
    m = _BINOMIO.match(nome or "")
    return m.group(0) if m and m.group(2) != "x" else None


def tem_lista(grupo: str) -> bool:
    return grupo in DA_FLORA or grupo in CHAVES_GBIF


# ---------- plantas e fungos: Flora e Funga do Brasil ----------

def _baixar_flora() -> None:
    """Baixa o arquivo da Flora e Funga do Brasil (~20 MB) e guarda só o que usamos:
    {"Plantae"/"Fungi": {binômio: [UFs]}, "nomes": {binômio: nome popular}}. Sinônimos entram também
    (com os estados do nome aceito): o modelo às vezes usa um nome antigo."""
    print("Baixando a lista de plantas e fungos do Brasil (Flora e Funga do Brasil, uma vez só)...")
    req = urllib.request.Request(URL_FLORA, headers={"User-Agent": "Bem-te-vi"})
    with urllib.request.urlopen(req, timeout=300) as r:
        z = zipfile.ZipFile(io.BytesIO(r.read()))

    def linhas(nome):
        with z.open(nome) as f:
            yield from csv.DictReader(io.TextIOWrapper(f, "utf-8", errors="replace"), delimiter="\t",
                                      quoting=csv.QUOTE_NONE)

    ufs: dict[str, set] = {}
    for d in linhas("distribution.txt"):
        loc = d.get("locationID") or ""
        if loc.startswith("BR-"):
            ufs.setdefault(d["id"], set()).add(loc[3:])
    populares: dict[str, str] = {}
    for d in linhas("vernacularname.txt"):
        if (d.get("language") or "").upper().startswith("PORTUG") and d.get("vernacularName"):
            populares.setdefault(d["id"], d["vernacularName"].strip())

    reinos = {"Plantae": {}, "Fungi": {}}
    nomes: dict[str, str] = {}
    aceitos: dict[str, str] = {}  # binômio -> id do nome aceito (para o nome popular)
    for d in linhas("taxon.txt"):
        reino = d.get("kingdom")
        if reino not in reinos or not d.get("specificEpithet"):
            continue
        b = binomio(f"{d.get('genus', '')} {d['specificEpithet']}")
        if not b:
            continue
        sinonimo = d.get("taxonomicStatus") == "SINONIMO" and d.get("acceptedNameUsageID")
        alvo = d["acceptedNameUsageID"] if sinonimo else d["id"]
        estados = ufs.get(alvo, set()) | ufs.get(d["id"], set())
        reinos[reino].setdefault(b, set()).update(estados or {"BR"})
        if not sinonimo and d.get("taxonRank") == "ESPECIE":
            aceitos[b] = d["id"]
        elif b not in aceitos and alvo in populares:
            nomes.setdefault(b, populares[alvo])
    for b, i in aceitos.items():
        if i in populares:
            nomes[b] = populares[i]
    PASTA.mkdir(parents=True, exist_ok=True)
    saida = {r: {b: sorted(u) for b, u in esp.items()} for r, esp in reinos.items()}
    saida["nomes"] = nomes
    tmp = ARQ_FLORA.with_suffix(".tmp")
    tmp.write_text(json.dumps(saida, ensure_ascii=False), encoding="utf-8")
    tmp.replace(ARQ_FLORA)
    print(f"  Plantas: {len(saida['Plantae'])} espécies; fungos: {len(saida['Fungi'])}; "
          f"{len(nomes)} com nome popular.")


def _flora() -> dict:
    if "flora" not in _CACHE:
        if not ARQ_FLORA.exists():
            try:
                _baixar_flora()
            except Exception as e:
                print(f"  Não consegui baixar a lista de plantas e fungos ({e}); seguindo sem ela.")
                return {}
        _CACHE["flora"] = json.loads(ARQ_FLORA.read_text(encoding="utf-8"))
    return _CACHE["flora"]


def nomes_populares_flora() -> dict[str, str]:
    return _flora().get("nomes", {})


# ---------- animais: Catálogo Taxonômico da Fauna do Brasil ----------

def _baixar_fauna() -> None:
    """Baixa o Catálogo Taxonômico da Fauna do Brasil (~19 MB) e guarda só o que usamos:
    {"especies": {binômio: [UFs]}, "nomes": {binômio: nome popular}}. Sinônimos entram com os estados
    do nome aceito (o modelo às vezes usa um nome antigo). Aves ficam de fora (têm lista própria)."""
    print("Baixando a lista de animais do Brasil (Catálogo Taxonômico da Fauna do Brasil, uma vez só)...")
    req = urllib.request.Request(URL_FAUNA, headers={"User-Agent": "Bem-te-vi"})
    with urllib.request.urlopen(req, timeout=300) as r:
        z = zipfile.ZipFile(io.BytesIO(r.read()))
    csv.field_size_limit(10**9)

    def linhas(nome):
        with z.open(nome) as f:
            yield from csv.DictReader(io.TextIOWrapper(f, "utf-8", errors="replace"), delimiter="\t",
                                      quoting=csv.QUOTE_NONE)

    ufs: dict[str, set] = {}
    meios: dict[str, set] = {}
    for d in linhas("distribution.txt"):
        loc = d.get("locationID") or ""
        if loc.startswith("BR-"):
            ufs.setdefault(d["id"], set()).add(loc[3:])
        meios.setdefault(d["id"], set()).add(d.get("establishmentMeans") or "")
    populares: dict[str, str] = {}
    for d in linhas("vernacularname.txt"):
        if (d.get("language") or "").upper().startswith("PORTUG") and (d.get("vernacularName") or "").strip():
            populares.setdefault(d["id"], d["vernacularName"].strip())

    especies: dict[str, set] = {}
    nomes: dict[str, str] = {}
    aceitos: dict[str, str] = {}
    # Introduzida sem nenhum estado = bicho de criação/estimação de fora que o catálogo cita, sem
    # população conhecida (ex.: lagarto-de-vela da Indonésia, agama africana). Não entra como esperada.
    exoticas: set[str] = set()
    for d in linhas("taxon.txt"):
        if d.get("class") == "Aves" or not d.get("specificEpithet") or d.get("infraspecificEpithet"):
            continue
        b = binomio(f"{d.get('genus', '')} {d['specificEpithet']}")
        if not b:
            continue
        sinonimo = d.get("taxonomicStatus") == "synonym" and d.get("acceptedNameUsageID")
        alvo = d["acceptedNameUsageID"] if sinonimo else d["id"]
        especies.setdefault(b, set()).update(ufs.get(alvo, set()) | ufs.get(d["id"], set()) or {"BR"})
        if not (ufs.get(alvo) or ufs.get(d["id"])) and (meios.get(alvo) or meios.get(d["id"])) == {"introduced"}:
            exoticas.add(b)
        if not sinonimo:
            aceitos[b] = d["id"]
        elif b not in aceitos and alvo in populares:
            nomes.setdefault(b, populares[alvo])
    for b, i in aceitos.items():
        if i in populares:
            nomes[b] = populares[i]
    PASTA.mkdir(parents=True, exist_ok=True)
    exoticas = {b for b in exoticas if especies.get(b) == {"BR"}}
    saida = {"especies": {b: sorted(u) for b, u in especies.items()}, "nomes": nomes,
             "exoticas_sem_estado": sorted(exoticas)}
    tmp = ARQ_FAUNA.with_suffix(".tmp")
    tmp.write_text(json.dumps(saida, ensure_ascii=False), encoding="utf-8")
    tmp.replace(ARQ_FAUNA)
    print(f"  {len(especies)} espécies de animais; {len(nomes)} com nome popular; "
          f"{len(exoticas)} de fora sem estado.")


def _fauna(baixar: bool = True) -> dict:
    if "fauna" not in _CACHE:
        if not ARQ_FAUNA.exists():
            if not baixar:
                return {}
            try:
                _baixar_fauna()
            except Exception as e:
                print(f"  Não consegui baixar a lista de animais do Brasil ({e}); seguindo sem ela.")
                return {}
        dados = json.loads(ARQ_FAUNA.read_text(encoding="utf-8"))
        if "exoticas_sem_estado" not in dados and baixar:  # lista de antes de 23/12: baixa de novo uma vez
            try:
                _baixar_fauna()
                dados = json.loads(ARQ_FAUNA.read_text(encoding="utf-8"))
            except Exception as e:
                print(f"  Não consegui atualizar a lista de animais do Brasil ({e}); seguindo com a antiga.")
        _CACHE["fauna"] = dados
    return _CACHE["fauna"]


# ---------- animais: GBIF ----------

_DIVIDIR = ("orderKey", "familyKey", "genusKey")


def _nomes_gbif(params: dict, nivel: int = 0) -> dict[str, int]:
    """Nomes científicos com registros (e quantos). O GBIF manda no máximo ~11 mil nomes por consulta:
    se passar disso, divide por ordem, depois família, depois gênero."""
    cont, completo = facet(params, "scientificName")
    if completo or nivel >= len(_DIVIDIR):
        return cont
    partes, _ = facet(params, _DIVIDIR[nivel])
    total: dict[str, int] = {}
    with ThreadPoolExecutor(max_workers=2) as ex:  # mais que isso o GBIF pede para ir devagar
        for r in ex.map(lambda k: _nomes_gbif({**params, _DIVIDIR[nivel]: k}, nivel + 1), partes):
            for n, c in r.items():
                total[n] = total.get(n, 0) + c
    return total


def _chaves(grupo: str) -> list[int]:
    """Chaves do grupo no GBIF. Peixes de nadadeira raiada (Actinopterygii) não são uma classe no GBIF
    (as ordens ficam direto abaixo de Chordata): entram as ordens deles que o modelo conhece."""
    chaves = list(CHAVES_GBIF[grupo])
    if grupo == "peixes":
        from bioclip_grupos import PASTA as PASTA_GRUPOS
        from localidade import _get_json

        arq = PASTA_GRUPOS / "peixes.json"
        ordens = sorted({t[3] for t, _ in json.loads(arq.read_text(encoding="utf-8"))["nomes"]
                         if len(t) > 3 and t[2] in ("Actinopterygii", "") and t[3]}) if arq.exists() else []
        for o in ordens:
            q = urllib.parse.urlencode({"name": o, "rank": "ORDER", "strict": "true"})
            d = _get_json(f"{API}/species/match?{q}")
            if d.get("matchType") == "EXACT" and d.get("usageKey"):
                chaves.append(d["usageKey"])
    return chaves


def _arq_gbif(grupo: str, uf: str | None) -> Path:
    return PASTA / f"gbif_{grupo}_{uf or 'BR'}.csv"


def _baixar_gbif(grupo: str, uf: str | None) -> None:
    params = {"taxonKey": _chaves(grupo)}
    params.update({"gadmGid": f"BRA.{UF_GADM[uf]}_1"} if uf else {"country": "BR"})
    from grupos import GRUPOS

    print(f"Baixando a lista de {GRUPOS[grupo]['nome'].lower()} {'de ' + uf if uf else 'do Brasil'} "
          "do GBIF (uma vez só; pode demorar alguns minutos)...")
    especies: dict[str, int] = {}
    for n, c in _nomes_gbif(params).items():
        b = binomio(n)
        if b:
            especies[b] = especies.get(b, 0) + c
    PASTA.mkdir(parents=True, exist_ok=True)
    arq = _arq_gbif(grupo, uf)
    tmp = arq.with_suffix(".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["especie", "registros"])
        for b, c in sorted(especies.items(), key=lambda kv: -kv[1]):
            w.writerow([b, c])
    tmp.replace(arq)
    print(f"  {len(especies)} espécies.")


# ---------- uso ----------

MIN_REG_EXOTICA = 10  # registros no estado para um bicho de fora "sem estado" no catálogo contar como esperado


def lista(grupo: str, uf: str | None, baixar: bool = True) -> set[str]:
    """Espécies (binômios) do grupo esperadas no estado `uf` (ex.: "MG") ou, com uf=None, no Brasil.
    Conjunto vazio = sem lista (grupo sem fonte, estado desconhecido, ou sem internet)."""
    if uf and uf.upper() not in UF_GADM:
        return set()
    uf = uf.upper() if uf else None
    chave = (grupo, uf)
    with _TRAVA:
        if chave in _CACHE:
            return _CACHE[chave]
        out: set[str] = set()
        if grupo in DA_FLORA:
            esp = _flora().get(DA_FLORA[grupo], {})
            out = set(esp) if not uf else {b for b, u in esp.items() if uf in u}
        elif grupo in CHAVES_GBIF:
            arq = _arq_gbif(grupo, uf)
            if not arq.exists() and baixar:
                try:
                    _baixar_gbif(grupo, uf)
                except Exception as e:
                    print(f"  Não consegui baixar ({e}); seguindo sem essa lista.")
            gbif: dict[str, int] = {}
            if arq.exists():
                with open(arq, encoding="utf-8") as f:
                    gbif = {l["especie"]: int(l.get("registros") or 0) for l in csv.DictReader(f, delimiter=";")}
            # O Catálogo da Fauna vale mais (lista de especialistas; os registros do GBIF têm erros de
            # identificação). O GBIF fica só para as espécies que o catálogo não conhece.
            fauna = _fauna(baixar)
            esp = fauna.get("especies", {})
            # De fora sem estado no catálogo: só com vários registros NO ESTADO (tigre-d'água em MG sim;
            # leão de zoológico, cobra de estimação com 3 ou 4 registros, não; no Brasil todo, nunca).
            fora = set(fauna.get("exoticas_sem_estado", [])) - set(NOMES_FIXOS)  # domésticos ficam
            no_estado = (set(esp) if not uf else {b for b, u in esp.items() if uf in u}) - fora
            out = no_estado | {b for b, n in gbif.items()
                               if b not in esp or (uf and b in fora and n >= MIN_REG_EXOTICA)}
        _CACHE[chave] = out
        return out


# ---------- nomes populares em português ----------
# Animais: só o iNaturalist. Plantas e fungos: Flora e Funga do Brasil > iNaturalist > Wikidata (CC0).

URL_WIKIDATA = "https://query.wikidata.org/sparql"
COM_WIKIDATA = ("plantas", "fungos")


def _arq_nomes(grupo: str) -> Path:
    return PASTA / f"nomes_{grupo}.json"


def _wikidata(binomios: list[str]) -> dict[str, str]:
    """{binômio: nome em português} pelo Wikidata, 400 de cada vez. Prefere o rótulo em português do
    Brasil, depois o de Portugal, depois o "nome comum"; rótulo igual ao nome científico não conta."""
    import time

    out: dict[str, str] = {}
    for i in range(0, len(binomios), 400):
        valores = " ".join(json.dumps(b) for b in binomios[i:i + 400])
        q = ("SELECT ?n ?c ?l WHERE { VALUES ?n { %s } ?t wdt:P225 ?n . "
             "OPTIONAL { ?t wdt:P1843 ?c FILTER(LANG(?c) IN (\"pt\",\"pt-br\")) } "
             "OPTIONAL { ?t rdfs:label ?l FILTER(LANG(?l) IN (\"pt\",\"pt-br\")) } }") % valores
        dados = urllib.parse.urlencode({"query": q, "format": "json"}).encode()
        for tentativa in range(5):
            try:
                req = urllib.request.Request(URL_WIKIDATA, data=dados, headers={
                    "User-Agent": "Bem-te-vi (https://github.com/joaocarlosjkl/bem-te-vi)",
                    "Accept": "application/sparql-results+json"})
                with urllib.request.urlopen(req, timeout=120) as r:
                    res = json.load(r)["results"]["bindings"]
                break
            except urllib.error.HTTPError as e:
                if e.code not in (429, 500, 502, 503, 504) or tentativa == 4:
                    raise
                time.sleep(5 * 2 ** tentativa)
        notas: dict[str, tuple] = {}
        for b in res:
            n = b["n"]["value"]
            for campo, base in (("l", 0), ("c", 2)):
                v = b.get(campo)
                if not v or v["value"].strip().lower() == n.lower():
                    continue
                nota = base + (0 if v.get("xml:lang") == "pt-br" else 1)
                if n not in notas or nota < notas[n][0]:
                    notas[n] = (nota, v["value"].strip())
        out.update({n: v for n, (_, v) in notas.items()})
        print(f"  nomes em português: {min(i + 400, len(binomios))}/{len(binomios)}", flush=True)
    return out


def _baixar_nomes(grupo: str) -> None:
    if not tem_lista(grupo):
        return
    from bioclip_grupos import PASTA as PASTA_GRUPOS
    from grupos import cientifico

    arq = PASTA_GRUPOS / f"{grupo}.json"
    modelo = {binomio(cientifico(t[5], t[6])) for t, _ in json.loads(arq.read_text(encoding="utf-8"))["nomes"]
              if len(t) > 6} - {None} if arq.exists() else set()
    binomios = modelo & lista(grupo, None)  # só as do modelo com registro no Brasil
    from grupos import GRUPOS

    print(f"Baixando os nomes em português de {GRUPOS[grupo]['nome'].lower()} (Wikidata, uma vez só)...")
    nomes = _wikidata(sorted(binomios))
    PASTA.mkdir(parents=True, exist_ok=True)
    tmp = _arq_nomes(grupo).with_suffix(".tmp")
    tmp.write_text(json.dumps(nomes, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_arq_nomes(grupo))
    print(f"  {len(nomes)} de {len(binomios)} espécies com nome em português.")


# Bichos domésticos: no iNaturalist o nome é o de uma raça ou de outro país (Bos taurus = "Taurino",
# cavalo = "Sorraia", porquinho-da-índia = "Cuy")
NOMES_FIXOS = {
    "Bos taurus": "Boi", "Bos indicus": "Zebu", "Equus caballus": "Cavalo", "Equus asinus": "Jumento",
    "Felis catus": "Gato", "Canis familiaris": "Cachorro", "Canis lupus": "Lobo", "Capra hircus": "Cabra",
    "Ovis aries": "Ovelha", "Sus scrofa": "Porco", "Bubalus bubalis": "Búfalo", "Oryctolagus cuniculus": "Coelho",
    "Cavia porcellus": "Porquinho-da-índia", "Mus musculus": "Camundongo", "Rattus rattus": "Rato-preto",
    "Rattus norvegicus": "Ratazana", "Apis mellifera": "Abelha-europeia",
}


def _nomes() -> dict[str, str]:
    if "nomes" not in _CACHE:
        todos = {}
        for arq in (_arq_nomes(g) for g in COM_WIKIDATA if _arq_nomes(g).exists()):
            # rótulo que é outro nome científico (sinônimo, ex.: "Heraclides thoas") não é nome popular
            todos.update({b: n for b, n in json.loads(arq.read_text(encoding="utf-8")).items()
                          if not _BINOMIO.fullmatch(n.strip())})
        if ARQ_INAT.exists():  # vai junto com o programa
            todos.update(json.loads(ARQ_INAT.read_text(encoding="utf-8")))
        if ARQ_FLORA.exists():  # plantas e fungos: o nome da Flora e Funga do Brasil vale mais
            todos.update(nomes_populares_flora())
        todos.update(NOMES_FIXOS)
        _CACHE["nomes"] = todos
    return _CACHE["nomes"]


def nome_popular(cientifico: str) -> str:
    """Nome em português (1ª letra maiúscula) ou "" se não houver."""
    n = _nomes().get(binomio(cientifico) or "", "")
    return n[:1].upper() + n[1:] if n else ""


def nomes_por_texto(q: str, limite: int = 10) -> list[str]:
    """Binômios cujo nome em português contém `q` (sem acento; os que começam com `q` primeiro)."""
    from taxonomia import sem_acento

    if "busca_pt" not in _CACHE:
        _CACHE["busca_pt"] = [(sem_acento(n), b) for b, n in _nomes().items()]
    q = sem_acento(q.strip())
    if len(q) < 3:
        return []
    # começo do nome ou de uma palavra dele ("quati" acha "quati de cauda anelada", não "aquatica")
    achados = sorted((not n.startswith(q), len(n), b) for n, b in _CACHE["busca_pt"]
                     if n.startswith(q) or " " + q in n)
    return [b for _, _, b in achados[:limite]]


def nome_do_grupo(o: dict) -> str:
    """Nome em português do grupo mais próximo (gênero > família > ordem), em minúsculas,
    para quando a espécie não tem nome próprio: "Hexagenia albivitta" -> "efêmeras"."""
    if "grupos_sup" not in _CACHE:
        _CACHE["grupos_sup"] = json.loads(ARQ_INAT_GRUPOS.read_text(encoding="utf-8")) if ARQ_INAT_GRUPOS.exists() else {}
    sup = _CACHE["grupos_sup"]
    for k in ("genero", "familia", "ordem"):  # classe é larga demais ("insetos", "dicotiledóneas")
        n = (sup.get(k) or {}).get(o.get(k) or "")
        if n and "," not in n:  # listas ("manacás, eucaliptos, camarambaias e afins") confundem mais que ajudam
            return n.lower()
    return ""


def completar_nomes(obj) -> int:
    """Põe o nome em português de hoje nas sugestões e decisões dos outros grupos guardadas antes (no
    lugar, em listas e dicionários). Devolve quantas mudaram."""
    from grupos import COISAS

    if isinstance(obj, list):
        return sum(completar_nomes(v) for v in obj)
    if not isinstance(obj, dict):
        return 0
    n, g = 0, obj.get("grupo")
    if g not in (None, "", "aves", "pessoas") and g not in COISAS and obj.get("cientifico") and not obj.get("nivel"):
        pt = nome_popular(obj["cientifico"])
        # Plantas e fungos sem a lista da Flora neste computador: o nome guardado fica
        if pt or g not in COM_WIKIDATA or ARQ_FLORA.exists():
            novo = {"nome": pt or obj["cientifico"]}
            if "nome_pt" in obj:
                novo["nome_pt"] = bool(pt)
            if not pt:
                novo["nome_grupo"] = nome_do_grupo(obj)
            if any((obj.get(k) or "") != (v or "") for k, v in novo.items()) or (pt and obj.get("nome_grupo")):
                obj.update(novo)
                if pt:
                    obj.pop("nome_grupo", None)
                n = 1
    return n + sum(completar_nomes(v) for v in obj.values() if isinstance(v, (dict, list)))


def preparar(grupo: str, progresso=None) -> None:
    """Ao instalar o módulo: deixa prontas as listas do Brasil e de TODOS os estados (para identificar
    sem internet depois) e os nomes em português. Lista que não baixar agora é baixada quando for usada."""
    if tem_lista(grupo):
        lista(grupo, None)
        _CACHE.pop("nomes", None)
    if grupo in CHAVES_GBIF:
        for i, uf in enumerate(UF_GADM):
            if progresso:
                progresso(i / len(UF_GADM))
            if not _arq_gbif(grupo, uf).exists():
                try:
                    _baixar_gbif(grupo, uf)
                except Exception as e:
                    print(f"  Não consegui baixar a lista de {uf} ({e}); fica para quando for usada.")
    if grupo in COM_WIKIDATA and not _arq_nomes(grupo).exists():
        try:
            _baixar_nomes(grupo)
        except Exception as e:
            print(f"  Não consegui baixar os nomes em português ({e}); ficam só os científicos.")
        _CACHE.pop("nomes", None)
