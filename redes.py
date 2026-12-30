"""Módulos de redes e sites de observação: o programa PREPARA as fotos e a pessoa envia pelo site.

Nenhum deles entra no site nem envia nada (os termos do WikiAves proíbem robôs; nos outros, a pessoa
confere antes). Para cada um: JPGs dentro das regras do site, com o EXIF da câmera, numa pasta escolhida
pela pessoa, e a tela mostra o que preencher (local, espécie, data).
- WikiAves: JPG até 8 MB; uma subpasta por município (no site cada envio começa pelo local); só aves.
- iNaturalist: JPG com data e GPS no EXIF (o site lê de lá); foto sem GPS ganha, só na cópia, o ponto
  do centro do município (a tela avisa o raio, para ajustar a precisão no site); todos os grupos.
- eBird: planilha no formato de importação do eBird (Record Format: sem cabeçalho, 19 colunas), uma
  lista (checklist) por município e dia, protocolo Incidental, contagem X; JPGs para anexar; só aves.
- Bluesky: JPG até ~1 MB (limite do site) e o texto do post (espécie, local, mês/ano, hashtags);
  o botão abre o Bluesky com o texto já escrito; a foto a pessoa anexa.
"""
import io
import math
import os
import shutil
import tempfile
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

import catalogo

MIN_LADO = 400
REDES = {
    "wikiaves": {"nome": "WikiAves", "icone": "🐦", "url": "https://www.wikiaves.com.br/registro_indicarlocal.php",
                 "max_bytes": 8 * 1024 * 1024, "so_aves": True, "por_municipio": True},
    "inaturalist": {"nome": "iNaturalist", "icone": "🔎", "url": "https://www.inaturalist.org/observations/upload",
                    "max_bytes": 20 * 1024 * 1024, "so_aves": False, "gps": True},
    "ebird": {"nome": "eBird", "icone": "📋", "url": "https://ebird.org/import/upload.form",
              "max_bytes": 8 * 1024 * 1024, "so_aves": True, "planilha": True},
    "bluesky": {"nome": "Bluesky", "icone": "🦋", "url": "https://bsky.app/",
                "max_bytes": 950_000, "max_lado": 2000, "so_aves": False, "texto": True},
}
for _k, _r in REDES.items():
    _r["dica"] = f"Botão direito na foto ou nas fotos selecionadas: “Preparar para o {_r['nome']}…”"


# Em teste: estes módulos só aparecem na cópia do programa que tem este arquivo (vazio) ao lado
ARQ_VISIVEL = Path(__file__).parent / "redes_local.txt"


def visivel() -> bool:
    return ARQ_VISIVEL.exists()


def ligados() -> set[str]:
    if not visivel():
        return set()
    return set(catalogo.ler_config().get("redes") or [])


def ligar(chave: str) -> None:
    if not visivel():
        return
    c = catalogo.ler_config()
    c["redes"] = sorted(set(c.get("redes") or []) | {chave})
    catalogo.salvar_config(c)


def pasta_base() -> Path:
    """Pasta temporária (usada só nos testes, sem pasta escolhida)."""
    return Path(tempfile.gettempdir()) / "Bem-te-vi" / "redes"


def destino() -> str:
    """Pasta escolhida pela pessoa para criar as preparações ('' = ainda não escolheu)."""
    c = catalogo.ler_config()
    d = c.get("redes_pasta") or c.get("wikiaves_pasta") or ""  # wikiaves_pasta: nome antigo (09/12)
    return d if d and os.path.isdir(d) else ""


def definir_destino(pasta: str) -> None:
    c = catalogo.ler_config()
    c["redes_pasta"] = pasta
    c.pop("wikiaves_pasta", None)
    catalogo.salvar_config(c)


def _limpar_antigas(base: Path, dias: int = 7) -> None:
    """Só na pasta temporária: preparações de mais de uma semana saem."""
    if not base.is_dir():
        return
    for p in base.iterdir():
        try:
            if p.is_dir() and time.time() - p.stat().st_mtime > dias * 86400:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


