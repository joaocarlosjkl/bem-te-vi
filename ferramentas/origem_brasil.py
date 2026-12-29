"""
Gera origem_brasil.json: espécies que NÃO são nativas do Brasil, para a tela marcar junto do nome.
  "E" = exótica (Flora e Funga do Brasil: "Exótica"; Catálogo Taxonômico da Fauna do Brasil: "introduced";
        aves de criação, gaiola e de fora que estão em aves_exoticas.csv)
  "I" = invasora (aves introduzidas e estabelecidas na natureza, status "In" do CBRO)

  python ferramentas/origem_brasil.py <flora.zip> <fauna.zip>      (só para quem mantém o programa)

Os .zip são os arquivos DwC-A do IPT do Jardim Botânico do Rio de Janeiro (os mesmos que regioes.py baixa).
"""

import csv
import io
import json
import sys
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
from regioes import binomio  # noqa: E402

# Status "In" (introduzida) da Lista do CBRO 2021 + invasoras conhecidas no Brasil (escolhidas à mão)
INVASORAS = ["Columba livia", "Sturnus vulgaris", "Estrilda astrild", "Passer domesticus", "Carduelis carduelis",
             "Achatina fulica", "Lithobates catesbeianus", "Limnoperna fortunei", "Corbicula fluminea"]


def linhas(z, nome):
    with z.open(nome) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, "utf-8", errors="replace"), delimiter="\t", quoting=csv.QUOTE_NONE)


def exoticas(zip_, nativo, exotico, so_brasil):
    """Binômios aceitos com registro de exótica no Brasil e nenhum de nativa."""
    z = zipfile.ZipFile(zip_)
    meios: dict[str, set] = {}
    for d in linhas(z, "distribution.txt"):
        if so_brasil and (d.get("countryCode") or "") != "BR" and not (d.get("locationID") or "").startswith("BR-"):
            continue
        m = (d.get("establishmentMeans") or "").strip()
        if m:
            meios.setdefault(d["id"], set()).add(m)
    ids = {i for i, m in meios.items() if exotico in m and nativo not in m}
    out = set()
    for d in linhas(z, "taxon.txt"):
        if d["id"] in ids and (d.get("taxonRank") or "").upper() in ("ESPECIE", "SPECIES") and d.get("specificEpithet"):
            b = binomio(f"{d.get('genus', '')} {d['specificEpithet']}")
            if b:
                out.add(b)
    return out


def main():
    flora, fauna = sys.argv[1], sys.argv[2]
    origem = {b: "E" for b in exoticas(flora, "Nativa", "Exótica", False)}
    origem |= {b: "E" for b in exoticas(fauna, "native", "introduced", True)}
    with open(RAIZ / "aves_exoticas.csv", encoding="utf-8") as f:
        origem |= {l["cientifico"]: "E" for l in csv.DictReader(f, delimiter=";")}
    from regioes import NOMES_FIXOS  # animais domésticos (boi, cavalo, gato...)
    origem |= {b: "E" for b in NOMES_FIXOS}
    origem |= {b: "I" for b in INVASORAS}
    (RAIZ / "origem_brasil.json").write_text(json.dumps(dict(sorted(origem.items())), ensure_ascii=False, indent=0),
                                             encoding="utf-8")
    print(len(origem), "espécies:", sum(v == "E" for v in origem.values()), "exóticas,",
          sum(v == "I" for v in origem.values()), "invasoras")


if __name__ == "__main__":
    main()
