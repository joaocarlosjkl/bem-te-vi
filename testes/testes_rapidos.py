"""
Bem-te-vi: testes rápidos (segundos). Garantem o que protege o acervo:
RAW nunca alterado, JPG com a imagem idêntica, tags de ave trocadas sem perder as outras,
estrelas, dois XMP viram um, caminhos com acento, e a lógica da busca.

Usa só arquivos criados na hora (numa pasta temporária); nenhuma foto do acervo é tocada.
O resultado vai para testes/resultados/<data>_rapidos.json e é comparado com o anterior.

Uso:  python testes\\testes_rapidos.py
"""

import hashlib
import os
import json
import shutil
import sys
import tempfile
import time
import traceback
import zipfile
from datetime import datetime
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parent))

from PIL import Image  # noqa: E402

import confirmar as C  # noqa: E402
from taxonomia import (Taxonomia, especie_das_tags, estrelas_de, gravar_dentro_do_jpg, gravar_xmp,  # noqa: E402
                       ler_xmp, rodar_exiftool)

TAX = Taxonomia()
LOCAL = ["Brasil", "Brasil|Minas Gerais", "Brasil|Minas Gerais|Leandro Ferreira"]
VELHA = "Biota|Animais|Aves|Passeriformes|Thraupidae (Sanhaços, Tiês, Saíras)|Saíra-amarela (Stilpnia cayana)"
TESTES = []


def teste(f):
    TESTES.append(f)
    return f


def sha(p: Path) -> str:
    return hashlib.sha1(p.read_bytes()).hexdigest()


def hs(x: Path) -> list[str]:
    return ler_xmp(x)[0].get("XMP-lr:HierarchicalSubject", [])


def exif(args: list[str]):
    r = rodar_exiftool(["-overwrite_original", *args])
    assert r.returncode == 0, r.stderr


def raw_falso(d: Path, nome="foto.CR3") -> Path:
    """Um "RAW" de mentira (bytes aleatórios): o programa nunca deve abrir para escrita."""
    f = d / nome
    f.write_bytes(bytes(range(256)) * 400)
    return f


def jpg_de_teste(d: Path, nome="foto.JPG") -> Path:
    f = d / nome
    img = Image.new("RGB", (240, 160))
    img.putdata([(x % 256, y % 256, (x * y) % 256) for y in range(160) for x in range(240)])
    img.save(f, quality=90)
    return f


# ---------------------------------------------------------------- gravação no XMP

@teste
def raw_nunca_e_alterado(d):
    foto = raw_falso(d)
    antes = sha(foto)
    gravar_xmp(foto, TAX.caminho_tags("Turdus rufiventris") + LOCAL, [], None, estrelas=3)
    assert sha(foto) == antes, "o RAW mudou!"
    t, e = ler_xmp(d / "foto.xmp")
    assert any("Turdus rufiventris" in x for x in t["XMP-lr:HierarchicalSubject"]), "espécie não foi para o foto.xmp"
    assert e == 3, f"estrelas no xmp = {e}"


@teste
def gravar_dentro_de_raw_e_recusado(d):
    foto = raw_falso(d)
    try:
        gravar_dentro_do_jpg(foto, ["Aves"], [], None, None, True)
    except RuntimeError:
        return
    raise AssertionError("gravou dentro de um RAW")


@teste
def jpg_nunca_e_alterado(d):
    """O JPG segue o padrão do RAW: o arquivo fica idêntico e as tags vão para o foto.xmp."""
    jpg = jpg_de_teste(d)
    antes = sha(jpg)
    gravar_xmp(jpg, TAX.caminho_tags("Thraupis sayaca") + LOCAL, [], None, estrelas=4)
    assert sha(jpg) == antes, "o JPG mudou!"
    t, e = ler_xmp(d / "foto.xmp")
    assert any("Thraupis sayaca" in x for x in t["XMP-lr:HierarchicalSubject"]), "espécie não foi para o foto.xmp"
    assert e == 4, f"estrelas no xmp = {e}"


@teste
def jpg_por_dentro_opcional_imagem_identica(d):
    """Gravar dentro do JPG (desligado no programa): se um dia for ligado, a imagem não muda."""
    jpg = jpg_de_teste(d)
    exif([f"-XMP-lr:HierarchicalSubject+={VELHA}", "-XMP-lr:HierarchicalSubject+=Pessoas|Amigos|Jean",
          "-XMP-dc:Subject+=Saíra-amarela (Stilpnia cayana)", "-IPTC:Keywords+=Saíra-amarela (Stilpnia cayana)",
          "-charset", "iptc=utf8", str(jpg)])
    pix = Image.open(jpg).tobytes()
    gravar_dentro_do_jpg(jpg, TAX.caminho_tags("Thraupis sayaca") + LOCAL, [], None, 4, True)
    assert Image.open(jpg).tobytes() == pix, "os pixels do JPG mudaram!"
    t, e = ler_xmp(jpg)
    h = t.get("XMP-lr:HierarchicalSubject", [])
    assert not any(x.startswith("Biota|Animais|Aves") for x in h), "a árvore antiga de ave ficou dentro do JPG"
    assert "Pessoas|Amigos|Jean" in h, "a tag de pessoa sumiu"
    assert any("Thraupis sayaca" in x for x in h), "a espécie nova não entrou no JPG"
    kw = t.get("IPTC:Keywords", [])
    assert "Sanhaço-cinzento (Thraupis sayaca)" in kw, f"IPTC sem a espécie (ou acento errado): {kw}"
    assert not any("Stilpnia" in k for k in kw), "a espécie antiga ficou no IPTC"
    assert e == 4, f"estrelas dentro do JPG = {e}"
    r = rodar_exiftool(["-s3", "-IFD0:Rating", "-IFD0:RatingPercent", "-XMP-microsoft:RatingPercent", str(jpg)])
    assert r.stdout.split() == ["4", "75", "75"], f"campos de estrela: {r.stdout.split()}"


@teste
def tags_de_ave_antigas_saem_e_as_outras_ficam(d):
    foto = raw_falso(d)
    x = d / "foto.xmp"
    exif([f"-XMP-lr:HierarchicalSubject+={VELHA}", "-XMP-lr:HierarchicalSubject+=Biota|Animais|Aves",
          "-XMP-lr:HierarchicalSubject+=Brasil|Minas Gerais|Ouro Preto|Lavras Novas",
          "-XMP-dc:Subject+=Aves", "-XMP-dc:Subject+=Lavras Novas", str(x)])
    gravar_xmp(foto, TAX.caminho_tags("Stilpnia cayana") + LOCAL, [], None)
    h = hs(x)
    assert not any(t.startswith(("Biota|Animais", "Aves")) for t in h), f"sobrou árvore antiga: {h}"
    assert "Biota|Animalia|Aves|Passeriformes|Thraupidae|Stilpnia|Saíra-amarela (Stilpnia cayana)" in h, h
    assert "Brasil|Minas Gerais|Ouro Preto|Lavras Novas" in h, "o local antigo (com Lugar) sumiu"
    assert len(h) == len(set(h)), "tag repetida"


@teste
def mamifero_na_foto_mantem_biota(d):
    foto = raw_falso(d)
    x = d / "foto.xmp"
    exif([f"-XMP-lr:HierarchicalSubject+={VELHA}", "-XMP-lr:HierarchicalSubject+=Biota|Animais|Mamíferos|Quati",
          "-XMP-lr:HierarchicalSubject+=Biota|Animais", "-XMP-lr:HierarchicalSubject+=Biota", str(x)])
    gravar_xmp(foto, TAX.caminho_tags("Stilpnia cayana"), [], None)
    h = hs(x)
    assert "Biota|Animais|Mamíferos|Quati" in h and "Biota" in h and "Biota|Animais" in h, h
    assert VELHA not in h


@teste
def sem_ave_sem_local_nao_cria_arquivo(d):
    foto = raw_falso(d)
    assert gravar_xmp(foto, [], [], None) == ""
    assert not (d / "foto.xmp").exists()


@teste
def so_estrelas_nao_mexe_nas_tags(d):
    foto = raw_falso(d)
    x = d / "foto.xmp"
    exif([f"-XMP-lr:HierarchicalSubject+={VELHA}", "-XMP-lr:HierarchicalSubject+=Pessoas|Rita", str(x)])
    antes = hs(x)
    gravar_xmp(foto, [], [], None, estrelas=2, mexer_tags=False)
    assert hs(x) == antes, "gravar só estrelas mudou as tags"
    assert ler_xmp(x)[1] == 2


@teste
def dois_xmp_viram_um(d):
    foto = raw_falso(d)
    a, b = d / "foto.xmp", d / "foto.CR3.xmp"
    exif(["-XMP-lr:HierarchicalSubject+=Brasil|Minas Gerais", str(a)])
    exif(["-XMP-lr:HierarchicalSubject+=Pessoas|Rita", f"-XMP-lr:HierarchicalSubject+={VELHA}", "-XMP-xmp:Rating=5", str(b)])
    gravar_xmp(foto, TAX.caminho_tags("Stilpnia cayana"), [], None, pasta_extra=d / "bk")
    assert not b.exists() and (d / "bk" / "foto.CR3.xmp").exists(), "o 2º xmp não saiu da pasta"
    h = hs(a)
    assert "Pessoas|Rita" in h, "a tag do 2º xmp não veio"
    assert not any(t.startswith("Biota|Animais") for t in h), "a árvore antiga de ave do 2º xmp veio junto"
    assert ler_xmp(a)[1] == 5, "as estrelas do 2º xmp não vieram"


@teste
def regravar_nao_duplica(d):
    foto = raw_falso(d)
    novas = TAX.caminho_tags("Turdus rufiventris") + LOCAL
    gravar_xmp(foto, novas, [], None)
    gravar_xmp(foto, novas, novas, None)
    t, _ = ler_xmp(d / "foto.xmp")
    for campo, v in t.items():
        assert len(v) == len(set(v)), f"duplicado em {campo}: {v}"


@teste
def caminho_com_acento(d):
    p = d / "Pasta João Ação"
    p.mkdir()
    foto = raw_falso(p)
    gravar_xmp(foto, TAX.caminho_tags("Turdus rufiventris"), [], None, estrelas=1)
    assert ler_xmp(p / "foto.xmp")[1] == 1


def com_catalogo_temporario(f):
    def g(d):
        antes, prog = C.catalogo.PASTA_CATALOGO, C.programa_de_fotos_aberto
        C.catalogo.PASTA_CATALOGO = d.parent / (d.name + "__catalogo")  # ao lado, para não aparecer entre as fotos
        C.programa_de_fotos_aberto = lambda: False
        try:
            f(d)
        finally:
            C.catalogo.PASTA_CATALOGO, C.programa_de_fotos_aberto = antes, prog
    g.__name__ = f.__name__
    return g


@teste
@com_catalogo_temporario  # o registro de renomeações fica no catálogo: nunca no de verdade
def renomear_padrao_mesmo_segundo_e_sidecar(d):
    import renomear

    a, b = jpg_de_teste(d, "IMG_1.JPG"), jpg_de_teste(d, "IMG_2.JPG")
    for f in (a, b):
        exif(["-DateTimeOriginal=2026:03:28 13:16:40", "-Make=Canon", str(f)])
    (d / "IMG_1.xmp").write_text('<x:xmpmeta xmlns:x="adobe:ns:meta/"/>', encoding="utf-8")
    pix = Image.open(a).tobytes()
    renomear.executar(str(d), "Leandro Ferreira")
    nomes = sorted(p.name for p in d.iterdir())
    esperado = ["20260328_131640_01_Leandro_Ferreira_Canon.JPG", "20260328_131640_Leandro_Ferreira_Canon.JPG",
                "20260328_131640_Leandro_Ferreira_Canon.xmp"]
    assert nomes == esperado, nomes
    assert Image.open(d / esperado[1]).tobytes() == pix, "a foto mudou ao renomear"
    assert not renomear.planejar(str(d), "Leandro Ferreira")["itens"], "renomear de novo mudaria nomes"


@teste
@com_catalogo_temporario  # o registro de renomeações fica no catálogo: nunca no de verdade
def renomear_com_nome_da_ave(d):
    import renomear

    for i in range(1, 5):
        f = jpg_de_teste(d, f"IMG_{i}.JPG")
        exif([f"-DateTimeOriginal=2026:03:28 13:16:4{i}", "-Make=Canon", str(f)])
        (d / f"IMG_{i}.xmp").write_text(f"<x:xmpmeta xmlns:x='adobe:ns:meta/'/><!--{i}-->", encoding="utf-8")
    # foto SEM espécie que já tem o nome que a IMG_1 ganharia: nem ela nem o .xmp dela podem ser pisados
    parada = jpg_de_teste(d, "20260328_131641_João-de-barro_Canon.JPG")
    exif(["-DateTimeOriginal=2026:03:28 13:16:41", "-Make=Canon", str(parada)])
    sha = parada.read_bytes()
    aves = {"IMG_1.JPG": "joão-de-barro", "IMG_2.JPG": "canário-da-terra", "IMG_3.JPG": "gralha do campo", "IMG_4.JPG": ""}
    plano = renomear.planejar(str(d), "ignorado", aves)
    assert sorted(x["arquivo"] for x in plano["pulados"]) == [parada.name, "IMG_4.JPG"], plano["pulados"]
    renomear.executar(str(d), "ignorado", aves)
    nomes = {p.name for p in d.iterdir()}
    for n in ("20260328_131641_01_João-de-barro_Canon.JPG", "20260328_131641_01_João-de-barro_Canon.xmp",
              "20260328_131642_Canário-da-terr_Canon.JPG", "20260328_131642_Canário-da-terr_Canon.xmp",
              "20260328_131643_Gralha_do_campo_Canon.JPG", "IMG_4.JPG", "IMG_4.xmp"):
        assert n in nomes, (n, nomes)
    assert parada.read_bytes() == sha and len(nomes) == 9, "uma foto foi pisada"
    assert renomear.nome_da_ave("maria-cavaleira-de-rabo") == "Maria-cavaleira" and len(renomear.nome_da_ave("x" * 40)) == 15
    # de onde vem o nome: confirmada > já nas tags; nunca uma sugestão
    sug = {"cientifico": PARDAL[0], "nome": PARDAL[1]}
    assert C.nome_popular_da_foto(foto(ROLINHA, sug=sug)) == ROLINHA[1]
    assert C.nome_popular_da_foto(foto(sug=sug)) == ""
    assert C.nome_popular_da_foto(dict(foto(sug=sug), xmp_especie={"nome": BEIJA[1]})) == BEIJA[1]
    assert C.nome_popular_da_foto(dict(foto(), decisao={"status": "sem_ave"}, xmp_especie={"nome": BEIJA[1]})) == ""


# ---------------------------------------------------------------- gravação na hora

def pasta_de_teste(d: Path, nomes: list[str], gps: dict | None = None):
    """Uma pasta identificada de mentira, com a área de dados também na pasta temporária."""
    fotos = d / "fotos"
    fotos.mkdir(exist_ok=True)
    area = C.catalogo.pasta_dados(fotos)
    assert str(d) in str(area), "o teste não pode usar o catálogo de verdade"
    area.mkdir(parents=True, exist_ok=True)
    lista = []
    for n in nomes:
        f = raw_falso(fotos, n)
        lista.append({"arquivo": n, "caminho": str(f), "aves": [{"caixa": [0, 0, 9, 9], "sugestoes": []}],
                      "local_foto": (gps or {}).get(n)})
    (area / "resultados.json").write_text(json.dumps({"pasta": str(fotos), "fotos": lista, "local": None}), encoding="utf-8")
    return C.Pasta(str(fotos), TAX)


JOAO = {"status": "confirmada", "cientifico": "Furnarius rufus", "nome": "joão-de-barro",
        "ordem": "Passeriformes", "familia": "Furnariidae"}


def por_tags(p, nome, tags):
    exif([a for t in tags for a in (f"-XMP-digiKam:TagsList+={t.replace('|', '/')}", f"-XMP-lr:HierarchicalSubject+={t}",
                                    f"-XMP-dc:Subject+={t.split('|')[-1]}")] + [str(Path(p.pasta) / nome)])


@teste
@com_catalogo_temporario
def desfazer_devolve_as_tags_de_ave_antigas(d):
    p = pasta_de_teste(d, ["a.CR3"])
    c = next(iter(p.por_caminho))
    niveis = VELHA.split("|")
    arvore = ["|".join(niveis[:i]) for i in range(1, len(niveis) + 1)]
    por_tags(p, "a.xmp", arvore + ["Pessoas|Ana"])
    x, s = Path(c).with_suffix(".xmp"), sha(Path(c))
    p.decisoes[c] = JOAO
    assert p._gravar({c})["ok"]
    assert not any("Stilpnia" in t for t in hs(x)) and any("Furnarius rufus" in t for t in hs(x)), hs(x)
    p = C.Pasta(p.pasta, TAX)  # fechou e abriu o programa no meio
    p.decisoes.pop(c, None)
    assert p._gravar({c})["ok"]
    assert sorted(hs(x)) == sorted(arvore + ["Pessoas|Ana"]), hs(x)
    assert not p._a_gravar(), "ficou pendente depois de devolver"
    p.decisoes[c] = JOAO  # confirmar de novo e desfazer de novo: devolve outra vez
    p._gravar({c})
    p.decisoes.pop(c)
    p._gravar({c})
    assert sorted(hs(x)) == sorted(arvore + ["Pessoas|Ana"]), hs(x)
    assert sha(Path(c)) == s, "o RAW mudou"


