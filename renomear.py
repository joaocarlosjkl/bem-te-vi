"""
Bem-te-vi: renomear as fotos de uma pasta (data e hora da captura + texto ou nome da ave).

Padrão: <AAAAMMDD>_<HHMMSS>[_NN]_<texto>_<marca da câmera>.<ext>
  ex.: 20260328_131640_leandro_ferreira_Canon.CR3
       20260807_093957_01_Rabo_de_Galo_Canon.CR3   (2ª foto no mesmo segundo)

- No lugar do texto pode ir o nome popular da ave de cada foto, cortado em 15 letras
  (20260328_131640_Joao-de-barro_Canon.CR3, com os acentos); foto sem espécie não muda de nome.
- Data/hora: DateTimeOriginal da foto (com fração de segundo para ordenar as do mesmo segundo).
- Marca: campo Make do EXIF, como está (Canon, NIKON CORPORATION, samsung...).
- O conteúdo das fotos NÃO muda (RAW intocado): só o nome do arquivo.
- Vão junto: foto.xmp e foto.CR3.xmp; RAW e JPG com o mesmo nome ficam com o mesmo nome novo.
- Tudo o que o Bem-te-vi guardou da foto (sugestões, decisões, estrelas, quadrados, prévias...) é atualizado.
- Cada renomeação fica registrada em catalogo/pastas/<pasta>/renomeacoes.jsonl (antigo -> novo).
"""

import json
import os
import re
import unicodedata
from datetime import datetime
from pathlib import Path

import catalogo

INVALIDOS = r'[\\/:*?"<>|]+'


def limpar(s: str) -> str:
    """Texto livre -> pedaço de nome de arquivo (espaços viram _)."""
    s = re.sub(INVALIDOS, "", (s or "").strip())
    return re.sub(r"\s+", "_", s).strip("._ ")


MAX_NOME_AVE = 15


def nome_da_ave(nome: str) -> str:
    """Nome popular -> pedaço de nome de arquivo com até 15 letras (o que passar é cortado)."""
    s = limpar(unicodedata.normalize("NFC", nome or ""))[:MAX_NOME_AVE].rstrip("-._ ")
    return s[:1].upper() + s[1:]


def _ler(fotos: list[Path]) -> dict:
    from metadados import _data, _exiftool_json

    d = _exiftool_json(fotos, ["SubSecDateTimeOriginal", "DateTimeOriginal", "CreateDate", "Make"])
    out = {}
    for f in fotos:
        x = d.get(str(f.resolve()).lower(), {})
        data = _data(x.get("SubSecDateTimeOriginal")) or _data(x.get("DateTimeOriginal")) or _data(x.get("CreateDate"))
        out[f] = {"data": data, "marca": limpar(str(x.get("Make") or ""))}
    return out


