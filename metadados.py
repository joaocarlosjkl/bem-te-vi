"""
Metadados das fotos (só leitura) e agrupamento de sequências.

- ler_metadados: data/hora da captura (com fração de segundo) e GPS, pelo exiftool.
  Se a foto não tiver GPS mas o foto.xmp tiver (ex.: geotag feito em outro programa), usa o do XMP.
- agrupar: junta fotos seguidas da mesma ave (rajada): pouco tempo entre uma e outra
  E recortes parecidos (comparando as "impressões" do BioCLIP de cada recorte).
"""

import json
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from taxonomia import achar_exiftool, sidecar

# Padrões do agrupamento (ajustáveis no identificar.py)
SEG_MAX = 20      # segundos, no máximo, entre uma foto e a seguinte da sequência
SIM_MIN = 0.80    # semelhança mínima (0 a 1) entre os recortes de duas fotos seguidas
# Plantas e fungos: a mesma planta é fotografada em partes diferentes (tronco, flor, folha), que não se
# parecem entre si. Aí vale só o tempo (mais folgado) e o grupo: duas fotos seguidas de planta até
# SEG_PLANTA segundos uma da outra são a mesma sequência.
SEG_PLANTA = 120
GRUPOS_SO_TEMPO = ("plantas", "fungos")


def _data(texto) -> datetime | None:
    if not texto or not isinstance(texto, str):
        return None
    m = re.match(r"(\d{4}):(\d\d):(\d\d) (\d\d):(\d\d):(\d\d)(\.\d+)?", texto)
    if not m or m.group(1) == "0000":
        return None
    d = datetime(*map(int, m.groups()[:6]))
    if m.group(7):
        d = d.replace(microsecond=int(float(m.group(7)) * 1e6))
    return d


def _data_do_nome(nome: str) -> datetime | None:
    m = re.search(r"(20\d\d)(\d\d)(\d\d)[_-]?(\d\d)(\d\d)(\d\d)", nome)
    try:
        return datetime(*map(int, m.groups())) if m else None
    except ValueError:
        return None


def _exiftool_json(arquivos: list[Path], campos: list[str]) -> dict[str, dict]:
    if not arquivos:
        return {}
    args = ["-json", "-n", "-charset", "filename=utf8"] + [f"-{c}" for c in campos] + [str(a) for a in arquivos]
    with tempfile.NamedTemporaryFile("w", suffix=".args", delete=False, encoding="utf-8") as f:
        f.write("\n".join(args))
        arq_args = f.name
    try:
        r = subprocess.run([achar_exiftool(), "-@", arq_args], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           encoding="utf-8", errors="replace")
        dados = json.loads(r.stdout or "[]")
    except Exception as e:
        print(f"  Não consegui ler os metadados com o exiftool ({e}).")
        return {}
    finally:
        Path(arq_args).unlink(missing_ok=True)
    return {str(Path(d["SourceFile"]).resolve()).lower(): d for d in dados}


def _gps(d: dict):
    lat, lon = d.get("GPSLatitude"), d.get("GPSLongitude")
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and (lat or lon):
        return [round(float(lat), 6), round(float(lon), 6)]
    return None


def ler_metadados(fotos: list[Path]) -> dict[Path, dict]:
    """foto -> {"data": datetime|None, "gps": [lat, lon]|None}. Não altera nada."""
    campos = ["SubSecDateTimeOriginal", "DateTimeOriginal", "CreateDate",
              "Composite:GPSLatitude", "Composite:GPSLongitude"]
    da_foto = _exiftool_json(fotos, campos)
    xmps = [sidecar(f) for f in fotos if sidecar(f).exists()]
    do_xmp = _exiftool_json(xmps, ["XMP:GPSLatitude", "XMP:GPSLongitude"]) if xmps else {}
    saida = {}
    for f in fotos:
        d = da_foto.get(str(f.resolve()).lower(), {})
        data = (_data(d.get("SubSecDateTimeOriginal")) or _data(d.get("DateTimeOriginal"))
                or _data(d.get("CreateDate")) or _data_do_nome(f.stem))
        gps = _gps(d) or _gps(do_xmp.get(str(sidecar(f).resolve()).lower(), {}))
        saida[f] = {"data": data, "gps": gps}
    return saida


TAGS_HIERARQUICAS = ["XMP-lr:HierarchicalSubject", "XMP-digiKam:TagsList", "XMP-microsoft:LastKeywordXMP"]