def _nome_pasta(texto: str) -> str:
    return "".join(ch for ch in texto if ch not in '<>:"/\\|?*').strip() or "Sem local"


# ---------- Centro do município (para foto sem GPS) ----------
def centro_municipio(uf: str, municipio: str) -> tuple[float, float, float] | None:
    """(lat, lon, raio em km) do centro do maior pedaço do município, pelo mapa do IBGE.
    Se o centro cair fora (município em forma de "C"), usa o ponto do contorno mais perto dele."""
    import localidade

    if not uf or not municipio:
        return None
    alvo = localidade._norm(municipio)
    ids = {m["id"] for m in localidade._municipios() if m["uf"] == uf and localidade._norm(m["nome"]) == alvo}
    if not ids:
        return None
    pedacos = [aneis for _, aneis, m in localidade._carregar_malha() if m["id"] in ids]
    if not pedacos:
        return None

    def area_centro(anel):
        a = cx = cy = 0.0
        for (x1, y1), (x2, y2) in zip(anel, anel[1:] + anel[:1]):
            c = x1 * y2 - x2 * y1
            a += c; cx += (x1 + x2) * c; cy += (y1 + y2) * c
        return (abs(a) / 2, cx / (3 * a), cy / (3 * a)) if a else (0, anel[0][0], anel[0][1])

    anel = max((p[0] for p in pedacos), key=lambda r: area_centro([tuple(v[:2]) for v in r])[0])
    pts = [tuple(v[:2]) for v in anel]
    _, lon, lat = area_centro(pts)
    if not localidade._dentro(lon, lat, pts):
        lon, lat = min(pts, key=lambda p: (p[0] - lon) ** 2 + (p[1] - lat) ** 2)
    km = lambda p: math.hypot((p[0] - lon) * 111.32 * math.cos(math.radians(lat)), (p[1] - lat) * 110.57)
    return round(lat, 6), round(lon, 6), round(max(km(p) for p in pts), 1)


# ---------- JPG ----------
def jpg_preparado(caminho: str, destino: Path, max_bytes: int, max_lado: int | None = None,
                  gps: tuple[float, float] | None = None) -> dict:
    """Grava `destino` (.jpg) a partir da foto: JPG = cópia; RAW = o JPEG da câmera guardado nele.
    Com o EXIF da foto original (data, câmera). Maior que `max_bytes` (ou que `max_lado`): reduz.
    `gps`: grava esse ponto no EXIF da CÓPIA (foto sem GPS). A foto original nunca é alterada."""
    from PIL import Image, ImageOps

    from confirmar import jpeg_grande
    from taxonomia import rodar_exiftool

    eh_jpg = Path(caminho).suffix.lower() in (".jpg", ".jpeg")
    dados = Path(caminho).read_bytes() if eh_jpg else jpeg_grande(caminho)
    reduzida = False
    with Image.open(io.BytesIO(dados)) as im0:
        grande = max(im0.size) > max_lado if max_lado else False
    if len(dados) > max_bytes or grande:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(dados))).convert("RGB")
        if max_lado and max(img.size) > max_lado:
            img.thumbnail((max_lado, max_lado), Image.LANCZOS)
        q, escala = 92, 1.0
        while True:
            im = img if escala == 1.0 else img.resize((round(img.width * escala), round(img.height * escala)), Image.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=q)
            if buf.tell() <= max_bytes - 64 * 1024 or min(im.size) * 0.85 < MIN_LADO:  # folga para o EXIF
                break
            if q > 80:
                q -= 4
            else:
                escala *= 0.85
        dados, reduzida = buf.getvalue(), True
    destino.write_bytes(dados)
    args = []
    if not eh_jpg or reduzida:  # EXIF da original; a imagem já está de pé (orientação = normal)
        args += ["-TagsFromFile", caminho, "-EXIF:all", "-ThumbnailImage=", "-Orientation#=1"]
    if gps:
        lat, lon = gps
        args += [f"-GPSLatitude={abs(lat)}", f"-GPSLatitudeRef={'S' if lat < 0 else 'N'}",
                 f"-GPSLongitude={abs(lon)}", f"-GPSLongitudeRef={'W' if lon < 0 else 'E'}"]
    if args:
        rodar_exiftool(["-overwrite_original", *args, str(destino)])
    with Image.open(destino) as im:
        w, h = im.size
    return {"largura": w, "altura": h, "bytes": destino.stat().st_size, "pequena": min(w, h) < MIN_LADO}