def planejar(pasta: str, texto: str, aves: dict[str, str] | None = None) -> dict:
    """O que vai acontecer (sem mexer em nada): {"itens": [{antigo, novo}], "pulados": [{arquivo, motivo}]}.
    aves: {arquivo: nome popular} = usa o nome da ave de cada foto no lugar do texto."""
    pasta = Path(catalogo.normalizar(pasta))
    txt = limpar(texto)
    fotos = sorted(p for p in pasta.iterdir() if p.is_file() and catalogo.eh_foto(p.name))
    meta = _ler(fotos) if fotos else {}
    # RAW + JPG com o mesmo nome andam juntos (mesmo nome novo); a data vem do RAW, se houver
    grupos = {}
    for f in fotos:
        grupos.setdefault(f.stem.lower(), []).append(f)
    pulados, ordem = [], []
    for g in grupos.values():
        g.sort(key=lambda f: (f.suffix.lower() not in catalogo.EXT_RAW, f.name))
        m = meta[g[0]]
        if not m["data"]:
            pulados += [{"arquivo": f.name, "motivo": "sem data de captura"} for f in g]
            continue
        pedaco = txt
        if aves is not None:  # nome da ave (no par RAW + JPG, o do primeiro que tiver)
            pedaco = nome_da_ave(next((aves[f.name] for f in g if aves.get(f.name)), ""))
            if not pedaco:
                pulados += [{"arquivo": f.name, "motivo": "sem espécie"} for f in g]
                continue
        # Desempate no mesmo instante: a numeração que a foto já tem (_01, _02...) — renomear de novo
        # com o mesmo texto não troca nada de lugar; depois, o nome atual
        num = re.match(r"^\d{8}_\d{6}(?:_(\d{2}))?_", g[0].name)
        ordem.append((m["data"], int(num.group(1) or 0) if num else 0, g[0].name, g, m["marca"], pedaco))
    ordem.sort(key=lambda x: (x[0], x[1], x[2]))
    ordem = [(d, n, g, mc, pd) for d, _, n, g, mc, pd in ordem]
    itens, usados, por_segundo = [], set(), {}
    antigos = {f.name.lower() for _, _, g, _, _ in ordem for f in g}  # só as que vão mudar de nome
    parados = {Path(x["arquivo"]).stem.lower() for x in pulados}  # o foto.xmp delas não pode ser pisado
    # nome de foto deletada fica reservado: o que sabemos dela está guardado por esse nome
    parados |= {Path(c).stem.lower() for c in catalogo.fotos_fora(catalogo.pasta_dados(pasta))}
    for data, _, g, marca, pedaco in ordem:
        base = data.strftime("%Y%m%d_%H%M%S")
        n = por_segundo.get(base, 0)
        por_segundo[base] = n + 1
        while True:
            partes = [base + (f"_{n:02d}" if n else "")] + [p for p in (pedaco, marca) if p]
            stem = "_".join(partes)
            # livre: nem usado por outro deste plano, nem um arquivo que já existe e não vai ser renomeado
            livre = stem.lower() not in parados and all((stem + f.suffix).lower() not in usados for f in g) and all(
                not (pasta / (stem + f.suffix)).exists() or (stem + f.suffix).lower() in antigos for f in g)
            if livre:
                break
            n += 1
        for f in g:
            novo = stem + f.suffix
            usados.add(novo.lower())
            if novo != f.name:
                itens.append({"antigo": f.name, "novo": novo})
    return {"pasta": str(pasta), "texto": txt, "itens": itens, "pulados": pulados, "total": len(fotos)}


def _sidecars(pasta: Path, antigo: str, novo: str) -> list[tuple[Path, Path]]:
    """Os .xmp que acompanham a foto: foto.CR3.xmp (sempre) e foto.xmp."""
    a, n = Path(antigo), Path(novo)
    pares = [(pasta / (antigo + ".xmp"), pasta / (novo + ".xmp"))]
    pares.append((pasta / (a.stem + ".xmp"), pasta / (n.stem + ".xmp")))
    return [(x, y) for x, y in pares if x.exists()]


def executar(pasta: str, texto: str, aves: dict[str, str] | None = None) -> dict:
    """Renomeia de verdade (em duas etapas, para um nome novo nunca pisar num antigo) e atualiza o catálogo."""
    plano = planejar(pasta, texto, aves)
    p = Path(plano["pasta"])
    movs = []  # (origem, destino) de fotos e sidecars
    vistos = set()
    for it in plano["itens"]:
        movs.append((p / it["antigo"], p / it["novo"]))
        for x, y in _sidecars(p, it["antigo"], it["novo"]):
            if x.name.lower() not in vistos:  # foto.xmp de um par RAW+JPG: uma vez só
                vistos.add(x.name.lower())
                movs.append((x, y))
    marca = f".btv_{os.getpid()}"
    feitos = []
    try:
        for x, _ in movs:  # 1ª etapa: nome temporário
            x.rename(x.with_name(x.name + marca))
            feitos.append(x)
        for x, y in movs:  # 2ª etapa: nome final
            x.with_name(x.name + marca).rename(y)
    except OSError as e:
        for x in feitos:  # desfaz o que deu para desfazer
            t = x.with_name(x.name + marca)
            if t.exists():
                t.rename(x)
        raise RuntimeError(f"Não consegui renomear ({e}). Nada foi mudado.")
    nomes = {it["antigo"]: it["novo"] for it in plano["itens"]}
    atualizar_catalogo(p, nomes)
    reg = catalogo.pasta_dados(p) / "renomeacoes.jsonl"
    reg.parent.mkdir(parents=True, exist_ok=True)
    with reg.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"em": datetime.now().isoformat(timespec="seconds"), "texto": plano["texto"] if aves is None else "(nome da ave)",
                            "nomes": nomes}, ensure_ascii=False) + "\n")
    return {"ok": True, "renomeadas": len(plano["itens"]), "pulados": plano["pulados"]}


