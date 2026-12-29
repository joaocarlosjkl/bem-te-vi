"""Prévias editadas de outro programa de fotos (opção em ⚙ → Fotos).

O outro programa guarda, ao lado do catálogo dele (arquivo .lrcat), uma pasta "<nome> Previews.lrdata"
com as prévias já com as edições (cor, corte, endireitar). Aqui só LEMOS: o catálogo é aberto em modo
somente leitura ("immutable": nenhum arquivo é criado nem travado na pasta dele).

- Só fotos editadas e com a prévia em dia (a prévia foi feita depois da última edição).
- A prévia vem no quadro do sensor (sem girar) e já cortada: `geometria` diz onde ela cai na foto
  girada que o Bem-te-vi mostra (centro, tamanho e ângulo), para as marcações ficarem no lugar.
- Imagens servidas ficam guardadas em catalogo/editadas (já giradas), por versão da edição.
"""
from __future__ import annotations

import glob
import io
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

import catalogo

# código de orientação do outro programa → quartos de volta (horário) do quadro do sensor para a foto em pé
_GIRO = {"AB": 0, "BC": 1, "CD": 2, "DA": 3}

_TRAVA = threading.Lock()
_IDX: dict = {"chave": None, "por_caminho": {}, "por_nome": {}, "base": None, "conferido": 0.0, "lendo": False, "erro": None}


def pasta_previas(arq_catalogo: str) -> Path:
    p = Path(arq_catalogo)
    return p.with_name(p.stem + " Previews.lrdata")


def valido(arq_catalogo: str) -> str | None:
    """Erro em português, ou None se dá para usar."""
    if not arq_catalogo or not arq_catalogo.lower().endswith(".lrcat"):
        return "escolha o arquivo do catálogo (.lrcat)"
    if not os.path.isfile(arq_catalogo):
        return "o catálogo não foi encontrado"
    if not (pasta_previas(arq_catalogo) / "previews.db").is_file():
        return "a pasta das prévias deste catálogo não foi encontrada"
    return None


def _so_leitura(arq: str) -> sqlite3.Connection:
    uri = "file:" + Path(arq).resolve().as_posix().replace("?", "%3F").replace("#", "%23") + "?mode=ro&immutable=1"
    return sqlite3.connect(uri, uri=True)


def _num(texto: str, nome: str, padrao: float) -> float:
    m = re.search(nome + r" = (-?[\d.]+(?:e-?\d+)?)", texto)
    return float(m.group(1)) if m else padrao


def _chave(c: str) -> str:
    return os.path.normcase(os.path.normpath(c))


def ler_indice(arq_catalogo: str) -> dict:
    """{caminho normalizado: dados da prévia} só das fotos editadas com prévia em dia."""
    base = pasta_previas(arq_catalogo)
    cat = _so_leitura(arq_catalogo)
    q = """select r.absolutePath || f.pathFromRoot || l.baseName || '.' || l.extension, l.baseName || '.' || l.extension,
                  i.captureTime, i.orientation, i.fileWidth, i.fileHeight, s.croppedWidth, s.croppedHeight, s.text,
                  e.uuid, e.digest,
                  (select group_concat(cast(pl.longDimension as int)) from p.PyramidLevel pl where pl.uuid = e.uuid and pl.digest = e.digest)
           from Adobe_images i
           join AgLibraryFile l on i.rootFile = l.id_local
           join AgLibraryFolder f on l.folder = f.id_local
           join AgLibraryRootFolder r on f.rootFolder = r.id_local
           join Adobe_imageDevelopSettings s on s.image = i.id_local
           join p.ImageCacheEntry e on e.imageId = i.id_local
           where i.masterImage is null and s.hasDevelopAdjustmentsEx = 1 and s.digest = e.digest"""
    por_caminho, nomes = {}, {}
    try:
        cat.execute("attach database ? as p", ("file:" + (base / "previews.db").resolve().as_posix() + "?mode=ro&immutable=1",))
        for cam, nome, data, ori, fw, fh, cw, ch, texto, uuid, dig, niveis in cat.execute(q):
            if ori not in _GIRO or not (fw and fh and cw and ch and niveis):
                continue
            texto = texto or ""
            x = {"u": uuid, "d": dig, "k": _GIRO[ori], "fw": fw, "fh": fh, "cw": cw, "ch": ch,
                 "l": _num(texto, "CropLeft", 0), "t": _num(texto, "CropTop", 0),
                 "r": _num(texto, "CropRight", 1), "b": _num(texto, "CropBottom", 1),
                 "a": _num(texto, "CropAngle", 0), "niveis": sorted(int(n) for n in str(niveis).split(",")),
                 "data": (data or "")[:19]}
            por_caminho[_chave(cam)] = x
            nomes.setdefault(nome.lower(), []).append(x)
    finally:
        cat.close()
    return {"por_caminho": por_caminho, "por_nome": nomes, "base": str(base)}


def _assinatura(arq_catalogo: str):
    try:
        return tuple(os.stat(x).st_mtime_ns for x in (arq_catalogo, pasta_previas(arq_catalogo) / "previews.db"))
    except OSError:
        return None


