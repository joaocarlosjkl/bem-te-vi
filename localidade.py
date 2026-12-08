"""
Listas de espécies de aves esperadas por localidade (estado e Brasil), a partir
de registros públicos do GBIF (que já inclui eBird, iNaturalist, museus etc.).

Cada lista é baixada uma vez para ./dados e reaproveitada depois.
Uma espécie entra na lista se tiver pelo menos `min_registros` registros.
"""

import csv
import json
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PASTA_DADOS = Path(__file__).parent / "dados"
API = "https://api.gbif.org/v1"
CLASSE_AVES = 212  # chave da classe Aves no GBIF

# Código GADM de cada estado (ordem alfabética do nome, conferido na API do GBIF)
UF_GADM = {
    "AC": 1, "AL": 2, "AP": 3, "AM": 4, "BA": 5, "CE": 6, "DF": 7, "ES": 8, "GO": 9,
    "MA": 10, "MS": 11, "MT": 12, "MG": 13, "PA": 14, "PB": 15, "PR": 16, "PE": 17,
    "PI": 18, "RJ": 19, "RN": 20, "RS": 21, "RO": 22, "RR": 23, "SC": 24, "SP": 25,
    "SE": 26, "TO": 27,
}


URL_MUNICIPIOS = "https://servicodados.ibge.gov.br/api/v1/localidades/municipios?view=nivelado"
# Contorno dos municípios (IBGE). Baixado uma vez; a busca pela coordenada é feita
# aqui no computador, então as coordenadas das fotos não saem daqui.
URL_MALHA = ("https://servicodados.ibge.gov.br/api/v3/malhas/paises/BR?formato=application/vnd.geo%2Bjson"
             "&qualidade=intermediaria&intrarregiao=municipio")


def _norm(s: str) -> str:
    import unicodedata

    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return " ".join(s.lower().replace("_", " ").replace("-", " ").replace("'", " ").split())


def _municipios() -> list[dict]:
    """Lista do IBGE (nome, UF). Baixada uma vez para dados/ibge_municipios.json."""
    global _CACHE_MUNIS
    if _CACHE_MUNIS is not None:
        return _CACHE_MUNIS
    arq = PASTA_DADOS / "ibge_municipios.json"
    lista = json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else []
    if not lista or "id" not in lista[0]:  # versões antigas do arquivo não tinham o código
        PASTA_DADOS.mkdir(exist_ok=True)
        try:
            dados = _get_json(URL_MUNICIPIOS)
        except Exception as e:
            print(f"  Não consegui baixar a lista de municípios do IBGE ({e}).")
            return lista
        lista = [{"id": str(d["municipio-id"]), "nome": d["municipio-nome"], "uf": d["UF-sigla"],
                  "uf_nome": d["UF-nome"]} for d in dados]
        arq.write_text(json.dumps(lista, ensure_ascii=False), encoding="utf-8")
    _CACHE_MUNIS = lista
    return lista


_CACHE_MUNIS = None


def nome_uf(uf: str) -> str:
    """"MG" -> "Minas Gerais"."""
    for m in _municipios():
        if m["uf"] == uf:
            return m["uf_nome"]
    return uf


def _local(m: dict, fonte: str) -> dict:
    return {"uf": m["uf"], "uf_nome": m["uf_nome"], "municipio": m["nome"],
            "rotulo": f"{m['nome']} - {m['uf']}", "fonte": fonte}


def tags_local(local: dict | None) -> list[str]:
    """Tags de local no formato do acervo: Brasil > Estado > Cidade (cada nível uma tag)."""
    if not local or not local.get("uf"):
        return []
    niveis = ["Brasil", local.get("uf_nome") or nome_uf(local["uf"])]
    if local.get("municipio"):
        niveis.append(local["municipio"])
    niveis = [n.replace("/", "-").replace("|", "-").strip() for n in niveis]
    return ["|".join(niveis[:i]) for i in range(1, len(niveis) + 1)]


# ---- Coordenada -> município (contornos do IBGE, busca local) ----

_MALHA = None


def _carregar_malha():
    global _MALHA
    if _MALHA is not None:
        return _MALHA
    arq = PASTA_DADOS / "ibge_malha_municipios.json"
    if not arq.exists():
        PASTA_DADOS.mkdir(exist_ok=True)
        print("Baixando o mapa dos municípios do IBGE (uma vez só, ~12 MB)...")
        try:
            with urllib.request.urlopen(URL_MALHA, timeout=180) as r:
                arq.write_bytes(r.read())
        except Exception as e:
            print(f"  Não consegui baixar o mapa ({e}); seguindo sem GPS.")
            _MALHA = []
            return _MALHA
    por_id = {m["id"]: m for m in _municipios()}
    _MALHA = []
    for f in json.loads(arq.read_text(encoding="utf-8"))["features"]:
        m = por_id.get(str(f["properties"].get("codarea")))
        if not m:
            continue
        g = f["geometry"]
        poligonos = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for aneis in poligonos:
            xs = [p[0] for p in aneis[0]]
            ys = [p[1] for p in aneis[0]]
            _MALHA.append(((min(xs), min(ys), max(xs), max(ys)), aneis, m))
    return _MALHA