# ---------- Textos ----------
def _data_br(iso: str | None, so_mes=False) -> str:
    if not iso:
        return ""
    a, m, d = iso[:10].split("-")
    return f"{m}/{a}" if so_mes else f"{d}/{m}/{a}"


def texto_bluesky(f: dict) -> str:
    """Texto do post: espécie(s), local, mês/ano e hashtags (até 300 letras, o limite do Bluesky)."""
    esps = f.get("especies") or []
    linhas = [" e ".join(f"{(e['nome'] or e['cientifico'])[:1].upper()}{(e['nome'] or e['cientifico'])[1:]}"
                         + (f" ({e['cientifico']})" if e.get("nome") and e["nome"] != e["cientifico"] else "")
                         for e in esps)] if esps else []
    loc = f.get("local") or {}
    if loc.get("municipio") and loc.get("uf"):
        linhas.append(f"📍 {loc['municipio']}, {loc['uf']} – Brasil")
    elif loc.get("uf"):
        linhas.append(f"📍 {loc.get('uf_nome') or loc['uf']} – Brasil")
    if f.get("data"):
        linhas.append(f"📅 {_data_br(f['data'], so_mes=True)}")
    aves = not esps or all(e.get("grupo") in (None, "aves") for e in esps)
    linhas += ["", "#aves #birds #birdwatching" if aves else "#natureza #wildlife"]
    return "\n".join(linhas).strip()[:300]


def url_bluesky(texto: str) -> str:
    return "https://bsky.app/intent/compose?text=" + urllib.parse.quote(texto)


def _campo_csv(t) -> str:
    """O eBird não aceita aspas, vírgulas nem quebras de linha dentro dos campos."""
    return str(t if t is not None else "").replace(",", " ").replace('"', "").replace("\n", " ").strip()


def planilha_ebird(fotos: list[dict]) -> tuple[str, list[dict]]:
    """Linhas do eBird Record Format (19 colunas, sem cabeçalho): uma por espécie em cada lista;
    lista = município + dia (protocolo Incidental, 1 observador, contagem X = presente).
    Devolve (texto do .csv, resumo das listas para a tela)."""
    listas: dict[tuple, dict] = {}
    for f in fotos:
        loc = f.get("local") or {}
        if not f.get("data") or not loc.get("uf"):
            continue
        dia = f["data"][:10]
        ch = (loc.get("municipio") or "", loc["uf"], dia)
        L = listas.setdefault(ch, {"municipio": ch[0], "uf": ch[1], "dia": dia, "hora": f["data"][11:16],
                                   "ponto": None, "especies": {}})
        L["hora"] = min(L["hora"], f["data"][11:16]) if f["data"][11:16] else L["hora"]
        if f.get("ponto") and not L["ponto"]:
            L["ponto"] = f["ponto"]
        for e in f.get("especies") or []:
            L["especies"].setdefault(e["cientifico"], e)
    linhas, resumo = [], []
    for L in listas.values():
        a, m, d = L["dia"].split("-")
        lat, lon = (L["ponto"] or (None, None))[:2]
        for cient, e in L["especies"].items():
            partes = cient.split()
            if len(partes) < 2:
                continue  # confirmada só até gênero/família: o eBird pede a espécie
            linhas.append(",".join(_campo_csv(x) for x in [
                "", partes[0], " ".join(partes[1:]), "X", "", L["municipio"] or L["uf"],
                lat if lat is not None else "", lon if lon is not None else "", f"{m}/{d}/{a}", L["hora"],
                L["uf"], "BR", "Incidental", 1, "", "N", "", "", ""]))
        resumo.append({"local": f"{L['municipio']} - {L['uf']}" if L["municipio"] else L["uf"],
                       "data": L["dia"], "especies": list(L["especies"].values())})
    return "\n".join(linhas) + ("\n" if linhas else ""), resumo