@teste
@com_catalogo_temporario
def arvore_anterior_e_trocada_pela_biota_sem_tirar_o_mamifero(d):
    """Foto gravada pelo Bem-te-vi com a árvore anterior (Aves|...): ao abrir a pasta ela é mandada
    gravar de novo e fica só com Biota|Animalia|Aves|...; um mamífero (Biota|Animalia|Mammalia) e as
    outras tags ficam."""
    p = pasta_de_teste(d, ["a.CR3"])
    c = next(iter(p.por_caminho))
    x = Path(c).with_suffix(".xmp")
    velha = ["Aves", "Aves|Passeriformes", "Aves|Passeriformes|Furnariidae", "Aves|Passeriformes|Furnariidae|Furnarius",
             "Aves|Passeriformes|Furnariidae|Furnarius|João-de-barro (Furnarius rufus)"]
    mamifero = ["Biota", "Biota|Animalia", "Biota|Animalia|Mammalia", "Biota|Animalia|Mammalia|Primates"]
    por_tags(p, "a.xmp", velha + mamifero + ["Pessoas|Ana"])
    p.decisoes[c] = JOAO
    p.gravadas[c] = {"tags": list(velha), "dentro": False}
    assert p.estado()["local_por_gravar"] == ["a.CR3"], "a foto com a árvore anterior não foi mandada gravar"
    assert p._gravar({c})["ok"]
    h = hs(x)
    assert not any(t.split("|")[0] == "Aves" for t in h), h
    assert "Biota|Animalia|Aves|Passeriformes|Furnariidae|Furnarius|João-de-barro (Furnarius rufus)" in h, h
    assert set(mamifero + ["Pessoas|Ana"]) <= set(h), h
    assert p.estado()["local_por_gravar"] == [] and not p._a_gravar(), "continua pendente depois de trocar"


@teste
@com_catalogo_temporario
def especie_gravada_pelo_bemtevi_volta_confirmada(d):
    """Catálogo novo (ex.: computador formatado): fotos com a espécie gravada pelo Bem-te-vi no .xmp
    voltam confirmadas sem regravar; a árvore anterior é trocada; outras árvores e fotos já decididas
    não mudam; várias aves casam pela sugestão; na dúvida, pendente."""
    p = pasta_de_teste(d, ["a.CR3", "b.CR3", "c.CR3", "e.CR3", "f.CR3", "g.CR3"])
    ca, cb, cc, ce, cf, cg = sorted(p.por_caminho)
    joao = TAX.caminho_tags("Furnarius rufus", "joão-de-barro")
    sabia = TAX.caminho_tags("Turdus rufiventris", "sabiá-laranjeira")
    por_tags(p, "a.xmp", joao + ["Pessoas|Ana"])
    por_tags(p, "b.xmp", ["Aves|Passeriformes|Furnariidae|Furnarius|João-de-barro (Furnarius rufus)"])
    niveis = VELHA.split("|")
    por_tags(p, "c.xmp", ["|".join(niveis[:i]) for i in range(1, len(niveis) + 1)])  # árvore de outro acervo
    sug = lambda *cs: [{"cientifico": x, "score": 0.5} for x in cs]
    p.por_caminho[ce]["aves"] = [{"caixa": [0, 0, 9, 9], "sugestoes": sug("Turdus rufiventris", "Furnarius rufus")},
                                 {"caixa": [0, 0, 5, 5], "sugestoes": sug("Furnarius rufus")}]
    por_tags(p, "e.xmp", joao + sabia)
    p.por_caminho[cf]["aves"] = [{"caixa": [0, 0, 9, 9], "sugestoes": sug("Furnarius rufus")},
                                 {"caixa": [0, 0, 5, 5], "sugestoes": sug("Pitangus sulphuratus")}]
    por_tags(p, "f.xmp", joao + sabia)  # o sabiá não casa com nenhuma ave: a foto toda fica pendente
    por_tags(p, "g.xmp", joao)
    p.decisoes[cg] = {"status": "ignorada"}
    xa = Path(ca).with_suffix(".xmp")
    antes_a = sha(xa)
    est = p.estado()
    assert est["reconhecidas"] == 3, est["reconhecidas"]
    dec = {f["arquivo"]: f["decisao"] for f in est["fotos"]}
    assert dec["a.CR3"]["cientifico"] == "Furnarius rufus" and dec["a.CR3"]["origem"] == "xmp", dec["a.CR3"]
    assert dec["b.CR3"]["cientifico"] == "Furnarius rufus", dec["b.CR3"]
    assert dec["c.CR3"] is None and dec["f.CR3"] is None, (dec["c.CR3"], dec["f.CR3"])
    assert dec["g.CR3"] == {"status": "ignorada"}, dec["g.CR3"]
    assert dec["e.CR3"]["cientifico"] == "Turdus rufiventris", dec["e.CR3"]
    assert p.extras[ce]["2"]["cientifico"] == "Furnarius rufus", p.extras.get(ce)
    # a e e já têm exatamente as tags: nada a gravar; b (árvore anterior) é trocada sozinha
    assert {x[0] for x in p._a_gravar()} == {cb}, [x[0] for x in p._a_gravar()]
    assert est["local_por_gravar"] == ["b.CR3"], est["local_por_gravar"]
    assert p._gravar({cb})["ok"] and not p._a_gravar()
    assert "Biota|Animalia|Aves|Passeriformes|Furnariidae|Furnarius|João-de-barro (Furnarius rufus)" in hs(Path(cb).with_suffix(".xmp"))
    assert sha(xa) == antes_a, "o .xmp da foto a foi regravado sem precisar"
    # abrir de novo: nada muda; desfazer tira a espécie do .xmp (não volta como "tag de antes")
    q = C.Pasta(p.pasta, TAX)
    assert q.estado()["reconhecidas"] == 0
    q.decidir({"arquivo": "a.CR3", "status": "limpar"})
    assert q._gravar({ca})["ok"]
    assert sorted(hs(xa)) == ["Pessoas|Ana"], hs(xa)
    assert C.Pasta(p.pasta, TAX).estado()["reconhecidas"] == 0, "voltou a confirmar depois de desfeita"
    # "Refazer" com apagar: enquanto a retirada não foi gravada, a espécie não volta sozinha
    q.apagar_decisoes()
    assert C.Pasta(p.pasta, TAX).estado()["reconhecidas"] == 0


@teste
@com_catalogo_temporario
def jpg_exportado_com_tags_dentro_volta_confirmado_sem_gravar(d):
    """JPG exportado por um programa de fotos, com a espécie DENTRO do arquivo (qualquer árvore): volta
    confirmado, conta como gravado e nada é gravado (nem o .xmp é criado)."""
    p = pasta_de_teste(d, ["x.CR3"])
    fotos = Path(p.pasta)
    j = jpg_de_teste(fotos, "exp.jpg")
    exif([f"-XMP-lr:HierarchicalSubject+={VELHA}", "-overwrite_original", str(j)])
    area = C.catalogo.pasta_dados(fotos)
    r = json.loads((area / "resultados.json").read_text(encoding="utf-8"))
    r["fotos"].append({"arquivo": "exp.jpg", "caminho": str(j), "aves": [{"caixa": [0, 0, 9, 9], "sugestoes": []}]})
    (area / "resultados.json").write_text(json.dumps(r), encoding="utf-8")
    p = C.Pasta(str(fotos), TAX)
    p.info_xmp(ler_fotos=True)  # lê de dentro das fotos (na tela: em segundo plano / na identificação)
    antes = sha(j)
    est = p.estado()
    dec = {f["arquivo"]: f["decisao"] for f in est["fotos"]}
    assert dec["exp.jpg"] and dec["exp.jpg"]["origem"] == "jpg", dec["exp.jpg"]
    assert dec["x.CR3"] is None
    assert not p._a_gravar(), p._a_gravar()
    assert not j.with_suffix(".xmp").exists() and sha(j) == antes
    assert C.Pasta(str(fotos), TAX).estado()["reconhecidas"] == 0  # só uma vez


@teste
@com_catalogo_temporario
def copias_exportadas_herdam_o_cadastro_das_originais(d):
    """Cópia (inteira ou cortada) numa subpasta: recebe só o que foi confirmado, a marcação no lugar certo,
    sem criar .xmp nem mexer na original; depois acompanha a original, menos no que foi mudado na cópia."""
    import copias
    from PIL import ImageDraw
    import random

    pasta = d / "fotos"
    (pasta / "Impressas").mkdir(parents=True)
    sorte = random.Random(7)
    img = Image.new("RGB", (1200, 800), "white")
    des = ImageDraw.Draw(img)
    for _ in range(500):
        x, y = sorte.randrange(1200), sorte.randrange(800)
        des.rectangle([x, y, x + sorte.randrange(8, 60), y + sorte.randrange(8, 60)],
                      fill=tuple(sorte.randrange(256) for _ in range(3)))
    fotos, r = [], []
    hora = lambda i: f"2026:12:26 10:00:0{i}"
    for i, n in enumerate(("a.jpg", "b.jpg", "c.jpg")):
        img.save(pasta / n, quality=92)
        c = C.catalogo.normalizar(str(pasta / n))
        fotos.append(c)
        r.append({"arquivo": n, "caminho": c, "data": f"2026-12-26T10:00:0{i}.250", "gps": None, "local_foto": None,
                  "aves": [{"caixa": [0.4, 0.4, 0.6, 0.7], "conf": 0.9, "sugestoes": []},
                           {"caixa": [0.0, 0.0, 0.1, 0.1], "conf": 0.9, "sugestoes": []}], "sugestoes": []})
    imp = pasta / "Impressas"
    img.save(imp / "a.jpg", quality=92)
    img.crop((300, 200, 900, 600)).save(imp / "b.jpg", quality=92)  # cortada: a 2ª marcação fica fora
    img.save(imp / "c.jpg", quality=92)                             # mesmo nome, outra hora: não é a mesma foto
    for i, f in enumerate((imp / "a.jpg", imp / "b.jpg")):
        exif([f"-DateTimeOriginal={hora(i)}", "-overwrite_original", str(f)])
    exif(["-DateTimeOriginal=2020:01:01 08:00:00", "-overwrite_original", str(imp / "c.jpg")])
    area = C.catalogo.pasta_dados(str(pasta))
    area.mkdir(parents=True)
    salvar = lambda n, x: (area / n).write_text(json.dumps(x), encoding="utf-8")
    salvar("resultados.json", {"pasta": str(pasta), "local": None, "grupos": ["aves", "pessoas"], "fotos": r, "sequencias": {}})
    ana = {"status": "confirmada", "nome": "Ana", "cientifico": "Ana", "grupo": "pessoas"}
    salvar("confirmacoes.json", {fotos[0]: JOAO, fotos[1]: JOAO, fotos[2]: JOAO})
    salvar("aves_extras.json", {fotos[0]: {"2": {"status": "rejeitada"}}, fotos[1]: {"2": ana}})
    salvar("estrelas.json", {fotos[0]: 4})
    salvar("local_manual.json", {"uf": "MG", "uf_nome": "Minas Gerais", "municipio": "Brumadinho", "marcado": True})
    antes = {str(f): sha(f) for f in pasta.rglob("*") if f.is_file()}
    abrir = lambda q: C.Pasta(q, TAX)
    alvo = C.catalogo.normalizar(str(imp))
    salvar("resultados.json", {"pasta": str(pasta), "local": None, "grupos": ["aves"], "fotos": r[1:], "sequencias": {}})
    assert len(copias.candidatas(alvo)) == 2, "original ainda não identificada: espera"
    salvar("resultados.json", {"pasta": str(pasta), "local": None, "grupos": ["aves", "pessoas"], "fotos": r, "sequencias": {}})
    assert copias.precisa(alvo) == 3
    x = copias.herdar(alvo, abrir)
    assert (x["novas"], x["sem_lugar"]) == (2, 0), x
    p = abrir(alvo)
    est = p.estado()
    f = {y["arquivo"]: y for y in est["fotos"]}
    assert sorted(f) == ["a.jpg", "b.jpg"] and est["novas"] == 1, (sorted(f), est["novas"])
    assert f["a.jpg"]["decisao"]["cientifico"] == JOAO["cientifico"] and len(f["a.jpg"]["aves"]) == 1  # rejeitada não vem
    assert f["a.jpg"]["estrelas"] == 4 and f["a.jpg"]["local_usado"]["municipio"] == "Brumadinho"
    perto = lambda a, b: all(abs(m - n) < 0.02 for m, n in zip(a, b))
    assert perto(f["a.jpg"]["aves"][0]["caixa"], [0.4, 0.4, 0.6, 0.7]), f["a.jpg"]["aves"]
    assert len(f["b.jpg"]["aves"]) == 1 and perto(f["b.jpg"]["aves"][0]["caixa"], [0.3, 0.3, 0.7, 0.9]), f["b.jpg"]["aves"]
    assert not p._a_gravar() and not est["local_por_gravar"], p._a_gravar()
    assert copias.precisa(alvo) == 0, "não pode procurar de novo a cada abertura"

    # Acompanha: outra ave confirmada na "a" original e a decisão da "b" trocada; na cópia "b" a pessoa já tinha mudado
    outra = dict(JOAO, cientifico="Turdus rufiventris", nome="sabiá-laranjeira")
    p.decisoes[p.por_caminho and f["b.jpg"]["caminho"]] = {"status": "rejeitada"}
    C.salvar_json(p.arq_dec, p.decisoes)
    q = abrir(str(pasta))
    q.extras[fotos[0]] = {"2": ana}
    q.decisoes[fotos[1]] = outra
    C.salvar_json(q.arq_extras, q.extras)
    C.salvar_json(q.arq_dec, q.decisoes)
    assert copias.precisa(alvo) == -1
    assert copias.herdar(alvo, abrir)["mudou"] == 1
    p = abrir(alvo)
    ca, cb = f["a.jpg"]["caminho"], f["b.jpg"]["caminho"]
    assert p.extras[ca]["2"]["nome"] == "Ana" and perto(p.aves_da_foto(ca)[1]["caixa"], [0, 0, 0.1, 0.1])
    assert p.decisoes[cb]["status"] == "rejeitada", "mudou o que a pessoa decidiu na cópia"
    q.decisoes.pop(fotos[0])  # desfeita na original: sai da cópia
    C.salvar_json(q.arq_dec, q.decisoes)
    copias.herdar(alvo, abrir)
    p = abrir(alvo)
    assert [a["id"] for a in p.aves_da_foto(ca)] == ["2"], p.aves_da_foto(ca)
    assert copias.precisa(alvo) == 0
    assert {str(f): sha(f) for f in pasta.rglob("*") if f.is_file()} == antes, "mexeu nas fotos ou criou arquivo"


@teste
@com_catalogo_temporario
def refazer_com_apagar_tira_as_decisoes_e_a_especie_do_xmp(d):
    p = pasta_de_teste(d, ["a.CR3", "b.CR3", "c.CR3"])
    ca, cb, cc = sorted(p.por_caminho)
    niveis = VELHA.split("|")
    arvore = ["|".join(niveis[:i]) for i in range(1, len(niveis) + 1)]
    por_tags(p, "a.xmp", arvore + ["Pessoas|Ana"])
    p.decisoes[ca] = JOAO
    p.decisoes[cb] = {"status": "ignorada"}
    p.extras[cc] = {"2": JOAO}
    assert p._gravar({ca})["ok"]
    assert any("Furnarius rufus" in t for t in hs(Path(ca).with_suffix(".xmp")))
    cams = p.apagar_decisoes()
    assert sorted(cams) == [ca, cb, cc], cams
    q = C.Pasta(p.pasta, TAX)  # gravado no disco
    assert not q.decisoes and not q.extras, (q.decisoes, q.extras)
    assert q._gravar(set(cams))["ok"]
    assert sorted(hs(Path(ca).with_suffix(".xmp"))) == sorted(arvore + ["Pessoas|Ana"]), "a espécie gravada não saiu"
    assert not q._a_gravar(), "ficou pendente depois de apagar"


