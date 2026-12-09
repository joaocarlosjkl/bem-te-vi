"""
Gera nomes_inaturalist.json (vai junto com o programa): nome popular em português de cada espécie
dos outros grupos que o modelo conhece E que tem registro no Brasil, tirado da taxonomia do iNaturalist (arquivo mensal
https://www.inaturalist.org/taxa/inaturalist-taxonomy.dwca.zip).

Uso: python ferramentas/nomes_inaturalist.py <inaturalist-taxonomy.dwca.zip>

Para cada espécie fica UM nome: primeiro o marcado como do Brasil, depois o sem país, por último o
de Portugal (na ordem em que aparecem no arquivo). Aves ficam de fora (os nomes delas vêm do eBird).
"""

import csv
import io
import json
import sys
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
from regioes import binomio, lista, tem_lista  # noqa: E402
from grupos import cientifico  # noqa: E402

SAIDA = RAIZ / "nomes_inaturalist.json"
GRUPOS_DADOS = RAIZ / "dados_grupos"


def especies_do_modelo() -> set[str]:
    """Espécies do modelo que têm registro no Brasil (Flora e Funga, Catálogo da Fauna ou GBIF)."""
    out = set()
    brasil = set()
    for arq in GRUPOS_DADOS.glob("*.json"):
        if tem_lista(arq.stem):
            brasil |= lista(arq.stem, None)
        for t, _ in json.loads(arq.read_text(encoding="utf-8")).get("nomes", []):
            if len(t) > 6:
                b = binomio(cientifico(t[5], t[6]))
                if b and b in brasil:
                    out.add(b)
    return out


def prioridade(linha: dict) -> int:
    pais, local = linha.get("countryCode") or "", linha.get("locality") or ""
    if pais == "BR" or local.endswith(", BR") or "Brazil" in local or "Brasil" in local:
        return 0
    return 2 if pais == "PT" or "Portugal" in local else 1


def main(zip_inat: str) -> None:
    modelo = especies_do_modelo()
    if not modelo:
        sys.exit("Não achei as espécies do modelo em dados_grupos/ (instale os módulos antes).")
    csv.field_size_limit(10**9)
    z = zipfile.ZipFile(zip_inat)
    nomes: dict[str, list] = {}
    with z.open("VernacularNames-portuguese.csv") as f:
        for i, r in enumerate(csv.DictReader(io.TextIOWrapper(f, "utf-8"))):
            n = (r.get("vernacularName") or "").strip()
            if n and not binomio(n):  # rótulo que é outro nome científico não serve
                nomes.setdefault(r["id"], []).append((prioridade(r), i, n))
    out: dict[str, str] = {}
    with z.open("taxa.csv") as f:
        for r in csv.DictReader(io.TextIOWrapper(f, "utf-8")):
            if r["id"] in nomes and r["taxonRank"] == "species" and r.get("class") != "Aves":
                b = binomio(r["scientificName"])
                if b in modelo:
                    out[b] = min(nomes[r["id"]])[2]
    SAIDA.write_text(json.dumps(dict(sorted(out.items())), ensure_ascii=False, indent=0),
                     encoding="utf-8")
    print(f"{len(out)} espécies com nome em português -> {SAIDA.name}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
