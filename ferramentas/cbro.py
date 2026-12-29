"""
Gera aves_cbro.csv (nomes em português e classificação das aves do Brasil) a partir da planilha oficial
do CBRO (Pacheco et al. 2021, Zenodo 5138368, CC BY 4.0), já com as resoluções de 2025.

  python ferramentas/cbro.py <planilha.xlsx>      (precisa do openpyxl; só para quem mantém o programa)

aves_sinonimos.csv (nome do modelo, do GBIF ou gravado antes -> nome do CBRO) é mantido à mão:
aqui só é conferido.
"""

import csv
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
# Resoluções do CBRO depois da lista de 2021 (cbro.org.br/resolucoes, atualizada em 30/10/2025)
NOMES_2025 = {  # 2025-001, 004 e 005
    "Chaetura egregia": "andorinhão-de-garganta-branca",
    "Phaethornis margarettae": "rabo-branco-de-margaretta",
    "Lophornis ornatus": "topetinho-de-leque-canela",
}
INCLUIDAS_2025 = [  # 2025-002, 003, 006, 008 a 012
    ("Tachymarptis melba", "andorinhão-real", "Apodiformes", "Apodidae"),
    ("Apus apus", "andorinhão-asa-de-foice", "Apodiformes", "Apodidae"),
    ("Charadrius vociferus", "batuíra-de-cauda-ruiva", "Charadriiformes", "Charadriidae"),
    ("Tringa nebularia", "maçarico-de-perna-verde", "Charadriiformes", "Scolopacidae"),
    ("Pterodroma externa", "grazina-de-juan-fernandez", "Procellariiformes", "Procellariidae"),
    ("Falco subbuteo", "falcão-taperuçu", "Falconiformes", "Falconidae"),
    ("Chiroxiphia napensis", "tangará-príncipe-do-oeste", "Passeriformes", "Pipridae"),
    ("Setophaga tigrina", "mariquita-tigrada", "Passeriformes", "Parulidae"),
]
# Nomes abertos na planilha: 2025-007 (Charadrius sp.) e os dois com "cf." / "gr."
TROCAS = {"Charadrius sp.": "Charadrius leschenaultii", "Lophornis cf. delattrei": "Lophornis delattrei",
          "Hydrobates gr. castro": "Hydrobates castro"}


def main():
    import openpyxl

    wb = openpyxl.load_workbook(sys.argv[1], read_only=True)
    aves = {}
    for aba in ("Lista Primária", "Lista Secundária"):
        linhas = wb[aba].iter_rows(values_only=True)
        cab = next(linhas)
        for l in linhas:
            d = dict(zip(cab, l))
            if d["Categoria"] != "Espécie":
                continue
            s = " ".join(d["Nome do táxon (sem autoria)"].split())
            s = TROCAS.get(s, s)
            if s.endswith("sp."):  # espécie ainda sem nome científico
                continue
            aves.setdefault(s, (" ".join(d["Nome em Português"].split()), d["Ordem"], d["Família"]))
    for s, n in NOMES_2025.items():
        aves[s] = (n, *aves[s][1:])
    for s, *resto in INCLUIDAS_2025:
        assert s not in aves, s
        aves[s] = tuple(resto)
    with open(RAIZ / "aves_cbro.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";", lineterminator="\n")
        w.writerow(["cientifico", "nome", "ordem", "familia"])
        w.writerows([s, *v] for s, v in sorted(aves.items()))
    print(f"{len(aves)} espécies em aves_cbro.csv")
    with open(RAIZ / "aves_sinonimos.csv", encoding="utf-8") as f:
        for l in csv.DictReader(f, delimiter=";"):
            if l["cbro"] not in aves or l["nome"] in aves:
                print("  conferir em aves_sinonimos.csv:", l)


if __name__ == "__main__":
    main()