@teste
def copia_de_seguranca_faz_restaura_e_reconecta(d):
    """Cópia (sem prévias), "formatou" e as fotos voltaram em outro lugar: restaura, reconecta e
    refaz a prévia e o recorte que faltam."""
    import catalogo as K
    import copia
    antes = K.PASTA_CATALOGO, K.ARQ_CONFIG
    K.PASTA_CATALOGO, K.ARQ_CONFIG = d / "cat", d / "cat" / "config.json"
    try:
        velha = d / "fotos" / "Viagem"
        velha.mkdir(parents=True)
        foto = jpg_de_teste(velha, "a.JPG")
        V = K.normalizar(str(velha))
        area = K.pasta_dados(V)
        (area / "previas").mkdir(parents=True)
        (area / "previas" / "a.jpg").write_bytes(b"x")
        (area / "resultados.json").write_text(json.dumps({"pasta": V, "fotos": [
            {"arquivo": "a.JPG", "caminho": str(foto), "previa": "previas/a.jpg", "recorte": "recortes/a.jpg",
             "aves": [{"caixa": [0.1, 0.1, 0.6, 0.7], "recorte": "recortes/a.jpg", "sugestoes": []}]}]}), encoding="utf-8")
        (area / "confirmacoes.json").write_text(json.dumps({str(foto): JOAO}), encoding="utf-8")
        K.salvar_config({"raizes": [V], "ultima": V, "copia": {"pasta": str(d / "copias")}})
        (d / "copias").mkdir()
        r = copia.fazer(str(d / "copias"), "teste")
        assert r["ok"], r
        nomes = zipfile.ZipFile(r["arquivo"]).namelist()
        assert any(n.endswith("confirmacoes.json") for n in nomes) and not any("previas" in n for n in nomes), nomes
        assert not copia.fazer(str(K.PASTA_CATALOGO))["ok"], "cópia dentro do próprio catálogo"
        # "formatou": catálogo some; as fotos voltam do backup em outro lugar
        shutil.rmtree(K.PASTA_CATALOGO)
        nova = d / "backup" / "Viagem 2025"
        nova.parent.mkdir()
        velha.rename(nova)
        K.salvar_config({"raizes": [], "ultima": None, "copia": {"pasta": "X"}})
        r = copia.restaurar(r["arquivo"])
        assert r["ok"] and r["faltando"] == [V], r
        assert K.ler_config()["copia"]["pasta"] == "X", "a pasta das cópias desta instalação mudou"
        assert copia.reconectar(V, str(nova))["ok"]
        N = K.normalizar(str(nova))
        assert K.ler_config()["raizes"] == [N], K.ler_config()
        area2 = K.pasta_dados(N)
        dec = json.loads((area2 / "confirmacoes.json").read_text(encoding="utf-8"))
        assert list(dec) == [str(nova / "a.JPG")], dec
        assert C.refazer_imagem(area2, "previas/a.jpg") and C.refazer_imagem(area2, "recortes/a.jpg")
        assert (area2 / "previas" / "a.jpg").stat().st_size > 100 and (area2 / "recortes" / "a.jpg").is_file()
        assert not C.refazer_imagem(area2, "../fora.jpg")
    finally:
        K.PASTA_CATALOGO, K.ARQ_CONFIG = antes


@teste
@com_catalogo_temporario
def local_marcado_grava_sem_confirmar_e_nao_mexe_na_ave(d):
    gps = {"uf": "SP", "uf_nome": "São Paulo", "municipio": "Campinas", "rotulo": "Campinas - SP"}
    p = pasta_de_teste(d, ["a.CR3", "b.CR3", "g.CR3"], {"g.CR3": gps})
    a, b, g = p.por_caminho
    x = lambda c: Path(c).with_suffix(".xmp")
    por_tags(p, "a.xmp", ["Aves", "Aves|Passeriformes", "Pessoas|Ana"])
    assert not p._a_gravar(), "sem marcar nada, nada a gravar"
    assert p.definir_local({"texto": "Leandro Ferreira MG"})["ok"]
    assert p._gravar(None)["gravadas"] == 2, "a foto com GPS não entra"
    assert sorted(hs(x(a))) == sorted(["Aves", "Aves|Passeriformes", "Pessoas|Ana"] + LOCAL), hs(x(a))
    assert sorted(hs(x(b))) == sorted(LOCAL) and not x(g).exists()
    assert not p._a_gravar()
    # local só de uma foto: vale mais que o GPS e que o da pasta
    for n in ("b.CR3", "g.CR3"):
        assert p.definir_local_foto({"arquivo": n, "texto": "Belo Horizonte MG"})["ok"]
    p._gravar(None)
    for c in (b, g):
        assert sorted(hs(x(c))) == sorted(LOCAL[:2] + ["Brasil|Minas Gerais|Belo Horizonte"]), hs(x(c))
    p.definir_local_foto({"arquivo": "b.CR3", "texto": ""})  # tira: volta o da pasta
    p._gravar(None)
    assert sorted(hs(x(b))) == sorted(LOCAL), hs(x(b))
    p.definir_local({"texto": ""})  # tira o da pasta: a nossa tag sai, as outras ficam
    p = C.Pasta(p.pasta, TAX)
    p._gravar(None)
    assert sorted(hs(x(a))) == sorted(["Aves", "Aves|Passeriformes", "Pessoas|Ana"]) and not hs(x(b)), (hs(x(a)), hs(x(b)))


def subpasta_de_teste(d: Path, rel: str, nomes: list[str], local=None, gps=None):
    """Subpasta identificada de mentira dentro de d/fotos."""
    pasta = d / "fotos" / rel
    pasta.mkdir(parents=True, exist_ok=True)
    area = C.catalogo.pasta_dados(pasta)
    assert str(d) in str(area), "o teste não pode usar o catálogo de verdade"
    area.mkdir(parents=True)
    lista = [{"arquivo": n, "caminho": str(raw_falso(pasta, n)), "aves": [{"caixa": [0, 0, 9, 9], "sugestoes": []}],
              "local_foto": (gps or {}).get(n)} for n in nomes]
    (area / "resultados.json").write_text(json.dumps({"pasta": str(pasta), "fotos": lista, "local": local}), encoding="utf-8")
    return str(pasta)


@teste
@com_catalogo_temporario
def subpastas_herdam_o_local(d):
    ab = lambda c: C.Pasta(c, TAX)
    gps = {"uf": "SP", "uf_nome": "São Paulo", "municipio": "Campinas", "rotulo": "Campinas - SP"}
    ouro = {"uf": "MG", "uf_nome": "Minas Gerais", "municipio": "Ouro Preto", "rotulo": "Ouro Preto - MG", "fonte": "digitado"}
    dia1 = subpasta_de_teste(d, "Dia 1", ["a.CR3", "g.CR3"], gps={"g.CR3": gps})
    neta = subpasta_de_teste(d, "Dia 1/Tarde", ["t.CR3"])
    propria = subpasta_de_teste(d, "Própria", ["p.CR3"])
    filha = subpasta_de_teste(d, "Própria/Filha", ["f.CR3"])
    antiga = subpasta_de_teste(d, "Antiga", ["v.CR3"], local=ouro)  # escolhido só na identificação
    refeita = subpasta_de_teste(d, "Refeita", ["r.CR3"], local={**ouro, "fonte": "herdado"})
    ab(propria).definir_local({"texto": "Belo Horizonte MG"})
    app = C.Catalogo.__new__(C.Catalogo)
    app.tax, app.config, app._salvar = TAX, {}, lambda: None
    app.atual = ab(str(d / "fotos"))  # a pasta de cima não tem fotos nem identificação
    rot = lambda c: {f["arquivo"]: (f["local_usado"] or {}).get("rotulo") for f in ab(c).estado()["fotos"]}
    assert rot(refeita) == {"r.CR3": None}, "herança que não existe mais não vale"

    v = app.definir_local({"texto": "Leandro Ferreira MG", "previa": True})
    assert (v["fotos"], v["pastas"], v["proprias"]) == (3, 3, 2) and rot(dia1)["a.CR3"] is None, v
    r = app.definir_local({"texto": "Leandro Ferreira MG"})
    nomes = lambda cs: sorted(Path(c).name for c in cs)
    assert r["ok"] and nomes(r["herdaram"]) == ["a.CR3", "r.CR3", "t.CR3"], r["herdaram"]
    LF, BH = "Leandro Ferreira - MG", "Belo Horizonte - MG"
    assert rot(dia1) == {"a.CR3": LF, "g.CR3": "Campinas - SP"} and rot(neta) == {"t.CR3": LF}
    assert rot(propria) == {"p.CR3": BH} and rot(filha) == {"f.CR3": BH}, "herda da mais próxima"
    assert rot(antiga) == {"v.CR3": "Ouro Preto - MG"} and rot(refeita) == {"r.CR3": LF}
    assert sorted(ab(dia1).estado()["local_por_gravar"]) == ["a.CR3"]
    for c in (dia1, neta, refeita):
        ab(c)._gravar(None)
    xt = Path(neta) / "t.xmp"
    assert sorted(hs(xt)) == sorted(LOCAL) and not (Path(dia1) / "g.xmp").exists()

    p = ab(dia1)  # escolher o mesmo local na subpasta: continua herdando
    p.definir_local({"texto": "Leandro Ferreira MG"})
    assert not p.arq_local.exists() and p.local_manual["herdado_de"] == str(d / "fotos")
    p.definir_local({"texto": "Campinas SP"})  # local próprio; a neta passa a herdar dela
    assert rot(neta) == {"t.CR3": "Campinas - SP"}
    p.definir_local({"texto": ""})  # tirou o próprio: volta a herdar
    assert rot(dia1)["a.CR3"] == LF and rot(neta) == {"t.CR3": LF} and not ab(neta)._a_gravar()
    ab(antiga).definir_local({"texto": ""})
    assert rot(antiga) == {"v.CR3": LF}, "tirou o da identificação: herda"
    ab(antiga)._gravar(None)

    # com as subpastas juntas na tela (⧉): marca na pasta de cima e as outras herdam
    app.atual = C.Visao(str(d / "fotos"), TAX)
    r = app.definir_local({"texto": "Campinas SP"})
    usados = {f["arquivo"]: f["local_usado"]["rotulo"] for f in r["fotos"]}
    assert usados[str(Path("Própria/p.CR3"))] == BH and usados[str(Path("Dia 1/a.CR3"))] == "Campinas - SP", usados
    app.definir_local({"texto": "Leandro Ferreira MG"})
    app.atual = ab(str(d / "fotos"))
    v = app.definir_local({"texto": "", "previa": True})
    r = app.definir_local({"texto": ""})
    assert nomes(r["herdaram"]) == ["a.CR3", "r.CR3", "t.CR3", "v.CR3"] and v["fotos"] == 4, (v, r["herdaram"])
    ab(neta)._gravar(None)
    assert not hs(xt) and rot(propria) == {"p.CR3": BH}, hs(xt)


@teste
@com_catalogo_temporario
def estrela_nao_apaga_o_local_ja_gravado(d):
    p = pasta_de_teste(d, ["a.CR3"])
    c = next(iter(p.por_caminho))
    p.definir_local({"texto": "Leandro Ferreira MG"})
    p.decisoes[c] = JOAO
    p._gravar(None)
    p.arq_local.unlink()  # a pasta ficou sem local (sem a pessoa mandar tirar)
    p = C.Pasta(p.pasta, TAX)
    p.decisoes[c] = JOAO
    p.definir_estrelas({"arquivos": ["a.CR3"], "estrelas": 4})
    p._gravar({c})
    x = Path(c).with_suffix(".xmp")
    assert LOCAL[-1] in hs(x) and ler_xmp(x)[1] == 4, hs(x)
    p.definir_local({"texto": ""})  # agora mandou tirar
    p._gravar({c})
    assert LOCAL[-1] not in hs(x), hs(x)


@teste
@com_catalogo_temporario
def fila_de_gravacao(d):
    p = pasta_de_teste(d, [f"f{i}.CR3" for i in range(12)])
    app = C.Catalogo.__new__(C.Catalogo)
    import threading

    app.tax, app.atual, app.grav_trava = TAX, p, threading.Lock()
    app.grav_fila, app.grav_agora, app.grav_rodando, app.grav_feitas, app.grav_n, app.grav_erro = {}, [], False, [], 0, None
    nomes = [f["arquivo"] for f in p.por_caminho.values()]
    p.definir_estrelas({"arquivos": nomes, "estrelas": 3})

    def esperar():
        fim = time.time() + 60
        while app.gravando() and time.time() < fim:
            time.sleep(0.05)
        assert not app.gravando(), "a fila não terminou"

    C.programa_de_fotos_aberto = lambda: True  # programa de fotos aberto: não grava e avisa
    app.gravar_auto({"caminhos": list(p.por_caminho)})
    esperar()
    assert app.grav_erro and not list(Path(p.pasta).glob("*.xmp")) and len(p._a_gravar()) == 12
    C.programa_de_fotos_aberto = lambda: False
    t0 = time.time()
    app.gravar_auto({"caminhos": list(p.por_caminho) + [str(d / "fora.CR3")]})
    assert time.time() - t0 < 0.3, "quem clica não pode esperar a gravação"
    app.atual = None  # a pessoa trocou de pasta no meio
    time.sleep(0.5)
    app.atual = C.Pasta(p.pasta, TAX)  # e voltou
    esperar()
    assert len(list(Path(p.pasta).glob("*.xmp"))) == 12 and not (d / "fora.xmp").exists()
    assert all(ler_xmp(x)[1] == 3 for x in list(Path(p.pasta).glob("*.xmp"))[:2])
    assert not C.Pasta(p.pasta, TAX)._a_gravar() and not app.atual._a_gravar()
    assert len(app.gravacao(0)["feitas"]) >= 12


def catalogo_de_teste(p):
    import threading

    app = C.Catalogo.__new__(C.Catalogo)
    app.tax, app.atual, app.grav_trava, app.job = TAX, p, threading.Lock(), None
    app.grav_fila, app.grav_agora, app.grav_rodando, app.grav_feitas, app.grav_n, app.grav_erro = {}, [], False, [], 0, None
    return app


@teste
@com_catalogo_temporario
def deletar_para_descartadas(d):
    p = pasta_de_teste(d, ["a.CR3", "b.CR3", "b.JPG", "c.CR3"])
    pasta, app = Path(p.pasta), catalogo_de_teste(p)
    cam = lambda n: str(pasta / n)
    for n in ("a.xmp", "a.CR3.xmp", "b.xmp", "c.xmp"):
        (pasta / n).write_text("x " + n, encoding="utf-8")
    antes = sha(pasta / "a.CR3")
    p.decidir(dict(JOAO, arquivos=["a.CR3", "b.JPG"]))
    p.gravadas = {cam("b.JPG"): {"tags": ["Aves"]}, cam("b.CR3"): {"tags": ["Aves"]}}
    C.salvar_json(p.arq_grav, p.gravadas)
    app.grav_fila = {(p.pasta, cam("a.CR3")): None, (p.pasta, cam("c.CR3")): None}

    C.programa_de_fotos_aberto = lambda: True  # programa de fotos aberto: não deleta
    assert not app.deletar({"caminhos": [cam("a.CR3")], "destino": "descartadas"})["ok"] and (pasta / "a.CR3").exists()
    C.programa_de_fotos_aberto = lambda: False
    fora = raw_falso(d, "fora.CR3")  # foto que não está na tela: não deleta
    assert not app.deletar({"caminhos": [str(fora)], "destino": "descartadas"})["ok"] and fora.exists()

    r = app.deletar({"caminhos": [cam("a.CR3"), cam("b.CR3")], "destino": "descartadas"})
    desc = pasta / "Descartadas"
    assert r["ok"] and len(r["feitas"]) == 2 and not r["erros"], r
    assert sorted(x.name for x in desc.iterdir()) == ["a.CR3", "a.CR3.xmp", "a.xmp", "b.CR3", "b.xmp"]
    assert sha(desc / "a.CR3") == antes and (desc / "b.xmp").read_text(encoding="utf-8") == "x b.xmp"
    assert sorted(x.name for x in pasta.iterdir() if x.is_file()) == ["b.JPG", "c.CR3", "c.xmp"]
    assert r["sem_xmp"] == [cam("b.JPG")] and cam("b.JPG") not in C.ler_json(p.arq_grav, {})  # a outra do par
    assert [k[1] for k in app.grav_fila] == [cam("c.CR3")]
    for q in (p, C.Pasta(p.pasta, TAX)):  # some da tela, também ao reabrir
        e = q.estado()
        assert [f["arquivo"] for f in e["fotos"]] == ["b.JPG", "c.CR3"] and e["novas"] == 0
    assert C.catalogo._resumo(p.pasta)["decididas"] == 1 and not C.catalogo._resumo(p.pasta)["pode_juntar"]
    assert not C.tem_subpastas(p.pasta)  # Descartadas não entra no ⧉

    raw_falso(pasta, "a.CR3").write_bytes(b"outra")  # mesmo nome: nada é substituído
    (pasta / "a.xmp").write_text("novo", encoding="utf-8")
    app.atual = p = C.Pasta(p.pasta, TAX)
    assert p.estado()["fotos"][0]["decisao"]["nome"] == JOAO["nome"], "voltou para a pasta: volta com a decisão"
    r = app.deletar({"caminhos": [cam("a.CR3")], "destino": "descartadas"})
    assert r["feitas"] and sha(desc / "a.CR3") == antes and (desc / "a_2.CR3").read_bytes() == b"outra"
    assert (desc / "a_2.xmp").read_text(encoding="utf-8") == "novo" and (desc / "a.xmp").read_text(encoding="utf-8") == "x a.xmp"

    if os.name != "nt":  # no Linux, arquivo aberto por outro programa pode ser movido (não fica preso)
        return
    with open(cam("c.CR3"), "rb"):  # arquivo em uso: fica tudo no lugar
        r = app.deletar({"caminhos": [cam("c.CR3")], "destino": "descartadas"})
    assert not r["feitas"] and len(r["erros"]) == 1 and (pasta / "c.CR3").exists() and (pasta / "c.xmp").exists()