def atualizar_catalogo(pasta: Path, nomes: dict[str, str]):
    """Troca os nomes antigos pelos novos em tudo o que o Bem-te-vi guardou desta pasta."""
    area = catalogo.pasta_dados(pasta)
    if not area.exists() or not nomes:
        return
    cam = lambda n: str(pasta / n)
    caminhos = {cam(a): cam(n) for a, n in nomes.items()}
    stems = {Path(a).stem: Path(n).stem for a, n in nomes.items()}

    def ler(nome, padrao):
        try:
            return json.loads((area / nome).read_text(encoding="utf-8-sig"))
        except (FileNotFoundError, json.JSONDecodeError):
            return padrao

    def salvar(nome, dados):
        tmp = area / (nome + ".tmp")
        tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
        catalogo.trocar_arquivo(tmp, area / nome)

    movs_img = []  # (origem, destino) das prévias/recortes/miniaturas: movidos no fim, em duas etapas

    def troca_img(rel):  # previas/<stem>.jpg, recortes/<stem>_ave2.jpg
        if not rel:
            return rel
        d, f = rel.rsplit("/", 1)
        st, ext = os.path.splitext(f)
        for a, n in stems.items():
            if st == a or st.startswith(a + "_ave"):
                novo = n + st[len(a):] + ext
                if (area / d / f).exists():
                    movs_img.append((area / d / f, area / d / novo))
                return f"{d}/{novo}"
        return rel

    def mover_imgs():
        unicos = list(dict.fromkeys(movs_img))
        for x, _ in unicos:
            if x.exists():
                x.replace(x.with_name(x.name + ".btvtmp"))
        for x, y in unicos:
            t = x.with_name(x.name + ".btvtmp")
            if t.exists():
                t.replace(y)

    res = ler("resultados.json", None)
    if res:
        for f in res.get("fotos", []):
            if f["arquivo"] in nomes:
                f["arquivo"] = nomes[f["arquivo"]]
                f["caminho"] = caminhos.get(f["caminho"], cam(f["arquivo"]))
                f["previa"] = troca_img(f.get("previa"))
                f["recorte"] = troca_img(f.get("recorte"))
                for a in f.get("aves") or []:
                    a["recorte"] = troca_img(a.get("recorte"))
        for s in (res.get("sequencias") or {}).values():
            s["fotos"] = [nomes.get(x, x) for x in s.get("fotos", [])]
        res["gerado_em"] = datetime.now().isoformat(timespec="seconds")  # a tela recarrega as imagens
        salvar("resultados.json", res)
    for nome in ("confirmacoes.json", "gravadas.json", "estrelas.json", "aves_extras.json", "aves_manuais.json",
                 "conferir.json", "aves_apagadas.json", "locais_fotos.json", "aves_antes.json", "info.json", "estrelas_auto.json",
                 "rostos.json", "pessoas_xmp.json", "coisas_dec.json", "coisas_manuais.json", "vetores_extras.json", "copias.json"):
        d = ler(nome, None)
        if isinstance(d, dict):
            novo = {caminhos.get(k, k): v for k, v in d.items()}
            if nome == "gravadas.json":
                for v in novo.values():
                    if isinstance(v, dict) and v.get("xmp"):
                        x = Path(v["xmp"])
                        v["xmp"] = str(x.with_name(stems.get(x.stem, x.stem) + x.suffix))
            salvar(nome, novo)
    (area / "dentro_das_fotos.json").unlink(missing_ok=True)  # cache: relido sozinho
    mini = area / "miniaturas"
    for sub in ("p", "g"):
        for a, n in nomes.items():
            x = mini / sub / (a + ".jpg")
            if x.exists():
                movs_img.append((x, mini / sub / (n + ".jpg")))
    mover_imgs()
