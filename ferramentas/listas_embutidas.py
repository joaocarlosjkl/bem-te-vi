r"""
Listas que vão DENTRO do instalador (para a instalação não precisar baixá-las):
municípios e mapa do IBGE, listas de espécies do GBIF (aves e outros grupos; Brasil e cada estado),
Flora e Funga do Brasil, Catálogo Taxonômico da Fauna do Brasil e nomes do Wikidata.
O eBird NÃO entra (os termos dele não permitem redistribuir): continua sendo baixado na instalação.

Ficam em listas_embutidas\ (fora do Git), com versoes.json (de quando e de que versão é cada fonte).
O montar.ps1 copia para o instalador e roda "conferir" antes, para avisar se há versão nova.

  python ferramentas/listas_embutidas.py conferir          avisa o que está desatualizado (não baixa nada)
  python ferramentas/listas_embutidas.py atualizar [fonte] baixa de novo (todas, ou: ibge gbif flora fauna nomes)
  python ferramentas/listas_embutidas.py copiar <pasta>    copia para <pasta>\dados e <pasta>\dados_grupos\listas
"""

import json
import shutil
import sys
import time
import urllib.request
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

DESTINO = RAIZ / "listas_embutidas"
ARQ_VERSOES = DESTINO / "versoes.json"
DADOS = DESTINO / "dados"                       # vai para <programa>\dados
LISTAS = DESTINO / "dados_grupos" / "listas"    # vai para <programa>\dados_grupos\listas

IPT = {  # fontes do Jardim Botânico do Rio (IPT): versão no packageId do eml
    "flora": "lista_especies_flora_brasil",
    "fauna": "catalogo_taxonomico_da_fauna_do_brasil",
}
DIAS_MAX = {"gbif": 180, "ibge": 365, "nomes": 365}  # sem número de versão: avisa pela idade
FONTES = ["ibge", "gbif", "flora", "fauna", "nomes"]


def _ler_versoes() -> dict:
    return json.loads(ARQ_VERSOES.read_text(encoding="utf-8")) if ARQ_VERSOES.exists() else {}


def _gravar_versao(fonte: str, **extra) -> None:
    v = _ler_versoes()
    v[fonte] = {"baixado_em": datetime.now().strftime("%Y-%m-%d"), **extra}
    DESTINO.mkdir(exist_ok=True)
    ARQ_VERSOES.write_text(json.dumps(v, ensure_ascii=False, indent=1), encoding="utf-8")


def versao_ipt(fonte: str) -> str:
    """Versão publicada agora (ex.: 'v393.434'), lida do eml do IPT."""
    url = f"https://ipt.jbrj.gov.br/jbrj/eml.do?r={IPT[fonte]}"
    req = urllib.request.Request(url, headers={"User-Agent": "Bem-te-vi"})
    with urllib.request.urlopen(req, timeout=60) as r:
        texto = r.read(20000).decode("utf-8", "replace")
    i = texto.find('packageId="')
    if i < 0:
        raise RuntimeError("versão não encontrada")
    return texto[i + 11:texto.find('"', i + 11)].split("/")[-1]


def _apontar() -> None:
    """Faz os módulos do programa gravarem em listas_embutidas\\ em vez de dados\\."""
    import localidade
    import regioes

    DADOS.mkdir(parents=True, exist_ok=True)
    LISTAS.mkdir(parents=True, exist_ok=True)
    localidade.PASTA_DADOS = DADOS
    regioes.PASTA = LISTAS
    regioes.ARQ_FLORA = LISTAS / "flora_funga_brasil.json"
    regioes.ARQ_FAUNA = LISTAS / "fauna_brasil.json"


def _apagar(arqs) -> None:
    for a in arqs:
        a.unlink(missing_ok=True)