@teste
@com_catalogo_temporario
def deletar_para_lixeira(d):
    import descartar
    import taxonomia

    p = pasta_de_teste(d, ["a.CR3", "b.CR3", "ç ã.CR3"])
    pasta, app = Path(p.pasta), catalogo_de_teste(p)
    (pasta / "a.xmp").write_text("x", encoding="utf-8")
    cs = [str(pasta / n) for n in ("a.CR3", "ç ã.CR3")]
    tinha = descartar.tem_lixeira
    try:
        descartar.tem_lixeira = lambda x: False  # disco sem Lixeira: não apaga
        r = app.deletar({"caminhos": cs, "destino": "lixeira"})
        assert not r["feitas"] and len(r["erros"]) == 2 and (pasta / "a.CR3").exists() and (pasta / "a.xmp").exists()
    finally:
        descartar.tem_lixeira = tinha
    real, enviados = descartar.para_lixeira, []
    descartar.para_lixeira = lambda xs: enviados.append([x.name for x in xs]) or [x for x in xs if x.name == "ç ã.CR3"]
    try:  # uma não foi: o .xmp dela também não vai
        (pasta / "ç ã.xmp").write_text("x", encoding="utf-8")
        r = descartar.deletar([Path(c) for c in cs], "lixeira")
        assert enviados == [["a.CR3", "ç ã.CR3"], ["ç ã.CR3"], ["a.xmp"]] and [f.name for f in r["feitas"]] == ["a.CR3"] and len(r["erros"]) == 1
    finally:
        descartar.para_lixeira = real
    if taxonomia.tem_lixeira(pasta):  # de verdade, com arquivos criados aqui
        r = app.deletar({"caminhos": cs, "destino": "lixeira"})
        assert len(r["feitas"]) == 2 and sorted(x.name for x in pasta.iterdir()) == ["b.CR3"], r


@teste
@com_catalogo_temporario
def deletar_pasta_inteira_para_a_lixeira(d):
    import descartar
    import taxonomia

    p = pasta_de_teste(d, ["a.CR3", "b.CR3"])
    pasta, app, K = Path(p.pasta), catalogo_de_teste(p), C.catalogo
    p.decidir(dict(JOAO, arquivos=["a.CR3"]))
    app.config, app.fila, app.cl_job, app.cl_fila = {}, [], None, []
    raiz = Path(K.normalizar(str(pasta.parent)))
    vizinha = raiz / (pasta.name + " 2")  # começa com o mesmo nome: não pode ser tocada
    vizinha.mkdir()
    (vizinha / "fica.CR3").write_bytes(b"1")
    (pasta / "Sub").mkdir()
    for n in ("a.xmp", "v.mp4", "nota.txt", "desktop.ini", "Sub/c.jpg"):
        (pasta / n).write_bytes(b"12345")
    alvo = {"caminho": str(pasta)}
    arq, real = K.ARQ_CONFIG, (descartar.para_lixeira, taxonomia.tem_lixeira, taxonomia.espaco_lixeira)
    K.ARQ_CONFIG = K.PASTA_CATALOGO / "config.json"  # nunca o config de verdade
    guardada = d / "na_lixeira"
    try:
        for raizes in ([str(pasta)], [str(raiz), str(pasta / "Sub")], [str(vizinha)]):  # a própria raiz, uma raiz dentro, fora do menu
            app.config["raizes"] = raizes
            assert not app.deletar_pasta_info(alvo)["ok"], raizes
        app.config.update(raizes=[str(raiz)], ultima=str(pasta / "Sub"))
        taxonomia.tem_lixeira = lambda x: False
        assert "Lixeira" in app.deletar_pasta_info(alvo)["erro"]
        taxonomia.tem_lixeira = lambda x: True
        taxonomia.espaco_lixeira = lambda x: 3  # não cabe
        assert "cabem" in app.deletar_pasta_info(alvo)["erro"]
        taxonomia.espaco_lixeira = lambda x: None
        app.job = {"rodando": True, "pasta": str(pasta / "Sub")}
        assert "identificada" in app.deletar_pasta_info(alvo)["erro"]
        app.job = None
        i = app.deletar_pasta_info(alvo)
        q = i["resumo"]
        assert i["ok"] and (q["fotos"], q["videos"], q["xmp"], q["outros"], q["subpastas"]) == (3, 1, 1, 1, 1), i
        descartar.para_lixeira = lambda xs: [os.rename(x, guardada) for x in xs] and []
        assert not app.deletar_pasta(alvo)["ok"] and pasta.is_dir()  # sem o que a pessoa viu na pergunta: não apaga
        (pasta / "nova.CR3").write_bytes(b"1")
        assert "mudou" in app.deletar_pasta({**alvo, "resumo": q})["erro"] and pasta.is_dir()
        q = app.deletar_pasta_info(alvo)["resumo"]
        antes = {str(x.relative_to(K.PASTA_CATALOGO)) for x in (K.PASTA_CATALOGO / "pastas").rglob("*")}
        assert antes
        r = app.deletar_pasta({**alvo, "resumo": q})
        assert r["ok"] and not pasta.exists() and app.atual is None and (vizinha / "fica.CR3").exists(), r
        assert app.config["ultima"].lower() == str(raiz).lower()
        assert antes == {str(x.relative_to(K.PASTA_CATALOGO)) for x in (K.PASTA_CATALOGO / "pastas").rglob("*")}  # dados guardados
        os.rename(guardada, pasta)  # restaurada da Lixeira
        volta = {f["arquivo"]: f for f in C.Pasta(str(pasta), TAX).estado()["fotos"]}
        assert volta["a.CR3"]["decisao"]["cientifico"] == "Furnarius rufus" and not volta["b.CR3"].get("decisao")
        descartar.para_lixeira, taxonomia.tem_lixeira, taxonomia.espaco_lixeira = real
        if taxonomia.tem_lixeira(pasta):  # de verdade, com a pasta criada aqui
            q = app.deletar_pasta_info(alvo)["resumo"]
            r = app.deletar_pasta({**alvo, "resumo": q})
            assert r["ok"] and not pasta.exists() and vizinha.is_dir(), r
    finally:
        K.ARQ_CONFIG = arq
        descartar.para_lixeira, taxonomia.tem_lixeira, taxonomia.espaco_lixeira = real


@teste
def programas_abertos_lidos_do_sistema(d):
    nomes = C.processos_abertos()
    sistema = "explorer.exe" if os.name == "nt" else "systemd"  # um programa que sempre está aberto
    assert len(nomes) > 10 and sistema in nomes and any(n.startswith("python") for n in nomes), nomes
    t0 = time.time()
    C.processos_abertos()
    assert time.time() - t0 < 0.2, "ficou lento"


# ---------------------------------------------------------------- leitura

@teste
def estrelas_dos_varios_campos(d):
    assert estrelas_de({"XMP-microsoft:RatingPercent": 75}) == 4
    assert estrelas_de({"IFD0:RatingPercent": 99}) == 5
    assert estrelas_de({"XMP-xmp:Rating": -1}) == 0
    assert estrelas_de({}) is None
    assert estrelas_de({"XMP-acdsee:Rating": 2, "IFD0:Rating": 5}) == 2  # ordem de prioridade dos campos


@teste
def especie_das_tags_antigas_e_novas(d):
    e = especie_das_tags([VELHA], TAX)
    assert e and e["cientifico"] == "Stilpnia cayana", e
    e = especie_das_tags(["Biota/Animais/Aves/Passeriformes/Turdidae/Sabiá-laranjeira"], TAX)
    assert e and e["cientifico"] == "Turdus rufiventris", e
    assert especie_das_tags(["Brasil|Minas Gerais"], TAX) is None


# ---------------------------------------------------------------- busca

def foto(esp=None, sug=None, estrelas=None, local="Leandro Ferreira - MG", extras=None, aves=1, decisao=True, marcada=True):
    d = {"status": "confirmada", "cientifico": esp[0], "nome": esp[1], "familia": esp[2], "ordem": esp[3]} if esp and decisao else None
    cx = [0.1, 0.1, 0.5, 0.5] if marcada else None
    lista = [{"id": "1", "caixa": cx, "sugestoes": [sug] if sug else []}] + [{"id": str(i + 2), "caixa": cx, "sugestoes": []} for i in range(aves - 1)]
    return {"decisao": d, "aves": lista, "decisoes_extras": extras or {}, "estrelas": estrelas, "estrelas_xmp": None,
            "local_usado": {"rotulo": local, "municipio": local.split(" - ")[0], "uf_nome": "Minas Gerais", "uf": "MG"}}


PARDAL = ("Passer domesticus", "pardal", "Passeridae", "Passeriformes")
ROLINHA = ("Columbina talpacoti", "rolinha-roxa", "Columbidae", "Columbiformes")
BEIJA = ("Eupetomena macroura", "beija-flor-tesoura", "Trochilidae", "Apodiformes")


@teste
def busca_varios_termos_local_e_estrelas(d):
    c = lambda **k: C.criterios(k)
    duas = foto(PARDAL, aves=2, extras={"2": {"status": "confirmada", "cientifico": ROLINHA[0], "nome": ROLINHA[1],
                                              "familia": ROLINHA[2], "ordem": ROLINHA[3]}}, estrelas=4)
    so_pardal = foto(PARDAL, estrelas=2)
    beija_sp = foto(BEIJA, local="São Paulo - SP")
    assert C.casa_busca(duas, c(texto="pardal e rolinha"))
    assert not C.casa_busca(so_pardal, c(texto="pardal e rolinha"))
    assert C.casa_busca(duas, c(etiquetas=["pardal", "rolinha", "Leandro Ferreira"]))
    assert C.casa_busca(foto(BEIJA), c(texto="beija-flor em leandro ferreira"))
    assert not C.casa_busca(beija_sp, c(texto="beija-flor em leandro ferreira"))
    assert C.casa_busca(duas, c(texto="Columbidae"))  # família
    assert C.casa_busca(duas, c(estrelas=4, op=">=")) and not C.casa_busca(so_pardal, c(estrelas=4, op=">="))
    assert C.casa_busca(so_pardal, c(estrelas=2, op="=")) and C.casa_busca(so_pardal, c(estrelas=3, op="<="))
    assert C.casa_busca(duas, c(varias=True)) and not C.casa_busca(so_pardal, c(varias=True))
    pend = foto(decisao=False, sug={"cientifico": PARDAL[0], "nome": PARDAL[1], "familia": PARDAL[2], "ordem": PARDAL[3]})
    assert C.casa_busca(pend, c(texto="pardal")) and not C.casa_busca(pend, c(texto="pardal", situacao="confirmadas"))
    assert C.casa_busca(pend, c(situacao="pendentes")) and not C.casa_busca(duas, c(situacao="pendentes"))
    nada = foto(decisao=False, marcada=False, sug={"cientifico": PARDAL[0], "nome": PARDAL[1]})  # sem marcação: nada a fazer
    assert not C.casa_busca(nada, c(situacao="pendentes")) and not C.casa_busca(nada, c(situacao="confirmadas"))
    raw, jpg = dict(so_pardal, caminho="C:/x/a.CR3"), dict(so_pardal, caminho="C:/x/b.JPG")  # tipo de arquivo
    assert C.casa_busca(raw, c(tipo="raw")) and not C.casa_busca(jpg, c(tipo="raw"))
    assert C.casa_busca(jpg, c(tipo="jpg")) and not C.casa_busca(raw, c(tipo="jpg")) and C.casa_busca(raw, c(tipo="video"))
    # 2+ espécies: duas aves da MESMA espécie não contam
    dois_pardais = foto(PARDAL, aves=2, extras={"2": {"status": "confirmada", "cientifico": PARDAL[0], "nome": PARDAL[1]}})
    assert C.casa_busca(duas, c(especies=True)) and not C.casa_busca(so_pardal, c(especies=True))
    assert not C.casa_busca(dois_pardais, c(especies=True)) and C.casa_busca(dois_pardais, c(varias=True))


@teste
def colar_copia_com_xmp_sem_sobrescrever(d):
    """Colar: a foto vai com o .xmp; o original fica; colar de novo na mesma pasta vira _2; pasta não é colada."""
    import descartar
    origem, destino = d / "origem", d / "destino"
    origem.mkdir(); destino.mkdir()
    f = raw_falso(origem, "foto.CR3")
    (origem / "foto.xmp").write_text("tags", encoding="utf-8")
    (origem / "notas.txt").write_text("n", encoding="utf-8")
    r = descartar.colar([f, origem / "notas.txt"], destino)
    assert r["fotos"] == [destino / "foto.CR3"] and r["outros"] == 1 and not r["erros"]
    assert (destino / "foto.xmp").read_text(encoding="utf-8") == "tags" and f.exists()
    r = descartar.colar([f, origem / "foto.xmp", origem], destino)  # o .xmp junto não duplica; a pasta não vai
    assert r["fotos"] == [destino / "foto_2.CR3"] and r["outros"] == 0 and r["erros"]
    assert (destino / "foto_2.xmp").exists() and sha(destino / "foto.CR3") == sha(f)


@teste
def renomear_e_mover_pasta_leva_o_catalogo(d):
    """Pasta renomeada/movida: área de dados (dela e das subpastas) com o nome novo, caminhos trocados
    dentro dos .json (até em minúsculas), raízes e última pasta; pasta "Velha2" (mesmo começo) intacta."""
    import catalogo as K
    antes = K.PASTA_CATALOGO, K.ARQ_CONFIG
    K.PASTA_CATALOGO, K.ARQ_CONFIG = d / "cat", d / "cat" / "config.json"
    try:
        assert K.NOME_PROIBIDO.search("a\\b") and K.NOME_PROIBIDO.search("a/b") and not K.NOME_PROIBIDO.search("Dia 1")
        fotos = d / "fotos"
        velha, sub, outra = fotos / "Velha", fotos / "Velha" / "Dia 1", fotos / "Velha2"
        for p in (sub, outra):
            p.mkdir(parents=True)
        V, S, O = (K.normalizar(str(p)) for p in (velha, sub, outra))
        for pasta, nome in ((V, "a.CR3"), (S, "b.CR3"), (O, "c.CR3")):
            area = K.pasta_dados(pasta)
            area.mkdir(parents=True)
            foto = pasta + os.sep + nome
            (area / "confirmacoes.json").write_text(json.dumps({foto: {"status": "confirmada"}}), encoding="utf-8")
            (area / "dentro_das_fotos.json").write_text(json.dumps({foto.lower(): {"estrelas": 1}}), encoding="utf-8")
            (area / "resultados.json").write_text(json.dumps({"fotos": [{"caminho": foto, "previa": "previas/x.jpg"}]}), encoding="utf-8")
        K.salvar_config({"raizes": [K.normalizar(str(fotos))], "ultima": S})
        nova = K.normalizar(str(fotos / "Nova"))
        os.rename(V, nova)
        assert K.migrar_dados(V, nova) == 2
        N, NS = nova, nova + os.sep + "Dia 1"
        assert not K.pasta_dados(V).exists() and not K.pasta_dados(S).exists()
        conf = json.loads((K.pasta_dados(NS) / "confirmacoes.json").read_text(encoding="utf-8"))
        assert list(conf) == [NS + os.sep + "b.CR3"], conf
        dentro = json.loads((K.pasta_dados(N) / "dentro_das_fotos.json").read_text(encoding="utf-8"))
        assert list(dentro) == [(N + os.sep + "a.CR3").lower()], dentro
        res = json.loads((K.pasta_dados(N) / "resultados.json").read_text(encoding="utf-8"))
        assert res["fotos"][0] == {"caminho": N + os.sep + "a.CR3", "previa": "previas/x.jpg"}
        assert K.ler_config()["ultima"] == NS
        intacta = json.loads((K.pasta_dados(O) / "confirmacoes.json").read_text(encoding="utf-8"))
        assert list(intacta) == [O + os.sep + "c.CR3"]  # "Velha2" começa igual, mas é outra pasta
        # mover para dentro de outra pasta (mesmo disco)
        destino = K.normalizar(str(outra / "Nova"))
        os.rename(N, destino)
        assert K.migrar_dados(N, destino) == 2
        conf = json.loads((K.pasta_dados(destino + os.sep + "Dia 1") / "confirmacoes.json").read_text(encoding="utf-8"))
        assert list(conf) == [destino + os.sep + "Dia 1" + os.sep + "b.CR3"]
    finally:
        K.PASTA_CATALOGO, K.ARQ_CONFIG = antes


@teste
def restaurar_de_descartadas(d):
    """Foto deletada para "Descartadas" volta com o .xmp; nome ocupado na pasta de cima vira _2 (nada sobrescrito)."""
    import descartar
    f = raw_falso(d, "foto.CR3")
    (d / "foto.xmp").write_text("x", encoding="utf-8")
    assert descartar.deletar([f], "descartadas")["feitas"] == [f]
    la = d / "Descartadas" / "foto.CR3"
    assert la.exists() and (d / "Descartadas" / "foto.xmp").exists()
    f.write_bytes(b"outra")  # outra foto com o mesmo nome apareceu
    r = descartar.restaurar([la])
    assert r["feitas"] == [la] and not r["erros"]
    assert (d / "foto_2.CR3").exists() and (d / "foto_2.xmp").exists() and f.read_bytes() == b"outra"
    assert descartar.restaurar([d / "foto.CR3"])["erros"]  # fora de Descartadas: recusa