def _dentro(x: float, y: float, anel) -> bool:
    dentro = False
    j = len(anel) - 1
    for i in range(len(anel)):
        xi, yi = anel[i][0], anel[i][1]
        xj, yj = anel[j][0], anel[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            dentro = not dentro
        j = i
    return dentro


def local_da_coordenada(lat: float, lon: float) -> dict | None:
    """Município (do Brasil) onde fica a coordenada, ou None (fora do Brasil / sem mapa)."""
    for (x1, y1, x2, y2), aneis, m in _carregar_malha():
        if x1 <= lon <= x2 and y1 <= lat <= y2 and _dentro(lon, lat, aneis[0]) \
                and not any(_dentro(lon, lat, buraco) for buraco in aneis[1:]):
            return _local(m, "gps")
    return None


def resolver_local(texto: str) -> dict | None:
    """Texto digitado -> {"uf", "municipio", "rotulo"}.

    Aceita: sigla ("MG"), nome do estado ("Minas Gerais"), município ("Leandro Ferreira"),
    ou município com estado ("Leandro Ferreira MG", "Leandro Ferreira - MG").
    """
    t = _norm(texto)
    if not t:
        return None
    munis = _municipios()
    if t.upper() in UF_GADM:
        uf = t.upper()
        return {"uf": uf, "uf_nome": nome_uf(uf), "municipio": "", "rotulo": uf, "fonte": "digitado"}
    estados = {_norm(m["uf_nome"]): (m["uf"], m["uf_nome"]) for m in munis}
    if t in estados:
        uf, nome = estados[t]
        return {"uf": uf, "uf_nome": nome, "municipio": "", "rotulo": nome, "fonte": "digitado"}
    # "Cidade MG" / "Cidade - MG"
    uf_dada = None
    partes = t.split()
    if len(partes) > 1 and partes[-1].upper() in UF_GADM:
        uf_dada, t = partes[-1].upper(), " ".join(partes[:-1])
    achados = [m for m in munis if _norm(m["nome"]) == t and (not uf_dada or m["uf"] == uf_dada)]
    if len(achados) == 1:
        return _local(achados[0], "digitado")
    if len(achados) > 1:
        ufs = ", ".join(sorted(m["uf"] for m in achados))
        print(f"  '{texto}' existe em mais de um estado ({ufs}). Digite com a sigla, ex.: {achados[0]['nome']} MG")
    return None


def estados() -> list[dict]:
    """[{uf, nome}] para o seletor de estado da tela."""
    return sorted(({"uf": uf, "nome": nome_uf(uf)} for uf in UF_GADM), key=lambda e: e["nome"])


def cidades(uf: str) -> list[str]:
    """Nomes dos municípios de um estado, em ordem (para o seletor de cidade da tela)."""
    return sorted((m["nome"] for m in _municipios() if m["uf"] == (uf or "").upper()), key=_norm)


def local_do_nome(nomes: list[str]) -> dict | None:
    """Procura um município no nome dos arquivos ou da pasta (ex.: ..._leandro_ferreira_...).

    Só aceita se o nome do município não for ambíguo (existir em um só estado).
    """
    munis = _municipios()
    contagem = {}
    for m in munis:
        contagem[_norm(m["nome"])] = contagem.get(_norm(m["nome"]), 0) + 1
    por_nome = {_norm(m["nome"]): m for m in munis}
    melhor = None
    for nome in nomes:
        alvo = f" {_norm(nome)} "
        for chave, m in por_nome.items():
            if contagem[chave] == 1 and len(chave) >= 5 and f" {chave} " in alvo:
                if not melhor or len(chave) > len(_norm(melhor["nome"])):
                    melhor = m
        if melhor:
            break
    if melhor:
        return _local(melhor, "nome do arquivo")
    return None


def _get_json(url: str):
    import time
    import urllib.error

    for tentativa in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Bem-te-vi"}),
                                        timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429 or tentativa == 5:  # 429 = o GBIF pediu para ir mais devagar
                raise
            time.sleep(2 ** tentativa)


FACET_PAGINA = 1000   # o GBIF manda no máximo 1.000 itens por vez num "facet"...
FACET_FIM = 10000     # ...e só até a posição 10.000


def facet(params: dict, campo: str) -> tuple[dict, bool]:
    """Todas as entradas do facet `campo` de uma busca de registros, de 1.000 em 1.000.
    Devolve ({nome: registros}, completo); completo=False se passou do limite do GBIF."""
    out: dict = {}
    for pos in range(0, FACET_FIM + 1, FACET_PAGINA):
        q = {**params, "limit": 0, "facet": campo, "facetLimit": FACET_PAGINA, "facetOffset": pos}
        dados = _get_json(f"{API}/occurrence/search?{urllib.parse.urlencode(q, doseq=True)}")
        itens = dados["facets"][0]["counts"] if dados.get("facets") else []
        for c in itens:
            out[c["name"]] = out.get(c["name"], 0) + c["count"]
        if len(itens) < FACET_PAGINA:
            return out, True
    return out, False


def _nomes_das_chaves(chaves: list[int]) -> dict[int, str]:
    """speciesKey do GBIF -> nome científico. Guarda cache em dados/gbif_nomes.json."""
    arq = PASTA_DADOS / "gbif_nomes.json"
    cache = {int(k): v for k, v in json.loads(arq.read_text(encoding="utf-8")).items()} if arq.exists() else {}
    faltam = [k for k in chaves if k not in cache]
    if faltam:
        print(f"  buscando o nome de {len(faltam)} espécies no GBIF...")

        def nome(k):
            try:
                return k, _get_json(f"{API}/species/{k}").get("canonicalName", "")
            except Exception:
                return k, ""

        with ThreadPoolExecutor(max_workers=8) as ex:
            for k, n in ex.map(nome, faltam):
                if n:
                    cache[k] = n
        arq.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return {k: cache[k] for k in chaves if k in cache}


def _baixar(filtro: dict, destino: Path):
    contagens, _ = facet({"classKey": CLASSE_AVES, **filtro}, "speciesKey")
    contagens = {int(k): c for k, c in contagens.items()}
    nomes = _nomes_das_chaves(list(contagens))
    with open(destino, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["especie", "registros", LISTA_COMPLETA])
        for k, n in sorted(contagens.items(), key=lambda kv: -kv[1]):
            if k in nomes:
                w.writerow([nomes[k], n])


LISTA_COMPLETA = "completa"  # 3ª coluna do cabeçalho das listas baixadas com todas as páginas


def _cortada(arq: Path) -> bool:
    """Lista antiga que pode ter parado nas 1.000 espécies (o GBIF mudou o limite): sem a marca de
    completa e com perto de 1.000 linhas (as que têm bem menos estão inteiras)."""
    with open(arq, encoding="utf-8") as f:
        if LISTA_COMPLETA in f.readline():
            return False
        return sum(1 for _ in f) >= 900


def carregar_lista(uf: str | None, min_registros: int) -> set[str]:
    """Espécies esperadas no estado `uf` (ex.: "MG") ou, se uf=None, no Brasil."""
    PASTA_DADOS.mkdir(exist_ok=True)
    if uf:
        uf = uf.upper()
        if uf not in UF_GADM:
            raise SystemExit(f"Estado desconhecido: {uf}. Use a sigla, ex.: MG.")
        destino = PASTA_DADOS / f"gbif_aves_{uf}.csv"
        filtro = {"gadmGid": f"BRA.{UF_GADM[uf]}_1"}
    else:
        destino = PASTA_DADOS / "gbif_aves_BR.csv"
        filtro = {"country": "BR"}

    if destino.exists() and _cortada(destino):
        # Lista baixada quando o GBIF passou a mandar só 1.000 espécies por vez: baixa de novo
        # (sem internet, fica a que já existe)
        velha = destino.with_suffix(".cortada")
        destino.replace(velha)
        print(f"Atualizando a lista de aves {'de ' + uf if uf else 'do Brasil'} (estava incompleta)...")
        try:
            _baixar(filtro, destino)
            velha.unlink(missing_ok=True)
        except Exception as e:
            destino.unlink(missing_ok=True)
            velha.replace(destino)
            print(f"  Não consegui baixar ({e}); seguindo com a lista antiga.")
    if not destino.exists():
        print(f"Baixando lista de aves {'de ' + uf if uf else 'do Brasil'} do GBIF (uma vez só)...")
        try:
            _baixar(filtro, destino)
        except Exception as e:
            destino.unlink(missing_ok=True)
            print(f"  Não consegui baixar ({e}); seguindo sem essa lista.")
            return set()

    with open(destino, encoding="utf-8") as f:
        return {l["especie"] for l in csv.DictReader(f, delimiter=";") if int(l["registros"]) >= min_registros}