def atualizar(fonte: str) -> None:
    _apontar()
    import localidade
    import regioes

    print(f"== {fonte}")
    if fonte == "ibge":
        _apagar([DADOS / "ibge_municipios.json", DADOS / "ibge_malha_municipios.json"])
        localidade._CACHE_MUNIS = None
        localidade._MALHA = None
        localidade._municipios()
        if not localidade._carregar_malha():
            raise RuntimeError("não consegui baixar o mapa do IBGE")
        _gravar_versao("ibge")
    elif fonte == "gbif":
        _apagar(DADOS.glob("gbif_aves_*.csv"))
        for uf in [None, *localidade.UF_GADM]:
            if not localidade.carregar_lista(uf, 5):
                raise RuntimeError(f"lista de aves de {uf or 'Brasil'} vazia")
        for g in regioes.CHAVES_GBIF:
            _apagar(LISTAS.glob(f"gbif_{g}_*.csv"))
            for uf in [None, *regioes.UF_GADM]:
                regioes._baixar_gbif(g, uf)
                time.sleep(0.5)  # o GBIF pede para ir devagar
        _gravar_versao("gbif")
    elif fonte in IPT:
        v = versao_ipt(fonte)
        arq = regioes.ARQ_FLORA if fonte == "flora" else regioes.ARQ_FAUNA
        arq.unlink(missing_ok=True)
        (regioes._baixar_flora if fonte == "flora" else regioes._baixar_fauna)()
        _gravar_versao(fonte, versao=v)
    elif fonte == "nomes":
        for g in [g for g in regioes.CHAVES_GBIF] + list(regioes.DA_FLORA):
            regioes._arq_nomes(g).unlink(missing_ok=True)
            regioes._baixar_nomes(g)
        _gravar_versao("nomes")
    else:
        raise SystemExit(f"fonte desconhecida: {fonte}")


def conferir() -> list[str]:
    """Avisos (texto) do que está faltando ou desatualizado. Sem internet: avisa e segue."""
    avisos = []
    v = _ler_versoes()
    hoje = datetime.now()
    for f in FONTES:
        if f not in v:
            avisos.append(f"{f}: ainda não está em listas_embutidas (rode: atualizar {f})")
            continue
        if f in IPT:
            try:
                atual = versao_ipt(f)
                if atual != v[f].get("versao"):
                    avisos.append(f"{f}: versão nova publicada ({v[f].get('versao') or '?'} -> {atual})")
            except Exception as e:  # noqa: BLE001
                avisos.append(f"{f}: não consegui conferir a versão ({e})")
        else:
            dias = (hoje - datetime.strptime(v[f]["baixado_em"], "%Y-%m-%d")).days
            if dias > DIAS_MAX[f]:
                avisos.append(f"{f}: baixada há {dias} dias (mais de {DIAS_MAX[f]})")
    return avisos


def copiar(pasta: Path) -> None:
    if not ARQ_VERSOES.exists():
        raise SystemExit("listas_embutidas\\ não existe: rode 'atualizar' antes")
    for origem, destino in ((DADOS, pasta / "dados"), (LISTAS, pasta / "dados_grupos" / "listas")):
        destino.mkdir(parents=True, exist_ok=True)
        for a in origem.iterdir():
            if a.is_file() and a.suffix in (".csv", ".json"):
                shutil.copy2(a, destino / a.name)
    shutil.copy2(ARQ_VERSOES, pasta / "dados" / "listas_versoes.json")


if __name__ == "__main__":
    args = sys.argv[1:] or ["conferir"]
    if args[0] == "conferir":
        avisos = conferir()
        print("Listas embutidas: em dia." if not avisos else
              "ATENÇÃO, listas embutidas:\n  " + "\n  ".join(avisos)
              + "\n  (para atualizar: python ferramentas\\listas_embutidas.py atualizar <fonte>)")
    elif args[0] == "atualizar":
        for f in args[1:] or FONTES:
            atualizar(f)
        print("\n".join(conferir()) or "Listas embutidas: em dia.")
    elif args[0] == "copiar":
        copiar(Path(args[1]))
    else:
        raise SystemExit(__doc__)
