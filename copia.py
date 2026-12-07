"""
Cópia de segurança do catálogo (o que o Bem-te-vi sabe das fotos), para não perder nada se o
computador quebrar ou for formatado.

Vai num .zip pequeno, numa pasta que a pessoa escolhe (de preferência em outro disco ou na nuvem):
decisões, marcações à mão, estrelas, locais, sugestões, lista de pastas. NÃO vão as fotos (ficam
onde estão) nem as prévias e recortes: o programa refaz da foto quando precisar (confirmar.refazer_imagem).

- fazer(): uma cópia agora (Bem-te-vi-copia-AAAAMMDD-HHMM.zip); ficam as MANTER últimas.
- restaurar(zip): o catálogo atual vai para catalogo/antes_de_restaurar_<data>/ e o da cópia entra no lugar.
  Devolve as pastas de fotos que não estão mais no mesmo lugar (a tela pergunta onde estão agora).
- reconectar(velho, novo): pasta que mudou de lugar (outro disco, outro nome): o catálogo acompanha.
"""

import json
import os
import shutil
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import catalogo

PREFIXO = "Bem-te-vi-copia-"
MANTER = 10
EXT = {".json", ".jsonl", ".npy"}            # o que não dá para refazer sem identificar de novo
FORA_RAIZ = {"cache_xmp.json"}               # índice que se refaz sozinho
FORA_DIR = {"janela", "previas", "recortes", "miniaturas"}


def ajustes(config: dict) -> dict:
    c = dict(config.get("copia") or {})
    c.setdefault("pasta", "")
    c.setdefault("auto", True)
    c.setdefault("ultima", "")
    return c


def _arquivos():
    base = catalogo.PASTA_CATALOGO
    for raiz, dirs, arqs in os.walk(base):
        rel = Path(raiz).relative_to(base)
        dirs[:] = [d for d in dirs if d not in FORA_DIR and not d.startswith("antes_de_restaurar")]
        for a in arqs:
            p = Path(raiz) / a
            if rel == Path(".") and (a in FORA_RAIZ or p.suffix.lower() != ".json"):
                continue
            if rel != Path(".") and p.suffix.lower() not in EXT:
                continue
            yield p, (rel / a).as_posix()


def fazer(destino: str, versao: str = "") -> dict:
    """Faz a cópia agora. Devolve {"ok", "arquivo", "mb"}."""
    if not destino or not os.path.isdir(destino):
        return {"ok": False, "erro": "Escolha antes a pasta onde guardar as cópias."}
    if catalogo.normalizar(destino).lower().startswith(catalogo.normalizar(str(catalogo.PASTA_CATALOGO)).lower()):
        return {"ok": False, "erro": "Escolha uma pasta fora da pasta do programa."}
    agora = datetime.now()
    final = Path(destino) / f"{PREFIXO}{agora:%Y%m%d-%H%M%S}.zip"
    parcial = final.with_suffix(".parcial")
    cfg = catalogo.ler_config()
    info = {"programa": "Bem-te-vi", "versao": versao, "data": agora.isoformat(timespec="seconds"),
            "raizes": cfg.get("raizes", [])}
    try:
        with zipfile.ZipFile(parcial, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("copia.json", json.dumps(info, ensure_ascii=False, indent=1))
            for p, rel in _arquivos():
                try:  # lido de uma vez: o arquivo fica aberto só um instante (o programa pode estar gravando)
                    zi = zipfile.ZipInfo.from_file(p, "catalogo/" + rel)
                    zi.compress_type = zipfile.ZIP_DEFLATED
                    z.writestr(zi, Path(p).read_bytes())
                except OSError:
                    pass  # arquivo sendo trocado neste instante: vai na próxima cópia
        os.replace(parcial, final)
    except OSError as e:
        parcial.unlink(missing_ok=True)
        return {"ok": False, "erro": f"Não consegui gravar a cópia em {destino}: {e}"}
    antigas = sorted(Path(destino).glob(f"{PREFIXO}*.zip"))
    for velha in antigas[:-MANTER]:  # só as nossas, pelo nome
        try:
            velha.unlink()
        except OSError:
            pass
    return {"ok": True, "arquivo": str(final), "mb": round(final.stat().st_size / 1e6, 1), "data": info["data"]}


def precisa_fazer(aj: dict) -> bool:
    """Cópia automática: uma por dia (na abertura do programa)."""
    if not aj.get("auto") or not aj.get("pasta") or not os.path.isdir(aj["pasta"]):
        return False
    try:
        return datetime.now() - datetime.fromisoformat(aj.get("ultima") or "2000-01-01") >= timedelta(hours=20)
    except ValueError:
        return True


def ler_info(arquivo: str) -> dict:
    with zipfile.ZipFile(arquivo) as z:
        info = json.loads(z.read("copia.json").decode("utf-8"))
        if info.get("programa") != "Bem-te-vi":
            raise ValueError("não é uma cópia do Bem-te-vi")
        info["n_arquivos"] = sum(1 for n in z.namelist() if n.startswith("catalogo/"))
        return info


def restaurar(arquivo: str) -> dict:
    """Troca o catálogo atual pelo da cópia. O atual fica guardado (nada é apagado)."""
    try:
        info = ler_info(arquivo)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        return {"ok": False, "erro": "Este arquivo não é uma cópia de segurança do Bem-te-vi."}
    base = catalogo.PASTA_CATALOGO
    base.mkdir(exist_ok=True)
    ajustes_atuais = ajustes(catalogo.ler_config())
    guardado = base / f"antes_de_restaurar_{datetime.now():%Y%m%d-%H%M%S}"
    guardado.mkdir()
    for item in list(base.iterdir()):
        if item == guardado or item.name in ("janela", "bemtevi.log") or item.name.startswith("antes_de_restaurar"):
            continue
        shutil.move(str(item), str(guardado / item.name))
    with zipfile.ZipFile(arquivo) as z:
        for n in z.namelist():
            if not n.startswith("catalogo/") or n.endswith("/"):
                continue
            rel = Path(n[len("catalogo/"):])
            if ".." in rel.parts or rel.is_absolute():
                continue  # nada fora do catálogo
            dst = base / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(z.read(n))
    cfg = catalogo.ler_config()
    cfg["copia"] = ajustes_atuais  # a pasta das cópias continua a desta instalação
    catalogo.salvar_config(cfg)
    faltando = [r for r in cfg.get("raizes", []) if not os.path.isdir(r)]
    return {"ok": True, "data": info.get("data"), "faltando": faltando, "guardado": str(guardado)}


def reconectar(velho: str, novo: str) -> dict:
    """A pasta `velho` (da cópia) agora está em `novo`: leva o catálogo dela e das subpastas."""
    if not novo or not os.path.isdir(novo):
        return {"ok": False, "erro": "Pasta não encontrada."}
    n = catalogo.migrar_dados(velho, novo)
    cfg = catalogo.ler_config()
    raizes = [catalogo.normalizar(novo) if r.lower() == catalogo.normalizar(velho).lower() else r for r in cfg["raizes"]]
    cfg["raizes"] = list(dict.fromkeys(raizes))
    catalogo.salvar_config(cfg)
    return {"ok": True, "pastas": n}