@teste
def mover_fotos_leva_o_catalogo(d):
    """Foto movida para outra pasta: vai com o .xmp; nome ocupado vira _2; decisão, estrelas e o registro
    da identificação (com prévia e vetor) vão para a área da pasta nova; na antiga ela fica "fora"."""
    import numpy as np
    import catalogo as K
    import descartar
    antes = K.PASTA_CATALOGO, K.ARQ_CONFIG
    K.PASTA_CATALOGO, K.ARQ_CONFIG = d / "cat", d / "cat" / "config.json"
    try:
        A, B = d / "A", d / "B"
        A.mkdir(); B.mkdir()
        f = raw_falso(A, "foto.CR3")
        (A / "foto.xmp").write_text("x", encoding="utf-8")
        raw_falso(B, "foto.CR3")  # já existe uma com o mesmo nome em B
        b_velha = B / "velha.CR3"
        raw_falso(B, "velha.CR3")
        da, db = K.pasta_dados(str(A)), K.pasta_dados(str(B))
        (da / "previas").mkdir(parents=True); db.mkdir(parents=True)
        (da / "previas" / "foto.jpg").write_bytes(b"jpg")
        reg = {"arquivo": "foto.CR3", "caminho": str(f), "data": "2026-01-02T10:00:00", "grupo": 3, "previa": "previas/foto.jpg"}
        (da / "resultados.json").write_text(json.dumps({"fotos": [reg]}), encoding="utf-8")
        np.save(da / "vetores.npy", np.ones((1, 4), "float32"))
        (da / "confirmacoes.json").write_text(json.dumps({str(f): {"status": "confirmada", "nome": "tuim"}}), encoding="utf-8")
        (da / "estrelas.json").write_text(json.dumps({str(f): 4}), encoding="utf-8")
        (da / "gravadas.json").write_text(json.dumps({str(f): {"xmp": str(A / "foto.xmp")}}), encoding="utf-8")
        velho_reg = {"arquivo": "velha.CR3", "caminho": str(b_velha), "data": "2026-01-03T10:00:00"}
        (db / "resultados.json").write_text(json.dumps({"fotos": [velho_reg]}), encoding="utf-8")
        np.save(db / "vetores.npy", np.zeros((1, 4), "float32"))
        r = descartar.mover([f], B)
        assert not r["erros"] and len(r["feitas"]) == 1, r
        novo = r["feitas"][0][1]
        assert novo == B / "foto_2.CR3" and (B / "foto_2.xmp").exists() and not f.exists() and not (A / "foto.xmp").exists()
        K.levar_dados_fotos([(str(f), str(novo))])
        conf = json.loads((db / "confirmacoes.json").read_text(encoding="utf-8"))
        assert conf == {str(novo): {"status": "confirmada", "nome": "tuim"}}, conf
        assert json.loads((db / "estrelas.json").read_text(encoding="utf-8")) == {str(novo): 4}
        assert json.loads((db / "gravadas.json").read_text(encoding="utf-8")) == {str(novo): {"xmp": str(B / "foto_2.xmp")}}
        res = json.loads((db / "resultados.json").read_text(encoding="utf-8"))
        assert [x["arquivo"] for x in res["fotos"]] == ["foto_2.CR3", "velha.CR3"]  # pela data
        assert res["fotos"][0]["previa"] == "previas/foto_2.jpg" and res["fotos"][0]["grupo"] is None
        assert (db / "previas" / "foto_2.jpg").exists()
        V = np.load(db / "vetores.npy")
        assert V.shape == (2, 4) and V[0].sum() == 4 and V[1].sum() == 0
        assert str(f) in K.fotos_fora(da)  # na pasta antiga ela fica fora (se voltar, volta com tudo)
    finally:
        K.PASTA_CATALOGO, K.ARQ_CONFIG = antes


@teste
def pasta_do_resultado_igual_a_ler_tudo(d):
    """Atalho que lê só o começo do resultados.json: mesmo resultado que ler o arquivo todo, também
    com aspas, acento e barra no caminho, BOM, e "pasta" fora do começo (lê tudo)."""
    import catalogo as K
    casos = [r'C:\Fotos\Ação "teste" \ dia 1', "D:\\Viagem\\São João", "C:\\x"]
    for i, p in enumerate(casos):
        for ascii_ in (True, False):
            a = d / f"r{i}{ascii_}.json"
            a.write_text(json.dumps({"pasta": p, "fotos": [{"x": 1}] * 50}, ensure_ascii=ascii_, indent=1), encoding="utf-8")
            assert K.pasta_do_resultado(a) == p, (p, K.pasta_do_resultado(a))
    b = d / "bom.json"
    b.write_text("\ufeff" + json.dumps({"pasta": casos[1]}), encoding="utf-8")
    assert K.pasta_do_resultado(b) == casos[1]
    c = d / "fora.json"
    c.write_text(json.dumps({"local": None, "pasta": casos[0]}), encoding="utf-8")
    assert K.pasta_do_resultado(c) == casos[0]
    assert K.pasta_do_resultado(d / "nao_existe.json") is None


@teste
def filtro_pela_classificacao_casa_o_nivel_exato(d):
    """Tags do cabeçalho: "genero:Ara" pega a arara e não a Aratinga nem a Tangara; família, ordem,
    classe e espécie também pelo nível exato; junto com texto e outras etiquetas (todas precisam bater)."""
    from confirmar import casa_busca, criterios
    def foto(cient, nome, familia, ordem, status="confirmada"):
        dec = {"status": status, "cientifico": cient, "nome": nome, "familia": familia, "ordem": ordem}
        return {"caminho": f"C:\\x\\{nome}.CR3", "decisao": dec, "aves": [{"caixa": [0, 0, 1, 1], "id": "1"}], "estrelas": None}
    fotos = [foto("Ara ararauna", "arara-canindé", "Psittacidae", "Psittaciformes"),
             foto("Aratinga auricapillus", "jandaia-de-testa-vermelha", "Psittacidae", "Psittaciformes"),
             foto("Tangara cayana", "saíra-amarela", "Thraupidae", "Passeriformes"),
             foto("Megarynchus pitangua", "neinei", "Tyrannidae", "Passeriformes")]
    quem = lambda **k: [f["decisao"]["nome"] for f in fotos if casa_busca(f, criterios(k))]
    assert quem(etiquetas=["genero:Ara"]) == ["arara-canindé"]
    assert quem(etiquetas=["familia:Psittacidae"]) == ["arara-canindé", "jandaia-de-testa-vermelha"]
    assert quem(etiquetas=["ordem:passeriformes"]) == ["saíra-amarela", "neinei"]  # sem diferença de maiúsculas
    assert quem(etiquetas=["especie:Megarynchus pitangua"]) == ["neinei"]
    assert quem(etiquetas=["classe:Aves"]) == [f["decisao"]["nome"] for f in fotos]
    assert quem(etiquetas=["ordem:Passeriformes", "saira"]) == ["saíra-amarela"]  # com outra etiqueta de texto
    assert quem(etiquetas=["ordem:Passeriformes"], situacao="confirmadas") == ["saíra-amarela", "neinei"]
    assert quem(texto="ara") != ["arara-canindé"]  # o texto livre continua por pedaço (por isso a etiqueta de nível)
    # Pendentes: só se a espécie for a 1ª opção da lista que a tela mostra (a da sequência vale mais que a da foto)
    from confirmar import primeiras_opcoes
    neinei = {"cientifico": "Megarynchus pitangua", "nome": "neinei", "familia": "Tyrannidae", "ordem": "Passeriformes", "score": 0.6}
    bentevi = {"cientifico": "Pitangus sulphuratus", "nome": "bem-te-vi", "familia": "Tyrannidae", "ordem": "Passeriformes", "score": 0.3}
    def pend(nome, sugs, grupo=None):
        return {"caminho": f"C:\\x\\{nome}.CR3", "arquivo": f"{nome}.CR3", "decisao": None, "grupo": grupo, "sugestoes": sugs,
                "aves": [{"caixa": [0, 0, 1, 1], "id": "1", "sugestoes": sugs}], "estrelas": None}
    est = {"fotos": [pend("p1", [neinei, bentevi]), pend("p2", [bentevi, neinei]),
                     pend("s1", [neinei, bentevi], grupo=7), pend("s2", [bentevi], grupo=7)],
           "sequencias": {"7": {"fotos": ["s1.CR3", "s2.CR3"], "sugestoes": [bentevi, neinei]}}}
    prim = primeiras_opcoes(est)
    achou = [f["arquivo"] for f in est["fotos"] if casa_busca(f, criterios({"etiquetas": ["especie:Megarynchus pitangua"]}), prim.get(f["caminho"]))]
    assert achou == ["p1.CR3"], achou  # p2: neinei em 2º; s1: a sequência mostra bem-te-vi em 1º
    assert not [f for f in est["fotos"] if casa_busca(f, criterios({"etiquetas": ["especie:Megarynchus pitangua"], "situacao": "confirmadas"}), prim.get(f["caminho"]))]
    # sequência com uma foto já confirmada: as outras abrem com a mesma espécie
    est["fotos"][3]["decisao"] = dict(neinei, status="confirmada", em="2026-12-07T10:00:00")
    prim = primeiras_opcoes(est)
    achou = [f["arquivo"] for f in est["fotos"] if casa_busca(f, criterios({"etiquetas": ["especie:Megarynchus pitangua"]}), prim.get(f["caminho"]))]
    assert achou == ["p1.CR3", "s1.CR3", "s2.CR3"], achou
    # ...mas só do mesmo grupo: o nome da pessoa confirmada numa foto não passa para o inseto da foto seguinte
    besouro = {"cientifico": "Coytiera marginicollis", "nome": "besouro", "grupo": "insetos", "score": 0.11}
    seq = [dict(pend(n, [besouro], grupo=8), aves=[{"caixa": [0, 0, 1, 1], "id": "1", "grupo": "insetos", "sugestoes": [besouro]}]) for n in ("i1", "i2")]
    seq[0]["decisao"] = {"status": "confirmada", "em": "2026-12-27T18:00:00", "cientifico": "Ana Teste", "nome": "Ana Teste", "grupo": "pessoas"}
    prim = primeiras_opcoes({"fotos": seq, "sequencias": {"8": {"fotos": ["i1.CR3", "i2.CR3"], "sugestoes": [besouro]}}})
    assert [e["nome"] for e in prim["C:\\x\\i2.CR3"]] == ["besouro"], prim


@teste
def gravacao_da_pessoa_passa_na_frente_da_de_fundo(d):
    """Troca automática da árvore de tags (centenas de fotos, fila de fundo) não pode atrasar o ✓
    que a pessoa acabou de dar: ele vai para a frente; o de fundo não empurra ninguém para trás."""
    import threading, types
    from confirmar import Catalogo
    f = types.SimpleNamespace(grav_trava=threading.Lock(), grav_fila={}, grav_rodando=True, grav_agora=[])
    f.gravando = lambda pasta=None: len(f.grav_fila)
    p = lambda n: str(d / f"f{n}.CR3")
    Catalogo.gravar_auto(f, {"caminhos": [p(i) for i in range(5)], "fundo": True})
    Catalogo.gravar_auto(f, {"caminhos": [p(9)]})          # o ✓ da pessoa
    Catalogo.gravar_auto(f, {"caminhos": [p(2), p(7)], "fundo": True})  # fundo de novo: 2 fica onde estava
    ordem = [c for _, c in f.grav_fila]
    assert ordem == [p(9), p(0), p(1), p(2), p(3), p(4), p(7)], ordem
    Catalogo.gravar_auto(f, {"caminhos": [p(3), p(8)]})     # outra ação: 3 sai do meio e vai para a frente
    assert [c for _, c in f.grav_fila][:3] == [p(3), p(8), p(9)]
    assert len(f.grav_fila) == 8


@teste
def gravar_espera_arquivo_aberto_por_outro(d):
    """No Windows, trocar um arquivo que outro programa está lendo dá "Acesso negado". A gravação
    espera um instante e consegue (antes: erro e a decisão não era salva)."""
    import threading
    import catalogo as K
    from confirmar import salvar_json
    arq = d / "confirmacoes.json"
    arq.write_text("{}", encoding="utf-8")
    aberto = threading.Event()

    def segurar():
        with open(arq, "rb"):
            aberto.set()
            time.sleep(0.25)
    th = threading.Thread(target=segurar)
    th.start()
    aberto.wait()
    salvar_json(arq, {"foto.CR3": {"status": "confirmada"}})  # tem de esperar o outro soltar
    th.join()
    assert json.loads(arq.read_text(encoding="utf-8")) == {"foto.CR3": {"status": "confirmada"}}
    assert not list(d.glob("*.tmp"))
    if os.name != "nt":  # no Linux, arquivo aberto não impede a troca
        return
    # arquivo preso o tempo todo: desiste com o erro (não fica esperando para sempre)
    tmp = d / "x.tmp"
    tmp.write_text("1", encoding="utf-8")
    with open(arq, "rb"):
        t0 = time.time()
        try:
            K.trocar_arquivo(tmp, arq)
            assert False, "deveria desistir"
        except PermissionError:
            assert time.time() - t0 < 3


@teste
def informacoes_autor_legenda_e_padrao(d):
    """Aba 📝: campos gravados no .xmp; o autor padrão só entra onde não há autor (nunca troca o de outra pessoa)."""
    from taxonomia import CAMPOS_INFO, ler_xmp_varios

    def info(x):
        i = {}
        ler_xmp(x, info=i)
        return i
    pad = {"autor": "Fulano de Tal", "copyright": "© 2026 Fulano"}
    # 1) foto sem autor: estrela + padrão
    a = raw_falso(d, "a.CR3")
    gravar_xmp(a, [], [], None, estrelas=2, mexer_tags=False, padrao=pad)
    assert info(d / "a.xmp") == pad, info(d / "a.xmp")
    # 2) foto de outra pessoa: o autor dela fica e o copyright padrão NÃO entra; os campos escolhidos
    #    entram (acento, vários autores)
    b = raw_falso(d, "b.CR3")
    exif(["-XMP-dc:Creator=Outra Pessoa", str(d / "b.xmp")])
    escolhidos = {"titulo": "Ninho", "legenda": "Casal levando  capim\npara o ninho", "lugar": "Serra do Cipó"}
    gravar_xmp(b, [], [], None, mexer_tags=False, info=escolhidos, padrao=pad)
    i = info(d / "b.xmp")
    assert i["autor"] == "Outra Pessoa" and "copyright" not in i, i
    assert i["legenda"] == "Casal levando capim para o ninho" and i["lugar"] == "Serra do Cipó", i
    gravar_xmp(b, [], [], None, mexer_tags=False, info={"autor": "Ana; Beto", "legenda": ""})
    i = info(d / "b.xmp")
    assert i["autor"] == "Ana; Beto" and "legenda" not in i and i["titulo"] == "Ninho", i
    # 3) nada a gravar: o padrão sozinho não cria .xmp
    c = raw_falso(d, "c.CR3")
    gravar_xmp(c, [], [], None, mexer_tags=False, padrao=pad)
    assert not (d / "c.xmp").exists(), "o padrão sozinho criou um .xmp"
    # 4) leitura em lote (painel) traz as informações
    lidos = ler_xmp_varios([d / "b.xmp"])
    assert next(iter(lidos.values()))["info"]["titulo"] == "Ninho"
    assert set(CAMPOS_INFO) == {"autor", "copyright", "titulo", "legenda", "lugar", "bandeira", "cor"}


@teste
def bandeira_e_cor_como_os_programas_de_fotos(d):
    """Bandeira (xmpDM:Pick + Good) e cor (xmp:Label em português + photoshop:LabelColor em inglês):
    gravadas e lidas como os programas de fotos; tirar apaga; a busca filtra."""
    from confirmar import casa_busca, criterios

    def campos(x):
        r = rodar_exiftool(["-j", "-n", "-G1", "-XMP-xmpDM:Pick", "-XMP-xmpDM:Good", "-XMP-xmp:Label", "-XMP-photoshop:LabelColor", str(x)])
        return {k.split(":")[1]: v for k, v in json.loads(r.stdout)[0].items() if ":" in k}

    def info(x):
        i = {}
        ler_xmp(x, info=i)
        return {k: i.get(k) for k in ("bandeira", "cor")}
    a = raw_falso(d, "a.CR3")
    gravar_xmp(a, [], [], None, mexer_tags=False, info={"bandeira": "1", "cor": "roxo"})
    c = campos(d / "a.xmp")
    assert c == {"Pick": 1, "Good": True, "Label": "Roxo", "LabelColor": "purple"}, c
    assert info(d / "a.xmp") == {"bandeira": "1", "cor": "roxo"}
    gravar_xmp(a, [], [], None, mexer_tags=False, info={"bandeira": "-1", "cor": ""})
    c = campos(d / "a.xmp")
    assert c == {"Pick": -1, "Good": False}, c
    gravar_xmp(a, [], [], None, mexer_tags=False, info={"bandeira": ""})
    assert campos(d / "a.xmp") == {"Pick": 0} and info(d / "a.xmp") == {"bandeira": None, "cor": None}
    # cor gravada em inglês por outro programa também é lida
    exif(["-XMP-xmp:Label=Green", str(d / "a.xmp")])
    assert info(d / "a.xmp")["cor"] == "verde"
    f = {"caminho": str(a), "aves": [], "bandeira": "1", "cor": "verde"}
    assert casa_busca(f, criterios({"bandeira": "1", "cor": "verde"}))
    assert not casa_busca(f, criterios({"bandeira": "-1"})) and not casa_busca(f, criterios({"cor": "sem"}))
    assert casa_busca({**f, "bandeira": None}, criterios({"bandeira": "0"}))


@teste
@com_catalogo_temporario
def informacoes_pela_pasta_e_regravacao(d):
    """Escolhidas na tela: ficam pendentes, são gravadas uma vez, e o que já foi gravado não volta à fila."""
    p = pasta_de_teste(d, ["x.CR3"])
    c = str(d / "fotos" / "x.CR3")
    p.definir_info([c], {"titulo": "Teste", "autor": "Eu"})
    assert [x[0] for x in p._a_gravar()] == [c] and p._a_gravar()[0][4] == {"titulo": "Teste", "autor": "Eu"}
    p._gravar({c})
    assert not p._a_gravar(), "ficou pendente depois de gravar"
    assert p.info_foto(c)["valores"]["titulo"] == "Teste"


