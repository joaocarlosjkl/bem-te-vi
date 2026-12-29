"""Cópias exportadas herdam o cadastro das originais.

Uma pasta com JPG exportados (para imprimir, publicar...) guarda as mesmas fotos que já foram identificadas
e conferidas na pasta de cima ou numa pasta vizinha. Ao abrir a pasta das cópias, cada uma procura a sua
original (mesmo nome, sem a extensão, e mesma hora da foto) e recebe o que foi CONFIRMADO nela: espécies,
pessoas, objetos, local e estrelas. Nada é gravado nas originais nem criado ao lado das cópias.

- Marcações pendentes, rejeitadas ou ignoradas da original não vêm (senão haveria trabalho em dobro).
- Cópia cortada: as duas imagens são comparadas para achar o lugar de cada marcação; o que ficou fora do
  corte não vem. Sem conseguir comparar, vêm só os nomes, sem quadrado.
- Depois disso as cópias acompanham a original: o que for confirmado ou mudado nela passa para a cópia ao
  abrir a pasta, a não ser que a pessoa tenha mudado a própria cópia.

copias.json: {cópia: {"de": original, "m": transformação ou None, "ids": {id na cópia: id na original},
"dec": {id na cópia: decisão recebida}}}; copias_vistas.json: {"nao": {cópia: data do arquivo sem original},
"fontes": {pasta da original: assinatura das decisões na última vez}}.
"""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import catalogo

ARQ, ARQ_VISTAS = "copias.json", "copias_vistas.json"
DENTRO_MIN = 0.4  # parte da marcação que precisa ter ficado dentro do corte
_ler, _salvar = catalogo._ler_json, catalogo._salvar_json


def _exportada(nome: str) -> bool:
    return os.path.splitext(nome)[1].lower() in catalogo.EXT_JPG


def _vizinhas(pasta: str) -> list[str]:
    """Onde a original pode estar: a pasta de cima e as outras pastas dentro dela, já identificadas."""
    cima = os.path.dirname(pasta)
    if not cima or cima == pasta:
        return []
    try:
        irmas = sorted(e.path for e in os.scandir(cima) if e.is_dir() and not e.name.startswith(".")
                       and e.name.lower() not in catalogo.NAO_JUNTAR)
    except OSError:
        irmas = []
    eu = os.path.normcase(pasta)
    return [p for p in [cima, *irmas] if os.path.normcase(p) != eu
            and (catalogo.pasta_dados(p) / "resultados.json").exists()]


def _assinatura(pasta: str) -> list:
    out = []
    for n in ("confirmacoes.json", "aves_extras.json", "coisas_dec.json"):
        try:
            out.append((catalogo.pasta_dados(pasta) / n).stat().st_mtime_ns)
        except OSError:
            out.append(0)
    return out


def candidatas(pasta: str) -> dict[str, list[str]]:
    """{caminho da cópia: [pastas com uma foto de mesmo nome]}: só os nomes, sem abrir nenhuma foto."""
    area = catalogo.pasta_dados(pasta)
    nomes = [n for n in catalogo.fotos_da_pasta(pasta) if _exportada(n)]
    if not nomes:
        return {}
    viz = _vizinhas(pasta)
    if not viz:
        return {}
    ja = {f["arquivo"].lower() for f in (_ler(area / "resultados.json", None) or {}).get("fotos", [])}
    nao = _ler(area / ARQ_VISTAS, {}).get("nao", {})
    por_nome = {}
    for q in viz:
        for n in catalogo.fotos_da_pasta(q):
            por_nome.setdefault(os.path.splitext(n)[0].lower(), []).append(q)
    out = {}
    for n in nomes:
        c = os.path.join(pasta, n)
        ps = por_nome.get(os.path.splitext(n)[0].lower())
        if ps and n.lower() not in ja and nao.get(c) != os.stat(c).st_mtime_ns:
            out[c] = list(dict.fromkeys(ps))
    # só vale a original que já foi identificada (se entrar depois, a cópia é achada na próxima abertura)
    feitas = {q: {os.path.splitext(f["arquivo"])[0].lower() for f in (_ler(catalogo.pasta_dados(q) / "resultados.json", None)
                                                                      or {}).get("fotos", [])}
              for q in {q for ps in out.values() for q in ps}}
    out = {c: [q for q in ps if os.path.splitext(os.path.basename(c))[0].lower() in feitas[q]] for c, ps in out.items()}
    return {c: ps for c, ps in out.items() if ps}