def ler_dentro_das_fotos(fotos: list[Path], arq_cache: Path, so_cache: bool = False,
                         stats: dict | None = None) -> dict[str, dict]:
    """Estrelas e tags gravadas DENTRO de cada foto (muitos programas gravam dentro do JPG;
    a câmera põe as estrelas dentro do CR3). Só leitura.

    Ler isso é lento (~60 ms por foto), então fica guardado em `arq_cache` e só é relido
    quando a foto muda (data de modificação ou tamanho). `so_cache=True`: não lê nada novo.
    Devolve {caminho normalizado: {"estrelas": n ou None, "tags": [...], "mtime": t}}.
    `stats`: data e tamanho já listados (taxonomia.listar_arquivos), no lugar de um os.stat por foto.
    """
    import os

    from taxonomia import CAMPOS_ESTRELAS, estrelas_de, rodar_exiftool

    try:
        cache = json.loads(arq_cache.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        cache = {}
    chave = lambda p: os.path.normcase(os.path.abspath(str(p)))
    out, ler = {}, []
    for f in fotos:
        c = chave(f)
        if stats is not None:
            if c not in stats:
                continue
            marca = list(stats[c])
        else:
            try:
                st = os.stat(f)
            except OSError:
                continue
            marca = [st.st_mtime, st.st_size]
        if cache.get(c, {}).get("marca") == marca:
            out[c] = {"estrelas": cache[c]["estrelas"], "tags": cache[c].get("tags", []), "mtime": marca[0]}
        elif not so_cache:
            ler.append((f, c, marca))
    if ler:
        dados = {}
        try:
            r = rodar_exiftool(["-j", "-n", "-G1", "-fast2", *[f"-{x}" for x in CAMPOS_ESTRELAS + TAGS_HIERARQUICAS],
                                *[str(f) for f, _, _ in ler]])
            dados = {chave(d["SourceFile"]): d for d in json.loads(r.stdout or "[]")}
        except Exception as e:
            print(f"  Não consegui ler as estrelas das fotos ({e}).")
        for f, c, marca in ler:
            if c in dados:  # foto que o exiftool não leu fica para a próxima vez
                d = dados[c]
                n = estrelas_de(d)
                tags = []
                for campo in TAGS_HIERARQUICAS:
                    v = d.get(campo)
                    tags += [str(x) for x in (v if isinstance(v, list) else [v])] if v is not None else []
                cache[c] = {"marca": marca, "estrelas": n, "tags": tags}
                out[c] = {"estrelas": n, "tags": tags, "mtime": marca[0]}
        try:
            arq_cache.parent.mkdir(parents=True, exist_ok=True)
            import threading  # tela (várias ao mesmo tempo) e identificar podem gravar juntos

            tmp = arq_cache.with_name(f"{arq_cache.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
            tmp.replace(arq_cache)
        except OSError:
            pass
    return out


def agrupar(datas: list, vetores: list, seg_max: float = SEG_MAX, sim_min: float = SIM_MIN,
            grupos_fotos: list | None = None, seg_planta: float = SEG_PLANTA,
            especies: list | None = None) -> list[int]:
    """Número da sequência de cada foto (na ordem dada; fotos já em ordem de captura).

    Uma foto entra na sequência da anterior se foi tirada até `seg_max` segundos depois
    e o recorte é parecido (semelhança >= sim_min) com o dela ou com o de outra foto da mesma sequência. Sem data, compara só a semelhança.
    `vetores`: vetor normalizado do BioCLIP de cada recorte (ou None se deu erro).
    `especies`: 1ª sugestão de cada foto, só quando é ave e razoavelmente certa: a mesma espécie em fotos seguidas
    também junta (a ave virou de costas, e o recorte ficou diferente).
    `grupos_fotos`: grupo da marcação principal de cada foto (plantas e fungos: só o tempo, ver SEG_PLANTA).
    """
    grupos, g = [], 0
    for i in range(len(datas)):
        gi = grupos_fotos[i] if grupos_fotos else None
        if i > 0 and gi in GRUPOS_SO_TEMPO and gi == grupos_fotos[i - 1] and datas[i] and datas[i - 1]:
            if abs((datas[i] - datas[i - 1]).total_seconds()) > seg_planta:
                g += 1
        elif i > 0:
            junta = vetores[i] is not None and vetores[i - 1] is not None
            if junta and datas[i] and datas[i - 1]:
                junta = abs((datas[i] - datas[i - 1]).total_seconds()) <= seg_max
            if junta:
                junta = (float(vetores[i] @ vetores[i - 1]) >= sim_min
                         or bool(especies and especies[i] and especies[i] == especies[i - 1])
                         or any(vetores[k] is not None and float(vetores[i] @ vetores[k]) >= sim_min
                                for k in range(i - 1) if grupos[k] == g))
            if not junta:
                g += 1
        grupos.append(g)
    return grupos