@teste
def janela_de_pasta_devolve_acentos(d):
    """O caminho escolhido na janela do Windows chega com os acentos (antes: "Jo�o" e "pasta não existe")."""
    import catalogo as K
    env = {k: os.environ.pop(k) for k in ("PYTHONUTF8", "PYTHONIOENCODING") if k in os.environ}
    try:
        nome = "C:/Fotos/João/Ação ç ñ ü"
        assert K._rodar_janela("import sys; print(sys.argv[1])", nome) == nome
    finally:
        os.environ.update(env)


@teste
def atualizacao_so_da_mesma_linha(d: Path):
    import atualizar
    linha, beta = atualizar.LINHA, atualizar.ACEITA_BETA
    try:
        atualizar.LINHA, atualizar.ACEITA_BETA = "v1", False
        s = atualizar.serve
        assert s({"tag_name": "v1.0.3"}) and s({"tag_name": "v1.0"})
        assert not s({"tag_name": "v2.0-beta.1", "prerelease": True})
        assert not s({"tag_name": "v2.0"}) and not s({"tag_name": "v10.0"})
        assert not s({"tag_name": "v1.1-beta", "prerelease": True})
        assert not s({"tag_name": "v1.0.4", "draft": True})
        atualizar.LINHA, atualizar.ACEITA_BETA = "v2", True
        assert s({"tag_name": "v2.0-beta.2", "prerelease": True}) and s({"tag_name": "v2.0"})
        assert not s({"tag_name": "v1.0.5"})
    finally:
        atualizar.LINHA, atualizar.ACEITA_BETA = linha, beta


@teste
@com_catalogo_temporario  # o aprendizado fica no catálogo: nunca no de verdade
def estrelas_automaticas_nitidez_raridade_e_aprendizado(d):
    """⭐ Classificar: foto nítida vale mais que a mesma tremida; ave grande mais que pequena; espécie rara
    no estado ou fora do resto do acervo é protegida; baixar a nota do programa sobe o limite da estrela."""
    import numpy as np
    from PIL import Image, ImageFilter
    import classificar as cl
    rng = np.random.default_rng(1)
    nitida = Image.fromarray((rng.random((600, 600)) * 255).astype("uint8")).filter(ImageFilter.GaussianBlur(1))
    tremida = nitida.filter(ImageFilter.GaussianBlur(6))
    q1 = cl.nota_qualidade(cl.medir(nitida, True), 0.1)
    q2 = cl.nota_qualidade(cl.medir(tremida, True), 0.1)
    assert q1 > q2 + 0.2, (q1, q2)
    assert cl.nota_qualidade(cl.medir(nitida, True), 0.2) > cl.nota_qualidade(cl.medir(nitida, True), 0.005)
    assert [cl.estrelas_da_nota(q, cl.LIMITES) for q in (0, 0.4, 0.5, 0.7, 0.8, 0.99)] == [0, 1, 2, 3, 4, 5]
    reg = {"Turdus rufiventris": 5000, "Rara rarissima": 3}
    assert cl.raridade({"cientifico": "Rara rarissima"}, reg, {"Rara rarissima"}) == "local"
    assert cl.raridade({"cientifico": "Turdus rufiventris"}, reg, set()) == "acervo"
    assert cl.raridade({"cientifico": "Turdus rufiventris"}, reg, {"Turdus rufiventris"}) is None
    cl.anotar_correcao("f", {"n": 5, "q": 0.9}, 1)  # aprendizado desligado: nada é guardado
    assert not cl.arq_aprendizado().exists() and cl.limites_aprendidos() == cl.LIMITES
    antes, cl.APRENDER = cl.APRENDER, True
    try:
      assert cl.limites_aprendidos() == cl.LIMITES  # sem correções
      for i in range(cl.MIN_EXEMPLOS):  # a pessoa baixou para 2★ fotos com nota 0,9 (o programa deu 5★)
          cl.anotar_correcao(f"f{i}", {"n": 5, "q": 0.9}, 2)
      lim = cl.limites_aprendidos()
      assert cl.estrelas_da_nota(0.9, lim) == 2 and cl.estrelas_da_nota(0.95, lim) >= 3, lim
      assert lim == sorted(lim)
    finally:
      cl.APRENDER = antes


# ---------------------------------------------------------------- execução

def rodar() -> dict:
    res = {}
    base = Path(tempfile.mkdtemp(prefix="bemtevi_testes_"))
    try:
        for f in TESTES:
            d = base / f.__name__
            d.mkdir()
            t0 = time.time()
            try:
                f(d)
                res[f.__name__] = {"ok": True, "s": round(time.time() - t0, 2)}
                print(f"  ✓ {f.__name__}")
            except Exception as e:
                res[f.__name__] = {"ok": False, "erro": f"{type(e).__name__}: {e}", "s": round(time.time() - t0, 2)}
                print(f"  ✗ {f.__name__}: {type(e).__name__}: {e}")
                if "-v" in sys.argv:
                    traceback.print_exc()
    finally:
        shutil.rmtree(base, ignore_errors=True)
    return res


@teste
def tags_de_outros_grupos_e_grupo_do_taxon(d: Path):
    """Mamífero/planta: árvore Biota|Reino|Classe|Ordem|Família|Gênero|Espécie (científica); ave igual a antes;
    o grupo sai da classificação do modelo (peixe sob "Metazoa" conta como animal)."""
    from grupos import grupo_do_taxon

    t = TAX.caminho_tags("Callithrix penicillata", "Callithrix penicillata", "Primates", "Callitrichidae",
                         "Animalia", "Mammalia", "Callithrix")
    assert t[-1] == "Biota|Animalia|Mammalia|Primates|Callitrichidae|Callithrix|Callithrix penicillata", t
    assert t[0] == "Biota" and len(t) == 7, t
    p = TAX.caminho_tags("Nymphaea elegans", "", "Nymphaeales", "Nymphaeaceae", "Plantae", "Magnoliopsida", "Nymphaea")
    assert p[-1] == "Biota|Plantae|Magnoliopsida|Nymphaeales|Nymphaeaceae|Nymphaea|Nymphaea elegans", p
    sem_classe = TAX.caminho_tags("Xus yus", "", "", "Xidae", "Fungi", "", "Xus")
    assert sem_classe[-1] == "Biota|Fungi|Xidae|Xus|Xus yus", sem_classe  # nível vazio é pulado
    assert TAX.caminho_tags("Turdus rufiventris")[2] == "Biota|Animalia|Aves"  # aves: como sempre
    assert grupo_do_taxon(["Animalia", "Chordata", "Mammalia", "Primates"]) == "mamiferos"
    assert grupo_do_taxon(["Metazoa", "Chordata", "Actinopterygii"]) == "peixes"
    assert grupo_do_taxon(["Plantae", "Tracheophyta", "Magnoliopsida"]) == "plantas"
    assert grupo_do_taxon(["Fungi", "Basidiomycota", "Agaricomycetes"]) == "fungos"
    assert grupo_do_taxon(["Animalia", "Chordata", "Aves"]) == "aves"
    # identificação parcial: a árvore termina no gênero / família / ordem
    g = TAX.caminho_tags("Nymphaea", "", "Nymphaeales", "Nymphaeaceae", "Plantae", "Magnoliopsida", "Nymphaea", "genero")
    assert g[-1] == "Biota|Plantae|Magnoliopsida|Nymphaeales|Nymphaeaceae|Nymphaea", g
    f = TAX.caminho_tags("Nymphaeaceae", "", "Nymphaeales", "Nymphaeaceae", "Plantae", "Magnoliopsida", "", "familia")
    assert f[-1] == "Biota|Plantae|Magnoliopsida|Nymphaeales|Nymphaeaceae", f
    o = TAX.caminho_tags("Primates", "", "Primates", "", "Animalia", "Mammalia", "", "ordem")
    assert o[-1] == "Biota|Animalia|Mammalia|Primates", o


@teste
def outros_grupos_lista_do_estado_depois_brasil(d: Path):
    """Outros grupos seguem a ordem das aves: lista do estado -> Brasil -> todas ("fora do esperado");
    dentro da lista as chances somam o mesmo que o grupo; espécie de fora muito provável vira aviso.
    Nomes do GBIF viram binômio (autor, subespécie e gênero sozinho não contam)."""
    import torch
    import regioes
    from bioclip_grupos import Classificador

    b = regioes.binomio
    assert b("Tapirira guianensis Aubl.") == "Tapirira guianensis"
    assert b("Myrcia DC. ex Guill.") is None and b("Rubiaceae") is None
    assert b("Equus ferus caballus L.") == "Equus ferus" and b("Salix x rubens") is None
    c = Classificador.__new__(Classificador)
    c.torch, c.limiar, c.conf_fora = torch, 0.05, 0.80
    c.nomes = [[["Plantae", "", "", "", "", "G", f"e{i}"], ""] for i in range(6)]
    c.grupo_de = ["plantas"] * 6
    c.listas = {"plantas": [("MG", torch.tensor([1])), ("Brasil", torch.tensor([1, 2, 3]))]}
    p = torch.tensor([0.0, 0.5, 0.2, 0.1, 0.1, 0.1])  # posição 0 = outro grupo
    q, info = c._na_lista(p, "plantas", 1, 6)
    assert info["lista"] == "MG" and abs(float(q[1:6].sum()) - 1.0) < 1e-6 and float(q[2]) == 0, (q, info)
    p = torch.tensor([0.0, 0.01, 0.3, 0.2, 0.0, 0.49])  # MG com 1% -> Brasil
    q, info = c._na_lista(p, "plantas", 1, 6)
    assert info["lista"] == "Brasil" and float(q[5]) == 0 and float(q[2]) > 0.3, (q, info)
    p = torch.tensor([0.0, 0.0, 0.01, 0.01, 0.0, 0.98])  # nenhuma lista -> todas, sem aviso
    q, info = c._na_lista(p, "plantas", 1, 6)
    assert info["lista"] == "fora do esperado" and torch.equal(q, p) and info["alerta_fora"] is None
    p = torch.tensor([0.0, 0.1, 0.0, 0.0, 0.0, 0.9])  # MG passa do limiar, mas a de fora tem 90%: aviso
    q, info = c._na_lista(p, "plantas", 1, 6)
    assert info["lista"] == "MG" and info["alerta_fora"] and info["alerta_fora"]["cientifico"] == "G e5", info
    c.listas = {}
    q, info = c._na_lista(p, "plantas", 1, 6)  # grupo sem lista: como antes
    assert torch.equal(q, p) and info["lista"] is None


@teste
def marcacoes_regras_de_tamanho_rosto_e_planta(d: Path):
    """Folha não vira a ave principal; rosto só onde há pessoa; flores da mesma planta viram uma marcação; a
    caixa do tamanho da foto dá lugar ao que está dentro; sequência junta a mesma espécie."""
    from datetime import timedelta

    import torch
    from PIL import Image

    import identificar as I
    import metadados
    import rostos

    img = Image.new("RGB", (1000, 1000))
    antes = I.detectar
    try:
        I.detectar = lambda det, im, conf: [([0, 0, 400, 400], 0.28), ([500, 500, 700, 700], 0.91)]
        r = I.recortar_aves(None, img, 0.25)
        assert len(r) == 1 and r[0][1] == 0.91, r  # a folha grande e fraca sai
        I.detectar = lambda det, im, conf: [([0, 0, 400, 400], 0.28)]
        assert I.recortar_aves(None, img, 0.25)[0][1] == 0.28  # sozinha, fica
        I.detectar = lambda det, im, conf: [([0, 0, 300, 300], 0.88), ([500, 500, 700, 700], 0.91)]
        assert I.recortar_aves(None, img, 0.25)[0][1] == 0.88  # duas certas: a principal é a maior
    finally:
        I.detectar = antes

    assert rostos._dentro((10, 10, 20, 20), (0, 0, 50, 50)) == 1 and rostos._dentro((10, 10, 20, 20), (60, 60, 90, 90)) == 0

    class Geral:
        def grupo_sem_aves(self, v, dica=None):
            return "plantas" if float(v[0]) > 0 else "insetos"

        def vetor(self, im):
            return torch.tensor([1.0, 0.0])

        def sugerir(self, v, k=1, dica=None):
            return [{"score": 0.1, "grupo": "insetos"}]

    flor = lambda cx, cf, v=(1.0, 0.0), rot="flower": {"rec": img, "conf": cf, "caixa": cx, "rot": rot, "vetor": torch.tensor(v)}
    img._bemtevi = {"moldura": None}
    out = I.arrumar_plantas([flor((0, 0, 100, 100), .5), flor((100, 100, 200, 200), .6), flor((800, 800, 900, 900), .4), flor((400, 0, 500, 100), .9, (-1.0, 0.0), "bug")], img, Geral())
    assert sorted(m["caixa"] for m in out) == [(0, 0, 200, 200), (400, 0, 500, 100), (800, 800, 900, 900)], out
    img._bemtevi = {"moldura": ([0, 0, 1000, 1000], 0.7, "orange tree")}
    out = I.arrumar_plantas([flor((0, 0, 100, 100), .5)], img, Geral())
    assert [m["caixa"] for m in out] == [(0, 0, 100, 100)] and "vetores" not in out[0], out
    out = I.arrumar_plantas([flor((0, 0, 100, 100), .3, (-1.0, 0.0), "bug")], img, Geral())  # bicho duvidoso: volta a foto toda
    assert [m["caixa"] for m in out] == [(0, 0, 1000, 1000)], out

    m = lambda cx, cf: {"caixa": cx, "conf": cf}
    assert I.sobra_perto_da_ave(m((0, 0, 10, 10), .9), [{"grupo": "insetos", "score": .9}], {"area": 10000})
    assert not I.sobra_perto_da_ave(m((0, 0, 90, 90), .9), [{"grupo": "plantas", "score": .9}], {"area": 10000})
    assert I.sobra_perto_da_ave(m((0, 0, 90, 90), .9), [{"grupo": "mamiferos", "score": .9}], {"area": 10000})
    assert not I.sobra_perto_da_ave(m((0, 0, 300, 300), .9), [{"grupo": "mamiferos", "score": .1}], {"area": 10000})

    t = datetime(2026, 1, 1)
    a, b = torch.tensor([1.0, 0.0]), torch.tensor([0.0, 1.0])
    datas = [t + timedelta(seconds=5 * i) for i in range(3)]
    assert metadados.agrupar(datas, [a, b, a]) == [0, 1, 2]
    assert metadados.agrupar(datas, [a, b, a], especies=["x", "x", None]) == [0, 0, 0]  # a 3ª parece com a 1ª


@teste
def aves_exoticas_com_nome_popular(d: Path):
    """Criação, gaiola e invasoras fora do CBRO têm nome em português; as outras de fora, só o científico."""
    import csv as _csv

    import taxonomia as T

    t = T.Taxonomia()
    L = list(_csv.DictReader(open(T.ARQ_EXOTICAS, encoding="utf-8"), delimiter=";"))
    assert len({l["nome"] for l in L}) == len({l["cientifico"] for l in L}) == len(L)
    cbro = list(_csv.DictReader(open(T.ARQ_CBRO, encoding="utf-8"), delimiter=";"))
    assert not {l["nome"] for l in L} & {l["nome"] for l in cbro} and not {l["cientifico"] for l in L} & {l["cientifico"] for l in cbro}
    assert not {l["cientifico"] for l in L} & set(t.sinonimos)
    faltam = [l["cientifico"] for l in L if t.nome_pt(l["cientifico"]) != l["nome"]]
    assert not faltam, faltam
    assert t.nome_pt("Turdus migratorius") == "" and t.buscar("calopsita")[0]["cientifico"] == "Nymphicus hollandicus"
    s = [{"cientifico": "Gallus gallus", "nome": "Gallus gallus", "nome_pt": False}]
    assert t.atualizar_nomes(s) == 1 and s[0]["nome"] == "galinha-doméstica" and s[0]["nome_pt"]


@teste
def pessoas_no_xmp_com_regiao_do_rosto(d: Path):
    """Pessoa confirmada: tag Pessoas|Nome + região MWG com o nome (na foto girada, em relação à imagem
    sem girar); trocar o nome troca a região; desfazer tira; regiões de outros programas ficam."""
    import taxonomia as T

    f = d / "rosto.jpg"
    Image.new("RGB", (600, 400), "gray").save(f)
    T.rodar_exiftool(["-overwrite_original", "-IFD0:Orientation#=6", str(f)])
    x = d / "rosto.xmp"
    T.rodar_exiftool(["-o", str(x), "-XMP-mwg-rs:RegionInfo={RegionList=[{Area={X=0.1,Y=0.1,W=0.05,H=0.05,Unit=normalized},Name=Outro,Type=Face}]}", str(f)])
    ler = lambda: json.loads(T.rodar_exiftool(["-j", "-struct", "-XMP-mwg-rs:RegionInfo", "-XMP-lr:HierarchicalSubject", str(x)]).stdout)[0]
    cx = [0.2, 0.6, 0.4, 0.8]
    T.gravar_xmp(f, ["Pessoas", "Pessoas|João, filho"], [], None, regioes=[{"nome": "João, filho", "caixa": cx}], regioes_antes=[])
    r = ler()
    regs = {g["Name"]: g["Area"] for g in r["RegionInfo"]["RegionList"]}
    assert set(regs) == {"Outro", "João, filho"} and "Pessoas|João, filho" in r["HierarchicalSubject"]
    assert abs(regs["João, filho"]["X"] - 0.7) < 1e-6 and abs(regs["João, filho"]["Y"] - 0.7) < 1e-6
    assert r["RegionInfo"]["AppliedToDimensions"]["W"] == 600
    T.gravar_xmp(f, ["Pessoas", "Pessoas|Ana"], ["Pessoas", "Pessoas|João, filho"], None, regioes=[{"nome": "Ana", "caixa": cx}], regioes_antes=[cx])
    r = ler()
    assert {g["Name"] for g in r["RegionInfo"]["RegionList"]} == {"Outro", "Ana"} and "Pessoas|João, filho" not in r["HierarchicalSubject"]
    T.gravar_xmp(f, [], ["Pessoas", "Pessoas|Ana"], None, regioes=[], regioes_antes=[cx])
    r = ler()
    assert [g["Name"] for g in r["RegionInfo"]["RegionList"]] == ["Outro"] and "HierarchicalSubject" not in r