def mudaram(pasta: str) -> list[str]:
    """Pastas das originais com decisões novas desde a última vez."""
    area = catalogo.pasta_dados(pasta)
    if not (area / ARQ).exists():
        return []
    fontes = _ler(area / ARQ_VISTAS, {}).get("fontes", {})
    return [q for q, a in fontes.items() if _assinatura(q) != a]


def precisa(pasta: str) -> int:
    """Quantas fotos ainda podem receber o cadastro (0 = nada a fazer; -1 = só acompanhar as originais)."""
    return len(candidatas(pasta)) or (-1 if mudaram(pasta) else 0)


# ---- onde cada marcação caiu na cópia ----

def alinhar(original, copia):
    """Transformação (2x3, em frações da imagem) da original para a cópia, ou None se não der para confiar."""
    import cv2
    import numpy as np

    def cinza(img):
        g = img.convert("L")
        g.thumbnail((1000, 1000))
        return np.asarray(g)

    a, b = cinza(original), cinza(copia)
    sift = cv2.SIFT_create(4000)
    (ka, da), (kb, db) = sift.detectAndCompute(a, None), sift.detectAndCompute(b, None)
    if da is None or db is None or len(ka) < 10 or len(kb) < 10:
        return None
    pares = [m for m, *r in cv2.BFMatcher().knnMatch(da, db, k=2) if r and m.distance < 0.75 * r[0].distance]
    if len(pares) < 12:
        return None
    pa = np.float32([ka[m.queryIdx].pt for m in pares])
    pb = np.float32([kb[m.trainIdx].pt for m in pares])
    M, bons = cv2.estimateAffinePartial2D(pa, pb, method=cv2.RANSAC, ransacReprojThreshold=4)
    n = int(bons.sum()) if bons is not None else 0
    if M is None or n < 12 or n < 0.25 * len(pares):
        return None
    if not 0.5 < float(np.hypot(M[0, 0], M[1, 0])) < 20:
        return None
    ha, wa = a.shape
    hb, wb = b.shape
    return [[float(M[0, 0]) * wa / wb, float(M[0, 1]) * ha / wb, float(M[0, 2]) / wb],
            [float(M[1, 0]) * wa / hb, float(M[1, 1]) * ha / hb, float(M[1, 2]) / hb]]


IGUAL = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]


def levar_caixa(caixa, m):
    """A marcação no quadro da cópia; None = ficou fora do corte."""
    x0, y0, x1, y1 = caixa
    ps = [(m[0][0] * x + m[0][1] * y + m[0][2], m[1][0] * x + m[1][1] * y + m[1][2])
          for x in (x0, x1) for y in (y0, y1)]
    # girada alguns graus, o retângulo em volta cresce: usa o meio dos cantos de cada lado
    xs, ys = sorted(p[0] for p in ps), sorted(p[1] for p in ps)
    a, b, c, d = (xs[0] + xs[1]) / 2, (ys[0] + ys[1]) / 2, (xs[2] + xs[3]) / 2, (ys[2] + ys[3]) / 2
    r = [max(0.0, a), max(0.0, b), min(1.0, c), min(1.0, d)]
    area = (c - a) * (d - b)
    if area <= 0 or r[2] <= r[0] or r[3] <= r[1] or (r[2] - r[0]) * (r[3] - r[1]) < DENTRO_MIN * area:
        return None
    return [round(v, 4) for v in r]


# ---- o que vem da original ----

def _confirmadas(P, o: str) -> dict:
    """{id: (marcação, decisão)} do que foi confirmado na original."""
    out, aves = {}, P.aves_da_foto(o)
    for i, a in enumerate(aves):
        d = P.decisoes.get(o) if i == 0 else (P.extras.get(o) or {}).get(a["id"])
        if d and d.get("status") == "confirmada":
            out[a["id"]] = (a, d)
    return out


def _marca(a: dict, d: dict, m):
    """A marcação da original como ela fica na cópia (None = fora do corte)."""
    cx = a.get("caixa")
    if cx and m:
        cx = levar_caixa(cx, m)
        if not cx:
            return None
    elif cx:
        cx = None  # não deu para saber o lugar: só o nome
    r = {k: v for k, v in a.items() if k not in ("id", "manual", "recorte", "origem")}
    if (g := d.get("grupo") or a.get("grupo")):
        r["grupo"] = g
    return dict(r, caixa=cx, recorte=None, sugestoes=a.get("sugestoes") or [])