def indice(config: dict, esperar: bool = False) -> dict | None:
    """O índice do catálogo escolhido em ⚙ (None com a opção desligada). Relê por trás quando o
    catálogo muda (conferido no máximo a cada 20 s); enquanto isso vale o anterior."""
    op = config.get("previas_externas") or {}
    arq = op.get("catalogo") or ""
    if not op.get("ligado") or valido(arq):
        return None
    agora = time.time()
    with _TRAVA:
        mesmo = _IDX["chave"] and _IDX["chave"][0] == arq
        if mesmo and agora - _IDX["conferido"] < 20:
            return _IDX
        _IDX["conferido"] = agora
        ass = _assinatura(arq)
        if mesmo and _IDX["chave"][1] == ass:
            return _IDX
        if _IDX["lendo"]:
            return _IDX if mesmo else None
        _IDX["lendo"] = True

    def ler():
        try:
            novo = ler_indice(arq)
            with _TRAVA:
                _IDX.update(novo, chave=(arq, ass), erro=None)
        except Exception as e:  # catálogo aberto e ocupado pelo outro programa: fica o anterior
            with _TRAVA:
                _IDX["erro"] = str(e)
                _IDX["conferido"] = 0.0 if not mesmo else _IDX["conferido"]
        finally:
            with _TRAVA:
                _IDX["lendo"] = False

    if esperar or not mesmo:
        ler()
        return _IDX if _IDX["chave"] and _IDX["chave"][0] == arq else None
    threading.Thread(target=ler, daemon=True).start()
    return _IDX


def achar(idx: dict | None, caminho: str, data: str | None = None) -> dict | None:
    """A prévia editada da foto: pelo caminho; senão pelo nome do arquivo, se for o único com esse
    nome no outro catálogo E da mesma hora (cópias da foto em outra pasta)."""
    if not idx:
        return None
    x = idx["por_caminho"].get(_chave(caminho))
    if x or not data:
        return x
    xs = idx["por_nome"].get(os.path.basename(caminho).lower()) or []
    return xs[0] if len(xs) == 1 and xs[0]["data"][:19] == str(data)[:19].replace(" ", "T") else None


def geometria(x: dict) -> dict:
    """Onde a prévia cai na foto em pé (como o Bem-te-vi mostra): centro (0–1), tamanho (fração da
    largura da foto), ângulo (graus, horário) e a proporção da foto, para a tela conferir."""
    k, fw, fh = x["k"], x["fw"], x["fh"]
    cx, cy = (x["l"] + x["r"]) / 2, (x["t"] + x["b"]) / 2  # no quadro do sensor
    if k == 1:
        cx, cy = 1 - cy, cx
    elif k == 2:
        cx, cy = 1 - cx, 1 - cy
    elif k == 3:
        cx, cy = cy, 1 - cx
    larg = fh if k % 2 else fw  # largura da foto em pé, em pixels do original
    w, h = (x["ch"], x["cw"]) if k % 2 else (x["cw"], x["ch"])
    return {"v": x["d"][:10], "x": round(cx, 5), "y": round(cy, 5), "w": round(w / larg, 5), "h": round(h / larg, 5),
            "a": x["a"], "ar": round((fh / fw) if k % 2 else (fw / fh), 4), "max": x["niveis"][-1]}


def _arquivo_nivel(idx: dict, x: dict, n: int) -> str | None:
    u = x["u"]
    arq = os.path.join(idx["base"], u[0], u[:4], f"{u}-{x['d']}_{n}")
    if os.path.isfile(arq):
        return arq
    achados = glob.glob(os.path.join(glob.escape(os.path.join(idx["base"], u[0], u[:4])), f"{u}-{x['d']}_*"))
    return achados[0] if achados else None


def imagem(idx: dict, x: dict, tam: int) -> bytes | None:
    """JPEG da prévia editada, em pé: o menor nível com o lado maior >= tam (ou o maior que houver).
    Guardado em catalogo/editadas (a 2ª vez sai de lá)."""
    niveis = x["niveis"]
    n = next((v for v in niveis if v >= tam), niveis[-1])
    guarda = catalogo.PASTA_CATALOGO / "editadas" / f"{x['u']}-{x['d'][:10]}_{n}.jpg"
    if guarda.is_file():
        return guarda.read_bytes()
    arq = _arquivo_nivel(idx, x, n)
    if not arq:
        return None
    dados = Path(arq).read_bytes()
    if x["k"]:
        from PIL import Image
        im = Image.open(io.BytesIO(dados))
        im = im.transpose({1: Image.Transpose.ROTATE_270, 2: Image.Transpose.ROTATE_180, 3: Image.Transpose.ROTATE_90}[x["k"]])
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=90)
        dados = buf.getvalue()
    guarda.parent.mkdir(parents=True, exist_ok=True)
    tmp = guarda.with_suffix(".tmp")
    tmp.write_bytes(dados)
    os.replace(tmp, guarda)
    return dados


GRANDE = 1500  # a partir daqui a prévia editada serve para "Copiar como JPG"