# ---------- Preparar ----------
def preparar(rede: str, fotos: list[dict], base: Path | None = None) -> dict:
    """fotos: [{"caminho", "local": {uf, municipio...} | None, "especies": [{nome, cientifico, grupo}],
    "data", "gps": [lat, lon] | None}]. Cria, dentro de `base`, a pasta "<Rede> <data hora>".
    Na pasta escolhida pela pessoa nada é apagado; só a temporária (testes) é limpa."""
    from localidade import nome_uf

    R = REDES[rede]
    if base is None:
        base = pasta_base()
        _limpar_antigas(base)
    raiz = Path(base) / f"{R['nome']} {datetime.now():%Y-%m-%d %H%M%S}"
    grupos: dict[str, dict] = {}
    centros: dict[tuple, tuple | None] = {}
    for f in fotos:
        loc = f.get("local") or {}
        uf = loc.get("uf") or ""
        rotulo = f"{loc['municipio']} - {uf}" if loc.get("municipio") and uf else (nome_uf(uf) if uf else "Sem local")
        sub = _nome_pasta(rotulo) if R.get("por_municipio") else ""
        g = grupos.setdefault(rotulo, {"local": rotulo, "municipio": loc.get("municipio") or "",
                                       "estado": loc.get("uf_nome") or (nome_uf(uf) if uf else ""),
                                       "pasta": str(raiz / sub) if sub else str(raiz), "fotos": []})
        pasta = Path(g["pasta"])
        pasta.mkdir(parents=True, exist_ok=True)
        if R.get("so_aves"):
            f = dict(f, especies=[e for e in f.get("especies") or [] if e.get("grupo") in (None, "aves")])
        ponto, aprox = (tuple(f["gps"]) if f.get("gps") else None), None
        if not ponto and (R.get("gps") or R.get("planilha")):
            ch = (uf, loc.get("municipio") or "")
            if ch not in centros:
                centros[ch] = centro_municipio(*ch)
            if centros[ch]:
                ponto, aprox = centros[ch][:2], centros[ch][2]
        f = dict(f, ponto=ponto)
        nome = Path(f["caminho"]).stem + ".jpg"
        n = 2
        while (pasta / nome).exists():  # nomes iguais de pastas diferentes
            nome = f"{Path(f['caminho']).stem}_{n}.jpg"
            n += 1
        item = {"arquivo": nome, "original": f["caminho"], "especies": f.get("especies") or [], "data": f.get("data"),
                "raio_km": aprox}
        try:
            item.update(jpg_preparado(f["caminho"], pasta / nome, R["max_bytes"], R.get("max_lado"),
                                      gps=ponto if (aprox is not None and R.get("gps")) else None))
        except Exception as e:
            item["erro"] = str(e)
        if R.get("texto"):
            item["texto"] = texto_bluesky(f)
        g["fotos"].append(item)
        f_ok = f
        g.setdefault("_fotos", []).append(f_ok)
    out = {"ok": True, "rede": rede, "nome": R["nome"], "pasta": str(raiz), "url": R["url"], "grupos": []}
    todas = [x for g in grupos.values() for x in g.pop("_fotos")]
    out["grupos"] = list(grupos.values())
    if R.get("planilha"):
        texto, resumo = planilha_ebird(todas)
        arq = raiz / "ebird_importar.csv"
        arq.write_text(texto, encoding="utf-8")
        out["planilha"] = str(arq)
        out["listas"] = resumo
    return out


def preparar_wikiaves(fotos: list[dict], base: Path | None = None) -> dict:
    return preparar("wikiaves", fotos, base)