VAZIA = {"caixa": None, "recorte": None, "conf": None, "sugestoes": [], "lista": None, "alerta_fora": None}


def _espelhar(f: dict):
    """Os campos da 1ª marcação também ficam na foto (formato do resultados.json)."""
    p = f["aves"][0]
    f.update(caixa=p.get("caixa"), recorte=p.get("recorte"), conf_deteccao=p.get("conf"),
             sugestoes=p.get("sugestoes") or [], alerta_fora=p.get("alerta_fora"), lista=p.get("lista"))


def _mesma(a, b) -> bool:
    tirar = lambda x: {k: v for k, v in (x or {}).items() if k not in ("em", "origem")}
    return tirar(a) == tirar(b)


def herdar(pasta: str, abrir) -> dict:
    """Traz o cadastro das originais para as cópias desta pasta e atualiza o das que já tinham vindo.
    `abrir(pasta)` devolve a Pasta (confirmar.py) com as decisões mais novas."""
    import metadados
    from confirmar import Pasta
    from identificar import abrir_imagem

    pasta = catalogo.normalizar(pasta)
    area = catalogo.pasta_dados(pasta)
    cand = candidatas(pasta)
    vistas = _ler(area / ARQ_VISTAS, {})
    nao, fontes = vistas.setdefault("nao", {}), vistas.setdefault("fontes", {})
    agora = datetime.now().isoformat(timespec="seconds")
    lidas = metadados._exiftool_json([Path(c) for c in cand], ["SubSecDateTimeOriginal", "DateTimeOriginal", "CreateDate",
                                                               "XMP-crs:HasCrop", "XMP-xmp:Rating"]) if cand else {}
    pares = {}  # cópia: (Pasta da original, foto da original, dados lidos, data)
    for c, pastas in cand.items():
        x = lidas.get(str(Path(c).resolve()).lower(), {})
        data = next((dt for k in ("SubSecDateTimeOriginal", "DateTimeOriginal", "CreateDate")
                     if (dt := metadados._data(x.get(k)))), None)
        achou = None
        for q in pastas if data else []:
            Q = abrir(q)
            for f in Q.por_caminho.values():
                if (os.path.splitext(f["arquivo"])[0].lower() == Path(c).stem.lower() and f.get("data")
                        and not f.get("copia_de")  # a original nunca é outra cópia
                        and f["data"][:19] == data.isoformat()[:19]):
                    achou = (Q, f, x, data)
                    break
            if achou:
                break
        if achou:
            pares[c] = achou
        else:
            nao[c] = os.stat(c).st_mtime_ns

    def fazer(c):
        """Compara as imagens e guarda a prévia (a cópia já aberta, para não ler de novo depois)."""
        Q, f, x, _ = pares[c]
        img = abrir_imagem(Path(c), 1600)
        img.thumbnail((1600, 1600))
        m, previa = None, Q.saida / (f.get("previa") or "-")
        try:
            from PIL import Image
            o = Image.open(previa) if previa.is_file() else abrir_imagem(Path(f["caminho"]), 1600)
            m = alinhar(o, img)
            mesma_forma = abs(o.width / o.height - img.width / img.height) < 0.02
            if m is None and mesma_forma and str(x.get("HasCrop")).lower() != "true":
                m = IGUAL  # foto lisa demais para comparar, mas inteira
        except Exception:
            m = None
        rel = f"previas/{Path(c).stem}.jpg"
        (area / "previas").mkdir(parents=True, exist_ok=True)
        img.convert("RGB").save(area / rel, "JPEG", quality=85)
        return c, m, rel

    with ThreadPoolExecutor(4) as ex:
        feitas = list(ex.map(fazer, pares))

    res = _ler(area / "resultados.json", None)
    novo_res = res is None
    if novo_res:
        res = {"pasta": pasta, "local": None, "grupos": [], "gerado_em": agora, "fotos": [], "sequencias": {}}
    copias = _ler(area / ARQ, {})
    j = {n: _ler(area / n, {}) for n in ("confirmacoes.json", "aves_extras.json", "aves_apagadas.json", "coisas_dec.json",
                                         "coisas_manuais.json", "info.json", "estrelas.json", "pessoas_xmp.json",
                                         "locais_fotos.json", "gravadas.json", "xmp_conferidas.json")}
    dec, ext, apag = j["confirmacoes.json"], j["aves_extras.json"], j["aves_apagadas.json"]
    copiar = lambda x: json.loads(json.dumps(x))

    def por(c, k, d):  # decisão da marcação k (número) da cópia
        if k == 1:
            dec[c] = d
        else:
            ext.setdefault(c, {})[str(k)] = d

    n_novas = sem_lugar = 0
    mexidas, infos = set(), {}
    for c, m, rel in feitas:
        Q, f, x, data = pares[c]
        o = f["caminho"]
        reg = {"de": o, "m": m, "ids": {}, "dec": {}}
        aves = []
        dec.pop(c, None)
        ext.pop(c, None)
        for id_, (a, d) in _confirmadas(Q, o).items():
            mk = _marca(a, d, m)
            if mk is None:
                reg["ids"][f"fora{id_}"] = id_
                continue
            aves.append(mk)
            k = len(aves)
            d = dict(copiar(d), origem="copia")
            por(c, k, d)
            reg["ids"][str(k)], reg["dec"][str(k)] = id_, d
            sem_lugar += bool(a.get("caixa")) and not mk["caixa"]
        novo = {"arquivo": Path(c).name, "caminho": c, "data": data.isoformat(), "gps": f.get("gps"),
                "local_foto": f.get("local_foto"), "previa": rel, "classificador_viu_ave": None, "massa_lista": 0.0,
                "aves": aves or [dict(VAZIA)], "grupo": None, "copia_de": o}
        if f.get("coisas"):
            novo["coisas"] = [dict(copiar(y), caixa=None) for y in f["coisas"]]
        _espelhar(novo)
        res["fotos"].append(novo)
        res["grupos"] = list(dict.fromkeys(res.get("grupos", []) + (Q.resultados.get("grupos") or ["aves"])))
        for nome, d_ in (("coisas_dec.json", Q.coisas_dec), ("coisas_manuais.json", Q.coisas_man), ("info.json", Q.info_fotos)):
            if d_.get(o):
                j[nome][c] = copiar(d_[o])
        if x.get("Rating") is None:  # a estrela de dentro da cópia (dada antes de exportar) vale mais
            if Q not in infos:
                infos[Q] = Q.info_xmp()
            est = Q.estrelas.get(o)
            est = est if est is not None else (infos[Q].get(o) or {}).get("estrelas")
            if est is not None:
                j["estrelas.json"][c] = est
        j["pessoas_xmp.json"][c] = {"em": agora}
        j["xmp_conferidas.json"].update({c: agora, "dentro:" + c: agora})
        copias[c] = reg
        mexidas.add(c)
        n_novas += 1

    # As que já tinham vindo: acompanham a original
    n_mudou, por_c = 0, {f["caminho"]: f for f in res["fotos"]}
    velhas = {os.path.normcase(q) for q in mudaram(pasta)}
    for c, reg in copias.items():
        q = os.path.dirname(reg["de"])
        if c in mexidas or c not in por_c or os.path.normcase(q) not in velhas or not os.path.isdir(q):
            continue
        Q, f = abrir(q), por_c[c]
        if reg["de"] not in Q.por_caminho:
            continue
        atuais, mexeu = _confirmadas(Q, reg["de"]), False
        meu = lambda k: dec.get(c) if k == "1" else (ext.get(c) or {}).get(k)
        de_la = {v: k for k, v in reg["ids"].items()}
        for k, id_ in list(reg["ids"].items()):
            if k.startswith("fora"):
                continue
            d = atuais.get(id_, (None, None))[1]
            if _mesma(d, reg["dec"].get(k)) or not _mesma(meu(k), reg["dec"].get(k)):
                continue  # nada mudou lá, ou a pessoa mudou a cópia
            if d:
                d = dict(copiar(d), origem="copia")
                por(c, int(k), d)
                if k in apag.get(c, []):
                    apag[c].remove(k)
                g = d.get("grupo")
                if g:
                    f["aves"][int(k) - 1]["grupo"] = g
            else:  # desfeita ou tirada na original: some da cópia
                (dec.pop(c, None) if k == "1" else (ext.get(c) or {}).pop(k, None))
                if k not in apag.setdefault(c, []):
                    apag[c].append(k)
            reg["dec"][k] = d
            mexeu = True
        for id_, (a, d) in atuais.items():
            if id_ in de_la:
                continue
            mk = _marca(a, d, reg.get("m"))
            if mk is None:
                reg["ids"][f"fora{id_}"] = id_
                continue
            if len(f["aves"]) == 1 and not reg["dec"] and not f["aves"][0].get("caixa") and not dec.get(c):
                f["aves"] = []  # estava sem marcação nenhuma
            f["aves"].append(mk)
            k = len(f["aves"])
            d = dict(copiar(d), origem="copia")
            por(c, k, d)
            reg["ids"][str(k)], reg["dec"][str(k)] = id_, d
            mexeu = True
        if mexeu:
            _espelhar(f)
            mexidas.add(c)
            n_mudou += 1

    for q in {os.path.dirname(r["de"]) for r in copias.values()}:
        fontes[q] = _assinatura(q)
    if mexidas:
        for f in res["fotos"]:  # cada marcação com o seu recorte (refeito da foto quando a tela pedir)
            if f["caminho"] in mexidas:
                for k, a in enumerate(f["aves"]):
                    a["recorte"] = f"recortes/{Path(f['arquivo']).stem}{f'_ave{k + 1}' if k else ''}.jpg" if a.get("caixa") else f["previa"]
                _espelhar(f)
        res["fotos"].sort(key=lambda r: (r.get("data") is None, r.get("data") or "", r["arquivo"]))
        if not novo_res and (area / "vetores.npy").exists():
            _vetores(area, res)
        for n, d in j.items():
            if d or (area / n).exists():
                _salvar(area / n, d)
        _salvar(area / ARQ, copias)
        _salvar(area / "resultados.json", res)  # por último: é ele que diz que a pasta está identificada
        # Local da original, se for diferente do da pasta; e tudo conta como gravado (nenhum .xmp é criado:
        # só quando a pessoa mudar alguma coisa na cópia)
        P = Pasta(pasta, abrir(os.path.dirname(copias[next(iter(mexidas))]["de"])).tax)
        for c in mexidas:
            if c in pares:
                lo, lc = pares[c][0].local_da_foto(copias[c]["de"]), P.local_da_foto(c)
                if lo and (lo.get("uf"), lo.get("municipio")) != ((lc or {}).get("uf"), (lc or {}).get("municipio")):
                    P.locais_fotos[c] = {k: v for k, v in lo.items() if k != "herdado_de"}
        for c in mexidas:
            g = P.gravadas.get(c)
            if g and g.get("origem") != "copia":
                continue  # a pessoa já mudou esta cópia e o .xmp dela existe: a diferença fica para gravar
            P.gravadas[c] = {"tags": [], "estrelas": P.estrelas.get(c), "dentro": False,
                             "info": dict(P.info_fotos.get(c) or {}), "xmp": str(Path(c).with_suffix(".xmp")),
                             "em": agora, "origem": "copia"}
        for c, _, tags, _, _ in P._a_gravar({c for c in mexidas if P.gravadas[c].get("origem") == "copia"}):
            if tags:  # o que o programa gravaria agora conta como gravado
                P.gravadas[c]["tags"] = tags
        _salvar(P.arq_locais, P.locais_fotos)
        _salvar(P.arq_grav, P.gravadas)
        for c in mexidas:  # recorte de uma marcação que mudou de lugar na lista não vale mais
            for a in P.por_caminho.get(c, {}).get("aves") or []:
                if a.get("caixa") and c in pares:
                    (area / a["recorte"]).unlink(missing_ok=True)
    if n_novas:
        metadados.ler_dentro_das_fotos([Path(c) for c in por_c], area / "dentro_das_fotos.json")
    _salvar(area / ARQ_VISTAS, vistas)
    return {"ok": True, "novas": n_novas, "mudou": n_mudou, "sem_lugar": sem_lugar}


def _vetores(area: Path, res: dict):
    """vetores.npy segue a ordem das fotos: as cópias entram com zeros (não ensinam nada de novo à memória)."""
    import numpy as np

    antes = _ler(area / "resultados.json", {}).get("fotos", [])
    try:
        V = np.load(area / "vetores.npy")
    except Exception:
        return
    if len(V) == len(antes):
        i = {f["caminho"]: k for k, f in enumerate(antes)}
        z = np.zeros(V.shape[1], V.dtype)
        np.save(area / "vetores.npy", np.stack([V[i[f["caminho"]]] if f["caminho"] in i else z for f in res["fotos"]]))