@teste
def pessoas_antigas_lidas_e_tiradas_do_xmp(d: Path):
    """Pessoas de antes (Pessoas|Grupo|Nome + rostos com nome de outro programa): lidas na posição certa da foto
    girada; ao gravar com tirar_pessoas saem os grupos antigos e os rostos antigos, ficam Pessoas|Nome, o rosto
    de agora e as outras tags."""
    import confirmar as C2
    import taxonomia as T

    f = d / "festa.jpg"
    Image.new("RGB", (600, 400), "gray").save(f)
    T.rodar_exiftool(["-overwrite_original", "-IFD0:Orientation#=6", str(f)])
    x = d / "festa.xmp"
    T.rodar_exiftool(["-o", str(x), "-XMP-lr:HierarchicalSubject=Pessoas|Família Ana|Ana",
                      "-XMP-lr:HierarchicalSubject=Pessoas|Família Ana", "-XMP-lr:HierarchicalSubject=Brasil|MG",
                      "-XMP-dc:Subject=Ana", "-XMP-dc:Subject=Família Ana", "-XMP-dc:Subject=Pessoas", "-XMP-dc:Subject=MG",
                      "-XMP-mwg-rs:RegionInfo={RegionList=[{Area={X=0.7,Y=0.7,W=0.2,H=0.2,Unit=normalized},Name=Ana,Type=Face},"
                      "{Area={X=0.2,Y=0.2,W=0.1,H=0.1,Unit=normalized},Name=Festa,Type=Face}]}",
                      "-XMP-MP:RegionInfoMP={Regions=[{PersonDisplayName=Bia,Rectangle=0.1|, 0.1|, 0.2|, 0.2}]}", str(f)])
    lido = T.ler_pessoas_antigas([str(f)])[str(f)]
    assert lido["ori"] == 6 and set(lido["tags"]) == {"Pessoas|Família Ana|Ana", "Pessoas|Família Ana"}
    ana = next(r for r in lido["regioes"] if r["nome"] == "Ana")
    assert all(abs(a - b) < 1e-3 for a, b in zip(ana["caixa"], [0.2, 0.6, 0.4, 0.8])), ana  # como no teste acima
    e = C2._estrutura_pessoas(lido["tags"], [r["nome"] for r in lido["regioes"]])
    assert "ana" in e["grafia"] and e["grupos"] == {e["grafia"]["ana"]: ["Família Ana"]}
    T.gravar_xmp(f, ["Pessoas", "Pessoas|Ana"], [], None, regioes=[{"nome": "Ana", "caixa": ana["caixa"]}],
                 regioes_antes=[], tirar_pessoas=True)
    r = json.loads(T.rodar_exiftool(["-j", "-struct", "-XMP-mwg-rs:RegionInfo", "-XMP-lr:HierarchicalSubject",
                                     "-XMP-dc:Subject", str(x)]).stdout)[0]
    assert set(r["HierarchicalSubject"]) == {"Pessoas", "Pessoas|Ana", "Brasil|MG"}, r
    assert set(r["Subject"]) == {"Pessoas", "Ana", "MG"}, r
    assert [g["Name"] for g in r["RegionInfo"]["RegionList"]] == ["Ana"], r
    assert "Bia" in [g["nome"] for g in lido["regioes"]], lido  # rosto no formato da Microsoft lido
    mp = json.loads(T.rodar_exiftool(["-j", "-XMP-MP:RegionInfoMP", str(x)]).stdout)[0]
    assert "RegionInfoMP" not in mp, mp  # e tirado ao gravar


@teste
@com_catalogo_temporario
def fila_junta_pedidos_sem_perder_as_aves(d):
    """Pedidos da mesma pasta na fila ou rodando: junta os grupos; a identificação com aves nunca vira só
    um acréscimo (as aves não entram pelo acréscimo: foi assim que a ave sumiu em 11/12)."""
    p = pasta_de_teste(d, ["a.CR3"])
    pasta = p.pasta
    area = C.catalogo.pasta_dados(pasta)
    res = (area / "resultados.json").read_text(encoding="utf-8")
    antes = C.modulos_instalados, C.catalogo.salvar_config
    C.modulos_instalados = lambda: {"aves", "mamiferos", "pessoas", "objetos"}
    C._BASE_OK = True  # só a fila: não precisa do reconhecimento baixado
    C.catalogo.salvar_config = lambda c: None  # nunca a configuração de verdade
    try:
        app = catalogo_de_teste(None)
        app.config, app.fila, app.fins = {}, [], []
        job = lambda pa, cmd: {"pasta": pa, "so": None, "rodando": True, "cmd": cmd, "feitas": 0, "total": 0, "fase": "",
                               "ultimas": [], "ok": None, "inicio": time.time(), "proc": None, "pausado": False,
                               "pausa_desde": None, "pausa_total": 0.0}
        outra = job(str(d / "outra"), ["x", "--grupos", "aves"])
        gr = lambda c: c[c.index("--grupos") + 1].split(",")
        pede = lambda gs, **k: app.identificar({"caminho": pasta, "grupos": gs, **k})

        # a) pasta nova: 1º só pessoas (completa), depois espécies = um pedido completo com tudo
        (area / "resultados.json").unlink()
        app.job = dict(outra)
        assert pede(["pessoas"])["ok"] and pede(["aves", "mamiferos"]).get("juntou")
        assert len(app.fila) == 1 and "--acrescentar" not in app.fila[0]["cmd"]
        assert set(gr(app.fila[0]["cmd"])) == {"pessoas", "aves", "mamiferos"}, app.fila[0]["cmd"]

        # b) pasta já identificada: acréscimo de pessoas na fila + identificação de espécies = completa
        (area / "resultados.json").write_text(res, encoding="utf-8")
        app.fila = []
        assert pede(["pessoas"], acrescentar=True)["ok"] and "--acrescentar" in app.fila[0]["cmd"]
        assert pede(["aves"]).get("juntou")
        assert len(app.fila) == 1 and "--acrescentar" not in app.fila[0]["cmd"] and set(gr(app.fila[0]["cmd"])) == {"pessoas", "aves"}

        # c) rodando um acréscimo de pessoas nesta pasta + identificação de espécies = completa depois, com as duas
        app.fila = []
        app.job = job(pasta, ["x", "--grupos", "pessoas", "--acrescentar"])
        assert pede(["aves"]).get("juntou")
        assert "--acrescentar" not in app.fila[0]["cmd"] and set(gr(app.fila[0]["cmd"])) == {"pessoas", "aves"}

        # d) rodando a completa com aves + acréscimo de pessoas = só pessoas depois, como acréscimo
        app.fila = []
        app.job = job(pasta, ["x", "--grupos", "aves"])
        assert pede(["pessoas"], acrescentar=True).get("juntou")
        assert "--acrescentar" in app.fila[0]["cmd"] and gr(app.fila[0]["cmd"]) == ["pessoas"]
        assert not pede(["aves"])["ok"], "o mesmo pedido que está rodando é recusado"

        # e) rodando a 1ª identificação só com pessoas (completa, sem aves) + espécies = completa depois
        app.fila = []
        app.job = job(pasta, ["x", "--grupos", "pessoas"])
        assert pede(["aves"]).get("juntou")
        assert "--acrescentar" not in app.fila[0]["cmd"] and set(gr(app.fila[0]["cmd"])) == {"pessoas", "aves"}
    finally:
        C.modulos_instalados, C.catalogo.salvar_config = antes


@teste
@com_catalogo_temporario
def identificar_de_novo_sem_aves_nao_apaga_as_aves(d):
    """Pasta já identificada (aves, plantas, pessoas), identificada de novo só com plantas: refaz só as
    plantas; as aves, os rostos e as decisões deles ficam (17/12: as aves sumiam e as confirmações caíam
    nas plantas). Com aves marcadas e sem pessoas: completa, mas com pessoas junto."""
    p = pasta_de_teste(d, ["a.CR3"])
    pasta, area = p.pasta, C.catalogo.pasta_dados(p.pasta)
    res = json.loads((area / "resultados.json").read_text(encoding="utf-8"))
    res["grupos"] = ["aves", "plantas", "pessoas"]
    (area / "resultados.json").write_text(json.dumps(res), encoding="utf-8")
    antes = C.modulos_instalados, C.catalogo.salvar_config
    C.modulos_instalados = lambda: {"aves", "plantas", "insetos", "pessoas"}
    C._BASE_OK = True  # só a fila: não precisa do reconhecimento baixado
    C.catalogo.salvar_config = lambda c: None
    try:
        app = catalogo_de_teste(None)
        app.config, app.fila, app.fins = {}, [], []
        app.job = {"pasta": str(d / "outra"), "so": None, "rodando": True, "cmd": ["x", "--grupos", "aves"], "feitas": 0,
                   "total": 0, "fase": "", "ultimas": [], "ok": None, "inicio": time.time(), "proc": None, "pausado": False,
                   "pausa_desde": None, "pausa_total": 0.0}
        gr = lambda c: c[c.index("--grupos") + 1].split(",")
        assert app.identificar({"caminho": pasta, "grupos": ["plantas", "insetos"]})["ok"]
        c = app.fila[-1]["cmd"]
        assert "--acrescentar" in c and "--refazer-grupos" in c and set(gr(c)) == {"plantas", "insetos"}, c
        app.fila = []
        assert app.identificar({"caminho": pasta, "grupos": ["aves", "plantas"]})["ok"]
        c = app.fila[-1]["cmd"]
        assert "--acrescentar" not in c and set(gr(c)) == {"aves", "plantas", "pessoas"}, c
    finally:
        C.modulos_instalados, C.catalogo.salvar_config = antes

    # As marcações antigas do grupo refeito saem como "apagadas", no lugar delas: os números não mudam
    f = res["fotos"][0]
    cam = f["caminho"]
    f["aves"] = [{"caixa": [0, 0, 0.9, 0.9], "grupo": "plantas", "sugestoes": []},
                 {"caixa": [0.1, 0.1, 0.3, 0.3], "sugestoes": []},
                 {"caixa": [0.5, 0.5, 0.6, 0.6], "grupo": "pessoas", "sugestoes": []},
                 {"caixa": [0.6, 0.6, 0.8, 0.8], "grupo": "plantas", "sugestoes": []}]
    (area / "resultados.json").write_text(json.dumps(res), encoding="utf-8")
    planta = {"status": "confirmada", "cientifico": "Mangifera indica", "nome": "manga", "grupo": "plantas"}
    pessoa = {"status": "confirmada", "cientifico": "Ana", "nome": "Ana", "grupo": "pessoas"}
    (area / "confirmacoes.json").write_text(json.dumps({cam: planta}), encoding="utf-8")
    (area / "aves_extras.json").write_text(json.dumps({cam: {"2": JOAO, "3": pessoa}}), encoding="utf-8")
    (area / "apagar_marcacoes.json").write_text(json.dumps({cam: ["1"]}), encoding="utf-8")
    p = C.Pasta(pasta, TAX)
    assert not (area / "apagar_marcacoes.json").exists()
    aves = p.aves_da_foto(cam)
    assert [a["id"] for a in aves] == ["2", "3", "4"], aves
    assert p.decisoes[cam]["cientifico"] == "Furnarius rufus", "a ave vira a 1ª com a decisão dela"
    assert p.extras[cam] == {"3": pessoa}, p.extras


@teste
@com_catalogo_temporario
def ficha_da_pessoa_sem_nome_repetido_e_conjuge_dos_dois_lados(d):
    app = catalogo_de_teste(None)
    (C.catalogo.PASTA_CATALOGO).mkdir(parents=True, exist_ok=True)
    assert str(d) in str(app._arq_pessoas()), "o teste não pode usar o catálogo de verdade"
    app.pet_salvar({"nome": "Pipoca", "tutores": "Ana"})
    app.pessoa_salvar({"nome": "Pedro", "grupos": ["Amigos"]})
    r = app.pessoa_salvar({"nome": "ana", "conjuge": "pedro"})
    assert set(r["pessoas"]) == {"Pedro", "ana"}, r["pessoas"]  # "pedro" é o Pedro que já existe
    assert r["pessoas"]["Pedro"]["conjuge"] == "ana" and r["pessoas"]["ana"]["conjuge"] == "Pedro"
    r = app.pessoa_salvar({"nome": "Ana", "conjuge": "Pedro", "pai": "José"})
    assert list(r["pessoas"]) == ["Pedro", "Ana"], r["pessoas"]  # outra maiúscula = a mesma ficha, no mesmo lugar
    r = app.pessoa_salvar({"nome": "Ana", "conjuge": "Carlos"})  # trocou o cônjuge: sai do outro lado
    assert "conjuge" not in r["pessoas"]["Pedro"] and r["pessoas"]["Carlos"]["conjuge"] == "Ana"
    assert r["pessoas"]["Pedro"]["grupos"] == ["Amigos"] and "Pipoca" in r["pets"], "perdeu dados da ficha"
    assert not app.pessoa_salvar({"nome": "Ana", "pai": "ana"})["ok"]
    r = app.grupo_excluir({"grupo": "Amigos"})
    assert "Amigos" not in r["grupos"] and "grupos" not in r["pessoas"].get("Pedro", {})


@teste
@com_catalogo_temporario
def pet_e_pessoa_renomeados_nas_fotos_e_nas_tags(d):
    p = pasta_de_teste(d, ["a.CR3", "b.CR3"])
    ca, cb = list(p.por_caminho)
    p.decisoes[ca] = dict(JOAO)
    p.decisoes[cb] = {"status": "confirmada", "nome": "Ana", "cientifico": "Ana", "grupo": "pessoas"}
    assert p.dar_nome_pet("a.CR3", "1", "  Pipoca  ") == ca and p.decisoes[ca]["pet"] == "Pipoca"
    assert {"Pets", "Pets|Pipoca"} <= set(p._tags(p.decisoes[ca], ca))
    try:
        p.dar_nome_pet("b.CR3", "1", "Rex")
        raise AssertionError("pessoa não pode ter nome de pet")
    except ValueError:
        pass
    p.gravadas[ca] = {"tags": p._tags(p.decisoes[ca], ca)}
    assert p.renomear_pet("pipoca", "Pipoca Doce") == [ca]
    assert p._so_pessoas_mudou(ca, p._tags(p.decisoes[ca], ca)), "só o nome do pet mudou: grava de novo"
    assert {"Pessoas", "Pessoas|Ana"} <= set(p._tags(p.decisoes[cb], cb))
    assert p.fotos_da_pessoa("ANA") == [cb] and p.renomear_pessoa("ana", "Ana Maria") == [cb]
    q = C.Pasta(p.pasta, TAX)  # salvo no disco
    assert q.decisoes[cb]["nome"] == "Ana Maria" and q.decisoes[ca]["pet"] == "Pipoca Doce"
    p.dar_nome_pet("a.CR3", "1", "")
    assert "pet" not in p.decisoes[ca] and not any(t.startswith("Pets") for t in p._tags(p.decisoes[ca], ca))
    assert C._sobreposicao([0, 0, 1, 1], [0.5, 0.5, 0.7, 0.7]) == 1.0 and C._sobreposicao([0, 0, 0.1, 0.1], [0.5, 0.5, 1, 1]) == 0.0


@teste
def nome_dado_a_um_rosto_vira_sugestao_no_grupo_todo(d):
    """"Pessoa 1": um rosto ganhou nome; os outros pendentes do grupo recebem o nome como sugestão."""
    import numpy as np
    import rostos

    def un(v):
        v = np.asarray(v, "float32")
        return v / np.linalg.norm(v)

    mem = rostos.Memoria.__new__(rostos.Memoria)
    mem.X = np.stack([un([1, 0.0, 0])]); mem.nomes = ["Ana"]; mem.caminhos = ["x"]
    # 3 rostos do grupo 1: o do meio sozinho fica abaixo da régua (0,45), o centro do grupo passa
    vs = [un([1, 0.3, 0]), un([0.35, 1, 0]), un([1, 0, 0.3])]
    its = [{"situacao": "pendente", "sugestoes": []}, {"situacao": "pendente", "sugestoes": []},
           {"situacao": "rejeitada", "sugestoes": []}]
    assert float(mem.X[0] @ vs[1]) < rostos.SEMELHANCA_MIN
    rostos.sugerir_pelo_grupo(its, vs, [1, 1, 1], mem)
    assert [s["nome"] for s in its[0]["sugestoes"]] == ["Ana"]
    assert [s["nome"] for s in its[1]["sugestoes"]] == ["Ana"]
    assert its[2]["sugestoes"] == []  # rejeitado continua sem nome
    # rosto sozinho (grupo de 1) não ganha nada; quem já tem 3 sugestões ganha o nome no lugar da 3ª
    so = [{"situacao": "pendente", "sugestoes": []}]
    rostos.sugerir_pelo_grupo(so, [un([0, 1, 0])], [2], mem)
    assert so[0]["sugestoes"] == []
    cheio = [{"situacao": "pendente", "sugestoes": [{"nome": n} for n in "BCD"]}, {"situacao": "pendente", "sugestoes": []}]
    rostos.sugerir_pelo_grupo(cheio, vs[:2], [3, 3], mem)
    assert [s["nome"] for s in cheio[0]["sugestoes"]] == ["B", "C", "Ana"]


@teste
def pessoas_confirmadas_contam_as_feitas_a_mao_e_nao_as_apagadas(d):
    """Contagem das pessoas (lista "Nome da pessoa", memória dos rostos): como a tela vê as marcações."""
    import rostos

    area = d / "area"
    area.mkdir()
    pes = lambda n: {"status": "confirmada", "nome": n, "cientifico": n, "grupo": "pessoas"}
    w = lambda n, x: (area / n).write_text(json.dumps(x), encoding="utf-8")
    w("resultados.json", {"fotos": [
        {"caminho": "a", "aves": [{"caixa": [0, 0, 1, 1], "grupo": "pessoas"}, {"caixa": [0, 0, 1, 1], "grupo": "pessoas"}]},
        {"caminho": "b", "aves": [{"caixa": None}]}]})
    w("aves_apagadas.json", {"a": ["1"]})  # a 1ª sumiu: a 2ª passa a ser a principal
    w("confirmacoes.json", {"a": pes("Ana"), "b": pes("Bia")})
    w("aves_extras.json", {"a": {"m1": pes("Caio")}})
    w("aves_manuais.json", {"a": [{"id": "m1", "caixa": [0, 0, 1, 1], "grupo": "pessoas"}],
                            "b": [{"id": "m1", "caixa": [0, 0, 1, 1], "grupo": "pessoas"}]})
    r = sorted((c, k, x["nome"]) for c, k, x in rostos.confirmadas_da_area(area))
    assert r == [("a", "2", "Ana"), ("a", "m1", "Caio"), ("b", "m1", "Bia")], r


@teste
def foto_pendente_enquanto_houver_marcacao_de_bicho_sem_decisao(d):
    """A 1ª confirmada não basta: as outras marcações de bicho/planta também; rosto sem nome não conta.
    Menu de pastas (catalogo.fotos_resolvidas) e busca (confirmar.marcacoes_pendentes) com a mesma regra."""
    area = d / "area"
    area.mkdir()
    ave = lambda n: {"status": "confirmada", "nome": n, "cientifico": n}
    w = lambda n, x: (area / n).write_text(json.dumps(x), encoding="utf-8")
    cx = [0, 0, .5, .5]
    w("resultados.json", {"fotos": [
        {"caminho": "a", "aves": [{"caixa": cx}, {"caixa": cx}]},                          # 2ª sem decisão
        {"caminho": "b", "aves": [{"caixa": cx}, {"caixa": cx}]},                          # as duas decididas
        {"caminho": "c", "aves": [{"caixa": cx}, {"caixa": cx, "grupo": "pessoas"}]},      # rosto sem nome
        {"caminho": "d", "aves": [{"caixa": cx, "grupo": "pessoas"}]},                     # só rosto sem nome
        {"caminho": "e", "aves": [{"caixa": cx}, {"caixa": cx}]},                          # 2ª apagada
        {"caminho": "f", "aves": [{"caixa": None}]},                                       # sem marcação + à mão
        {"caminho": "g", "aves": [{"caixa": None}]}]})                                     # sem marcação
    w("confirmacoes.json", {k: ave("x") for k in "abce"} | {"f": ave("x")})
    w("aves_extras.json", {"b": {"2": ave("y")}})
    w("aves_apagadas.json", {"e": ["2"]})
    w("aves_manuais.json", {"f": [{"id": "m1", "caixa": cx}, {"id": "m2", "caixa": cx}]})  # m1 = a 1ª; m2 sem decisão
    res = C.catalogo.fotos_resolvidas(area)
    assert res == {"b", "c", "d", "e", "g"}, res
    # o mesmo pela regra da busca, com as fotos como sai do Pasta.estado (ids, sem as apagadas)
    est = [{"aves": [{"id": "1", "caixa": cx}, {"id": "2", "caixa": cx}], "decisao": ave("x")},
           {"aves": [{"id": "1", "caixa": cx}, {"id": "2", "caixa": cx}], "decisao": ave("x"), "decisoes_extras": {"2": ave("y")}},
           {"aves": [{"id": "1", "caixa": cx}, {"id": "2", "caixa": cx, "grupo": "pessoas"}], "decisao": ave("x")},
           {"aves": [{"id": "1", "caixa": cx, "grupo": "pessoas"}]}]
    assert [C.marcacoes_pendentes(f) for f in est] == [1, 0, 0, 0]
    crit = C.criterios({"situacao": "pendentes"})
    assert [C.casa_busca(dict(f, caminho="x.CR3"), crit) for f in est] == [True, False, False, False]


@teste
@com_catalogo_temporario  # as prévias guardadas vão para o catálogo: nunca o de verdade
def previas_editadas_de_outro_programa(d):
    """Prévia editada em outro programa: só leitura do catálogo dele, só editadas e em dia, cópia achada
    pelo nome + hora, geometria do corte na foto em pé, imagem girada."""
    import sqlite3

    from PIL import Image

    import previas_externas as PE
    lrcat = d / "Cat.lrcat"
    prev = d / "Cat Previews.lrdata"
    prev.mkdir()
    c = sqlite3.connect(lrcat)
    c.executescript("""
      create table AgLibraryRootFolder(id_local, absolutePath);
      create table AgLibraryFolder(id_local, rootFolder, pathFromRoot);
      create table AgLibraryFile(id_local, folder, baseName, extension);
      create table Adobe_images(id_local, rootFile, captureTime, orientation, fileWidth, fileHeight, masterImage);
      create table Adobe_imageDevelopSettings(image, croppedWidth, croppedHeight, text, hasDevelopAdjustmentsEx, digest);
      insert into AgLibraryRootFolder values (1, 'C:/Fotos/');
      insert into AgLibraryFolder values (1, 1, 'Dia 1/');
      insert into AgLibraryFile values (1, 1, 'a', 'CR3'), (2, 1, 'b', 'CR3'), (3, 1, 'c', 'CR3'), (4, 1, 'd', 'CR3');
      insert into Adobe_images values (1, 1, '2026-01-02T10:00:00.12', 'BC', 600, 400, null),
        (2, 2, '2026-01-02T10:00:01', 'AB', 600, 400, null), (3, 3, '2026-01-02T10:00:02', 'AB', 600, 400, null),
        (4, 4, '2026-01-02T10:00:03', 'AB', 600, 400, null);
      insert into Adobe_imageDevelopSettings values
        (1, 300, 200, 'CropLeft = 0.1, CropTop = 0.2, CropRight = 0.6, CropBottom = 0.7, CropAngle = -2.5,', 1, 'dA'),
        (2, 600, 400, '', 0, 'dB'),
        (3, 600, 400, '', 1, 'dC'),
        (4, 600, 400, '', 1, 'dD');""")
    c.commit(); c.close()
    p = sqlite3.connect(prev / "previews.db")
    p.executescript("""
      create table ImageCacheEntry(imageId, uuid, digest, orientation);
      create table PyramidLevel(uuid, digest, level, longDimension);
      insert into ImageCacheEntry values (1, 'U1', 'dA', 'BC'), (2, 'U2', 'dB', 'AB'), (3, 'U3', 'velho', 'AB'), (4, 'U4', 'dD', 'AB');
      insert into PyramidLevel values ('U1', 'dA', 1, 320), ('U1', 'dA', 2, 1800), ('U4', 'dD', 1, 640);""")
    p.commit(); p.close()
    (prev / "U" / "U1").mkdir(parents=True)
    Image.new("RGB", (300, 200), (200, 10, 10)).save(prev / "U" / "U1" / "U1-dA_1800", "JPEG")
    antes = {x.name: x.stat().st_mtime_ns for x in d.rglob("*")}
    idx = PE.ler_indice(str(lrcat))
    assert {x.name: x.stat().st_mtime_ns for x in d.rglob("*")} == antes  # nada criado nem mexido lá
    assert set(idx["por_caminho"]) == {os.path.normcase(os.path.normpath("C:/Fotos/Dia 1/a.CR3")),
                                        os.path.normcase(os.path.normpath("C:/Fotos/Dia 1/d.CR3"))}  # b sem edição, c antiga
    x = PE.achar(idx, os.path.normpath("C:/Fotos/Dia 1/a.CR3"))
    assert x and PE.achar(idx, r"D:\Copia\a.CR3" if os.name == "nt" else "/Copia/a.CR3", "2026-01-02T10:00:00") is x  # cópia: mesmo nome e mesma hora
    assert PE.achar(idx, r"D:\Copia\a.CR3", "2026-01-02T10:00:09") is None  # outra hora: outra foto
    g = PE.geometria(x)  # sensor 600x400, BC = 1/4 de volta: foto em pé 400x600
    assert (g["x"], g["y"], g["w"], g["h"], g["a"], g["ar"], g["max"]) == (0.55, 0.35, 0.5, 0.75, -2.5, 0.6667, 1800), g
    dados = PE.imagem(idx, x, 1600)
    assert Image.open(__import__("io").BytesIO(dados)).size == (200, 300)  # girada para ficar em pé
    assert (C.catalogo.PASTA_CATALOGO / "editadas").is_dir() and PE.imagem(idx, x, 1600) == dados
    assert PE.valido(str(lrcat)) is None and PE.valido(str(d / "x.lrcat"))


@teste
@com_catalogo_temporario
def modulos_das_redes_so_na_copia_liberada(d):
    import redes
    arq, cfg = redes.ARQ_VISIVEL, C.catalogo.ARQ_CONFIG
    redes.ARQ_VISIVEL, C.catalogo.ARQ_CONFIG = d / "redes_local.txt", C.catalogo.PASTA_CATALOGO / "config.json"
    try:
        C.catalogo.salvar_config({"redes": ["bluesky"]})
        assert not redes.ligados() and [m["chave"] for m in C.modulos_extras()] == ["estrelas"]
        redes.ligar("wikiaves")
        assert C.catalogo.ler_config()["redes"] == ["bluesky"]
        redes.ARQ_VISIVEL.write_text("")
        redes.ligar("wikiaves")
        assert redes.ligados() == {"bluesky", "wikiaves"}
        assert {m["chave"] for m in C.modulos_extras()} == {"estrelas", *redes.REDES}
    finally:
        redes.ARQ_VISIVEL, C.catalogo.ARQ_CONFIG = arq, cfg


@teste
def arrastar_para_fora_leva_jpg_e_nao_mexe_no_original(d):
    import arrastar as A
    (d / "x").mkdir()
    fotos = [d / "a.CR3", d / "a.jpg", d / "x" / "a.NEF", d / "b.JPG"]
    for f in fotos:
        f.write_bytes(b"original " + f.name.encode())
    pedidos = []

    def jpg(caminho, versao, data):
        pedidos.append((Path(caminho).name, versao, data))
        return b"jpg de " + Path(caminho).name.encode()
    a = A.Arrasto([{"caminho": str(f), "data": "h"} for f in fotos] + [{"caminho": str(d / "sumiu.jpg")}], jpg, d / "tmp")
    assert [Path(x).name for x in a.arquivos] == ["a_2.jpg", "a.jpg", "a_3.jpg", "b.JPG"], a.arquivos  # nenhum nome repetido
    assert a.arquivos[1] == str(fotos[1]) and a.arquivos[3] == str(fotos[3])  # JPG: o próprio arquivo
    assert not pedidos and not (d / "tmp").exists()  # solto dentro do programa: nenhum JPG é feito
    assert a.esperar() and pedidos == [("a.CR3", "", "h"), ("a.NEF", "", "h")]
    assert Path(a.arquivos[0]).read_bytes() == b"jpg de a.CR3" and Path(a.arquivos[2]).read_bytes() == b"jpg de a.NEF"
    assert all(f.read_bytes() == b"original " + f.name.encode() for f in fotos)

    def falha(*_):
        raise ValueError("arquivo ruim")
    b = A.Arrasto([{"caminho": str(fotos[0])}], falha, d / "tmp")
    assert not b.esperar() and "arquivo ruim" in b.erro  # não deu para fazer o JPG: nada é solto
    velha = d / "tmp" / "123"
    velha.mkdir()
    os.utime(velha, (1, 1))
    A.limpar(d / "tmp")
    assert not velha.exists() and Path(a.arquivos[0]).exists()


@teste
def disco_externo_e_textos_deste_sistema(d):
    """HD externo no Linux (/media, /run/media, /mnt) faz o papel da letra no Windows; textos sem "Windows" no Linux."""
    import sistema as S
    if S.WINDOWS:
        assert S.partes_disco("F:\\Fotos\\a") == ("F:", "\\Fotos\\a") and "E:" in S.outros_discos("F:")
        assert S.textos("Lixeira do Windows") == "Lixeira do Windows"
        return
    for c, r in {"/media/ana/HD/Fotos/x": ("/media/ana/HD", "/Fotos/x"), "/run/media/ana/HD": ("/run/media/ana/HD", ""),
                 "/mnt/hd/Fotos": ("/mnt/hd", "/Fotos"), "/home/ana/media/x/y": ("", "/home/ana/media/x/y"),
                 "/media/ana": ("", "/media/ana"), "/": ("", "/")}.items():
        assert S.partes_disco(c) == r, (c, S.partes_disco(c))
    assert S.disco_desconectado("/media/ninguem/HD/Fotos") and not S.disco_desconectado(str(d / "sumiu"))
    assert "não está conectado" in C.catalogo.erro_pasta("/media/ninguem/HD/Fotos")
    # religado com outro nome de montagem
    antes = S._MONTADOS, os.path.ismount
    (d / "HD2" / "Fotos").mkdir(parents=True)
    try:
        S._MONTADOS, os.path.ismount = (str(d) + "/*",), lambda x: Path(x).exists()
        assert C.catalogo.achar_em_outro_disco(str(d / "HD" / "Fotos")) == str(d / "HD2" / "Fotos")
    finally:
        S._MONTADOS, os.path.ismount = antes
    tela = S.textos((AQUI.parent / "confirmar.html").read_text(encoding="utf-8"))
    sobra = [l.strip()[:90] for l in tela.splitlines() if ("Windows" in l or "Explorer" in l) and "//" not in l and "/*" not in l]
    assert not sobra, sobra


@teste
def atualizacao_pega_o_arquivo_deste_sistema(d):
    import atualizar as A
    fim, marca = ("exe", "montagem") if os.name == "nt" else ("sh", "montagem-linux")
    rel = {"tag_name": "v2.1", "body": "<!-- montagem: 20270101-0101 versao: 2.1 -->\n<!-- montagem-linux: 20270202-0202 versao: 2.1 -->",
           "assets": [{"name": "Bem-te-vi-instalador.exe"}, {"name": "Bem-te-vi-instalador-linux.sh"}]}
    antes = A.urllib.request.urlopen
    import io
    resposta = [rel]
    A.urllib.request.urlopen = lambda *a, **k: io.BytesIO(json.dumps(resposta).encode())
    try:
        r = A._ultima_release()
        assert r["exe"]["name"].endswith(fim) and r["marca"] == {"montagem": "20270101-0101", "montagem-linux": "20270202-0202"}[marca]
        rel["body"] = "<!-- montagem%s: 20270101-0101 -->" % ("-linux" if os.name == "nt" else "")  # só a do outro sistema
        assert A._ultima_release() is None
    finally:
        A.urllib.request.urlopen = antes


def main():
    print("Bem-te-vi: testes rápidos")
    res = rodar()
    ok = sum(r["ok"] for r in res.values())
    print(f"\n{ok} de {len(res)} testes passaram.")
    pasta = AQUI / "resultados"
    pasta.mkdir(exist_ok=True)
    anteriores = sorted(pasta.glob("*_rapidos.json"))
    if anteriores:
        ant = json.loads(anteriores[-1].read_text(encoding="utf-8"))["testes"]
        quebrou = [n for n, r in res.items() if not r["ok"] and ant.get(n, {}).get("ok")]
        voltou = [n for n, r in res.items() if r["ok"] and n in ant and not ant[n]["ok"]]
        print(f"Comparando com {anteriores[-1].name}: "
              + (f"PAROU de passar: {', '.join(quebrou)}. " if quebrou else "nada parou de passar. ")
              + (f"Voltou a passar: {', '.join(voltou)}." if voltou else ""))
    arq = pasta / f"{datetime.now():%Y-%m-%d_%H%M%S}_rapidos.json"
    arq.write_text(json.dumps({"quando": datetime.now().isoformat(timespec="seconds"), "versao": C.VERSAO,
                               "passaram": ok, "total": len(res), "testes": res}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print(f"Resultado guardado em {arq}")
    sys.exit(0 if ok == len(res) else 1)


if __name__ == "__main__":
    main()
