"""
Bem-te-vi: catálogo de fotos — tela (servidor local).

Abre no navegador uma tela local (só neste computador) com:
- menu lateral de pastas (as pastas-raiz escolhidas ficam salvas em catalogo/config.json);
- identificação da pasta pela própria tela (roda o identificar.py);
- confirmação da espécie de cada foto e gravação das tags.

- Os arquivos de trabalho de cada pasta ficam em catalogo/pastas/... (ver catalogo.py).
- As tags são gravadas na hora (ave, estrela, local) ou, com isso desligado, no "Gravar tags": no sidecar foto.xmp e, nos
  JPG, também dentro do arquivo (só metadados). RAW nunca é alterado.

Uso:
  python confirmar.py
"""

import argparse
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from PIL import Image

# Fotos de celular de 200 megapixels (16320x12240) passam do limite padrão do Pillow (179 Mpx, proteção contra
# arquivo malicioso) e ficavam sem prévia e sem identificação: limite de 1 bilhão de pixels
Image.MAX_IMAGE_PIXELS = 1_000_000_000

import atualizar
import catalogo
import copia
import previas_externas
from taxonomia import NIVEIS_PARCIAIS, Taxonomia, grava_dentro, gravar_xmp

AQUI = Path(__file__).parent
TRAVA = threading.Lock()
# Decisões que hoje são "Ignorar" (tira a marcação): a atual e as das versões antigas
IGNORADAS_ANTIGAS = ("ignorada", "nao_identificado")
LEITURA_PESADA = threading.Lock()  # ler estrelas/tags de dentro das fotos: uma pasta por vez
GRAVANDO = threading.RLock()  # uma gravação por vez (mesmo .xmp, gravadas.json)
_CACHE_EXIF: dict = {}  # caminho -> (data+tamanho, dados da câmera)


# Tipo enviado ao navegador: .mov/.m4v da câmera costumam ser H.264, que o Edge toca se vier como mp4
TIPO_MIDIA = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4", ".webm": "video/webm", ".mkv": "video/webm",
              ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".aac": "audio/aac",
              ".ogg": "audio/ogg", ".opus": "audio/ogg", ".flac": "audio/flac"}


def arquivo_midia(pasta: str, nome: str) -> Path:
    """Vídeo/áudio direto na pasta aberta (só o nome: não aceita caminho para fora dela)."""
    if not nome or os.path.basename(nome) != nome or not catalogo._tipo_midia(nome):
        raise ValueError("arquivo desconhecido")
    arq = Path(pasta) / nome
    if not arq.is_file():
        raise ValueError("arquivo não encontrado")
    return arq


_SEM_MINI_VIDEO = threading.Semaphore(2)  # no máximo 2 vídeos sendo abertos ao mesmo tempo (CPU)


def _cache_midias(pasta: str) -> Path:
    return catalogo.pasta_dados(pasta) / "miniaturas" / "midias.json"


def miniatura_video(pasta: str, nome: str) -> bytes:
    """Um quadro do vídeo (aos 1 s), em JPG pequeno, guardado em catalogo/pastas/<pasta>/miniaturas/.
    Também guarda a duração. Feito só quando a miniatura aparece na tela (~0,25 s por vídeo, uma vez)."""
    arq = arquivo_midia(pasta, nome)
    st = arq.stat()
    marca = f"{int(st.st_mtime)}_{st.st_size}"
    destino = catalogo.pasta_dados(pasta) / "miniaturas" / f"video_{arq.stem}_{marca}.jpg"
    if destino.exists():
        return destino.read_bytes()
    if catalogo._tipo_midia(nome) != "video":
        raise ValueError("não é vídeo")
    import cv2

    with _SEM_MINI_VIDEO:
        c = cv2.VideoCapture(str(arq))
        try:
            fps, n = c.get(cv2.CAP_PROP_FPS) or 0, c.get(cv2.CAP_PROP_FRAME_COUNT) or 0
            dur = n / fps if fps else None
            c.set(cv2.CAP_PROP_POS_MSEC, 1000 if not dur or dur > 2 else 0)
            ok, quadro = c.read()
            if not ok:
                c.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, quadro = c.read()
        finally:
            c.release()
    if not ok:
        raise ValueError("não consegui ler o vídeo")
    h, w = quadro.shape[:2]
    quadro = cv2.resize(quadro, (480, max(1, round(480 * h / w))), interpolation=cv2.INTER_AREA)
    ok, jpg = cv2.imencode(".jpg", quadro, [cv2.IMWRITE_JPEG_QUALITY, 80])
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(jpg.tobytes())
    with TRAVA:  # duração guardada para a lista
        info = ler_json(_cache_midias(pasta), {})
        info[nome] = {"marca": marca, "duracao": round(dur, 1) if dur else None, "largura": w, "altura": h}
        salvar_json(_cache_midias(pasta), info)
    return destino.read_bytes()


def lista_midias(pasta: str) -> list[dict]:
    """Vídeos e áudios da pasta, com a duração quando já conhecida (da miniatura).
    "data" (para pôr os vídeos entre as fotos): hora do arquivo, que a câmera grava no FIM da gravação;
    com a duração conhecida, vira a hora do início."""
    info = ler_json(_cache_midias(pasta), {})
    out = []
    for m in catalogo.lista_midias(pasta):
        i = info.get(m["nome"]) or {}
        dur = i.get("duracao")
        data = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(m.pop("mtime") - (dur or 0)))
        out.append(dict(m, duracao=dur, largura=i.get("largura"), altura=i.get("altura"), data=data))
    return out


def dados_camera(caminho: str) -> dict:
    """Câmera, lente, ISO, velocidade, abertura e distância focal (só leitura, guardado na memória)."""
    from taxonomia import rodar_exiftool

    p = Path(caminho)
    if not p.is_file() or not catalogo.eh_foto(p.name):
        raise ValueError("foto desconhecida")
    st = p.stat()
    marca = (st.st_mtime, st.st_size)
    if caminho in _CACHE_EXIF and _CACHE_EXIF[caminho][0] == marca:
        return _CACHE_EXIF[caminho][1]
    r = rodar_exiftool(["-j", "-fast", "-Model", "-LensModel", "-LensID", "-ISO", "-ExposureTime",
                        "-FNumber", "-FocalLength", str(p)])
    d = (json.loads(r.stdout or "[{}]") or [{}])[0]
    lente = str(d.get("LensModel") or d.get("LensID") or "")
    out = {"camera": str(d.get("Model") or ""), "lente": lente if not lente.lower().startswith("unknown") else "",
           "iso": d.get("ISO"), "velocidade": str(d.get("ExposureTime") or ""),
           "abertura": d.get("FNumber"), "focal": str(d.get("FocalLength") or "")}
    _CACHE_EXIF[caminho] = (marca, out)
    return out
_LISTAS = {}  # listas de espécies por estado (GBIF), lidas uma vez


# ---------- Busca e filtro ----------
# Texto: "tuim" · "pardal e rolinha" (as duas na mesma foto) · "beija-flor em Leandro Ferreira".
# Cada termo precisa achar uma espécie da foto (nome, científico, família ou ordem) ou o local dela.

def _norm(s) -> str:
    from taxonomia import sem_acento

    return sem_acento(str(s or ""))


def interpretar_busca(texto: str) -> tuple[list[str], str | None]:
    t = (texto or "").strip()
    local = None
    partes = re.split(r"\s+em\s+", t, maxsplit=1, flags=re.I)
    if len(partes) == 2:
        t, local = partes
    termos = [_norm(x) for x in re.split(r"\s+e\s+|\s*[,+;]\s*", t, flags=re.I) if x.strip()]
    return [x for x in termos if x], (_norm(local) or None) if local else None


def _decisao_da_ave(f: dict, k: int, ave: dict):
    return f.get("decisao") if k == 0 else (f.get("decisoes_extras") or {}).get(ave.get("id"))


def especies_da_foto(f: dict, so_confirmadas: bool) -> list[dict]:
    """Espécies de cada ave da foto: a confirmada; se ainda não decidida, a do XMP ou a 1ª sugestão."""
    out = []
    for k, a in enumerate(f.get("aves") or [{}]):
        d = _decisao_da_ave(f, k, a)
        if d and d.get("status") == "confirmada":
            out.append(d)
        elif not d and not so_confirmadas:
            s = (f.get("xmp_especie") if k == 0 else None) or (a.get("sugestoes") or [None])[0]
            if s:
                out.append(s)
    return out


def especies_nas_tags(f: dict) -> list[dict]:
    """Espécies que estão (ou vão, ao gravar) nas tags da foto: as confirmadas de cada ave e, na ave
    principal ainda sem decisão, a que já estava no .xmp. Sugestão não conta (filtro pela tag)."""
    out = []
    for k, a in enumerate(f.get("aves") or [{}]):
        d = _decisao_da_ave(f, k, a)
        if d and d.get("status") == "confirmada":
            out.append(d)
        elif not d and k == 0 and f.get("xmp_especie"):
            out.append(f["xmp_especie"])
    return out


def primeiras_opcoes(est: dict) -> dict:
    """{caminho: [espécies]} da 1ª opção da lista que a tela mostra em cada ave ainda sem decisão (a que
    vem escolhida), com a mesma regra da tela (padrao/opcoes): na ave principal, outra foto da
    sequência já confirmada > espécie que já estava nas tags > 1ª sugestão da sequência > 1ª sugestão
    da foto; nas outras aves, a 1ª sugestão delas. Sem sugestão, o alerta "fora do esperado"."""
    fotos, seqs = est.get("fotos") or [], est.get("sequencias") or {}
    confirmadas = {}  # grupo -> decisões confirmadas (a mais recente primeiro, como a tela)
    for f in fotos:
        d = f.get("decisao") or {}
        if f.get("grupo") is not None and d.get("status") == "confirmada":
            confirmadas.setdefault(f["grupo"], []).append(d)
    for g in confirmadas:
        confirmadas[g].sort(key=lambda d: d.get("em") or "", reverse=True)
    primeira = lambda sugs, alerta: (sugs or [None])[0] or alerta
    out = {}
    for f in fotos:
        if f.get("erro"):
            continue
        aves = f.get("aves") or [{"caixa": f.get("caixa")}]
        if not any(a.get("caixa") for a in aves):  # sem nenhuma marcação: não é pendente
            continue
        esps = []
        if not f.get("decisao"):
            g = f.get("grupo")
            s = seqs.get(str(g)) if g is not None else None
            s = s if s and len(s.get("fotos") or []) > 1 else None
            if s and ((s.get("sugestoes") or [{}])[0].get("grupo") or "aves") != (aves[0].get("grupo") or "aves"):
                s = None  # sugestão da sequência de outro grupo (ave numa sequência de abelhas): não vale
            # decisão da sequência: só a do mesmo grupo (o nome de uma pessoa não passa para o inseto)
            conf = [d for d in confirmadas.get(g, []) if (d.get("grupo") or "aves") == (aves[0].get("grupo") or "aves")]
            if s and conf:
                esps.append(conf[0])
            elif f.get("xmp_especie"):
                esps.append(f["xmp_especie"])
            else:
                e = primeira(s.get("sugestoes"), s.get("alerta_fora")) if s else primeira(f.get("sugestoes"), f.get("alerta_fora"))
                if e:
                    esps.append(e)
        for k, a in enumerate(f.get("aves") or [], start=0):
            if k and not _decisao_da_ave(f, k, a):
                e = primeira(a.get("sugestoes"), a.get("alerta_fora"))
                if e:
                    esps.append(e)
        if esps:
            out[f["caminho"]] = esps
    return out


def nome_popular_da_foto(f: dict) -> str:
    """Nome da ave para renomear a foto: só espécie confirmada ou que já está nas tags (nunca uma sugestão).
    Com várias aves, vale a principal."""
    aves = f.get("aves") or [{}]
    decs = [_decisao_da_ave(f, k, a) for k, a in enumerate(aves)]
    if decs[0] is None and f.get("xmp_especie"):
        e = f["xmp_especie"]
    else:
        e = next((d for d in decs if d and d.get("status") == "confirmada"), None) or {}
    return e.get("nome") or e.get("cientifico") or ""


def coisas_da_foto(f: dict, so_confirmadas: bool = False) -> list[dict]:
    """Objetos e cena da foto para a busca: os confirmados (com o nome escolhido) e, sem decisão, a 1ª
    sugestão; os rejeitados não entram."""
    decs, out = f.get("coisas_dec") or {}, []
    for x in f.get("coisas") or []:
        d = decs.get(x["id"]) or {}
        if d.get("status") == "confirmada":
            out.append({"nome": d.get("nome") or "", "classe": d.get("classe"), "grupo": x["grupo"]})
        elif not d and not so_confirmadas and x.get("sugestoes"):
            s = x["sugestoes"][0]
            out.append({"nome": s.get("nome") or "", "classe": s.get("classe"), "grupo": x["grupo"]})
    return out


def marcacoes_pendentes(f: dict) -> int:
    """Marcações de bicho ou planta da foto (como sai de Pasta.estado) ainda sem decisão: a 1ª e as outras.
    Pessoas não contam (rosto sem nome não deixa a foto pendente). Igual a `pendente` da tela e a
    catalogo.fotos_resolvidas (menu de pastas)."""
    if f.get("erro"):
        return 0
    n = 0
    for k, a in enumerate(f.get("aves") or [{"caixa": f.get("caixa")}]):
        if not a.get("caixa") or a.get("grupo") == "pessoas":
            continue
        dec = f.get("decisao") if k == 0 else (f.get("decisoes_extras") or {}).get(a.get("id") or str(k + 1))
        n += not dec
    return n


def casa_busca(f: dict, c: dict, primeiras: list | None = None) -> bool:
    """A foto (como sai de Pasta.estado) passa pelos critérios da busca?
    `primeiras`: a 1ª opção da lista nas aves sem decisão (primeiras_opcoes), para o filtro pela classificação."""
    tipo = c.get("tipo")  # tipo de arquivo: "raw" ou "jpg" (JPG inclui PNG e TIFF)
    if tipo:
        ext = os.path.splitext(f.get("caminho") or "")[1].lower()
        if ext not in (catalogo.EXT_RAW if tipo == "raw" else catalogo.EXT_JPG):
            return False
    if c.get("grupo") in ("objetos", "cenas"):  # objetos e cenas: o que foi achado (menos o rejeitado)
        if not any(x["grupo"] == c["grupo"] for x in coisas_da_foto(f, c["situacao"] == "confirmadas")):
            return False
    elif c.get("grupo"):  # só fotos com uma marcação deste grupo (o da decisão, se houver; senão o da identificação)
        aves = f.get("aves") or []
        if not any(a.get("caixa") and ((_decisao_da_ave(f, k, a) or {}).get("grupo") or a.get("grupo") or "aves") == c["grupo"]
                   for k, a in enumerate(aves)):
            return False
    decidida = bool(f.get("decisao"))
    # pendente = alguma marcação de bicho ou planta sem decisão (foto sem nenhuma marcação não precisa de nada)
    if (c["situacao"] == "confirmadas" and not decidida) or (c["situacao"] == "pendentes" and not marcacoes_pendentes(f)):
        return False
    if c["situacao"] == "duvida" and not f.get("conferir"):  # ⚠ Dúvida: marcou, mas pode estar errado
        return False
    if c.get("bandeira") and (f.get("bandeira") or "0") != c["bandeira"]:  # "1" escolhida, "-1" rejeitada, "0" sem
        return False
    if c.get("cor") and (f.get("cor") or "sem") != c["cor"]:
        return False
    n = c.get("estrelas")
    if n is not None:
        est = f["estrelas"] if f.get("estrelas") is not None else (f.get("estrelas_xmp") or 0)
        op = c.get("op") or ">="
        if (op == ">=" and est < n) or (op == "=" and est != n) or (op == "<=" and est > n):
            return False
    if c.get("varias"):
        vivas = [a for k, a in enumerate(f.get("aves") or [])
                 if (_decisao_da_ave(f, k, a) or {}).get("status") != "sem_ave"]
        if len(vivas) < 2:
            return False
    if c.get("especies"):  # duas ou mais espécies diferentes na mesma foto
        sps = {(e.get("cientifico") or e.get("nome") or "").lower()
               for e in especies_da_foto(f, c["situacao"] == "confirmadas")}
        if len(sps - {""}) < 2:
            return False
    lf = f.get("local_usado") or {}
    onde = _norm(" ".join(str(lf.get(k) or "") for k in ("rotulo", "municipio", "uf_nome", "uf")))
    if c["local"] and c["local"] not in onde:
        return False
    if c.get("taxons"):  # nível da classificação (tags do cabeçalho): o que está nas tags da foto e, nas
        # aves sem decisão, só a 1ª opção da lista da tela (nunca a 2ª ou 3ª sugestão)
        nas_tags = especies_nas_tags(f) + list(primeiras or [])
        if not all(any(casa_taxon(e, n, v) for e in nas_tags) for n, v in c["taxons"]):
            return False
    esps = especies_da_foto(f, c["situacao"] == "confirmadas")
    nomes = [_norm(" ".join(str(e.get(k) or "") for k in ("nome", "cientifico", "familia", "ordem", "pet"))) for e in esps]
    nomes += [_norm(f"{x['nome']} {x.get('classe') or ''}") for x in coisas_da_foto(f, c["situacao"] == "confirmadas")]
    return all(any(t in nm for nm in nomes) or t in onde for t in c["termos"])


# Etiqueta de um nível da classificação (vem das tags clicáveis do cabeçalho): "familia:Tyrannidae".
# Casa o nível exato (por pedaço de texto, o gênero "Ara" casaria também com "Aratinga" e "Tangara").
_RE_TAXON = re.compile(r"^(classe|ordem|familia|genero|especie):(.+)$", re.I)


def casa_taxon(e: dict, nivel: str, valor: str) -> bool:
    """A espécie `e` (decisão, XMP ou sugestão) está neste nível da classificação? `valor` já normalizado."""
    cient = _norm(e.get("cientifico"))
    if nivel == "classe":  # por enquanto só aves
        return _norm(e.get("classe") or "Aves") == valor
    if nivel == "ordem":
        return _norm(e.get("ordem")) == valor
    if nivel == "familia":
        return _norm(e.get("familia")) == valor
    if nivel == "genero":
        return cient.split(" ")[0] == valor if cient else False
    return cient == valor  # espécie: pelo nome científico


def criterios(d: dict) -> dict:
    termos, local = interpretar_busca(d.get("texto"))
    taxons = []
    # Etiquetas da busca (cada palavra confirmada com Enter): todas precisam bater
    for etq in d.get("etiquetas") or []:
        m = _RE_TAXON.match(str(etq).strip())
        if m:
            taxons.append((m.group(1).lower(), _norm(m.group(2))))
            continue
        t, l = interpretar_busca(etq)
        termos += t
        local = local or l
    est = d.get("estrelas")
    return {"termos": termos, "local": local, "situacao": d.get("situacao") or "",
            "estrelas": int(est) if est not in (None, "") else None, "op": d.get("op") or ">=",
            "varias": bool(d.get("varias")), "especies": bool(d.get("especies")), "tipo": d.get("tipo") if d.get("tipo") in ("raw", "jpg") else "",
            "taxons": taxons, "grupo": str(d.get("grupo") or ""),
            "bandeira": str(d.get("bandeira") or ""), "cor": str(d.get("cor") or "")}
# Cópia do .xmp (e do JPG) antes de alterar. Desligado por padrão.
# Desligado, o 2º sidecar (foto.CR3.xmp), depois de juntado ao foto.xmp, vai para a Lixeira.
FAZER_BACKUP = False
# Versão única: aparece no título da janela, no cabeçalho, na Ajuda e no instalador (montar.ps1 lê daqui).
# Versão do programa (título, Ajuda, instalador). Cada versão publicada ganha uma Release própria no GitHub;
# o arquivo do instalador tem sempre o mesmo nome (Bem-te-vi-instalador.exe), para o link "latest" não mudar.
VERSAO = "2.0 Beta 1"
SITES = {"instagram": "https://www.instagram.com/joaocarloslf/"}


def modulos() -> list[dict]:
    """Os grupos (módulos) e se os dados de cada um já estão no computador. Aves sempre."""
    import bioclip_grupos
    from grupos import ABAS, GRUPOS

    import coisas
    import rostos

    inst = set(bioclip_grupos.instalados()) | {"aves"}
    tem_detector = (AQUI / "yoloe-11l-seg-pf.pt").exists()
    return [{"chave": k, "nome": g["nome"], "icone": g["icone"], "aba": g["aba"], "nome_aba": ABAS[g["aba"]],
             "tamanho": "1,5 GB" if g.get("coisa") else None,
             "instalado": k == "aves" or (rostos.instalado() if g.get("pessoa") else coisas.instalado(k) if g.get("coisa")
                                          else (k in inst and tem_detector)),
             **({"tem": rostos.ha_rostos()} if g.get("pessoa") else {})}
            for k, g in GRUPOS.items()]


def modulos_extras() -> list[dict]:
    """Módulos que não são grupos de seres vivos (não entram em "O que procurar")."""
    import classificar
    import redes

    return [{"chave": "estrelas", "nome": "Estrelas automáticas", "icone": "⭐", "tamanho": "1,7 GB",
             "dica": "⭐ Classificar… no botão direito da pasta: estrelas pela beleza da foto",
             "instalado": classificar.beleza_instalada()}] + [
        dict(r, chave=k, instalado=k in redes.ligados(), sem_download=True) for k, r in redes.REDES.items() if redes.visivel()]


def base_instalada() -> bool:
    """O reconhecimento (detector + BioCLIP com as aves) já está no computador? Desde 27/12 ele é baixado
    com o programa aberto, não mais na instalação."""
    global _BASE_OK
    if not _BASE_OK:
        import bioclip_aves
        import identificar

        _BASE_OK = ((AQUI / "yolo11x.pt").exists() and bioclip_aves.ARQ_EMB.exists() and bioclip_aves.ARQ_NOMES.exists()
                    and identificar._modelo_ja_baixado())
    return _BASE_OK


_BASE_OK = False
ARQ_MODULOS = AQUI / "modulos.txt"  # módulos marcados no instalador (um por linha) que ainda faltam baixar


def baixar_base(medir) -> None:
    """Baixa o reconhecimento num processo à parte (preparar.py --modelos)."""
    import bioclip_aves

    hub = Path(os.environ.get("HF_HUB_CACHE") or Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub")
    onde = [AQUI / "yolo11x.pt", AQUI / "yolo11x.pt.parcial", bioclip_aves.ARQ_EMB, hub / "models--imageomics--bioclip-2"]
    medir(onde, TAM_DOWNLOAD["base"], "Baixando o reconhecimento", True)
    env = {k: v for k, v in os.environ.items() if k not in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")}
    r = subprocess.run([sys.executable, "-X", "utf8", "-W", "ignore", str(AQUI / "preparar.py"), "--modelos", str(os.getpid())],
                       cwd=AQUI, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       encoding="utf-8", errors="replace")
    if r.returncode or not base_instalada():
        linhas = [x for x in (r.stdout or "").splitlines() if x.strip()]
        print("\n".join(linhas[-15:]), flush=True)  # detalhe só no log
        raise RuntimeError(next((x[6:] for x in reversed(linhas) if x.startswith("ERRO: ")), "o download não terminou"))


TAM_DOWNLOAD = {"base": 1_860_000_000, "estrelas": 1_718_000_000, "coisas": 1_537_000_000, "yoloe": 74_300_000}


def preparar_modulo(g: str, medir=None, passo=None, tamanhos=None) -> None:
    """Baixa os dados de um módulo. Usada por ⚙ Adicionar módulo e pela instalação (preparar.py).
    medir(caminhos, total, texto) = progresso pelo tamanho do que chegou; passo(texto, a, b) -> f(fração)."""
    from grupos import GRUPOS

    medir = medir or (lambda *a: None)
    passo = passo or (lambda *a: (lambda f: None))
    tamanhos = tamanhos or TAM_DOWNLOAD

    def baixar_yoloe():
        if (AQUI / "yoloe-11l-seg-pf.pt").exists():  # detector dos outros grupos (uma vez só)
            return
        import urllib.request

        tmp = AQUI / "yoloe-11l-seg-pf.pt.parcial"
        tmp.unlink(missing_ok=True)
        medir([tmp], tamanhos["yoloe"], "Baixando o detector")
        urllib.request.urlretrieve(
            "https://github.com/ultralytics/assets/releases/download/v8.4.0/yoloe-11l-seg-pf.pt", tmp)
        tmp.replace(AQUI / "yoloe-11l-seg-pf.pt")

    if g == "estrelas":  # Estrelas automáticas: o modelo de beleza da foto
        import classificar

        medir([classificar.PASTA_BELEZA], tamanhos["estrelas"], "Baixando o modelo")
        classificar.preparar_beleza()
        return
    if GRUPOS[g].get("pessoa"):  # Pessoas: só os dois modelos de rosto (~37 MB)
        import rostos

        passo("Baixando os modelos de rosto")
        rostos.preparar()
        return
    if GRUPOS[g].get("coisa"):  # Objetos e Cenas: o SigLIP 2 (+ o detector, nos objetos)
        import coisas

        if not coisas.modelo_baixado():
            medir([coisas.PASTA_DADOS], tamanhos["coisas"], "Baixando o modelo")
        coisas.preparar()
        if g == "objetos":
            baixar_yoloe()
        return
    import bioclip_grupos

    bioclip_grupos.preparar(g, progresso=passo("Baixando as espécies do grupo", 0.0, 0.5))
    import regioes  # listas do Brasil e dos estados + nomes em português

    regioes.preparar(g, progresso=passo("Baixando as listas dos estados", 0.5, 1.0))
    baixar_yoloe()


def modulos_instalados() -> set[str]:
    return {m["chave"] for m in modulos() if m["instalado"]}


def ler_json(arq: Path, padrao):
    try:
        return json.loads(arq.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return padrao


def salvar_json(arq: Path, dados):
    arq.parent.mkdir(parents=True, exist_ok=True)  # pasta ainda sem identificar (ex.: local escolhido antes)
    tmp = arq.with_suffix(".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
    catalogo.trocar_arquivo(tmp, arq)  # espera um instante se outro programa estiver com ele aberto


def processos_abertos() -> set[str]:
    """Nomes dos programas abertos agora (ex.: "lightroom.exe"), perguntando direto ao Windows:
    alguns milésimos de segundo (o comando tasklist levava meio segundo)."""
    try:
        import ctypes
        from ctypes import wintypes

        class Entrada(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                        ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                        ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
                        ("szExeFile", wintypes.WCHAR * 260)]

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entrada)]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        foto = k.CreateToolhelp32Snapshot(0x2, 0)
        nomes, e = set(), Entrada()
        e.dwSize = ctypes.sizeof(Entrada)
        try:
            ok = k.Process32FirstW(foto, ctypes.byref(e))
            while ok:
                nomes.add(e.szExeFile.lower())
                ok = k.Process32NextW(foto, ctypes.byref(e))
        finally:
            k.CloseHandle(foto)
        if nomes:
            return nomes
    except Exception:
        pass
    try:  # reserva
        r = subprocess.run(["tasklist", "/NH", "/FO", "CSV"], capture_output=True, text=True, errors="replace")
        return {l.split('","')[0].strip('"').lower() for l in r.stdout.splitlines() if l}
    except Exception:
        return set()


def processo_rodando(nome: str) -> bool:
    return nome.lower() in processos_abertos()


# Programas que catalogam/editam fotos e podem gravar nos mesmos arquivos (nomes do processo no Windows)
PROGRAMAS_DE_FOTOS = {"lightroom.exe", "digikam.exe", "darktable.exe", "bridge.exe", "acdsee.exe",
                      "acdseepro.exe", "photomechanic.exe", "photo mechanic.exe", "xnviewmp.exe"}


def programa_de_fotos_aberto() -> bool:
    """Algum programa de catálogo/edição de fotos aberto agora (pelo nome; não dá para saber que pasta ele usa)."""
    return bool(processos_abertos() & PROGRAMAS_DE_FOTOS)


def copiar_arquivos(caminhos: list[str]) -> None:
    """Põe os arquivos na área de transferência do Windows, como o Ctrl+C do Explorer
    (depois é só colar numa pasta, num e-mail...). Os caminhos vão por variável de ambiente,
    sem passar pela linha de comando (acentos e espaços ficam intactos)."""
    env = dict(os.environ, BEMTEVI_COPIAR=chr(10).join(caminhos))
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                        "Set-Clipboard -LiteralPath ($env:BEMTEVI_COPIAR -split \"`n\")"],
                       env=env, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise RuntimeError("não deu para copiar: " + (r.stderr.strip().splitlines() or ["erro"])[-1])


def arquivos_copiados() -> list[str]:
    """Arquivos que estão na área de transferência do Windows (copiados no Explorer, por exemplo)."""
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                        "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
                        "Get-Clipboard -Format FileDropList | ForEach-Object { $_.FullName }"],
                       capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise RuntimeError("não deu para ler o que foi copiado: " + (r.stderr.strip().splitlines() or ["erro"])[-1])
    return [x.strip() for x in r.stdout.splitlines() if x.strip()]


_GRANDES: dict = {}  # últimas imagens grandes (zoom), por caminho + data
_APP = None  # o Catalogo em uso (a opção das prévias editadas fica na config dele)


def editada_da_foto(caminho: str, data: str | None = None):
    """(índice, dados) da prévia editada em outro programa (opção em ⚙), ou (None, None)."""
    idx = previas_externas.indice(_APP.config) if _APP else None
    return idx, previas_externas.achar(idx, caminho, data)


_IMG_TRAVA = threading.Lock()


def refazer_imagem(area: Path, rel: str) -> bool:
    """Prévia ou recorte que falta na área de uma pasta (catálogo restaurado de uma cópia de segurança,
    que não leva as imagens): refaz da foto, igual à identificação. Devolve True se refez."""
    rel = rel.replace(chr(92), "/")
    if not rel.endswith(".jpg") or not rel.startswith(("previas/", "recortes/")):
        return False
    res = ler_json(area / "resultados.json", None)
    if not res:
        return False
    foto = caixa = None
    for f in res.get("fotos") or []:
        if f.get("previa") == rel:
            foto = f["caminho"]
            break
        a = next((a for a in (f.get("aves") or []) if a.get("recorte") == rel and a.get("caixa")), None)
        if a or (f.get("recorte") == rel and f.get("caixa")):
            foto, caixa = f["caminho"], (a or f)["caixa"]
            break
    if not foto or not os.path.isfile(foto):
        return False
    with _IMG_TRAVA:
        dst = area / rel
        if dst.is_file():  # outro pedido já refez
            return True
        from identificar import abrir_imagem
        img = abrir_imagem(Path(foto))
        if caixa:
            img = img.crop((int(caixa[0] * img.width), int(caixa[1] * img.height),
                            int(caixa[2] * img.width), int(caixa[3] * img.height)))
            img.thumbnail((1024, 1024))
        else:
            img.thumbnail((1600, 1600))
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_suffix(".tmp")
        img.save(tmp, "JPEG", quality=90 if caixa else 85)
        os.replace(tmp, dst)
    return True


def jpeg_grande(caminho: str) -> bytes:
    """A foto em JPEG no tamanho cheio, para o zoom e para "Copiar como JPG" (só leitura).
    JPG: o próprio arquivo. RAW: a imagem JPEG que a câmera guarda dentro dele (sem as edições
    feitas em outros programas), girada se preciso. Guarda as últimas 4 na memória."""
    import io

    ext = Path(caminho).suffix.lower()
    chave = (caminho.lower(), os.path.getmtime(caminho))
    if chave in _GRANDES:
        return _GRANDES[chave]
    if ext in (".jpg", ".jpeg"):
        dados = Path(caminho).read_bytes()
    else:
        dados = None
        if ext in catalogo.EXT_RAW:
            import rawpy

            from identificar import ROTACAO_RAW
            with rawpy.imread(caminho) as raw:
                try:
                    th = raw.extract_thumb()
                    if th.format == rawpy.ThumbFormat.JPEG and raw.sizes.flip not in ROTACAO_RAW:
                        dados = bytes(th.data)  # já é JPEG e não precisa girar: vai como veio
                except Exception:
                    pass
        if dados is None:
            from identificar import abrir_imagem
            buf = io.BytesIO()
            abrir_imagem(Path(caminho)).save(buf, "JPEG", quality=92)
            dados = buf.getvalue()
    _GRANDES[chave] = dados
    while len(_GRANDES) > 4:
        _GRANDES.pop(next(iter(_GRANDES)))
    return dados


def jpg_da_foto(caminho: str, versao: str = "", data: str | None = None) -> bytes:
    """A foto em JPG, no tamanho cheio, para levar para fora (copiar, arrastar).
    versao: "editada" (prévia editada em outro programa), "original", ou "" = a editada se for grande."""
    idx, x = editada_da_foto(caminho, data) if versao != "original" else (None, None)
    dados = None
    if x and (versao == "editada" or x["niveis"][-1] >= previas_externas.GRANDE):
        dados = previas_externas.imagem(idx, x, 100000)  # a maior que houver
    return dados or jpeg_grande(caminho)


def copiar_como_jpg(caminho: str, versao: str = "", data: str | None = None) -> str:
    """Grava a foto como JPG numa pasta temporária e põe na área de transferência (como arquivo)."""
    import tempfile

    pasta = Path(tempfile.gettempdir()) / "Bem-te-vi" / "copiadas"
    pasta.mkdir(parents=True, exist_ok=True)
    for velho in pasta.glob("*.jpg"):  # limpa as cópias de mais de 1 dia
        try:
            if time.time() - velho.stat().st_mtime > 86400:
                velho.unlink()
        except OSError:
            pass
    destino = pasta / (Path(caminho).stem + ".jpg")
    destino.write_bytes(jpg_da_foto(caminho, versao, data))
    copiar_arquivos([str(destino)])
    return destino.name


def mostrar_no_explorer(caminho: str) -> None:
    """Abre a pasta da foto no Explorer, com a foto selecionada."""
    subprocess.Popen(f'explorer /select,"{caminho}"')


class Pasta:
    """Uma pasta de fotos aberta na tela (resultados, decisões e gravação)."""

    def __init__(self, pasta: str, tax: Taxonomia):
        self.pasta = catalogo.normalizar(pasta)
        self.saida = catalogo.pasta_dados(self.pasta).resolve()
        self.tax = tax
        self.resultados = ler_json(self.saida / "resultados.json", None)
        self.arq_dec = self.saida / "confirmacoes.json"
        self.arq_grav = self.saida / "gravadas.json"
        self.decisoes = ler_json(self.arq_dec, {})
        self.gravadas = ler_json(self.arq_grav, {})
        # Decisões das outras aves da mesma foto (2ª, 3ª...): {caminho: {"2": decisão, ...}}
        # A ave principal (a maior) continua em confirmacoes.json.
        self.arq_extras = self.saida / "aves_extras.json"
        self.extras = ler_json(self.arq_extras, {})
        # Objetos e cena da foto (campo "coisas" do resultados.json): {caminho: {id: decisão}}
        self.arq_coisas_dec = self.saida / "coisas_dec.json"
        self.coisas_dec = ler_json(self.arq_coisas_dec, {})
        if any(not isinstance(v, dict) for x in self.coisas_dec.values() for v in x.values()):
            # formato da 1ª versão de teste ({"c:Grupo|Cena": "sim"}): guardado de lado, começa de novo
            self.arq_coisas_dec.replace(self.saida / "coisas_dec_teste.json")
            self.coisas_dec = {}
        # Objetos e cenas incluídos à mão pela busca (ex.: foto sem marcação de ser vivo): {caminho: [item]}
        self.arq_coisas_man = self.saida / "coisas_manuais.json"
        self.coisas_man = ler_json(self.arq_coisas_man, {})
        # Aves marcadas à mão (quadrado desenhado na tela): {caminho: [{"id": "m1", "caixa": [...]}]}
        self.arq_manuais = self.saida / "aves_manuais.json"
        self.manuais = ler_json(self.arq_manuais, {})
        # Quadrados automáticos que o usuário apagou ("não é ave"): {caminho: ["1", "3"]}. Só somem da tela.
        self.arq_apagadas = self.saida / "aves_apagadas.json"
        self.apagadas = ler_json(self.arq_apagadas, {})
        # Marcador "🚩 Conferir depois", por marcação: {caminho: ["1", "m1"...]} (true = de antes, quando era
        # da foto: vale para a 1ª). Independente da resposta (dá para confirmar e marcar)
        self.arq_conferir = self.saida / "conferir.json"
        self.conferir = ler_json(self.arq_conferir, {})
        # Estrelas dadas na tela (0 a 5), por caminho; vão para o XMP no "Gravar tags"
        self.arq_est = self.saida / "estrelas.json"
        self.estrelas = ler_json(self.arq_est, {})
        # Estrelas dadas pelo "⭐ Classificar…" e ainda não mudadas pela pessoa: {caminho: {"n", "q", "rara", "em"}}
        self.arq_auto = self.saida / "estrelas_auto.json"
        # Local digitado na tela (vale para as fotos sem GPS)
        self.arq_local = self.saida / "local_manual.json"
        self.ler_local()
        # Local marcado numa foto só (vale mais que o GPS e que o da pasta): {caminho: local ou {"tirado": true}}
        self.arq_locais = self.saida / "locais_fotos.json"
        self.locais_fotos = ler_json(self.arq_locais, {})
        # Informações escolhidas na aba 📝 (autor, copyright, título, legenda, lugar): {caminho: {campo: texto}}
        # "" = apagar o campo do .xmp. Vão para o .xmp na gravação (como as estrelas).
        self.arq_info = self.saida / "info.json"
        self.info_fotos = ler_json(self.arq_info, {})
        # Tags de ave que a foto já tinha e saíram ao gravar a confirmação (voltam se ela for desfeita)
        self.arq_antes = self.saida / "aves_antes.json"
        self.aves_antes = ler_json(self.arq_antes, {})
        # Fotos já conferidas atrás da espécie gravada pelo Bem-te-vi no .xmp (reconhecer_xmp): cada foto
        # só uma vez, na 1ª vez que este catálogo a vê; depois vale o que a pessoa decidir (desfazer, apagar...)
        self.arq_xmp_vistas = self.saida / "xmp_conferidas.json"
        self.xmp_vistas = ler_json(self.arq_xmp_vistas, {})
        # Pessoas que a foto já tinha no .xmp (tags Pessoas|Grupo|...|Nome e rostos com nome, de outros programas):
        # lidas uma vez (importar_pessoas_xmp) e guardadas aqui; ao gravar, saem do .xmp e ficam as de agora.
        # {caminho: {"em", "tags", "regioes", "sem_rosto": [nomes sem rosto marcado], "ignorados": [...]}}
        self.arq_pes_xmp = self.saida / "pessoas_xmp.json"
        self.pes_xmp = ler_json(self.arq_pes_xmp, {})
        self.nomes_de_hoje()
        self.por_caminho = {f["caminho"]: f for f in (self.resultados or {}).get("fotos", [])}
        self.arq_fora = self.saida / "descartadas.json"
        self.coisas_sem_marcacao()  # antes do tirar(): grava o resultados.json inteiro
        self.tirar(catalogo.fotos_fora(self.saida))
        self.ignoradas_sem_marcacao()
        self.apagar_refeitas()
        self.prioridade = set()
        local = (self.resultados or {}).get("local")
        try:
            from localidade import carregar_lista

            uf = local["uf"] if local else None
            if uf not in _LISTAS:  # a mesma lista serve para todas as pastas do estado
                _LISTAS[uf] = carregar_lista(uf, 5)
            self.prioridade = _LISTAS[uf]
        except Exception:
            pass

    @property
    def identificada(self) -> bool:
        return bool(self.resultados)

    def nomes_de_hoje(self):
        """Pastas identificadas antes de a fonte dos nomes mudar (aves: CBRO; outros animais: iNaturalist):
        sugestões e decisões passam para os nomes de hoje. As tags já gravadas com o nome antigo são
        trocadas sozinhas (ver estado() e Taxonomia.mesmas_especies)."""
        if not self.resultados:
            return
        import regioes

        def trocar(x):
            return self.tax.atualizar_nomes(x) + regioes.completar_nomes(x)

        trocar(self.resultados.get("fotos"))
        trocar(self.resultados.get("sequencias"))
        mudou_dec, mudou_ex = trocar(self.decisoes), trocar(self.extras)
        with TRAVA:
            if mudou_dec:
                salvar_json(self.arq_dec, self.decisoes)
            if mudou_ex:
                salvar_json(self.arq_extras, self.extras)

    def coisas_sem_marcacao(self):
        """Objetos e cenas eram marcações (como os bichos) na 1ª versão: passam para o campo "coisas" da foto
        (só informados), levando as decisões (confirmada/rejeitada; marcação tirada = rejeitada)."""
        from grupos import COISAS

        if not self.resultados or not any(a.get("grupo") in COISAS for f in self.resultados["fotos"] for a in f.get("aves") or []):
            return
        copia = self.saida / "resultados_antes_coisas.json"
        if not copia.exists():
            copia.write_bytes((self.saida / "resultados.json").read_bytes())
        mudou_dec = mudou_ex = mudou_ap = False
        for f in self.resultados["fotos"]:
            aves, c = f.get("aves") or [], f["caminho"]
            if not any(a.get("grupo") in COISAS for a in aves):
                continue
            ex, ap = self.extras.get(c) or {}, set(self.apagadas.get(c) or [])
            vivas, lista, n = [], [], 0
            for k, a in enumerate(aves):
                id_velho = str(k + 1)
                if a.get("grupo") not in COISAS:
                    vivas.append(a)
                    continue
                if a["grupo"] == "cenas":
                    id_, caixa = "c1", None
                else:
                    n += 1
                    id_, caixa = f"o{n}", a.get("caixa")
                lista.append({"id": id_, "grupo": a["grupo"], "caixa": caixa, "conf": a.get("conf"),
                              "detector": a.get("detector"), "sugestoes": a.get("sugestoes") or []})
                dec = self.decisoes.pop(c, None) if k == 0 else ex.pop(id_velho, None)
                mudou_dec, mudou_ex = mudou_dec or (k == 0 and dec is not None), mudou_ex or (k > 0 and dec is not None)
                st = (dec or {}).get("status")
                if id_velho in ap:
                    st, mudou_ap = "rejeitada", True
                    ap.discard(id_velho)
                if st in ("confirmada", "rejeitada"):
                    d = dec if st == "confirmada" else {}
                    self.coisas_dec.setdefault(c, {})[id_] = {
                        "status": st, "em": (dec or {}).get("em") or datetime.now().isoformat(timespec="seconds"),
                        "nome": d.get("nome") or (a.get("sugestoes") or [{}])[0].get("nome"),
                        "cientifico": d.get("cientifico") or (a.get("sugestoes") or [{}])[0].get("cientifico"),
                        "classe": d.get("classe") or (a.get("sugestoes") or [{}])[0].get("classe"),
                        "reino": d.get("reino") or (a.get("sugestoes") or [{}])[0].get("reino"), "grupo": a["grupo"]}
            if c in self.extras:
                self.extras[c] = ex
            if c in self.apagadas:
                self.apagadas[c] = sorted(ap)
            f["coisas"] = lista
            if not vivas:  # só havia objetos/cena: a foto fica sem marcação
                vivas = [{"caixa": None, "recorte": f.get("recorte"), "conf": None, "sugestoes": [], "lista": None,
                          "alerta_fora": None}]
                f.update(caixa=None, conf_deteccao=None, sugestoes=[], alerta_fora=None, lista=None)
            f["aves"] = vivas
        with TRAVA:
            salvar_json(self.saida / "resultados.json", self.resultados)
            salvar_json(self.arq_coisas_dec, self.coisas_dec)
            if mudou_dec:
                salvar_json(self.arq_dec, self.decisoes)
            if mudou_ex:
                salvar_json(self.arq_extras, self.extras)
            if mudou_ap:
                salvar_json(self.arq_apagadas, self.apagadas)

    def apagar_refeitas(self):
        """Grupos identificados de novo (identificar.py --refazer-grupos): as marcações antigas deles saem como
        no "Apagar marcação" (cada uma no seu número; as outras marcações e as decisões delas não mudam)."""
        arq = self.saida / "apagar_marcacoes.json"
        if not self.resultados or not arq.exists():
            return
        for c, ids in ler_json(arq, {}).items():
            f = self.por_caminho.get(c)
            if not f:
                continue
            n = len(f.get("aves") or [])
            for a in ids:
                if a.isdigit() and int(a) <= n and a not in self.apagadas.get(c, []):
                    self.ave_manual({"arquivo": f["arquivo"], "apagar": a})
        arq.unlink(missing_ok=True)

    def ignoradas_sem_marcacao(self):
        """Desde a 1.0.1, "Ignorar" tira a marcação (o quadrado some; dá para trazer de volta).
        As aves ignoradas antes (e as antigas "espécie desconhecida" e "não é ave") passam pelo mesmo.
        "Sem ave" antiga numa foto de uma ave só: o quadrado sai, a decisão fica (já foi gravada assim)."""
        if not self.resultados:
            return
        velhas = IGNORADAS_ANTIGAS + ("sem_ave",)
        for c, f in list(self.por_caminho.items()):
            dec, ex = self.decisoes.get(c) or {}, self.extras.get(c) or {}
            if dec.get("status") not in velhas and not any((x or {}).get("status") in velhas for x in ex.values()):
                continue
            aves = self.aves_da_foto(c)
            alvos = [a["id"] for a in aves[1:] if a.get("caixa") and (ex.get(a["id"]) or {}).get("status") in velhas]
            manter = None
            if aves[0].get("caixa"):
                st = dec.get("status")
                if st in IGNORADAS_ANTIGAS:
                    alvos.insert(0, aves[0]["id"])
                elif st == "sem_ave" and len(aves) == 1:
                    alvos.insert(0, aves[0]["id"])
                    manter = dict(dec)
            for a in alvos:
                self.ave_manual({"arquivo": f["arquivo"], "apagar": a})
            if manter:
                self.decisoes[c] = manter
                with TRAVA:
                    salvar_json(self.arq_dec, self.decisoes)

    def tirar(self, caminhos: set):
        """Fotos deletadas somem da tela (só na memória: o que sabemos delas continua guardado)."""
        if not self.resultados or not caminhos:
            return
        fotos = [f for f in self.resultados["fotos"] if f["caminho"] not in caminhos]
        nomes = {f["arquivo"] for f in fotos}
        seqs = {g: dict(s, fotos=[a for a in s.get("fotos", []) if a in nomes])
                for g, s in (self.resultados.get("sequencias") or {}).items()}
        self.resultados = dict(self.resultados, fotos=fotos, sequencias=seqs)
        self.por_caminho = {f["caminho"]: f for f in fotos}

    def deletar(self, caminhos: list[str], destino: str) -> dict:
        """Deleta fotos desta pasta (chamar com GRAVANDO preso: nada pode estar sendo gravado)."""
        import descartar

        r = descartar.deletar([Path(c) for c in caminhos], destino)
        feitas, sem_xmp = [str(f) for f in r["feitas"]], [str(f) for f in r["sem_xmp"]]
        if self.identificada:
            with TRAVA:
                fora = ler_json(self.arq_fora, {})
                fora.update({c: datetime.now().isoformat(timespec="seconds") for c in feitas})
                salvar_json(self.arq_fora, fora)
                self.gravadas = ler_json(self.arq_grav, {})
                if any(self.gravadas.pop(c, None) for c in sem_xmp):  # a outra do par ficou sem .xmp: não está mais gravada
                    salvar_json(self.arq_grav, self.gravadas)
            self.tirar(set(feitas))
        return {"feitas": feitas, "erros": r["erros"], "sem_xmp": sem_xmp}

    def ler_local(self):
        """Local da pasta: o marcado nela; sem ele (e sem local escolhido na identificação), o herdado
        da pasta de cima ("herdado_de" diz de qual)."""
        local = ler_json(self.arq_local, None) or {}
        self.tirado_aqui = self.local_tirado = bool(local.get("tirado"))  # "Tirar o local": as tags de local saem
        self.local_manual = None if self.tirado_aqui or not local else local
        if not self.local_proprio():
            self.local_manual, tirado = catalogo.local_herdado(self.pasta)
            self.local_tirado = (self.local_tirado or tirado) and not self.local_manual

    def local_proprio(self) -> bool:
        """A pasta tem local só dela (não herda)?"""
        if self.local_manual and not self.local_manual.get("herdado_de"):
            return True
        return (self.local_pasta() or {}).get("fonte") == "digitado" and not self.tirado_aqui

    # Decisões e gravações ficam guardadas pelo caminho completo da foto
    # (assim pastas diferentes com arquivos de mesmo nome não se misturam).

    def local_pasta(self) -> dict | None:
        """Local da pasta: o escolhido na identificação ou o do GPS. O que tinha vindo do nome dos
        arquivos/pastas é ignorado (ex.: "Serra Sagrada" virava o município de Serra-ES)."""
        loc = (self.resultados or {}).get("local")
        return None if loc and loc.get("fonte") == "nome do arquivo" else loc

    def local_da_foto(self, caminho: str) -> dict | None:
        """Local marcado na foto > GPS da foto > local escolhido para a pasta > local da identificação."""
        f = self.por_caminho.get(caminho, {})
        desta = self.locais_fotos.get(caminho) or {}
        if desta.get("uf"):
            return desta
        if f.get("local_foto") or self.local_manual:
            return f.get("local_foto") or self.local_manual
        loc = self.local_pasta()  # o da identificação; herdado ou já tirado não vale mais
        fonte = (loc or {}).get("fonte")
        return None if fonte == "herdado" or (fonte == "digitado" and self.tirado_aqui) else loc

    def local_marcado(self, caminho: str) -> bool:
        """A pessoa marcou o local desta foto (nela ou na pasta)? Aí a tag de local é gravada mesmo
        antes de confirmar a ave. ("marcado": locais escolhidos antes de 02/12 não entram sozinhos.)"""
        if (self.locais_fotos.get(caminho) or {}).get("uf"):
            return True
        return bool((self.local_manual or {}).get("marcado")) and not self.por_caminho.get(caminho, {}).get("local_foto")

    def estado(self):
        if not self.identificada:
            arqs = catalogo.fotos_da_pasta(self.pasta)
            return {"pasta": self.pasta, "identificada": False, "fotos_no_disco": len(arqs),
                    "arquivos": arqs, "fotos": [], "midias": catalogo.midias_da_pasta(self.pasta),
                    "local_manual": self.local_manual,
                    "tem_sub": tem_subpastas(self.pasta)}
        from localidade import tags_local

        info_xmp = self.info_xmp()
        reconhecidas = self.reconhecer_xmp(info_xmp)  # espécie já gravada pelo Bem-te-vi: volta confirmada
        pessoas_lidas = self.importar_pessoas_xmp()  # pessoas marcadas antes (outros programas): voltam com o nome
        self.tirar_conferir_da_importacao()
        fotos = []
        for f in self.resultados["fotos"]:
            f = dict(f)
            ix = info_xmp.get(f["caminho"], {})
            f["xmp_especie"] = ix.get("especie")
            f["estrelas_xmp"] = ix.get("estrelas")
            f["estrelas"] = self.estrelas.get(f["caminho"])
            nosso = self.info_fotos.get(f["caminho"]) or {}  # bandeira e cor: o escolhido aqui vale mais que o .xmp
            for k in ("bandeira", "cor"):
                f[k] = (nosso[k] if k in nosso else (ix.get("marca") or {}).get(k)) or None
            f["decisao"] = self.decisoes.get(f["caminho"])
            f["decisoes_extras"] = self.extras.get(f["caminho"], {})
            f["coisas_dec"] = self.coisas_dec.get(f["caminho"], {})
            if self.coisas_man.get(f["caminho"]):
                f["coisas"] = self._coisas_de(f)
            f["aves"] = self.aves_da_foto(f["caminho"])
            f["conferir"] = self._conferir(f["caminho"], f["aves"])
            if self.apagadas.get(f["caminho"]):  # a foto passa a valer pelo que sobrou
                p = f["aves"][0]
                f.update(caixa=p["caixa"], recorte=p.get("recorte"), conf_deteccao=p.get("conf"))
            f["apagadas"] = len(self.apagadas.get(f["caminho"], []))
            f["gravada"] = self.gravadas.get(f["caminho"])
            lf = self.local_da_foto(f["caminho"])
            f["local_usado"] = dict(lf, tags=tags_local(lf)) if lf else None
            f["local_da_foto"] = bool((self.locais_fotos.get(f["caminho"]) or {}).get("uf"))
            fotos.append(f)
        idx = previas_externas.indice(_APP.config) if _APP else None  # prévias editadas em outro programa (⚙)
        if idx:
            for f in fotos:
                x = previas_externas.achar(idx, f["caminho"], f.get("data"))
                if x:
                    f["ed"] = previas_externas.geometria(x)
        sem_local = sum(1 for f in fotos if not f["local_usado"])
        a_gravar = self._a_gravar()
        # local marcado antes de identificar (ou fotos novas): a tela manda gravar ao abrir
        # ... e as confirmadas gravadas com a árvore de tags anterior (Aves|...): trocadas pela atual sozinhas
        # (decisão desfeita continua esperando a pessoa mandar gravar, como antes)
        from taxonomia import tem_arvore_anterior
        por_local = [self.por_caminho[c]["arquivo"] for c, _, tags, _, _ in a_gravar
                     if (tags and self.local_marcado(c)
                         and (not self._decidida(c) or (self.local_manual or {}).get("herdado_de")))
                     # ... ou gravadas com o nome de antes da mesma espécie (CBRO, iNaturalist)
                     # ... ou só os nomes das pessoas mudaram (gravados no .xmp a partir de 15/12; nome trocado)
                     or (tags and self._so_pessoas_mudou(c, tags))
                     # ... ou as pessoas antigas (grupos e rostos de antes) ainda não saíram do .xmp
                     or (tags is not None and self._limpar_pessoas(c))
                     or (tags and self._decidida(c) and (
                         tem_arvore_anterior((self.gravadas.get(c) or {}).get("tags"))
                         or self.tax.mesmas_especies((self.gravadas.get(c) or {}).get("tags"), tags)))]
        return {"pasta": self.pasta, "identificada": True, "local": self.local_pasta(), "fotos_sem_local": sem_local,
                "local_proprio": self.local_proprio(),
                "tem_sub": tem_subpastas(self.pasta),
                "gerado_em": self.resultados.get("gerado_em"),
                "grupos": self.resultados.get("grupos") or ["aves"],
                "local_manual": self.local_manual, "sequencias": self.resultados.get("sequencias", {}),
                "midias": catalogo.midias_da_pasta(self.pasta),
                "fotos_no_disco": len(no_disco := catalogo.fotos_da_pasta(self.pasta)),
                # fotos que entraram na pasta depois da identificação ("Atualizar pasta")
                "novas": len(set(no_disco) - {f["arquivo"] for f in self.resultados["fotos"]}),
                "fotos": fotos, "pendentes_gravar": len(a_gravar), "local_por_gravar": por_local,
                "reconhecidas": reconhecidas, "pessoas_lidas": pessoas_lidas}

    def info_xmp(self, ler_fotos: bool = False) -> dict:
        """O que já existe em cada foto (feito antes em outro programa ou na câmera):
        espécie e estrelas. Só leitura.

        Espécie: das tags do foto.xmp e depois do foto.CR3.xmp.
        Estrelas: do foto.xmp, do foto.CR3.xmp e de dentro da própria foto (alguns programas gravam
        dentro do JPG; a câmera, dentro do CR3). Se mais de um tiver, vale o modificado por último.
        `ler_fotos`: relê de dentro das fotos as que mudaram (lento); senão usa só o que já foi lido.
        """
        from metadados import ler_dentro_das_fotos
        from taxonomia import especie_das_tags, ler_xmp_varios, listar_arquivos, pode_gravar_dentro

        chave = lambda p: os.path.normcase(os.path.abspath(str(p)))
        candidatos = self.candidatos_xmp()
        stats = listar_arquivos({os.path.dirname(c) for c in self.por_caminho})  # uma listagem, não um stat por arquivo
        try:
            lidos = ler_xmp_varios([x for xs in candidatos.values() for x in xs], stats=stats)
        except Exception:
            lidos = {}
        dentro = ler_dentro_das_fotos(list(self.por_caminho), self.saida / "dentro_das_fotos.json",
                                      so_cache=not ler_fotos, stats=stats)
        out = {}
        for c, xs in candidatos.items():
            especie, fontes, bemtevi = None, [], None  # fontes: (data de modificação, ordem, estrelas)
            for i, x in enumerate(xs):
                d = lidos.get(chave(x), {})
                if i == 0:  # o foto.xmp (o que o Bem-te-vi grava): as tags, se houver a árvore de ave dele
                    ts = list(dict.fromkeys(t.replace("/", "|") for t in d.get("tags", [])))
                    if any(t.startswith(("Biota|Animalia|Aves|", "Aves|")) for t in ts):
                        bemtevi = ts
                if especie is None:
                    especie = especie_das_tags(d.get("tags", []), self.tax)
                if d.get("estrelas") is not None and chave(x) in stats:
                    fontes.append((stats[chave(x)][0], -i, d["estrelas"]))
            a = dentro.get(chave(c))
            if a and especie is None:  # ex.: JPG exportado com as tags dentro
                especie = especie_das_tags(a.get("tags", []), self.tax)
                if especie and pode_gravar_dentro(Path(c)):  # todas as espécies de dentro (reconhecer_xmp)
                    tags_d = [t.replace("/", "|") for t in a.get("tags", [])]
                    folhas = [t for t in tags_d if not any(u.startswith(t + "|") for u in tags_d)]
                    es = [e for t in folhas if (e := especie_das_tags([t], self.tax))]
                    out_dentro = list({e["cientifico"]: e for e in es}.values())
                else:
                    out_dentro = None
            else:
                out_dentro = None
            if a and a["estrelas"] is not None:
                fontes.append((a["mtime"], -2, a["estrelas"]))
            marca = {}  # bandeira e cor (programas de fotos): o foto.xmp vale mais
            for x in reversed(xs):
                ix = lidos.get(chave(x), {}).get("info") or {}
                marca.update({k: ix[k] for k in ("bandeira", "cor") if k in ix})
            out[c] = {"especie": especie, "estrelas": max(fontes)[2] if fontes else None, "marca": marca}
            if out_dentro:
                out[c]["dentro"] = out_dentro
            if bemtevi:
                out[c]["bemtevi"] = bemtevi
        return out

    def reconhecer_xmp(self, info: dict) -> int:
        """Fotos que este catálogo vê pela 1ª vez, sem decisão nem gravação, mas cujo foto.xmp já tem a espécie gravada pelo
        Bem-te-vi (computador formatado sem cópia de segurança, fotos vindas de outro computador...): a
        confirmação volta sozinha, sem regravar nada. Várias aves: taxonomia.casar_especies; na dúvida (ou
        foto com marcação apagada/feita à mão), a foto fica pendente, como antes. Devolve quantas voltaram."""
        from taxonomia import casar_especies, eh_tag_bemtevi, especies_do_bemtevi, grava_dentro, sidecar

        agora, n = datetime.now().isoformat(timespec="seconds"), 0
        novas = [c for c in info if c not in self.xmp_vistas]
        for c in novas:
            tags = info[c].get("bemtevi")
            if (not tags or c in self.decisoes or self.extras.get(c) or c in self.gravadas
                    or self.apagadas.get(c) or self.manuais.get(c)):
                continue
            aves = self.aves_da_foto(c)
            if not aves[0].get("caixa") or not (par := casar_especies(especies_do_bemtevi(tags, self.tax), aves)):
                continue
            for id_, e in par.items():
                reg = {"status": "confirmada", "em": agora, "origem": "xmp", **e}
                if id_ == aves[0]["id"]:
                    self.decisoes[c] = reg
                else:
                    self.extras.setdefault(c, {})[id_] = reg
            # O que já está gravado conta como gravado por nós: nada é regravado se a foto já tem exatamente
            # as tags que o programa gravaria; se não (ex.: árvore anterior Aves|..., local diferente), só a
            # diferença fica para gravar (a árvore anterior é trocada sozinha, como nas outras fotos).
            esperado, tem = self._tags(self.decisoes.get(c), c), set(tags)
            ja = esperado if tem >= set(esperado) else [t for t in tags if t in esperado or eh_tag_bemtevi(t)]
            self.gravadas[c] = {"tags": ja, "estrelas": None, "dentro": grava_dentro(Path(c)),
                                "xmp": str(sidecar(Path(c))), "em": agora, "origem": "xmp"}
            n += 1
        # JPG exportado por um programa de fotos (já editado, com as tags DENTRO do arquivo): a espécie de
        # dentro volta confirmada e conta como gravada; nada é gravado por causa disso (nem o .xmp é criado)
        vistas_d = []
        for c, ix in info.items():
            if not ix.get("dentro") or ("dentro:" + c) in self.xmp_vistas:
                continue
            vistas_d.append("dentro:" + c)
            if (c in self.decisoes or self.extras.get(c) or c in self.gravadas
                    or self.apagadas.get(c) or self.manuais.get(c)):
                continue
            aves = self.aves_da_foto(c)
            ix_aves = [a for a in aves if a.get("grupo") in (None, "aves")] or aves
            par = casar_especies(ix["dentro"], ix_aves) if aves[0].get("caixa") else None
            if not par and not aves[0].get("caixa") and len(ix["dentro"]) == 1:
                par = {aves[0]["id"]: ix["dentro"][0]}  # nada marcado: a espécie fica para a foto
            if not par:
                continue
            for id_, e in par.items():
                reg = {"status": "confirmada", "em": agora, "origem": "jpg",
                       **{k: e[k] for k in ("cientifico", "nome", "ordem", "familia") if k in e}}
                if id_ == aves[0]["id"]:
                    self.decisoes[c] = reg
                else:
                    self.extras.setdefault(c, {})[id_] = reg
            self.gravadas[c] = {"tags": self._tags(self.decisoes.get(c), c), "estrelas": self.estrelas.get(c),
                                "dentro": grava_dentro(Path(c)), "xmp": str(sidecar(Path(c))), "em": agora,
                                "origem": "jpg"}
            n += 1
        if vistas_d:
            self.xmp_vistas.update(dict.fromkeys(vistas_d, agora))
        if novas or vistas_d:
            self.xmp_vistas.update(dict.fromkeys(novas, agora))
            with TRAVA:
                if n:
                    salvar_json(self.arq_dec, self.decisoes)
                    salvar_json(self.arq_extras, self.extras)
                    salvar_json(self.arq_grav, self.gravadas)
                salvar_json(self.arq_xmp_vistas, self.xmp_vistas)
        return n

    def _limpar_pessoas(self, caminho: str) -> bool:
        """A foto tinha pessoas de antes no .xmp (já lidas pelo programa) que ainda não saíram de lá."""
        d = self.pes_xmp.get(caminho) or {}
        return bool(d.get("tags") or d.get("regioes")) and not (self.gravadas.get(caminho) or {}).get("pessoas_xmp")

    def importar_pessoas_xmp(self) -> int:
        """Pessoas que as fotos já tinham no .xmp (tags Pessoas|Grupo|...|Nome e rostos com nome, de outros
        programas ou de antes): cada foto uma vez, quando a pasta já foi identificada com Pessoas.
        Rosto achado agora no mesmo lugar de um rosto com nome = confirmado com esse nome; rosto antigo sem rosto
        achado = marcação à mão já com o nome; nome só na tag (sem rosto) = não entra; mesmo nome em dois rostos = os dois.
        Os grupos de cima (Família..., Amigos...) viram grupos do programa (pessoas.json). Rostos com nome que
        não é de pessoa (nome de grupo, de evento) não entram. Tudo o que havia fica guardado em pessoas_xmp.json.
        Devolve quantas fotos ganharam pessoas."""
        from taxonomia import ler_pessoas_antigas, sem_acento as chave

        if not self.resultados or "pessoas" not in (self.resultados.get("grupos") or []):
            return 0
        novas = [c for c in self.por_caminho if c not in self.pes_xmp]
        if not novas:
            return 0
        lidos = ler_pessoas_antigas(novas)
        agora = datetime.now().isoformat(timespec="seconds")
        estrutura = _estrutura_pessoas([t for d in lidos.values() for t in d["tags"]],
                                       [r["nome"] for d in lidos.values() for r in d["regioes"]])
        eh_pessoa, grafia, grupos = estrutura["eh_pessoa"], estrutura["grafia"], estrutura["grupos"]
        n_fotos = 0
        for c in novas:
            d = lidos.get(c)
            if not d:
                self.pes_xmp[c] = {"em": agora}
                continue
            ps = [tuple(t.split("|")) for t in d["tags"]]
            nomes_tag = list(dict.fromkeys(grafia[chave(p[-1])] for p in ps if len(p) >= 2 and eh_pessoa(p)))
            aves = self.aves_da_foto(c)
            ex = self.extras.get(c) or {}

            def dec_de(a):
                return self.decisoes.get(c) if a["id"] == aves[0]["id"] else ex.get(a["id"])

            livres = [a for a in aves if a.get("grupo") == "pessoas" and a.get("caixa") and not dec_de(a)]
            ja = {chave((dec_de(a) or {}).get("nome") or "") for a in aves if (dec_de(a) or {}).get("grupo") == "pessoas"}
            usados, ignorados, novos_reg = set(), [], {}
            postos = []  # (caixa, nome) já trazidos nesta foto
            for r in d["regioes"]:
                k = chave(r["nome"])
                if k not in grafia:
                    ignorados.append(r["nome"])
                    continue
                if k in ja:
                    continue
                # O mesmo rosto marcado duas vezes no .xmp (por dois programas, ou por este e por outro, com
                # quadrados um pouco diferentes): entra uma vez só. Dois rostos com o mesmo nome em lugares
                # diferentes continuam entrando os dois.
                if any(kk == k and _sobreposicao(r["caixa"], cx) >= 0.4 for cx, kk in postos):
                    continue
                usados.add(k)  # o mesmo nome em dois rostos da foto: os dois entram (a pessoa decide)
                nome = grafia[k]
                melhor, nota = None, 0.0
                for a in livres:
                    nt = _sobreposicao(r["caixa"], a["caixa"])
                    if nt > nota:
                        melhor, nota = a, nt
                reg = {"status": "confirmada", "em": agora, "origem": "xmp", "cientifico": nome, "nome": nome,
                       "grupo": "pessoas"}
                postos.append((r["caixa"], k))
                if melhor is not None and nota >= 0.4:
                    livres.remove(melhor)
                    id_ = melhor["id"]
                    postos.append((melhor["caixa"], k))
                else:  # rosto marcado antes que a identificação não achou (de perfil, pequeno, de costas...)
                    lista = self.manuais.setdefault(c, [])
                    n = max([int(m["id"][1:]) for m in lista] + [0]) + 1
                    lista.append({"id": f"m{n}", "caixa": r["caixa"], "grupo": "pessoas", "origem": "xmp"})
                    id_ = f"m{n}"
                novos_reg[id_] = reg
            primeira = self.aves_da_foto(c)[0]["id"]  # marcações à mão podem virar a 1ª (foto sem nada achado)
            for id_, reg in novos_reg.items():
                if id_ == primeira and not self.decisoes.get(c):
                    self.decisoes[c] = reg
                else:
                    self.extras.setdefault(c, {})[id_] = reg
            # nomes só na tag, sem rosto (o lote todo marcado com as mesmas pessoas): não entram
            sem_rosto = [n for n in nomes_tag if chave(n) not in usados and chave(n) not in ja]
            self.pes_xmp[c] = {"em": agora, "tags": d["tags"], "regioes": d["regioes"], "sem_rosto": sem_rosto,
                               "ignorados": list(dict.fromkeys(ignorados))}
            n_fotos += bool(novos_reg)
        if grupos:
            _juntar_grupos(grupos)
        with TRAVA:
            salvar_json(self.arq_dec, self.decisoes)
            salvar_json(self.arq_extras, self.extras)
            salvar_json(self.arq_manuais, self.manuais)
            salvar_json(self.arq_pes_xmp, self.pes_xmp)
        return n_fotos

    def tirar_conferir_da_importacao(self):
        """A 1ª versão da importação (15/12) punha 🚩 nos rostos com o mesmo nome repetido na foto: sai (uma vez)."""
        marca = self.saida / "pessoas_xmp_sem_conferir"
        if marca.exists() or not self.pes_xmp or not self.conferir:
            return
        mudou = False
        for c in list(self.conferir):
            if c not in self.pes_xmp or self.conferir[c] is True:
                continue
            ex, aves = self.extras.get(c) or {}, self.aves_da_foto(c)
            dec = lambda i: self.decisoes.get(c) if aves and i == aves[0]["id"] else ex.get(i)
            fica = [i for i in self.conferir[c] if (dec(i) or {}).get("origem") != "xmp" or (dec(i) or {}).get("grupo") != "pessoas"]
            if fica != self.conferir[c]:
                mudou = True
                if fica:
                    self.conferir[c] = fica
                else:
                    del self.conferir[c]
        with TRAVA:
            if mudou:
                salvar_json(self.arq_conferir, self.conferir)
            marca.write_text("1", encoding="utf-8")

    def candidatos_xmp(self) -> dict:
        """Sidecars possíveis de cada foto: foto.xmp e foto.CR3.xmp (texto, sem Path: com milhares
        de fotos, montar os Path pesava; o resultado é o mesmo de taxonomia.sidecar)."""
        return {c: [os.path.splitext(c)[0] + ".xmp", c + ".xmp"] for c in self.por_caminho}

    def tags_foto(self, caminho: str) -> dict:
        """Painel "Tags desta foto": as tags que já estão na foto (foto.xmp, foto.CR3.xmp e dentro
        do JPG) e o que muda no próximo "Gravar tags". Só os caminhos completos (folhas), com "|".
        Só leitura."""
        from metadados import ler_dentro_das_fotos
        from taxonomia import eh_tag_ave, ler_xmp_varios

        def folhas(tags):
            ts = {t.replace("/", "|").strip("|") for t in tags if t}
            return {t for t in ts if t and not any(o.startswith(t + "|") for o in ts)}

        chave = lambda p: os.path.normcase(os.path.abspath(str(p)))
        xs = self.candidatos_xmp().get(caminho, [])
        lidos = ler_xmp_varios(xs) if xs else {}
        atuais = [t for x in xs for t in lidos.get(chave(x), {}).get("tags", [])]
        est_atual = next((lidos[chave(x)]["estrelas"] for x in xs
                          if lidos.get(chave(x), {}).get("estrelas") is not None), None)
        dentro = ler_dentro_das_fotos([Path(caminho)], self.saida / "dentro_das_fotos.json", so_cache=True)
        a = dentro.get(chave(caminho))
        if a:
            atuais += a.get("tags", [])
            if est_atual is None:
                est_atual = a.get("estrelas")
        atuais = folhas(atuais)
        pend = self._a_gravar({caminho})
        entram, saem = set(), set()
        est_nova = None
        if pend:
            _, _, tags, est_nova, _ = pend[0]
            if tags is not None:
                novas = folhas(tags + self._devolver(caminho))
                antigas = folhas(self.gravadas.get(caminho, {}).get("tags") or [])
                limpar = self._decidida(caminho)
                saem = {t for t in atuais if (limpar and eh_tag_ave(t.split("|"))) or t in antigas} - novas
                entram = novas - atuais
        ordem = lambda s: sorted(s, key=lambda t: (not eh_tag_ave(t.split("|")), t.lower()))
        return {"ok": True, "ficam": ordem(atuais - saem), "entram": ordem(entram), "saem": ordem(saem),
                "pendente": bool(pend), "estrelas_atual": est_atual, "estrelas_nova": est_nova,
                "gravada": bool(self.gravadas.get(caminho))}

    def estrelas_existentes(self):
        """Relê as estrelas de dentro das fotos que mudaram (a tela chama depois de abrir a pasta).
        Ler de dentro das fotos é pesado: uma leitura dessas por vez."""
        if not self.identificada:
            return {"ok": True, "estrelas_xmp": {}}
        with LEITURA_PESADA:
            info = self.info_xmp(ler_fotos=True)
        return {"ok": True,
                "estrelas_xmp": {self.por_caminho[c]["arquivo"]: v["estrelas"] for c, v in info.items()},
                "xmp_especie": {self.por_caminho[c]["arquivo"]: v["especie"] for c, v in info.items()}}

    def taxon_de_outro_grupo(self, cientifico: str) -> dict | None:
        """Espécie de outro grupo (não ave) sugerida nesta pasta: a sugestão traz a classificação toda."""
        if getattr(self, "_outros_ref", None) is not self.resultados:
            self._outros_ref, self._outros = self.resultados, {}
            res = self.resultados or {}
            listas = [a.get("sugestoes") or [] for f in res.get("fotos", []) for a in f.get("aves") or []]
            listas += [q.get("sugestoes") or [] for q in (res.get("sequencias") or {}).values()]
            for l in listas:
                for x in l:
                    if x.get("grupo") and x["grupo"] != "aves":
                        self._outros.setdefault(x["cientifico"], x)
        return self._outros.get(cientifico)

    def aves_da_foto(self, caminho: str) -> list[dict]:
        """Aves da foto: as achadas pela identificação (id "1" = principal, "2", "3"...) e depois
        as marcadas à mão (id "m1", "m2"...)."""
        f = self.por_caminho.get(caminho, {})
        auto = f.get("aves") or [{"caixa": f.get("caixa"), "recorte": f.get("recorte"), "conf": f.get("conf_deteccao"),
                                  "sugestoes": f.get("sugestoes") or [], "alerta_fora": f.get("alerta_fora")}]
        fora = set(self.apagadas.get(caminho, []))
        manuais = [dict(m, manual=True, recorte=None, sugestoes=[]) for m in self.manuais.get(caminho, [])]
        if manuais and len(auto) == 1 and not auto[0].get("caixa"):
            # Nenhuma ave detectada (a "ave" era a foto inteira, sem quadrado): as marcadas à mão
            # passam a ser a 1, 2, 3... (antes ficavam 2, 3..., com uma 1 invisível)
            auto = []
        aves = [dict(a, id=str(i + 1)) for i, a in enumerate(auto) if str(i + 1) not in fora] + manuais
        if not aves:  # apagou todos os quadrados: a foto fica como "nenhuma ave detectada"
            aves = [{"id": "0", "caixa": None, "recorte": None, "conf": None,
                     "sugestoes": auto[0].get("sugestoes") or [], "alerta_fora": None}]
        return aves

    def ave_manual(self, d: dict):
        """Acrescenta uma ave marcada à mão ({"arquivo", "caixa": [x1, y1, x2, y2] de 0 a 1}),
        apaga um quadrado ({"arquivo", "apagar": "m1"} à mão, ou "2" achado pela identificação:
        só some, sem virar "sem ave") ou traz de volta os apagados ({"arquivo", "restaurar": true}).
        A decisão da 1ª ave da foto fica em confirmacoes.json: se a 1ª mudar, a decisão acompanha."""
        caminhos = {f["arquivo"]: f["caminho"] for f in self.resultados["fotos"]}
        c = caminhos.get(d.get("arquivo"))
        if not c:
            raise ValueError("foto desconhecida")
        lista = self.manuais.setdefault(c, [])
        primeira = self.aves_da_foto(c)[0]
        antes = primeira["id"]
        ex = self.extras.setdefault(c, {})
        novo = None
        if d.get("restaurar"):
            self.apagadas.pop(c, None)
        elif d.get("apagar"):
            alvo = str(d["apagar"])
            if alvo.startswith("m"):
                lista[:] = [m for m in lista if m["id"] != alvo]
            elif alvo != "0":
                ap = self.apagadas.setdefault(c, [])
                if alvo not in ap:
                    ap.append(alvo)
            ex.pop(alvo, None)
            if alvo == antes:
                self.decisoes.pop(c, None)
        else:
            x1, y1, x2, y2 = (min(1.0, max(0.0, float(v))) for v in d.get("caixa") or [])
            if x2 - x1 < 0.005 or y2 - y1 < 0.005:
                raise ValueError("quadrado pequeno demais")
            n = max([int(m["id"][1:]) for m in lista] + [0]) + 1
            novo = f"m{n}"
            lista.append({"id": novo, "caixa": [round(v, 4) for v in (x1, y1, x2, y2)]}
                         | ({"grupo": "pessoas"} if d.get("grupo") == "pessoas" else {}))
        aves = self.aves_da_foto(c)
        depois = aves[0]["id"]
        if depois != antes and (not primeira.get("caixa") or not aves[0].get("caixa")) and depois not in ex:
            pass  # a foto inteira (sem quadrado) virou a marcada à mão, ou o contrário: a decisão da foto fica
        elif depois != antes:  # outra ave virou a 1ª: a decisão da antiga 1ª vai para as extras, e vice-versa
            dec = self.decisoes.pop(c, None)
            if dec and antes in {a["id"] for a in aves}:
                ex[antes] = dec
            if depois in ex:
                self.decisoes[c] = ex.pop(depois)
        if not ex:
            self.extras.pop(c, None)
        if not lista:
            self.manuais.pop(c, None)
        with TRAVA:
            salvar_json(self.arq_manuais, self.manuais)
            salvar_json(self.arq_extras, self.extras)
            salvar_json(self.arq_apagadas, self.apagadas)
            salvar_json(self.arq_dec, self.decisoes)
        p = aves[0]
        return {"ok": True, "novo": novo, "aves": aves, "decisoes_extras": self.extras.get(c, {}),
                "decisao": self.decisoes.get(c), "apagadas": len(self.apagadas.get(c, [])),
                "caixa": p["caixa"], "recorte": p.get("recorte"), "conf_deteccao": p.get("conf"),
                "pendentes_gravar": len(self._a_gravar())}

    def marcar_conferir(self, d: dict):
        """Liga/desliga o marcador "Conferir depois" (não vai para o XMP): de uma marcação ("ave": id) ou,
        sem "ave", da 1ª marcação de cada foto (desligar tira de todas)."""
        caminhos = {f["arquivo"]: f["caminho"] for f in self.resultados["fotos"]}
        arquivos = d.get("arquivos") or []
        if not arquivos or any(a not in caminhos for a in arquivos):
            raise ValueError("foto desconhecida")
        liga = bool(d.get("valor"))
        ave = str(d["ave"]) if d.get("ave") else None
        out = {}
        for a in arquivos:
            c = caminhos[a]
            aves = self.aves_da_foto(c)
            ids = self._conferir(c, aves) or []
            alvo = ave or aves[0]["id"]
            if liga:
                ids = [x["id"] for x in aves if x["id"] in ids or x["id"] == alvo]
            else:
                ids = [x for x in ids if x != alvo] if ave else []
            if ids:
                self.conferir[c] = ids
            else:
                self.conferir.pop(c, None)
            out[a] = ids or None
        with TRAVA:
            salvar_json(self.arq_conferir, self.conferir)
        return {"ok": True, "conferir": out}

    def _conferir(self, caminho: str, aves: list[dict]) -> list[str] | None:
        """Marcações da foto com 🚩 (só as que ainda existem), ou None."""
        v = self.conferir.get(caminho)
        if not v:
            return None
        return [aves[0]["id"]] if v is True else [a["id"] for a in aves if a["id"] in v] or None

    def info_foto(self, caminho: str) -> dict:
        """Aba 📝: o que vale para a foto em cada campo. O escolhido na tela (ainda não gravado ou já
        gravado) vale mais que o que está no .xmp (foto.xmp, depois foto.CR3.xmp). Só leitura."""
        from taxonomia import ler_xmp_varios

        chave = lambda p: os.path.normcase(os.path.abspath(str(p)))
        xs = self.candidatos_xmp().get(caminho, [])
        lidos = ler_xmp_varios(xs) if xs else {}
        no_xmp = {}
        for x in reversed(xs):  # o foto.xmp vale mais: lido por último
            no_xmp.update(lidos.get(chave(x), {}).get("info") or {})
        nosso = self.info_fotos.get(caminho) or {}
        return {"valores": {**no_xmp, **nosso}, "no_xmp": no_xmp,
                "pendente": bool(self._info_pendente(caminho, self.gravadas.get(caminho, {})))}

    def definir_info(self, caminhos: list[str], campos: dict) -> dict:
        """Aba 📝: guarda os campos escolhidos para estas fotos ("" = apagar do .xmp). Gravados como as estrelas."""
        from taxonomia import CAMPOS_INFO, texto_info

        if any(c not in self.por_caminho for c in caminhos):
            raise ValueError("foto desconhecida")
        from taxonomia import CORES
        campos = {k: texto_info(v) for k, v in campos.items() if k in CAMPOS_INFO}
        if campos.get("bandeira") not in (None, "", "1", "-1") or campos.get("cor") not in (None, "", *CORES):
            raise ValueError("bandeira ou cor desconhecida")
        with TRAVA:
            for c in caminhos:
                self.info_fotos[c] = {**(self.info_fotos.get(c) or {}), **campos}
            salvar_json(self.arq_info, self.info_fotos)
        return {"ok": True}

    def definir_estrelas(self, d: dict):
        """Estrelas (0 a 5) de uma ou várias fotos. Só vão para o XMP no "Gravar tags"."""
        caminhos = {f["arquivo"]: f["caminho"] for f in self.resultados["fotos"]}
        arquivos = d.get("arquivos") or []
        if not arquivos or any(a not in caminhos for a in arquivos):
            raise ValueError("foto desconhecida")
        n = int(d.get("estrelas"))
        if not 0 <= n <= 5:
            raise ValueError("estrelas: de 0 a 5")
        with TRAVA:
            auto = ler_json(self.arq_auto, {})
            mexeu = False
            for a in arquivos:
                c = caminhos[a]
                x = auto.pop(c, None)  # mudada pela pessoa: deixa de ser do programa
                if x:
                    mexeu = True
                    if 0 <= n < x["n"] and self.estrelas.get(c) == x["n"]:  # baixou a nota do programa: ensina
                        import classificar
                        classificar.anotar_correcao(c, x, n)
                self.estrelas[c] = n
            salvar_json(self.arq_est, self.estrelas)
            if mexeu:
                salvar_json(self.arq_auto, auto)
        return {"ok": True, "estrelas": {a: n for a in arquivos}, "pendentes_gravar": len(self._a_gravar())}

    def niveis_de_estrelas(self) -> dict:
        """Estrelas de cada foto agora: as dadas no programa ou, sem elas, as que já estavam na foto (0 = sem)."""
        with LEITURA_PESADA:
            info = self.info_xmp(ler_fotos=True)
        out = {}
        for c, f in self.por_caminho.items():
            if f.get("erro"):
                continue
            n = self.estrelas.get(c)
            out[c] = int((n if n is not None else (info.get(c) or {}).get("estrelas")) or 0)
        return out

    def classificar(self, niveis: set, acervo: set | None, parar=None, avancar=None) -> tuple[list[str], dict]:
        """"⭐ Classificar…": estrelas pela qualidade do assunto (classificar.py) nas fotos cujas estrelas
        atuais (0 = sem) estão em `niveis`. `acervo`: espécies que já aparecem no resto do acervo (as que
        não aparecem são 1º registro: nunca ficam com nota baixa; None = não proteger). Devolve (caminhos que mudaram, {caminho: nota})."""
        import classificar as cl

        if not self.identificada:
            return [], {}
        atuais = self.niveis_de_estrelas()
        est = self.estado()
        beleza = cl.beleza_instalada()  # módulo Estrelas automáticas: beleza da foto inteira
        limites = cl.LIMITES_BELEZA if beleza else cl.limites_aprendidos()
        agora = datetime.now().isoformat(timespec="seconds")
        novas = {}
        for f in est["fotos"]:
            c = f["caminho"]
            if c not in atuais or atuais[c] not in niveis:
                continue
            if parar and parar():
                break
            aves = f.get("aves") or []
            ave = aves[0] if aves and aves[0].get("caixa") else None  # sem marcação: a foto inteira
            try:
                if beleza:
                    from PIL import Image

                    prev = self.saida / (f.get("previa") or "")
                    q = cl.nota_beleza(Image.open(prev)) if f.get("previa") and prev.exists() else None
                else:
                    r = cl.assunto(self.saida, f, ave)
                    q = cl.nota_qualidade(cl.medir(r[0], r[1]), r[2]) if r else None
            except Exception:  # noqa: BLE001 — imagem estragada: fica sem nota
                q = None
            if avancar:
                avancar()
            if q is None:
                continue
            n = cl.estrelas_da_nota(q, limites)
            rara = None
            if ave:
                reg = cl.registros_no_estado((self.local_da_foto(c) or {}).get("uf"))
                rara = next((x for x in (cl.raridade(e, reg, acervo) for e in especies_da_foto(f, False)) if x), None)
                if rara:
                    n = max(n, cl.NOTA_MIN_RARA)
            novas[c] = {"n": n, "q": round(q, 4), "rara": rara, "em": agora}
        mudaram = []
        with TRAVA:
            self.estrelas = ler_json(self.arq_est, {})  # vale o que está guardado (outra tela pode ter mudado)
            auto = ler_json(self.arq_auto, {})
            for c, a in novas.items():
                if atuais.get(c, 0) != a["n"] or (c in self.estrelas and self.estrelas[c] != a["n"]):
                    mudaram.append(c)
                self.estrelas[c] = a["n"]
                auto[c] = a
            if novas:
                salvar_json(self.arq_est, self.estrelas)
                salvar_json(self.arq_auto, auto)
        return mudaram, novas

    def separar_midias(self, d: dict):
        """Move vídeos e áudios para as subpastas "Vídeos" e "Áudios" (só quando o usuário clica)."""
        if programa_de_fotos_aberto():
            return {"ok": False, "erro": "Feche os programas de fotos que usam esta pasta (catalogadores, editores) antes de mover arquivos."}
        if "onedrive" in self.pasta.lower() and processo_rodando("OneDrive.exe") and not d.get("onedrive_pausado"):
            return {"ok": False, "erro": "A pasta está no OneDrive: pause a sincronização e confirme."}
        r = catalogo.separar_midias(self.pasta)
        return {"ok": True, **r}

    def definir_local(self, d: dict):
        from localidade import resolver_local

        texto = (d.get("texto") or "").strip()
        if not texto:
            with TRAVA:
                salvar_json(self.arq_local, {"tirado": True})
        else:
            local = resolver_local(texto)
            if not local:
                return {"ok": False, "erro": "Não reconheci o local. Ex.: Leandro Ferreira, Leandro Ferreira MG, MG."}
            h = self.local_manual or {}  # igual ao herdado: continua herdando
            if not (h.get("herdado_de") and h.get("marcado") and h.get("rotulo") == local["rotulo"]):
                with TRAVA:
                    salvar_json(self.arq_local, dict(local, marcado=True))
        self.ler_local()
        return {"ok": True, **self.estado()}

    def por_gravar_do_local(self, tirando: bool) -> list[str]:
        """Fotos cuja tag de local muda com o local que vale agora (marcado aqui ou herdado)."""
        return [c for c, _, tags, _, _ in self._a_gravar()
                if tags is not None and (tirando or self._decidida(c) or self.local_marcado(c))]

    def definir_local_foto(self, d: dict):
        """Local de uma foto só ("" = tira: volta a valer o GPS ou o local da pasta)."""
        from localidade import resolver_local

        caminho = next((f["caminho"] for f in self.resultados["fotos"] if f["arquivo"] == d.get("arquivo")), None)
        if not caminho:
            raise ValueError("foto desconhecida")
        texto = (d.get("texto") or "").strip()
        local = resolver_local(texto) if texto else {"tirado": True}
        if not local:
            return {"ok": False, "erro": "Não reconheci o local. Ex.: Leandro Ferreira, Leandro Ferreira MG, MG."}
        self.locais_fotos[caminho] = local
        with TRAVA:
            salvar_json(self.arq_locais, self.locais_fotos)
        return {"ok": True, **self.estado()}

    def decidir(self, d: dict):
        """Decide uma foto ("arquivo") ou várias de uma vez ("arquivos").
        "ave": 2, 3... decide outra ave da mesma foto (uma foto por vez)."""
        caminhos = {f["arquivo"]: f["caminho"] for f in self.resultados["fotos"]}
        arquivos = d.get("arquivos") or [d.get("arquivo")]
        if not arquivos or any(a not in caminhos for a in arquivos):
            raise ValueError("foto desconhecida")
        status = d.get("status")
        reg = None
        if status in ("confirmada", "sem_ave", "nao_identificado", "precisa_confirmar", "rejeitada", "ignorada"):
            reg = {"status": status, "em": datetime.now().isoformat(timespec="seconds")}
            if status == "confirmada" and d.get("grupo") == "pessoas":  # rosto: só o nome da pessoa
                nome = " ".join((d.get("nome") or d.get("cientifico") or "").split())
                if not nome:
                    raise ValueError("falta o nome da pessoa")
                reg.update(cientifico=nome, nome=nome, grupo="pessoas")
            elif status == "confirmada":
                if not d.get("cientifico"):
                    raise ValueError("falta a espécie")
                nivel = d.get("nivel") if d.get("nivel") in NIVEIS_PARCIAIS else None
                outro = None if nivel else self.taxon_de_outro_grupo(d["cientifico"])
                if not outro and d.get("grupo") not in (None, "", "aves") and d.get("reino"):
                    outro = d  # outro grupo escolhido na busca "Outra espécie" ou só até um nível: a classificação vem junto
                if nivel and not outro:  # ave confirmada só até o gênero, a família ou a ordem (escolha da pessoa)
                    reg.update(cientifico=d["cientifico"], nome=d.get("nome") or d["cientifico"], nivel=nivel,
                               ordem=d.get("ordem", "") if nivel in ("ordem", "familia", "genero") else "",
                               familia=d.get("familia", "") if nivel in ("familia", "genero") else "",
                               genero=d["cientifico"] if nivel == "genero" else "",
                               classe=d.get("classe") or "Aves", filo=d.get("filo") or "Chordata")
                elif outro:  # mamífero, planta...: a classificação vem do modelo (o CBRO é só de aves)
                    reg.update({k: outro.get(k, "") for k in ("cientifico", "nome", "ordem", "familia",
                                                              "grupo", "reino", "classe", "genero", "filo")})
                    if outro.get("nivel"):  # identificação parcial: só até o gênero, a família ou a ordem
                        reg["nivel"] = outro["nivel"]
                    if outro.get("nome_grupo") and not outro.get("nome_pt"):  # "(efêmeras)": só para mostrar
                        reg["nome_grupo"] = outro["nome_grupo"]
                else:
                    t = self.tax.resolver(d["cientifico"])
                    reg.update(
                        cientifico=t["cientifico"] if t else d["cientifico"],
                        nome=(self.tax.nome_pt(t["cientifico"]) if t else "") or d.get("nome", ""),
                        ordem=(t or {}).get("ordem") or d.get("ordem", ""),
                        familia=(t or {}).get("familia") or d.get("familia", ""),
                    )
        elif status != "limpar":
            raise ValueError("status inválido")
        ave = str(d.get("ave") or "1")  # "1" = principal; "2", "3"... e "m1"... = as outras aves da foto
        if ave != "1":
            if len(arquivos) != 1:
                raise ValueError("a 2ª, 3ª... ave é decidida uma foto por vez")
            c = caminhos[arquivos[0]]
            if ave not in {a["id"] for a in self.aves_da_foto(c)}:
                raise ValueError("esta foto não tem essa ave")
            ex = self.extras.setdefault(c, {})
            if status == "limpar":
                ex.pop(ave, None)
            else:
                ex[ave] = reg
            with TRAVA:
                salvar_json(self.arq_extras, self.extras)
            return {"ok": True, "decisao": reg, "decisoes_extras": ex, "pendentes_gravar": len(self._a_gravar())}
        for a in arquivos:
            if status == "limpar":
                self.decisoes.pop(caminhos[a], None)
            else:
                self.decisoes[caminhos[a]] = dict(reg)
        with TRAVA:
            salvar_json(self.arq_dec, self.decisoes)
        return {"ok": True, "decisao": reg, "decisoes": {a: self.decisoes.get(caminhos[a]) for a in arquivos},
                "pendentes_gravar": len(self._a_gravar())}

    def fotos_da_pessoa(self, nome: str) -> list[str]:
        chave = nome.casefold()
        eh = lambda x: isinstance(x, dict) and x.get("grupo") == "pessoas" and (x.get("nome") or "").casefold() == chave
        return [c for c, x in self.decisoes.items() if eh(x)] + [c for c, ex in self.extras.items() if any(eh(x) for x in (ex or {}).values())]

    def renomear_pessoa(self, velho: str, novo: str) -> list[str]:
        """Troca o nome de uma pessoa em todas as fotos desta pasta (principal e outras marcações).
        Devolve os caminhos das fotos que mudaram."""
        chave = velho.casefold()
        eh = lambda x: isinstance(x, dict) and x.get("grupo") == "pessoas" and (x.get("nome") or "").casefold() == chave
        mudou = []
        for c, x in self.decisoes.items():
            if eh(x):
                x.update(nome=novo, cientifico=novo); mudou.append(c)
        for c, ex in self.extras.items():
            for x in (ex or {}).values():
                if eh(x):
                    x.update(nome=novo, cientifico=novo); mudou.append(c)
        if mudou:
            with TRAVA:
                salvar_json(self.arq_dec, self.decisoes)
                salvar_json(self.arq_extras, self.extras)
        return list(dict.fromkeys(mudou))

    def dar_nome_pet(self, arquivo: str, ave: str, nome: str) -> str:
        """Bicho de estimação: o nome fica na decisão da marcação (espécie confirmada) e vira a tag Pets|Nome."""
        f = next((x for x in self.resultados["fotos"] if x["arquivo"] == arquivo), None)
        if not f:
            raise ValueError("foto desconhecida")
        c, aves = f["caminho"], self.aves_da_foto(f["caminho"])
        i = next((k for k, a in enumerate(aves) if str(a.get("id")) == str(ave)), None)
        if i is None:
            raise ValueError("marcação desconhecida")
        x = self.decisoes.get(c) if i == 0 else (self.extras.get(c) or {}).get(aves[i]["id"])
        if not x or x.get("status") != "confirmada" or x.get("grupo") == "pessoas":
            raise ValueError("Confirme a espécie do bicho antes de dar o nome.")
        nome = " ".join((nome or "").split())
        if nome:
            x["pet"] = nome
        else:
            x.pop("pet", None)
        with TRAVA:
            salvar_json(self.arq_dec, self.decisoes)
            salvar_json(self.arq_extras, self.extras)
        return c

    def renomear_pet(self, velho: str, novo: str) -> list[str]:
        k, mudou = velho.casefold(), []
        for c, x in [*self.decisoes.items(), *[(c, x) for c, ex in self.extras.items() for x in (ex or {}).values()]]:
            if isinstance(x, dict) and (x.get("pet") or "").casefold() == k:
                x["pet"] = novo; mudou.append(c)
        if mudou:
            with TRAVA:
                salvar_json(self.arq_dec, self.decisoes)
                salvar_json(self.arq_extras, self.extras)
        return list(dict.fromkeys(mudou))

    def _coisas_de(self, f: dict) -> list[dict]:
        """Objetos e cena achados na identificação + os incluídos à mão."""
        return list(f.get("coisas") or []) + list(self.coisas_man.get(f["caminho"]) or [])

    def decidir_coisa(self, d: dict):
        """Objeto ou cena da foto: {"arquivo", "id", "status": confirmada | rejeitada | limpar}; com
        "nome" (escolhido na aba Coisas), confirma com esse nome. id "novo" + nome/grupo = inclui à mão
        (já confirmado); "limpar" num incluído à mão tira ele da foto."""
        f = next((x for x in self.resultados["fotos"] if x["arquivo"] == d.get("arquivo")), None)
        if not f:
            raise ValueError("foto desconhecida")
        c, st = f["caminho"], d.get("status")
        if d.get("id") == "novo":
            from grupos import COISAS
            if d.get("grupo") not in COISAS or not d.get("nome"):
                raise ValueError("objeto ou cena sem nome")
            man = self.coisas_man.setdefault(c, [])
            n = 1 + max([int(x["id"][1:]) for x in man if x["id"][1:].isdigit()] or [0])
            s = {k: d.get(k) for k in ("nome", "cientifico", "classe", "reino", "grupo")}
            s.update(cientifico=s["cientifico"] or s["nome"], score=None)
            man.append({"id": f"m{n}", "grupo": d["grupo"], "caixa": None, "conf": None, "manual": True, "sugestoes": [s]})
            d = dict(d, id=f"m{n}", status="confirmada")
            st = "confirmada"
            with TRAVA:
                salvar_json(self.arq_coisas_man, self.coisas_man)
        item = next((x for x in self._coisas_de(f) if x["id"] == d.get("id")), None)
        if not item:
            raise ValueError("objeto desconhecido")
        decs = self.coisas_dec.setdefault(c, {})
        if st == "limpar":
            decs.pop(item["id"], None)
            if item.get("manual"):
                self.coisas_man[c] = [x for x in self.coisas_man.get(c, []) if x["id"] != item["id"]]
                if not self.coisas_man[c]:
                    self.coisas_man.pop(c)
                with TRAVA:
                    salvar_json(self.arq_coisas_man, self.coisas_man)
        elif st in ("confirmada", "rejeitada"):
            s = item["sugestoes"][0] if item.get("sugestoes") else {}
            if d.get("nome"):
                s = {k: d.get(k) for k in ("nome", "cientifico", "classe", "reino", "grupo")}
            decs[item["id"]] = {"status": st, "em": datetime.now().isoformat(timespec="seconds"),
                                "nome": s.get("nome"), "cientifico": s.get("cientifico") or s.get("nome"),
                                "classe": s.get("classe"), "reino": s.get("reino"), "grupo": s.get("grupo") or item["grupo"]}
        else:
            raise ValueError("ação desconhecida")
        if not decs:
            self.coisas_dec.pop(c, None)
        with TRAVA:
            salvar_json(self.arq_coisas_dec, self.coisas_dec)
        return {"ok": True, "coisas_dec": self.coisas_dec.get(c, {}), "coisas": self._coisas_de(f),
                "pendentes_gravar": len(self._a_gravar())}

    def _tags_coisas(self, caminho: str) -> list[str]:
        """Tags dos objetos e da cena confirmados (Coisas|Veículos|Carro, Cenas|Água|Cachoeira)."""
        tags = []
        for x in (self.coisas_dec.get(caminho) or {}).values():
            if x.get("status") == "confirmada":
                for t in self.tax.caminho_tags(x["cientifico"], x.get("nome", ""), "", "", x.get("reino"), x.get("classe")):
                    if t not in tags:
                        tags.append(t)
        return tags

    def _tags(self, dec: dict, caminho: str) -> list[str]:
        """Tags de cada espécie confirmada na foto (a principal e as outras aves; nenhuma se
        "sem ave") + tags de local (Brasil > Estado > Cidade)."""
        from localidade import tags_local

        ex = self.extras.get(caminho, {})
        confirmadas = [dec] + [ex[a["id"]] for a in self.aves_da_foto(caminho)[1:] if a["id"] in ex]
        tags = []
        for x in confirmadas:
            if x and x.get("status") == "confirmada" and x.get("grupo") != "pessoas":  # pessoas: .xmp na etapa 4
                for t in self.tax.caminho_tags(x["cientifico"], x.get("nome", ""), x.get("ordem", ""), x.get("familia", ""),
                                               x.get("reino"), x.get("classe"), x.get("genero"), x.get("nivel"),
                                               x.get("filo")):
                    if t not in tags:  # duas aves da mesma ordem/família: os níveis de cima não repetem
                        tags.append(t)
        pes = [t for x in self._pessoas_da_foto(caminho) for t in ("Pessoas", "Pessoas|" + x["nome"])]
        pets = [t for x in confirmadas if x and x.get("status") == "confirmada" and x.get("pet")
                for t in ("Pets", "Pets|" + x["pet"])]
        tags += [t for t in dict.fromkeys(pes + pets) if t not in tags]
        return tags + [t for t in self._tags_coisas(caminho) if t not in tags] + tags_local(self.local_da_foto(caminho))

    def _pessoas_da_foto(self, caminho: str) -> list[dict]:
        """Rostos com nome confirmado: [{"nome", "caixa"}] (tag Pessoas|Nome + região do rosto no .xmp)."""
        aves, ex = self.aves_da_foto(caminho), self.extras.get(caminho, {})
        out = []
        for i, a in enumerate(aves):
            x = (self.decisoes.get(caminho) or {}) if i == 0 else ex.get(a["id"])
            if x and x.get("status") == "confirmada" and x.get("grupo") == "pessoas" and x.get("nome"):
                out.append({"nome": x["nome"], "caixa": a.get("caixa")})
        return out

    def _so_pessoas_mudou(self, caminho: str, tags: list) -> bool:
        antes = (self.gravadas.get(caminho) or {}).get("tags")
        if antes is None:
            return False
        dif = set(tags) ^ set(antes)
        return bool(dif) and all(t in ("Pessoas", "Pets") or t.startswith(("Pessoas|", "Pets|")) for t in dif)

    def _tem_especie(self, caminho: str) -> bool:
        """Alguma espécie (não pessoa) confirmada: só aí as tags de ave antigas da foto saem."""
        aves, ex = self.aves_da_foto(caminho), self.extras.get(caminho, {})
        xs = [self.decisoes.get(caminho)] + [ex.get(a["id"]) for a in aves[1:]]
        return any((x or {}).get("status") in ("confirmada", "sem_ave") and (x or {}).get("grupo") != "pessoas" for x in xs)

    def _decidida(self, caminho: str) -> bool:
        """Tem o que gravar: a 1ª ave confirmada (ou "sem ave", das versões antigas) ou QUALQUER outra
        ave da foto confirmada (a 1ª pode ter sido ignorada ou rejeitada)."""
        if (self.decisoes.get(caminho) or {}).get("status") in ("confirmada", "sem_ave"):
            return True
        vivas = {a["id"] for a in self.aves_da_foto(caminho)[1:]}
        return any((x or {}).get("status") == "confirmada" for k, x in self.extras.get(caminho, {}).items() if k in vivas)

    def _devolver(self, caminho: str) -> list[str]:
        """Confirmação desfeita: as tags de ave que a foto tinha antes voltam."""
        return [] if self._decidida(caminho) else list(self.aves_antes.get(caminho) or [])

    def _local_de_antes(self, caminho: str, grav: dict) -> list[str]:
        """Foto que já tinha a tag de local gravada e agora não tem local nenhum: a tag fica
        (só sai se a pessoa mandou tirar o local)."""
        if self.local_da_foto(caminho) or self.local_tirado or (self.locais_fotos.get(caminho) or {}).get("tirado"):
            return []
        return [t for t in grav.get("tags") or [] if t == "Brasil" or t.startswith("Brasil|")]

    def _guardar_aves_antes(self, caminho: str, tags: list[str]):
        self.aves_antes[caminho] = list(dict.fromkeys((self.aves_antes.get(caminho) or []) + tags))
        with TRAVA:
            salvar_json(self.arq_antes, self.aves_antes)

    def apagar_decisoes(self) -> list[str]:
        """"Refazer a identificação" com "apagar": tira TODAS as decisões da pasta (confirmadas, rejeitadas,
        ignoradas, também das aves extras). Devolve os caminhos que tinham decisão: a próxima gravação
        tira deles as tags de ave que gravamos (e devolve as que a foto tinha antes)."""
        with TRAVA:
            cams = sorted(set(self.decisoes) | {c for c, ex in self.extras.items() if ex})
            self.decisoes.clear()
            self.extras.clear()
            cams = sorted(set(cams) | set(self.coisas_dec))
            self.coisas_dec.clear()
            salvar_json(self.arq_dec, self.decisoes)
            salvar_json(self.arq_extras, self.extras)
            salvar_json(self.arq_coisas_dec, self.coisas_dec)
        return cams

    def _info_pendente(self, caminho: str, grav: dict) -> dict:
        """Informações escolhidas na tela que ainda não foram gravadas."""
        feitas = grav.get("info") or {}
        return {k: v for k, v in (self.info_fotos.get(caminho) or {}).items() if feitas.get(k) != v}

    def _a_gravar(self, so: set | None = None):
        """Fotos com algo ainda não gravado no XMP: tags (confirmada ou "sem ave") que mudaram,
        estrelas novas e/ou informações (aba 📝). Itens: (caminho, foto, tags ou None, estrelas ou None,
        informações {} ); None = esta parte não muda. `so`: só estes caminhos (gravação na hora)."""
        if not self.identificada:
            return []
        from localidade import tags_local
        from taxonomia import grava_dentro

        lista = []
        for caminho in self.por_caminho:
            if so is not None and caminho not in so:
                continue
            dec, grav = self.decisoes.get(caminho) or {}, self.gravadas.get(caminho, {})
            # JPG gravado antes só no sidecar (antes de 29/11): grava de novo, agora também por dentro
            refazer = bool(grav) and not grav.get("dentro") and grava_dentro(Path(caminho))
            devolver = self._devolver(caminho)
            limpar = self._limpar_pessoas(caminho)
            # (pessoas antigas já tiradas: a foto continua com o que foi gravado junto, ex.: o local)
            if self._decidida(caminho) or self._tags_coisas(caminho) or limpar or grav.get("pessoas_xmp"):  # ave/bicho/planta, objeto, cena, pessoas antigas
                tags = self._tags(dec, caminho)
                tags += self._local_de_antes(caminho, grav)
            elif self.local_marcado(caminho):
                tags = tags_local(self.local_da_foto(caminho))  # ainda sem confirmar: só o local
            elif grav.get("tags") or devolver:
                tags = []  # decisão desfeita (Del, "não identificada"...) depois de gravada: as tags que gravamos saem
            else:
                tags = None
            if tags is not None and grav.get("tags") == tags and not refazer and not devolver and not limpar:
                tags = None
            est = self.estrelas.get(caminho)
            if est is not None and grav.get("estrelas") == est and not refazer:
                est = None
            inf = self._info_pendente(caminho, grav)
            if tags is not None or est is not None or inf:
                lista.append((caminho, Path(caminho), tags, est, inf))
        return lista

    def verificar(self):
        return {
            "programa_aberto": programa_de_fotos_aberto(),
            "pasta_no_onedrive": "onedrive" in self.pasta.lower(),
            "onedrive_rodando": processo_rodando("OneDrive.exe"),
            "a_gravar": len(self._a_gravar()),
            "fazer_backup": FAZER_BACKUP,
        }

    def gravar(self, d: dict):
        """"Gravar tags" (todas as pendentes) ou, com "arquivos", só essas fotos ("auto": não pergunta da nuvem)."""
        so = None
        if d.get("arquivos") is not None:
            caminhos = {f["arquivo"]: f["caminho"] for f in self.resultados["fotos"]}
            so = {caminhos[a] for a in d["arquivos"] if a in caminhos}
        with GRAVANDO:
            v = self.verificar()
            if v["programa_aberto"]:
                return {"ok": False, "erro": "Feche os programas de fotos que usam esta pasta (catalogadores, editores) antes de gravar.", **v}
            if (v["pasta_no_onedrive"] and v["onedrive_rodando"] and not d.get("onedrive_pausado")
                    and not d.get("auto")):
                return {"ok": False, "erro": "A pasta está no OneDrive: pause a sincronização e confirme.", **v}
            return self._gravar(so)

    def _gravar(self, so: set | None):
        # outra visão da mesma pasta pode ter gravado: vale o que está guardado
        self.gravadas = ler_json(self.arq_grav, {})
        self.aves_antes = ler_json(self.arq_antes, {})
        feitas, erros = [], []
        carimbo = datetime.now().strftime("%Y%m%d_%H%M%S")
        backups = set()
        padrao = catalogo.ler_config().get("info_padrao") or {}
        padrao = padrao if padrao.get("ligado", True) else {}
        for arq, foto, tags, est, inf in self._a_gravar(so):
            antes = self.gravadas.get(arq, {})
            # Backup ao lado das fotos: <pasta da foto>\backup_xmp\<data_hora>\
            pasta_bkp = foto.parent / "backup_xmp" / carimbo
            backup = pasta_bkp if FAZER_BACKUP else None
            if FAZER_BACKUP:
                backups.add(pasta_bkp)
            try:
                # O 2º sidecar (foto.CR3.xmp): com backup ligado vai para backup_xmp; senão, para a Lixeira
                devolver = self._devolver(arq)
                pes = self._pessoas_da_foto(arq) if tags is not None else None
                xmp = gravar_xmp(foto, (tags or []) + devolver, antes.get("tags") or [], backup, pasta_extra=backup,
                                 estrelas=est, mexer_tags=tags is not None, limpar_aves=self._tem_especie(arq),
                                 ao_tirar_aves=lambda ts, c=arq: self._guardar_aves_antes(c, ts),
                                 info=inf, padrao=padrao,
                                 regioes=pes, regioes_antes=antes.get("regioes") if pes is not None else None,
                                 tirar_pessoas=tags is not None and self._limpar_pessoas(arq))
                if devolver:
                    self.aves_antes.pop(arq, None)
                    with TRAVA:
                        salvar_json(self.arq_antes, self.aves_antes)
                self.gravadas[arq] = {"tags": tags if tags is not None else antes.get("tags"),
                                      "estrelas": est if est is not None else antes.get("estrelas"),
                                      "dentro": grava_dentro(foto),  # JPG com GRAVAR_DENTRO_DO_JPG: também dentro
                                      "info": {**(antes.get("info") or {}), **inf},
                                      "regioes": [x["caixa"] for x in pes if x.get("caixa")] if pes is not None else antes.get("regioes"),
                                      "xmp": xmp, "em": datetime.now().isoformat(timespec="seconds")}
                if antes.get("pessoas_xmp") or (tags is not None and arq in self.pes_xmp):
                    self.gravadas[arq]["pessoas_xmp"] = True  # as pessoas antigas já saíram do .xmp
                feitas.append(arq)
            except Exception as e:
                erros.append(f"{arq}: {e}")
        with TRAVA:
            salvar_json(self.arq_grav, self.gravadas)
        return {"ok": not erros, "gravadas": len(feitas), "erros": erros,
                "backup": "; ".join(str(b) for b in sorted(backups) if b.exists()),
                "feitas": {self.por_caminho[c]["arquivo"]: self.gravadas[c] for c in feitas},
                "pendentes_gravar": len(self._a_gravar())}


def _sobreposicao(a, b) -> float:
    """Quanto as duas caixas se cobrem: área em comum / área da menor (0 a 1)."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    menor = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return w * h / menor if menor > 0 else 0.0


GRUPO_ANTIGO = ("familia", "parentes", "irmaos", "ignorad", "amigos", "comunidade", "trabalho")


def _estrutura_pessoas(tags: list[str], nomes_rosto: list[str]) -> dict:
    """Lê a árvore antiga de pessoas (Pessoas|Grupo|...|Nome). Nível logo abaixo de Pessoas = grupo (Família...,
    Amigos); nível com outros embaixo = grupo, a não ser que tenha rosto marcado com esse nome (então é uma
    pessoa: Pessoas|Família|Pedro|Ana). Os grupos de cada pessoa = os níveis de grupo acima dela até a
    1ª pessoa do caminho. Grafia: a que o catálogo já tem, senão a da tag."""
    from taxonomia import sem_acento as chave

    caminhos = {tuple(t.split("|")) for t in tags}
    caminhos = {c for c in caminhos if len(c) >= 2 and c[0] == "Pessoas"}
    com_filhos = {c[:i] for c in caminhos for i in range(2, len(c))}
    rosto = {chave(n) for n in nomes_rosto}

    def eh_pessoa(no: tuple) -> bool:
        if len(no) == 2 or chave(no[-1]).startswith(GRUPO_ANTIGO) or " e " in chave(no[-1]):
            return False  # logo abaixo de Pessoas, "Família...", "Irmãos", "Ana e Pedro": grupos
        return no not in com_filhos or chave(no[-1]) in rosto

    grafia = {}
    try:
        import rostos

        for n in rostos.pessoas_do_catalogo():
            grafia.setdefault(chave(n), n)
    except Exception:
        pass
    grupos = {}
    for c in sorted(caminhos, key=len):
        if not eh_pessoa(c):
            continue
        nome = grafia.setdefault(chave(c[-1]), c[-1])
        if any(eh_pessoa(c[:i + 1]) for i in range(1, len(c) - 1)):
            continue  # embaixo de outra pessoa (Pedro|Ana): os grupos vêm de onde ela está sozinha
        for g in c[1:-1]:
            if g not in grupos.setdefault(nome, []):
                grupos[nome].append(g)
    return {"eh_pessoa": eh_pessoa, "grafia": grafia, "grupos": {n: g for n, g in grupos.items() if g}}


def _juntar_grupos(grupos: dict):
    """Grupos lidos das tags antigas ({nome: [grupos]}) entram na ficha de cada pessoa (pessoas.json), sem tirar nada."""
    from taxonomia import sem_acento

    arq = catalogo.PASTA_CATALOGO / "pessoas.json"
    with TRAVA:
        p = ler_json(arq, {})
        fichas, lista = p.setdefault("pessoas", {}), p.setdefault("grupos", [])
        por_chave = {sem_acento(n): n for n in fichas}
        g_chave = {sem_acento(g): g for g in lista}
        for nome, gs in grupos.items():
            f = fichas.setdefault(por_chave.get(sem_acento(nome), nome), {})
            for g in gs:
                g = g_chave.setdefault(sem_acento(g), g)
                if g not in lista:
                    lista.append(g)
                if g not in f.setdefault("grupos", []):
                    f["grupos"].append(g)
        salvar_json(arq, p)


def tem_subpastas(caminho: str) -> bool:
    try:
        with os.scandir(caminho) as it:
            return any(e.is_dir(follow_symlinks=False) and not e.name.startswith(".")
                       and e.name.lower() not in catalogo.NAO_JUNTAR for e in it)
    except OSError:
        return False


class Visao:
    """"Incluir subpastas": a pasta e todas as subpastas identificadas numa tela só.

    Para a tela, cada foto se chama pelo caminho relativo à pasta aberta (ex.: "Dia 1\\foto.CR3");
    cada ação é repassada à Pasta (subpasta) dona da foto, com o nome simples. Imagens são servidas
    a partir de catalogo/pastas/ (o endereço leva o nome da área de cada subpasta).
    """

    def __init__(self, pasta: str, tax: Taxonomia, itens: list | None = None, so: set | None = None):
        """`itens`/`so`: resultado da busca no catálogo — as pastas (caminho, Pasta) e só as fotos
        achadas (caminhos). Aí `pasta` é só um rótulo e as fotos se chamam pelo caminho completo."""
        self.busca = itens is not None
        self.so = so
        self.tax = tax
        self.saida = (catalogo.PASTA_CATALOGO / "pastas").resolve()
        self.itens, self.nao_identificadas = [], []  # itens: (relativo, Pasta)
        if self.busca:
            self.pasta = pasta
            self.itens = itens
            self.raiz = itens[0][1]
            self.por_rel = {rel.lower(): p for rel, p in self.itens}
            self.prioridade = set().union(*[p.prioridade for _, p in self.itens])
            return
        self.pasta = catalogo.normalizar(pasta)
        self.raiz = Pasta(self.pasta, tax)
        for d, subs, arqs in os.walk(self.pasta):
            subs[:] = sorted(s for s in subs if not s.startswith(".") and s.lower() not in catalogo.NAO_JUNTAR)
            rel = os.path.relpath(d, self.pasta)
            rel = "" if rel == "." else rel
            if (catalogo.pasta_dados(d) / "resultados.json").exists():
                self.itens.append((rel, self.raiz if not rel else Pasta(d, tax)))
            elif any(catalogo.eh_foto(a) for a in arqs):
                self.nao_identificadas.append(rel or "(esta pasta)")
        self.por_rel = {rel.lower(): p for rel, p in self.itens}
        self.prioridade = set().union(*[p.prioridade for _, p in self.itens]) if self.itens else self.raiz.prioridade

    @property
    def identificada(self) -> bool:
        return bool(self.itens)

    # ---- nomes: "Dia 1\foto.CR3" <-> (Pasta da subpasta, "foto.CR3") ----
    def _dividir(self, arquivos: list[str]) -> dict:
        grupos = {}
        for a in arquivos:
            rel, nome = os.path.split(a)
            p = self.por_rel.get(rel.lower())
            if p is None:
                raise ValueError("foto desconhecida")
            grupos.setdefault(id(p), (p, rel, []))[2].append(nome)
        return grupos

    @staticmethod
    def _nome(rel: str, nome: str) -> str:
        return os.path.join(rel, nome) if rel else nome

    def _pref_aves(self, p, aves):
        base = p.saida.name
        return [dict(a, recorte=f"{base}/{a['recorte']}" if a.get("recorte") else None) for a in aves or []]

    def _pref(self, i: int, rel: str, p, f: dict) -> dict:
        f = dict(f, arquivo=self._nome(rel, f["arquivo"]), subpasta=rel)
        for k in ("previa", "recorte"):
            if f.get(k):
                f[k] = f"{p.saida.name}/{f[k]}"
        f["aves"] = self._pref_aves(p, f.get("aves"))
        if f.get("grupo") is not None:
            f["grupo"] = f"{i}:{f['grupo']}"  # sequências de subpastas diferentes não se misturam
        return f

    def _pendentes(self) -> int:
        return sum(len(p._a_gravar()) for _, p in self.itens)

    def estado(self):
        if not self.itens:  # nenhuma subpasta identificada ainda: mostra a pasta como ela é
            return dict(self.raiz.estado(), subpastas=True, tem_sub=True, nao_identificadas=self.nao_identificadas)
        from taxonomia import ler_xmp_varios

        # Lê os .xmp de todas as subpastas numa chamada só (depois cada uma acha o seu já lido)
        from taxonomia import listar_arquivos
        ler_xmp_varios([x for _, p in self.itens for xs in p.candidatos_xmp().values() for x in xs],
                       stats=listar_arquivos({p.pasta for _, p in self.itens}))
        fotos, seqs, locais, datas, por_local, reconhecidas = [], {}, set(), [], [], 0
        for i, (rel, p) in enumerate(self.itens):
            est = p.estado()
            reconhecidas += est.get("reconhecidas", 0)
            fotos += [self._pref(i, rel, p, f) for f in est["fotos"] if self.so is None or f["caminho"] in self.so]
            for g, s in est.get("sequencias", {}).items():
                seqs[f"{i}:{g}"] = dict(s, fotos=[self._nome(rel, x) for x in s["fotos"]])
            por_local += [] if self.busca else [self._nome(rel, a) for a in est["local_por_gravar"]]
            locais.add((est.get("local") or {}).get("rotulo"))
            datas.append(est.get("gerado_em") or "")
        fotos.sort(key=lambda f: (f.get("data") is None, f.get("data") or "", f["arquivo"]))
        r_est = self.raiz.estado() if self.raiz.identificada else {}
        local = next((p.resultados.get("local") for _, p in self.itens), None) if len(locais) == 1 else None
        if self.busca:
            r_est = {}
        return {"pasta": self.pasta, "identificada": True, "subpastas": not self.busca, "busca": self.busca,
                "tem_sub": not self.busca,
                "n_pastas": len(self.itens), "nao_identificadas": self.nao_identificadas,
                "local": local, "gerado_em": max(datas),
                "grupos": sorted({g for _, p in self.itens for g in (p.resultados.get("grupos") or ["aves"])}), "sequencias": seqs, "local_por_gravar": por_local,
                "local_manual": None if self.busca else self.raiz.local_manual,
                "local_proprio": not self.busca and self.raiz.local_proprio(),
                "midias": catalogo.midias_da_pasta(self.pasta),
                "fotos_no_disco": sum(len(catalogo.fotos_da_pasta(p.pasta)) for _, p in self.itens),
                "fotos_proprias": 0 if self.busca else len(catalogo.fotos_da_pasta(self.pasta)),  # soltas nesta pasta (sem as subpastas)
                "novas": r_est.get("novas", 0), "fotos": fotos, "pendentes_gravar": self._pendentes(),
                "reconhecidas": reconhecidas}

    # ---- ações: repassadas à subpasta dona de cada foto ----
    def decidir_coisa(self, d: dict):
        (p, rel, nomes), = self._dividir([d.get("arquivo")]).values()
        return dict(p.decidir_coisa(dict(d, arquivo=nomes[0])), pendentes_gravar=self._pendentes())

    def decidir(self, d: dict):
        arquivos = d.get("arquivos") or [d.get("arquivo")]
        out = {"ok": True, "decisoes": {}}
        for p, rel, nomes in self._dividir(arquivos).values():
            r = p.decidir(dict(d, arquivos=nomes, arquivo=None))
            out["decisao"] = r.get("decisao")
            out["decisoes"].update({self._nome(rel, a): v for a, v in (r.get("decisoes") or {}).items()})
            if "decisoes_extras" in r:
                out["decisoes_extras"] = r["decisoes_extras"]
        out["pendentes_gravar"] = self._pendentes()
        return out

    def definir_estrelas(self, d: dict):
        out = {"ok": True, "estrelas": {}}
        for p, rel, nomes in self._dividir(d.get("arquivos") or []).values():
            r = p.definir_estrelas(dict(d, arquivos=nomes))
            out["estrelas"].update({self._nome(rel, a): v for a, v in r["estrelas"].items()})
        out["pendentes_gravar"] = self._pendentes()
        return out

    def marcar_conferir(self, d: dict):
        out = {"ok": True, "conferir": {}}
        for p, rel, nomes in self._dividir(d.get("arquivos") or []).values():
            r = p.marcar_conferir(dict(d, arquivos=nomes))
            out["conferir"].update({self._nome(rel, a): v for a, v in r["conferir"].items()})
        return out

    def ave_manual(self, d: dict):
        (p, rel, nomes), = self._dividir([d.get("arquivo")]).values()
        r = p.ave_manual(dict(d, arquivo=nomes[0]))
        return dict(r, aves=self._pref_aves(p, r["aves"]), pendentes_gravar=self._pendentes(),
                    recorte=f"{p.saida.name}/{r['recorte']}" if r.get("recorte") else None)

    def estrelas_existentes(self):
        out = {"ok": True, "estrelas_xmp": {}, "xmp_especie": {}}
        for rel, p in self.itens:
            r = p.estrelas_existentes()
            for k in ("estrelas_xmp", "xmp_especie"):
                out[k].update({self._nome(rel, a): v for a, v in r.get(k, {}).items()})
        return out

    def definir_local_foto(self, d: dict):
        for p, rel, nomes in self._dividir([d.get("arquivo") or ""]).values():
            r = p.definir_local_foto(dict(d, arquivo=nomes[0]))
            if not r.get("ok"):
                return r
        return {"ok": True, **self.estado()}

    def definir_local(self, d: dict):
        r = self.raiz.definir_local(d)  # as subpastas herdam
        if not r.get("ok"):
            return r
        for _, p in self.itens:
            p.ler_local()
        return {"ok": True, **self.estado()}

    def verificar(self):
        v = self.raiz.verificar()
        v["a_gravar"] = self._pendentes()
        return v

    def gravar(self, d: dict):
        total, erros, backups, feitas = 0, [], [], {}
        if d.get("arquivos") is not None:  # só estas fotos, cada uma na sua subpasta
            alvos = [(p, rel, dict(d, arquivos=nomes)) for p, rel, nomes in self._dividir(d["arquivos"]).values()]
        else:
            alvos = [(p, rel, d) for rel, p in self.itens if p._a_gravar()]
        for p, rel, dp in alvos:
            r = p.gravar(dp)
            if not r.get("ok") and r.get("erro"):  # programa de fotos aberto, OneDrive...
                return r
            feitas.update({self._nome(rel, a): v for a, v in r.get("feitas", {}).items()})
            total += r.get("gravadas", 0)
            erros += r.get("erros", [])
            if r.get("backup"):
                backups.append(r["backup"])
        return {"ok": not erros, "gravadas": total, "erros": erros, "backup": "; ".join(backups),
                "feitas": feitas, "pendentes_gravar": self._pendentes()}

    def separar_midias(self, d: dict):
        return self.raiz.separar_midias(d)

    def recarregar(self):
        """A mesma visão, com os dados lidos de novo (depois de uma identificação)."""
        if self.busca:
            return Visao(self.pasta, self.tax, [(rel, Pasta(p.pasta, self.tax)) for rel, p in self.itens], self.so)
        return Visao(self.pasta, self.tax)


def _mesmo_caminho(a: str, b: str) -> bool:
    return os.path.normcase(os.path.normpath(a or "")) == os.path.normcase(os.path.normpath(b or ""))


class Catalogo:
    """Estado do programa: pastas-raiz salvas, pasta aberta e identificação em andamento."""

    def __init__(self):
        import taxonomia
        taxonomia.ARQ_CACHE_XMP = catalogo.PASTA_CATALOGO / "cache_xmp.json"  # leitura dos .xmp guardada entre aberturas
        self.config = catalogo.ler_config()
        global _APP
        _APP = self
        self.tax = Taxonomia()
        self.atual: Pasta | None = None
        self.job = None  # identificação rodando (uma por vez)
        self.fila = []  # pedidos esperando a vez: {"pasta", "so", "novas", "cmd"}
        self.fins = []  # últimas que terminaram: {"n", "pasta", "ok", "so"} (a tela recarrega a pasta aberta)
        self.n_fim = 0
        self.srv = None
        # Gravação na hora: fila de (pasta, caminho), gravada aos poucos por uma thread
        self.grav_trava = threading.Lock()
        self.grav_fila = {}  # dict = fila na ordem, sem repetir
        self.grav_agora = []  # as que estão sendo gravadas neste momento
        self.grav_rodando = False
        self.grav_feitas = []  # {"n", "caminho", "gravada"}: a tela busca as novas
        self.grav_n = 0
        self.grav_erro = None  # {"n", "texto"}
        self.cl_job = None  # "⭐ Classificar…" rodando ou o último: {"pasta", "rodando", "feitas", "total", ...}
        self.cl_fila = []  # pedidos de "⭐ Classificar…" esperando: {"pasta", "itens", "niveis", "gravar", "primeiro"}
        self.cl_fim = None  # o último que terminou (a tela avisa o resultado, mesmo com outro já rodando)
        self.cl_trava = threading.Lock()
        if self.config.get("ultima") and os.path.isdir(self.config["ultima"]):
            self.atual = Pasta(self.config["ultima"], self.tax)
        self.copia_trava = threading.Lock()
        if copia.precisa_fazer(copia.ajustes(self.config)):  # cópia de segurança automática: uma por dia
            threading.Thread(target=self._fazer_copia, daemon=True).start()

    # ---------- Cópia de segurança (copia.py) ----------
    def _fazer_copia(self) -> dict:
        if not self.copia_trava.acquire(blocking=False):
            return {"ok": False, "erro": "Já estou fazendo uma cópia. Espere um pouco."}
        try:
            aj = copia.ajustes(self.config)
            r = copia.fazer(aj["pasta"], VERSAO)
            if r["ok"]:
                self.config["copia"] = {**copia.ajustes(self.config), "ultima": r["data"]}
                self._salvar()
            return r
        finally:
            self.copia_trava.release()

    def copia(self, d: dict):
        acao, aj = d.get("acao"), copia.ajustes(self.config)
        if acao == "estado":
            return {"ok": True, **aj}
        if acao == "escolher":
            pasta = catalogo.escolher_pasta_windows("Bem-te-vi: pasta para as cópias de segurança")
            if not pasta:
                return {"ok": False, "cancelado": True}
            self.config["copia"] = {**aj, "pasta": pasta}
            self._salvar()
            return self._fazer_copia()  # a 1ª já sai na hora
        if acao == "auto":
            self.config["copia"] = {**aj, "auto": bool(d.get("auto"))}
            self._salvar()
            return {"ok": True}
        if acao == "fazer":
            return self._fazer_copia()
        if acao == "escolher_arquivo":
            arq = catalogo.escolher_copia_windows()
            if not arq:
                return {"ok": False, "cancelado": True}
            try:
                info = copia.ler_info(arq)
            except Exception:  # noqa: BLE001 — zip estragado, outro arquivo...
                return {"ok": False, "erro": "Este arquivo não é uma cópia de segurança do Bem-te-vi."}
            return {"ok": True, "arquivo": arq, "data": info.get("data"), "raizes": info.get("raizes", []),
                    "versao": info.get("versao")}
        if acao == "restaurar":
            if self.job and self.job.get("rodando") or self.fila:
                return {"ok": False, "erro": "Espere terminar a identificação antes de restaurar."}
            if self.grav_fila or self.grav_agora:
                return {"ok": False, "erro": "Espere terminar a gravação antes de restaurar."}
            with self.copia_trava:
                r = copia.restaurar(d.get("arquivo") or "")
            if r.get("ok"):
                self.config = catalogo.ler_config()
                self.atual = None
            return r
        if acao == "reconectar":
            velho = d.get("velho") or ""
            novo = catalogo.escolher_pasta_windows(f"Bem-te-vi: onde está agora a pasta “{os.path.basename(velho)}”?")
            if not novo:
                return {"ok": False, "cancelado": True}
            r = copia.reconectar(velho, novo)
            self.config = catalogo.ler_config()
            return {**r, "novo": novo}
        return {"ok": False, "erro": "ação desconhecida"}

    def _salvar(self):
        with TRAVA:
            catalogo.salvar_config(self.config)

    def info(self):
        return {"raizes": catalogo.raizes(self.config), "atual": self.atual.pasta if self.atual else None,
                "job": self.estado_job(), "versao": VERSAO, "montagem": atualizar.data_legivel(atualizar.montagem()), "ultimo_local": self.config.get("ultimo_local"), "ultimos_locais": self.config.get("ultimos_locais", []),
                "modulos": modulos(), "extras": modulos_extras(), "ultimos_grupos": self.config.get("ultimos_grupos") or ["aves"],
                "ultimo_texto_renomear": self.config.get("ultimo_texto_renomear", ""),
                "desmembradas": self._desmembradas()}

    def _desmembradas(self):
        if not hasattr(self, "_desm"):
            from taxonomia import alertas_desmembradas
            self._desm = alertas_desmembradas(self.tax)
        return self._desm

    # ---- aba 📝 Informações ----
    def _donos(self, caminhos: list[str]) -> dict:
        """{Pasta: [caminhos]} das fotos da tela (pasta aberta, subpastas juntas ou busca)."""
        a = self.atual
        pastas = [p for _, p in a.itens] if isinstance(a, Visao) else [a] if a else []
        out = {}
        for c in caminhos:
            p = next((x for x in pastas if c in x.por_caminho), None)
            if p is None:
                raise ValueError("foto desconhecida")
            out.setdefault(id(p), (p, []))[1].append(c)
        return out

    def redes(self, d: dict) -> dict:
        """Módulos das redes (WikiAves, iNaturalist, eBird, Bluesky): prepara as fotos pedidas (JPGs e,
        conforme a rede, planilha ou texto) na pasta escolhida e abre a pasta. Nada é enviado: a pessoa
        envia pelo site (o site só abre pelo botão da janela)."""
        import redes

        if d.get("ver_destino"):
            return {"ok": True, "destino": redes.destino()}
        if d.get("escolher_destino"):  # janela do Windows; a pasta fica guardada para as próximas vezes
            pasta = catalogo.escolher_pasta_windows("Bem-te-vi: onde criar as fotos preparadas para as redes")
            if pasta:
                redes.definir_destino(pasta)
            return {"ok": True, "destino": redes.destino()}
        if d.get("abrir_pasta"):  # só pastas preparadas pelo próprio módulo
            alvo = Path(os.path.abspath(d["abrir_pasta"]))
            bases = [Path(b).resolve() for b in (redes.destino(), redes.pasta_base()) if b]
            if not alvo.is_dir() or not any(b == alvo.resolve() or b in alvo.resolve().parents for b in bases):
                return {"ok": False, "erro": "Essa pasta não existe mais."}
            subprocess.Popen(f'explorer "{alvo}"')
            return {"ok": True}
        if d.get("abrir_url"):  # site da rede ou o post do Bluesky com o texto
            u = str(d["abrir_url"])
            if not any(u.startswith(r["url"]) for r in redes.REDES.values()) and not u.startswith("https://bsky.app/intent/compose?"):
                return {"ok": False, "erro": "endereço desconhecido"}
            webbrowser.open(u)
            return {"ok": True}
        rede = d.get("rede") or "wikiaves"
        if rede not in redes.REDES:
            return {"ok": False, "erro": "rede desconhecida"}
        if rede not in redes.ligados():
            return {"ok": False, "erro": f"O módulo {redes.REDES[rede]['nome']} não está instalado (⚙ Configurações → Módulos)."}
        dest = redes.destino()
        if not dest and d.get("abrir", True):
            return {"ok": False, "sem_destino": True}
        caminhos = (d.get("caminhos") or [])[:200]
        fotos = []
        for p, cs in self._donos(caminhos).values():
            for c in cs:
                f = {"aves": p.aves_da_foto(c), "decisao": p.decisoes.get(c), "decisoes_extras": p.extras.get(c, {})}
                esps, vistos = [], set()
                for e in especies_da_foto(f, so_confirmadas=True):
                    if e.get("cientifico") in vistos:
                        continue
                    vistos.add(e.get("cientifico"))
                    esps.append({"nome": e.get("nome") or "", "cientifico": e.get("cientifico") or "",
                                 "grupo": e.get("grupo")})
                r0 = p.por_caminho.get(c, {})
                fotos.append({"caminho": c, "local": p.local_da_foto(c), "especies": esps,
                              "data": r0.get("data"), "gps": r0.get("gps")})
        r = redes.preparar(rede, fotos, dest or None)
        r["destino"] = dest
        if d.get("abrir", True):  # abre a pasta para arrastar as fotos
            subprocess.Popen(f'explorer "{r["pasta"]}"')
        return r

    def info_fotos(self, d: dict) -> dict:
        """Valores de cada campo nas fotos pedidas: o texto, se todas têm o mesmo; None se diferem."""
        from taxonomia import CAMPOS_INFO

        caminhos = (d.get("caminhos") or [])[:500]
        lidos = [p.info_foto(c) for p, cs in self._donos(caminhos).values() for c in cs]
        valores = {}
        for k in CAMPOS_INFO:
            vs = {r["valores"].get(k, "") for r in lidos}
            valores[k] = vs.pop() if len(vs) == 1 else None
        padrao = self.config.get("info_padrao") or {}
        return {"ok": True, "n": len(lidos), "valores": valores, "pendente": any(r["pendente"] for r in lidos),
                "padrao": padrao if padrao.get("ligado", True) else {}}

    def definir_info(self, d: dict) -> dict:
        for p, cs in self._donos(d.get("caminhos") or []).values():
            p.definir_info(cs, d.get("campos") or {})
        a = self.atual
        return {"ok": True, "pendentes_gravar": a._pendentes() if isinstance(a, Visao) else len(a._a_gravar())}

    def previas_editadas(self, d: dict) -> dict:
        """⚙ → Fotos: usar as prévias editadas de outro programa de fotos (escolher o catálogo dele)."""
        op = dict(self.config.get("previas_externas") or {})
        if d.get("escolher"):
            arq = catalogo.escolher_arquivo_windows("Bem-te-vi: escolha o catálogo do outro programa",
                                                    [("Catálogo", "*.lrcat")])
            if not arq:
                return {"ok": False, "cancelado": True}
            erro = previas_externas.valido(arq)
            if erro:
                return {"ok": False, "erro": erro}
            op.update(catalogo=arq, ligado=True)
        if "ligado" in d:
            op["ligado"] = bool(d["ligado"]) and bool(op.get("catalogo"))
        if d.get("escolher") or "ligado" in d:
            self.config["previas_externas"] = op
            with TRAVA:
                catalogo.salvar_config(self.config)
        arq = op.get("catalogo") or ""
        erro = previas_externas.valido(arq) if arq else None
        idx = previas_externas.indice(self.config, esperar=True) if op.get("ligado") and not erro else None
        return {"ok": True, "ligado": bool(op.get("ligado")), "catalogo": arq, "erro": erro,
                "fotos": len(idx["por_caminho"]) if idx else 0}

    def info_padrao(self, d: dict) -> dict:
        """Autor e copyright de Configurações (vão nas fotos que ainda não têm, ao gravar)."""
        from taxonomia import texto_info

        if d.get("salvar"):
            self.config["info_padrao"] = {"autor": texto_info(d.get("autor")), "copyright": texto_info(d.get("copyright")),
                                          "ligado": bool(d.get("ligado", True))}
            with TRAVA:
                catalogo.salvar_config(self.config)
        return {"ok": True, **{"autor": "", "copyright": "", "ligado": True, **(self.config.get("info_padrao") or {})}}

    # ---- gravação na hora ----
    def gravar_auto(self, d: dict):
        """Põe fotos na fila de gravação e volta logo (a tela não espera).
        O que a pessoa acabou de fazer (✓, estrela, local de uma foto) passa na FRENTE; o que é em
        massa e feito sozinho (`fundo`: troca da árvore de tags ao abrir a pasta, local da pasta
        inteira) vai para o fim, sem empurrar para trás o que já estava na fila."""
        with self.grav_trava:
            chaves = [(catalogo.normalizar(os.path.dirname(c)), c) for c in d.get("caminhos") or []]
            if d.get("fundo"):
                for k in chaves:
                    self.grav_fila.setdefault(k, None)
            else:
                resto = {k: None for k in self.grav_fila if k not in set(chaves)}
                self.grav_fila.clear()
                self.grav_fila.update(dict.fromkeys(chaves))
                self.grav_fila.update(resto)
            if self.grav_fila and not self.grav_rodando:
                self.grav_rodando = True
                threading.Thread(target=self._gravador, daemon=True).start()
        return {"ok": True, "fila": self.gravando()}

    def gravando(self, pasta: str | None = None) -> int:
        """Quantas fotos faltam gravar (só as desta pasta, se informada)."""
        with self.grav_trava:
            chaves = list(self.grav_fila) + list(self.grav_agora)
        return len(chaves) if pasta is None else sum(1 for p, _ in chaves if p.lower() == pasta.lower())

    def _pasta_viva(self, pasta: str):
        """A Pasta aberta na tela (decisões mais novas) ou uma lida agora do disco."""
        a = self.atual
        for p in ([p for _, p in a.itens] if isinstance(a, Visao) else [a] if a else []):
            if p.pasta.lower() == pasta.lower():
                return p
        # Lida do disco: guardada enquanto nenhum arquivo de dados da pasta mudar (a aba Pessoas/Animais
        # passava por todas as pastas a cada abertura e relia tudo)
        assin = self._assinatura(pasta)
        cache = self.__dict__.setdefault("_pastas_lidas", {})
        g = cache.get(pasta.lower())
        if assin is not None and g and g[0] == assin:
            return g[1]
        P = Pasta(pasta, self.tax)
        if assin is not None:
            cache[pasta.lower()] = (assin, P)
        return P

    @staticmethod
    def _assinatura(pasta: str):
        try:
            return tuple(sorted((e.name, e.stat().st_mtime_ns, e.stat().st_size) for e in os.scandir(catalogo.pasta_dados(pasta))
                                if e.name.endswith((".json", ".npy"))))
        except OSError:
            return None

    def _pasta_lida_sem_mudar(self, P):
        """Depois do estado() (que pode gravar arquivos da própria pasta), a Pasta guardada continua valendo."""
        g = self.__dict__.get("_pastas_lidas", {}).get(P.pasta.lower())
        if g and g[1] is P:
            self._pastas_lidas[P.pasta.lower()] = (self._assinatura(P.pasta), P)

    def _anotar_erro(self, texto: str):
        self.grav_n += 1
        self.grav_erro = {"n": self.grav_n, "texto": texto}

    def _gravador(self):
        while True:
            with self.grav_trava:
                self.grav_agora = []
                if not self.grav_fila:
                    self.grav_rodando = False
                    return
                pasta = next(iter(self.grav_fila))[0]
                self.grav_agora = [k for k in self.grav_fila if k[0] == pasta][:8]
                for k in self.grav_agora:
                    del self.grav_fila[k]
            try:
                if programa_de_fotos_aberto():
                    with self.grav_trava:
                        self.grav_fila.clear()
                    self._anotar_erro("há um programa de fotos aberto. Feche-o e clique em “não gravadas”, no alto da tela.")
                    continue
                with GRAVANDO:
                    p = self._pasta_viva(pasta)
                    if not p.identificada:
                        continue
                    r = p._gravar({c for _, c in self.grav_agora})
                    viva = self._pasta_viva(pasta)
                    if viva is not p:  # a pasta foi reaberta enquanto gravava
                        viva.gravadas, viva.aves_antes = p.gravadas, p.aves_antes
                    for arq, g in r["feitas"].items():
                        self.grav_n += 1
                        self.grav_feitas.append({"n": self.grav_n, "caminho": os.path.join(p.pasta, arq), "gravada": g})
                    self.grav_feitas = self.grav_feitas[-3000:]
                    if r["erros"]:
                        self._anotar_erro(r["erros"][0])
            except Exception as e:
                self._anotar_erro(str(e))

    def gravacao(self, desde: int):
        a = self.atual
        fila = self.gravando()
        pend = 0 if a is None else a._pendentes() if isinstance(a, Visao) else len(a._a_gravar())
        erro = self.grav_erro
        return {"ok": True, "fila": fila, "n": self.grav_n, "pasta": a.pasta if a else None, "pendentes_gravar": pend,
                "feitas": [x for x in list(self.grav_feitas) if x["n"] > desde],
                "erro": erro["texto"] if erro and erro["n"] > desde else None}

    def parar_gravacao(self):
        """Outro Bem-te-vi vai assumir: termina as que estão sendo gravadas; o resto fica para depois."""
        with self.grav_trava:
            self.grav_fila.clear()
        with GRAVANDO:
            pass

    # ---- ⭐ Classificar (estrelas automáticas, classificar.py) ----
    def _itens_abertos(self) -> list:
        a = self.atual
        if isinstance(a, Visao):
            return [] if a.busca else list(a.itens)
        return [("", a)] if a and a.identificada else []

    def classificar(self, d: dict):
        """acao "contar": quantas fotos da pasta aberta (com as subpastas, se ⧉) há em cada nível de estrelas;
        "iniciar" {niveis, gravar}: classifica em segundo plano; "estado"; "parar"."""
        acao = d.get("acao")
        if acao == "estado":
            return {"ok": True, "job": self.cl_job, "fim": self.cl_fim, "fila": [x["pasta"] for x in self.cl_fila]}
        if acao == "parar":
            if self.cl_job and self.cl_job.get("rodando"):
                self.cl_job["parar"] = True
            return {"ok": True}
        if acao == "tirar":  # tira da fila (o ✕ ao lado do nome)
            with self.cl_trava:
                self.cl_fila = [x for x in self.cl_fila if not _mesmo_caminho(x["pasta"], d.get("pasta") or "")]
            return {"ok": True, "fila": [x["pasta"] for x in self.cl_fila]}
        itens = self._itens_abertos()
        if not itens:
            return {"ok": False, "erro": "Abra uma pasta já identificada."}
        if acao == "contar":
            cont = [0] * 6
            for _, p in itens:
                for n in p.niveis_de_estrelas().values():
                    cont[max(0, min(5, n))] += 1
            return {"ok": True, "niveis": cont}
        if acao != "iniciar":
            return {"ok": False, "erro": "ação desconhecida"}
        niveis = {int(n) for n in d.get("niveis") or [] if 0 <= int(n) <= 5}
        if not niveis:
            return {"ok": False, "erro": "Escolha quais fotos classificar."}
        pedido = {"pasta": self.atual.pasta, "itens": itens, "niveis": niveis,
                  "gravar": bool(d.get("gravar")), "primeiro": bool(d.get("primeiro"))}
        with self.cl_trava:
            rodando = self.cl_job and self.cl_job.get("rodando")
            if rodando and _mesmo_caminho(self.cl_job["pasta"], pedido["pasta"]):
                return {"ok": False, "erro": "Esta pasta já está sendo classificada."}
            if any(_mesmo_caminho(x["pasta"], pedido["pasta"]) for x in self.cl_fila):
                return {"ok": False, "erro": "Esta pasta já está na fila para classificar."}
            if rodando:  # entra na fila: começa sozinha quando a de agora terminar
                self.cl_fila.append(pedido)
                return {"ok": True, "na_fila": True, "job": self.cl_job, "fila": [x["pasta"] for x in self.cl_fila]}
            job = self._iniciar_cl(pedido)
        return {"ok": True, "job": job, "fila": [x["pasta"] for x in self.cl_fila]}

    def _iniciar_cl(self, pedido: dict) -> dict:
        job = {"n": (self.cl_job or {}).get("n", 0) + 1, "pasta": pedido["pasta"], "rodando": True,
               "feitas": 0, "total": 0, "mudaram": 0, "classificadas": 0, "erro": None, "parar": False,
               "estrelas": {}, "pendentes_gravar": None}
        self.cl_job = job
        threading.Thread(target=self._classificar,
                         args=(job, pedido["itens"], pedido["niveis"], pedido["gravar"], pedido["primeiro"]),
                         daemon=True).start()
        return job

    def _classificar(self, job: dict, itens: list, niveis: set, gravar: bool, primeiro: bool):
        """`primeiro`: o 1º registro da espécie no acervo também é protegido (⚙; bom só com o acervo todo no programa)."""
        import classificar as cl

        try:
            cont = [p.niveis_de_estrelas() for _, p in itens]
            job["total"] = sum(1 for c in cont for n in c.values() if n in niveis)
            acervo = cl.especies_no_acervo({p.pasta.lower() for _, p in itens}, self.tax) if primeiro else None
            todas = []
            for rel, p in itens:
                if job["parar"]:
                    break
                mudaram, novas = p.classificar(niveis, acervo, parar=lambda: job["parar"],
                                               avancar=lambda: job.__setitem__("feitas", job["feitas"] + 1))
                job["classificadas"] += len(novas)
                job["mudaram"] += len(mudaram)
                job["estrelas"].update({Visao._nome(rel, p.por_caminho[c]["arquivo"]): a["n"] for c, a in novas.items()})
                viva = self._pasta_viva(p.pasta)
                if viva is not p:  # a pasta foi reaberta enquanto classificava: fica com as estrelas novas
                    viva.estrelas = ler_json(viva.arq_est, {})
                todas += mudaram
            if gravar and todas:
                self.gravar_auto({"caminhos": todas, "fundo": True})
            job["pendentes_gravar"] = sum(len(p._a_gravar()) for _, p in itens)
        except Exception as e:  # noqa: BLE001
            job["erro"] = str(e)
        finally:
            with self.cl_trava:
                job["rodando"] = False
                self.cl_fim = job
                if self.cl_fila:  # "Parar" para só a de agora; a próxima da fila começa
                    self._iniciar_cl(self.cl_fila.pop(0))

    def definir_local(self, d: dict):
        """Local da pasta aberta; as subpastas sem local próprio herdam. "previa": só conta o que muda
        nelas. "herdaram": as fotos das subpastas que têm tag a gravar."""
        from localidade import resolver_local

        a = self.atual
        if not a or (isinstance(a, Visao) and a.busca):
            return {"ok": False, "erro": "Abra uma pasta antes."}
        texto = (d.get("texto") or "").strip()
        local = resolver_local(texto) if texto else None
        if texto and not local:
            return {"ok": False, "erro": "Não reconheci o local. Ex.: Leandro Ferreira, Leandro Ferreira MG, MG."}
        local = dict(local, marcado=True, herdado_de=a.pasta) if local else catalogo.local_herdado(a.pasta)[0]
        if d.get("previa"):
            caminhos, pastas, proprias = self._herdeiras(a.pasta, local, not texto)
            return {"ok": True, "fotos": len(caminhos), "pastas": pastas, "proprias": proprias}
        self.lembrar_local(texto)
        r = a.definir_local(d)
        if r.get("ok"):
            r["herdaram"] = self._herdeiras(a.pasta, local, not texto)[0]
        return r

    def _herdeiras(self, base: str, local: dict | None, tirando: bool):
        """(fotos a gravar nas subpastas que herdam o local de `base`, quantas subpastas são essas,
        quantas ficam de fora por terem local próprio)."""
        caminhos, pastas, proprias = [], 0, 0
        for d, subs, _ in os.walk(base):
            subs[:] = sorted(s for s in subs if not s.startswith(".") and s.lower() not in catalogo.NAO_JUNTAR)
            if d == base:
                continue
            area = catalogo.pasta_dados(d)
            identificada = (area / "resultados.json").exists()
            if not identificada and not (area / "local_manual.json").exists():
                continue
            p = Pasta(d, self.tax)
            if p.local_manual and not p.local_manual.get("herdado_de"):
                proprias += 1
                subs[:] = []  # as de baixo herdam desta
            elif p.local_proprio():  # local escolhido só na identificação
                proprias += 1
            elif identificada:
                p.local_manual, p.local_tirado = local, tirando and not local
                novas = p.por_gravar_do_local(tirando)
                caminhos += novas
                pastas += bool(novas)
        return caminhos, pastas, proprias

    def lembrar_local(self, texto: str, so_recentes: bool = False):
        """O último local escolhido vem preenchido na próxima pasta; os 5 últimos aparecem como atalhos
        no seletor de local (como as espécies recentes). `so_recentes`: local de uma foto só (não muda
        o que vem preenchido)."""
        texto = (texto or "").strip()
        if not texto:
            return
        rec = [texto] + [x for x in self.config.get("ultimos_locais", []) if x.lower() != texto.lower()]
        mudou = rec[:5] != self.config.get("ultimos_locais")
        self.config["ultimos_locais"] = rec[:5]
        if not so_recentes and texto != self.config.get("ultimo_local"):
            self.config["ultimo_local"] = texto
            mudou = True
        if mudou:
            self._salvar()

    def raiz(self, d: dict):
        acao = d.get("acao")
        if acao == "adicionar":
            caminho = d.get("caminho") or catalogo.escolher_pasta_windows()
            if not caminho:
                return {"ok": False, "cancelado": True}
            caminho = catalogo.normalizar(caminho)
            if not os.path.isdir(caminho):
                return {"ok": False, "erro": f"Pasta não encontrada: {caminho}"}
            if caminho.lower() not in (r.lower() for r in self.config["raizes"]):
                self.config["raizes"].append(caminho)
                self._salvar()
            return {"ok": True, "caminho": caminho, **self.info()}
        if acao == "remover":
            alvo = (d.get("caminho") or "").lower()
            self.config["raizes"] = [r for r in self.config["raizes"] if r.lower() != alvo]
            self._salvar()
            return {"ok": True, **self.info()}
        raise ValueError("ação inválida")

    def abrir(self, d: dict):
        if not (d.get("caminho") or "").strip():  # sem caminho, normalizar("") daria a pasta do programa
            return {"ok": False, "erro": "Nenhuma pasta indicada."}
        caminho = catalogo.normalizar(d.get("caminho"))
        if not os.path.isdir(caminho):
            return {"ok": False, "erro": catalogo.erro_pasta(caminho), "desconectado": catalogo.disco_desconectado(caminho)}
        self.atual = self._carregar(caminho, bool(d.get("subpastas")))
        self.config["ultima"] = caminho
        self._salvar()
        r = {"ok": True, "subpastas": isinstance(self.atual, Visao)}
        try:  # cópias exportadas cuja original já tem cadastro: a tela chama /api/herdar_copias
            r["copias"] = sum(abs(n) for _, n in self._copias_por_herdar())
        except Exception as e:
            print(f"Cópias exportadas: {type(e).__name__}: {e}")
        if isinstance(self.atual, Pasta) and not self.atual.identificada:
            try:  # renomeada/movida fora do programa: a tela pergunta se leva os dados da antiga
                r["renomeada"] = catalogo.achar_renomeada(caminho)
            except Exception:
                pass
        return r

    def _copias_por_herdar(self) -> list[tuple[str, int]]:
        """Pastas abertas na tela com cópias que podem receber (ou atualizar) o cadastro das originais."""
        import copias

        a = self.atual
        if isinstance(a, Visao):
            pastas = [p.pasta for _, p in a.itens]
            pastas += [a.pasta if n == "(esta pasta)" else os.path.join(a.pasta, n) for n in a.nao_identificadas]
        else:
            pastas = [a.pasta] if a else []
        with TRAVA:
            ocupadas = {p["pasta"].lower() for p in [self.job if self.job and self.job["rodando"] else None, *self.fila] if p}
        return [(p, n) for p in pastas if p.lower() not in ocupadas
                and catalogo.PASTA_DESCARTADAS.lower() not in (x.lower() for x in Path(p).parts) and (n := copias.precisa(p))]

    def herdar_copias(self, d: dict):
        """Traz para as cópias da pasta aberta o cadastro das originais (copias.py)."""
        import copias

        if d.get("ver"):  # a tela abriu já numa pasta: há o que trazer?
            return {"ok": True, "copias": sum(abs(n) for _, n in self._copias_por_herdar())}
        t = {"novas": 0, "mudou": 0, "sem_lugar": 0}
        with self.TRAVA_COPIAS:
            for p, _ in self._copias_por_herdar():
                r = copias.herdar(p, self._pasta_viva)
                for k in t:
                    t[k] += r[k]
        return {"ok": True, **t}

    TRAVA_COPIAS = threading.Lock()

    def _carregar(self, caminho: str, subpastas: bool):
        """Pasta sozinha, ou com as subpastas juntas ("Incluir subpastas", se ela tiver subpastas)."""
        return Visao(caminho, self.tax) if subpastas and tem_subpastas(caminho) else Pasta(caminho, self.tax)

    def separar_midias(self, d: dict):
        """Separar áudio e vídeo de qualquer pasta (botão direito no menu) ou da aberta."""
        caminho = catalogo.normalizar(d.get("caminho") or (self.atual.pasta if self.atual else ""))
        if not os.path.isdir(caminho):
            return {"ok": False, "erro": "Pasta não encontrada."}
        aberta = self.atual and self.atual.pasta.lower() == caminho.lower()
        r = (self.atual if aberta else Pasta(caminho, self.tax)).separar_midias(d)
        return r

    def buscar(self, d: dict):
        """Busca/filtro. escopo "pasta": devolve os caminhos das fotos da pasta aberta que batem
        (a tela filtra). escopo "catalogo": procura em todas as pastas identificadas e abre o
        resultado como uma pasta virtual."""
        c = criterios(d)
        if d.get("escopo") == "catalogo":
            vistos, pastas = set(), []
            for arq in sorted((catalogo.PASTA_CATALOGO / "pastas").glob("*/resultados.json")):
                p = catalogo.pasta_do_resultado(arq)
                if p and catalogo.PASTA_DESCARTADAS.lower() in (x.lower() for x in Path(p).parts):
                    continue
                if p and os.path.isdir(p) and p.lower() not in vistos:
                    vistos.add(p.lower())
                    pastas.append((p, Pasta(p, self.tax)))
        else:
            a = self.atual
            if not a or not a.identificada:
                return {"ok": False, "erro": "Abra uma pasta já identificada (ou busque no catálogo todo)."}
            pastas = [(rel, p) for rel, p in a.itens] if isinstance(a, Visao) else [("", a)]
        achadas = []
        for rel, p in pastas:
            if p.identificada:
                est = p.estado()
                prim = primeiras_opcoes(est) if c.get("taxons") else {}
                achadas += [(rel, p, f["caminho"]) for f in est["fotos"] if casa_busca(f, c, prim.get(f["caminho"]))]
        if d.get("escopo") != "catalogo":
            return {"ok": True, "total": len(achadas), "caminhos": [x for _, _, x in achadas]}
        if not achadas:
            return {"ok": True, "total": 0}
        usadas = {id(p) for _, p, _ in achadas}
        self.atual = Visao("🔎 Busca no catálogo", self.tax, [(p.pasta, p) for _, p in pastas if id(p) in usadas],
                           {x for _, _, x in achadas})
        return {"ok": True, "total": len(achadas), "pastas": len(usadas)}

    # ---- Aba Aves: revisão das aves do catálogo todo (revisao.py) ----
    def revisao(self, d: dict):
        import revisao as R

        t0, itens = time.time(), []
        for p in R.pastas_identificadas():
            P = self._pasta_viva(p)  # a aberta na tela é a mesma (decisões mais novas)
            if P.identificada:
                itens += R.itens_da_pasta(P, P.estado())
                self._pasta_lida_sem_mudar(P)
        aba = d.get("aba") or "animais"  # aba da esquerda: Animais, Plantas ou Fungos
        itens = [it for it in itens if ("animais" if it.get("naoid") else it["aba"]) == aba]
        if aba == "pessoas":  # rostos sem nome: sugestões de agora + grupos de rostos parecidos
            import rostos

            rostos.preparar_revisao(itens)
        return {"ok": True, "itens": itens, **R.resumo(itens), "segundos": round(time.time() - t0, 2)}

    # ---- Pessoas: família (pai, mãe, cônjuge) e grupos livres; só no programa (não vão para o .xmp) ----
    def _arq_pessoas(self) -> Path:
        return catalogo.PASTA_CATALOGO / "pessoas.json"

    def pessoas(self, d: dict | None = None):
        """{"eu": nome, "pessoas": {nome: {pai, mae, conjuge, grupos}}, "grupos": [nomes dos grupos livres]}"""
        p = ler_json(self._arq_pessoas(), {})
        return {"ok": True, "eu": p.get("eu") or "", "pessoas": p.get("pessoas") or {}, "grupos": p.get("grupos") or [],
                "pets": p.get("pets") or {}}  # quem salva pessoas.json a partir daqui não pode perder os pets

    def pessoa_salvar(self, d: dict):
        """Ficha de uma pessoa: {"nome", "pai", "mae", "conjuge", "grupos": [...], "eu": bool}."""
        limpa = lambda s: " ".join(str(s or "").split())
        nome = limpa(d.get("nome"))
        if not nome:
            return {"ok": False, "erro": "Falta o nome."}
        p = self.pessoas()
        ficha = {k: limpa(d.get(k)) for k in ("pai", "mae", "conjuge")}
        # criado também por (padrasto, madrasta, pais de criação): nomes separados por vírgula
        criacao = [limpa(x) for x in str(d.get("criacao") or "").split(",") if limpa(x)]
        if nome.casefold() in {v.casefold() for v in [*ficha.values(), *criacao] if v}:
            return {"ok": False, "erro": "A pessoa não pode ser pai, mãe ou cônjuge dela mesma."}
        grupos = list(dict.fromkeys(limpa(g) for g in d.get("grupos") or [] if limpa(g)))
        ficha["grupos"] = grupos
        ficha["criacao"] = ", ".join(dict.fromkeys(criacao))
        k_antiga = next((n for n in p["pessoas"] if n.casefold() == nome.casefold()), None)
        antiga = p["pessoas"].get(k_antiga) or {}
        ficha["foto"] = antiga.get("foto")
        ficha = {k: v for k, v in ficha.items() if v}
        # no mesmo lugar da lista (a ordem decide quem a árvore mostra primeiro); outra maiúscula = a mesma pessoa
        p["pessoas"] = {(nome if n == k_antiga else n): (ficha if n == k_antiga else f) for n, f in p["pessoas"].items()}
        if not k_antiga:
            p["pessoas"][nome] = ficha
        if not ficha:
            p["pessoas"].pop(nome, None)
        conj = ficha.get("conjuge")
        for outro, f in p["pessoas"].items():  # cônjuge tirado ou trocado: sai também do outro lado
            if outro.casefold() != (conj or "").casefold() and (f.get("conjuge") or "").casefold() == nome.casefold():
                f.pop("conjuge", None)
        if conj:  # cônjuge vale para os dois lados
            conj = next((n for n in p["pessoas"] if n.casefold() == conj.casefold() and n != nome), conj)
            ficha["conjuge"] = conj
            o = p["pessoas"].setdefault(conj, {})
            if o.get("conjuge") and o["conjuge"].casefold() != nome.casefold():
                old = p["pessoas"].get(o["conjuge"], {})
                if (old.get("conjuge") or "").casefold() == conj.casefold():
                    old.pop("conjuge", None)
            o["conjuge"] = nome
        if "eu" in d:  # a tela não pergunta mais "sou eu" (15/12); fica o que estava
            if d.get("eu"):
                p["eu"] = nome
            elif (p.get("eu") or "").casefold() == nome.casefold():
                p["eu"] = ""
        p["grupos"] = list(dict.fromkeys([*p["grupos"], *grupos]))
        with TRAVA:
            salvar_json(self._arq_pessoas(), {k: v for k, v in p.items() if k != "ok"})
        return self.pessoas()

    def pessoa_foto(self, d: dict):
        """Rosto escolhido para mostrar a pessoa (árvore, cartões): {"nome", "caminho", "ave"}."""
        nome = " ".join(str(d.get("nome") or "").split())
        if not nome or not d.get("caminho"):
            return {"ok": False, "erro": "Falta a pessoa ou a foto."}
        p = self.pessoas()
        k = next((n for n in p["pessoas"] if n.casefold() == nome.casefold()), nome)
        p["pessoas"].setdefault(k, {})["foto"] = {"caminho": str(d["caminho"]), "ave": str(d.get("ave") or "1")}
        with TRAVA:
            salvar_json(self._arq_pessoas(), {k: v for k, v in p.items() if k != "ok"})
        return self.pessoas()

    def pets(self, d: dict | None = None):
        """Bichos de estimação: {nome: {"tutores", "n" fotos, "especie", "recorte" (área/arquivo) mais recente}}."""
        import revisao as R

        cad = ler_json(self._arq_pessoas(), {}).get("pets") or {}
        novo = lambda f={}: {"tutores": f.get("tutores", ""), "n": 0, "especie": "", "recorte": None, "data": ""}
        out = {n: novo(f) for n, f in cad.items()}
        for p in R.pastas_identificadas():
            P = self._pasta_viva(p)
            if not P.identificada:
                continue
            for f in P.resultados.get("fotos", []):
                c, aves = f["caminho"], f.get("aves") or []
                for i, a in enumerate(aves):
                    x = P.decisoes.get(c) if i == 0 else (P.extras.get(c) or {}).get(a.get("id"))
                    if not (x and x.get("status") == "confirmada" and x.get("pet")):
                        continue
                    k = next((n for n in out if n.casefold() == x["pet"].casefold()), x["pet"])
                    e = out.setdefault(k, novo())
                    e["n"] += 1
                    e["especie"] = e["especie"] or x.get("nome") or x.get("cientifico")
                    if a.get("recorte") and (f.get("data") or "") >= e["data"]:
                        e.update(recorte=f"{P.saida.name}/{a['recorte']}", data=f.get("data") or "")
        return {"ok": True, "pets": out}

    def pet_nome(self, d: dict):
        """Dar (ou tirar) o nome de um bicho de estimação numa marcação da foto aberta."""
        P, arq = self.atual, d.get("arquivo")
        if not P:
            return {"ok": False, "erro": "Abra a pasta da foto."}
        if isinstance(P, Visao):
            (P, _rel, nomes), = P._dividir([arq]).values()
            arq = nomes[0]
        try:
            c = P.dar_nome_pet(arq, str(d.get("ave") or "1"), d.get("nome") or "")
            Catalogo._PET_VETS = None  # as marcações com nome de pet mudaram
        except ValueError as e:
            return {"ok": False, "erro": str(e)}
        nome = " ".join((d.get("nome") or "").split())
        if nome:
            todos = ler_json(self._arq_pessoas(), {})
            pets = todos.setdefault("pets", {})
            if not any(n.casefold() == nome.casefold() for n in pets):
                pets[nome] = {}
                with TRAVA:
                    salvar_json(self._arq_pessoas(), todos)
        self.gravar_auto({"caminhos": [c]})
        return {"ok": True, "caminho": c}

    # ---- Nome do pet pela imagem: a marcação é comparada com as marcações que já têm nome de pet ----
    _PET_VETS: list | None = None  # [(nome do pet, vetor normalizado)], refeita quando um nome de pet muda
    _PET_ASSIN: list | None = None  # datas dos arquivos de decisões quando _PET_VETS foi montada

    @staticmethod
    def _vetor_marca(P, i: int, idm: str, lidos: dict | None = None):
        """Vetor (BioCLIP) da marcação `idm` da foto i da pasta P: a 1ª em vetores.npy, as outras em vetores_extras.json.
        `lidos`: guarda os arquivos já abertos desta pasta (várias marcações da mesma pasta)."""
        import numpy as np

        f = P.resultados["fotos"][i]
        aves = f.get("aves") or []
        lidos = {} if lidos is None else lidos
        try:
            if not aves or str(aves[0].get("id") or "1") == idm:
                if "V" not in lidos:
                    lidos["V"] = np.load(P.saida / "vetores.npy", mmap_mode="r")
                V = lidos["V"]
                v = np.asarray(V[i], dtype="float32") if i < len(V) else None
            else:
                if "vx" not in lidos:
                    lidos["vx"] = ler_json(P.saida / "vetores_extras.json", {})
                v = (lidos["vx"].get(f["caminho"]) or {}).get(idm)
                v = np.asarray(v, dtype="float32") if v else None
        except Exception:
            return None
        n = float(np.linalg.norm(v)) if v is not None else 0
        return v / n if n > 0 else None

    def rostos_sugestoes(self, d: dict):
        """Rostos sem nome destas fotos: as sugestões de agora, as mesmas da aba Pessoas (rostos já confirmados
        + nome dado a outro rosto do mesmo grupo "Pessoa N"). {caminho em minúsculas: {id da marcação: [...]}}"""
        quer = {str(c).lower() for c in d.get("caminhos") or []}
        out: dict = {}
        if quer:
            for it in self.revisao({"aba": "pessoas"}).get("itens") or []:
                c = it["caminho"].lower()
                if c in quer and it["situacao"] == "pendente":
                    out.setdefault(c, {})[str(it["ave"])] = [x for x in it.get("sugestoes") or [] if x]
        return {"ok": True, "sugestoes": out}

    def pet_sugerir(self, d: dict):
        """Bichos de estimação parecidos com esta marcação: [{nome, sim}] (sim de 0 a 1, os mais parecidos antes)."""
        import numpy as np
        import revisao as R

        cad = ler_json(self._arq_pessoas(), {}).get("pets") or {}
        P, arq, idm = self.atual, d.get("arquivo"), str(d.get("ave") or "1")
        if not cad or not P:
            return {"ok": True, "pets": []}
        if isinstance(P, Visao):
            (P, _rel, nomes), = P._dividir([arq]).values()
            arq = nomes[0]
        fotos = P.resultados.get("fotos", [])
        i = next((j for j, f in enumerate(fotos) if Path(f["caminho"]).name == arq or f["caminho"] == arq), None)
        v = self._vetor_marca(P, i, idm) if i is not None else None
        if v is None:
            return {"ok": True, "pets": []}
        # refeita quando alguma decisão do catálogo muda (nome de pet tirado, decisão desfeita...)
        pastas = R.pastas_identificadas()
        assin = []
        for p in pastas:
            for nome_arq in ("confirmacoes.json", "aves_extras.json"):
                try:
                    st = (catalogo.pasta_dados(p) / nome_arq).stat()
                    assin.append((p, nome_arq, st.st_mtime_ns, st.st_size))
                except OSError:
                    pass
        if Catalogo._PET_VETS is None or Catalogo._PET_ASSIN != assin:
            Catalogo._PET_ASSIN = assin
            vets = []
            for p in pastas:
                Q = self._pasta_viva(p)
                if not Q.identificada:
                    continue
                lidos = {}
                for j, f in enumerate(Q.resultados.get("fotos", [])):
                    c = f["caminho"]
                    for k, a in enumerate(f.get("aves") or []):
                        x = Q.decisoes.get(c) if k == 0 else (Q.extras.get(c) or {}).get(a.get("id"))
                        if x and x.get("status") == "confirmada" and x.get("pet"):
                            w = self._vetor_marca(Q, j, str(a.get("id") or "1"), lidos)
                            if w is not None and w.shape == v.shape:
                                vets.append((x["pet"], w))
            Catalogo._PET_VETS = vets
        melhor: dict = {}
        c_atual = fotos[i]["caminho"]
        for nome, w in Catalogo._PET_VETS:
            sim = float(np.dot(v, w))
            k = nome.casefold()
            if sim > melhor.get(k, ("", -1))[1]:
                melhor[k] = (nome, sim)
        out = sorted(({"nome": n, "sim": round(s_, 3)} for n, s_ in melhor.values() if s_ >= 0.75), key=lambda x: -x["sim"])
        return {"ok": True, "pets": out[:3], "caminho": c_atual}

    def pet_salvar(self, d: dict):
        """Ficha do pet: {"velho", "nome", "tutores" (nomes por vírgula)}; trocar o nome troca em todas as fotos."""
        Catalogo._PET_VETS = None
        limpa = lambda s: " ".join(str(s or "").split())
        velho, nome = limpa(d.get("velho")), limpa(d.get("nome")) or limpa(d.get("velho"))
        if not nome:
            return {"ok": False, "erro": "Falta o nome."}
        todos = ler_json(self._arq_pessoas(), {})
        pets = todos.setdefault("pets", {})
        ficha = next((pets.pop(n) for n in list(pets) if n.casefold() == (velho or nome).casefold()), {})
        ficha["tutores"] = ", ".join(dict.fromkeys(limpa(x) for x in str(d.get("tutores") or "").split(",") if limpa(x)))
        pets[nome] = {k: v for k, v in ficha.items() if v}
        with TRAVA:
            salvar_json(self._arq_pessoas(), todos)
        if velho and velho != nome:
            import revisao as R

            caminhos = []
            for P in map(self._pasta_viva, R.pastas_identificadas()):
                if P.identificada:
                    caminhos += P.renomear_pet(velho, nome)
            if caminhos:
                self.gravar_auto({"caminhos": caminhos, "fundo": True})
        return {"ok": True}

    def grupo_excluir(self, d: dict):
        """Tira um grupo livre (amigos, trabalho...) do programa; as pessoas e as fotos ficam (grupo não vai para o .xmp)."""
        g = " ".join(str(d.get("grupo") or "").split())
        p = self.pessoas()
        if g not in p["grupos"]:
            return {"ok": False, "erro": "Grupo não encontrado."}
        p["grupos"] = [x for x in p["grupos"] if x != g]
        for f in p["pessoas"].values():
            if g in (f.get("grupos") or []):
                f["grupos"] = [x for x in f["grupos"] if x != g]
                if not f["grupos"]:
                    f.pop("grupos")
        p["pessoas"] = {n: f for n, f in p["pessoas"].items() if f}
        with TRAVA:
            salvar_json(self._arq_pessoas(), {k: v for k, v in p.items() if k != "ok"})
        return self.pessoas()

    def _renomear_na_familia(self, velho: str, novo: str):
        p = self.pessoas()
        k = velho.casefold()
        mesmo = lambda s: (s or "").casefold() == k
        mudou = False
        for nome in list(p["pessoas"]):
            if mesmo(nome):
                antiga = p["pessoas"].pop(nome)
                atual = p["pessoas"].get(novo, {})
                junto = {**antiga, **atual}  # juntar: vale o que a outra já tinha
                junto["grupos"] = list(dict.fromkeys((atual.get("grupos") or []) + (antiga.get("grupos") or [])))
                p["pessoas"][novo] = {a: b for a, b in junto.items() if b}
                mudou = True
        for f in p["pessoas"].values():
            for c in ("pai", "mae", "conjuge"):
                if mesmo(f.get(c)):
                    f[c] = novo; mudou = True
            if f.get("criacao"):
                nomes = [novo if mesmo(x.strip()) else x.strip() for x in f["criacao"].split(",")]
                if ", ".join(nomes) != f["criacao"]:
                    f["criacao"] = ", ".join(dict.fromkeys(nomes)); mudou = True
        if mesmo(p["eu"]):
            p["eu"] = novo; mudou = True
        if mudou:
            with TRAVA:
                salvar_json(self._arq_pessoas(), {k2: v for k2, v in p.items() if k2 != "ok"})

    def renomear_pessoa(self, d: dict):
        """Nome de uma pessoa escrito errado: troca em todas as fotos do catálogo (aba Pessoas, botão direito)."""
        import revisao as R

        velho = " ".join((d.get("velho") or "").split())
        novo = " ".join((d.get("novo") or "").split())
        if not velho or not novo:
            return {"ok": False, "erro": "Digite o nome novo."}
        if self.job and self.job["rodando"]:
            return {"ok": False, "erro": "Espere a identificação terminar."}
        pastas = [P for P in map(self._pasta_viva, R.pastas_identificadas()) if P.identificada]
        if novo.casefold() != velho.casefold() and not d.get("juntar"):
            # já existe outra pessoa com esse nome: a tela avisa antes de juntar
            n = sum(len(P.fotos_da_pessoa(novo)) for P in pastas)
            if n:
                return {"ok": False, "existe": True, "n_outra": n}
        caminhos = []
        for P in pastas:
            caminhos += P.renomear_pessoa(velho, novo)
        self._renomear_na_familia(velho, novo)
        if caminhos:  # o nome novo vai para o .xmp (tag e região do rosto)
            self.gravar_auto({"caminhos": caminhos, "fundo": True})
        return {"ok": True, "n": len(caminhos), "caminhos": caminhos}

    def apagar_confirmacoes(self, d: dict):
        """Apaga as decisões de UMA pasta (não das subpastas), antes de refazer a identificação."""
        pasta = catalogo.normalizar(d.get("caminho") or "")
        if self.job and self.job["rodando"] and self.job["pasta"].lower() == pasta.lower():
            return {"ok": False, "erro": "Esta pasta está sendo identificada. Espere terminar."}
        P = self._pasta_viva(pasta)
        if not P.identificada:
            return {"ok": True, "n": 0, "caminhos": []}
        cams = P.apagar_decisoes()
        return {"ok": True, "n": len(cams), "caminhos": cams}

    def revisao_decidir(self, d: dict):
        """Decide várias aves de uma vez, de pastas diferentes:
        {"itens": [{"pasta", "arquivo", "caminho", "ave", "principal"}], "status", + espécie se "confirmada"}.
        Usa a mesma decisão da tela normal (Pasta.decidir); a gravação na hora a tela pede depois."""
        status = d.get("status")
        if status not in ("confirmada", "rejeitada", "ignorada", "limpar", "apagar"):
            return {"ok": False, "erro": "ação desconhecida"}
        esp = {k: d.get(k) for k in ("cientifico", "nome", "nome_en", "ordem", "familia", "grupo",
                                     "reino", "classe", "genero", "nivel", "filo") if d.get(k)}
        if status == "confirmada" and not esp.get("cientifico"):
            return {"ok": False, "erro": "Escolha a espécie."}
        por_pasta = {}
        for it in d.get("itens") or []:
            por_pasta.setdefault(catalogo.normalizar(it.get("pasta") or ""), []).append(it)
        feitas, caminhos = [], []
        for pasta, its in por_pasta.items():
            if self.job and self.job["rodando"] and self.job["pasta"].lower() == pasta.lower():
                return {"ok": False, "erro": f"A pasta “{os.path.basename(pasta)}” está sendo identificada. Espere terminar."}
            P = self._pasta_viva(pasta)
            for it in [x for x in its if x.get("coisa")] if status in ("apagar", "ignorada") else []:
                P.decidir_coisa({"arquivo": it["arquivo"], "id": it["ave"], "status": "rejeitada"})
            if status in ("apagar", "ignorada"):  # Ignorar = apagar a marcação: o quadrado some, dá para trazer de volta
                for it in [x for x in its if not x.get("coisa")]:
                    P.ave_manual({"arquivo": it["arquivo"], "apagar": it["ave"]})
                feitas += [{"caminho": it["caminho"], "ave": it["ave"]} for it in its]
                caminhos += [it["caminho"] for it in its]
                continue
            for it in [x for x in its if x.get("coisa")]:  # objeto ou cena: confirmar com o nome / rejeitar
                st = {"confirmada": "confirmada", "limpar": "limpar"}.get(status, "rejeitada")
                P.decidir_coisa({"arquivo": it["arquivo"], "id": it["ave"], "status": st,
                                 **({"nome": esp.get("nome"), "cientifico": esp.get("cientifico"), "classe": esp.get("classe"),
                                     "reino": esp.get("reino"), "grupo": esp.get("grupo")} if st == "confirmada" else {})})
            feitas += [{"caminho": it["caminho"], "ave": it["ave"]} for it in its if it.get("coisa")]
            caminhos += [it["caminho"] for it in its if it.get("coisa")]
            its = [x for x in its if not x.get("coisa")]
            principais = [it["arquivo"] for it in its if it.get("principal")]
            if principais:
                P.decidir({"arquivos": principais, "status": status, **esp})
            for it in its:
                if not it.get("principal"):
                    P.decidir({"arquivo": it["arquivo"], "ave": it["ave"], "status": status, **esp})
            feitas += [{"caminho": it["caminho"], "ave": it["ave"]} for it in its]
            caminhos += [it["caminho"] for it in its]
        return {"ok": True, "feitas": feitas, "caminhos": list(dict.fromkeys(caminhos))}

    def renomear(self, d: dict):
        """Renomear as fotos de uma pasta: data_hora + texto + marca. Sem "executar": só a prévia."""
        import renomear

        caminho = catalogo.normalizar(d.get("caminho") or "")
        if not os.path.isdir(caminho):
            return {"ok": False, "erro": "Pasta não encontrada."}
        if self.job and self.job["rodando"] and self.job["pasta"].lower() == caminho.lower():
            return {"ok": False, "erro": "Esta pasta está sendo identificada. Espere terminar."}
        texto = (d.get("texto") or "").strip()
        aves = None
        if d.get("modo") == "ave":  # o nome popular da ave de cada foto, no lugar do texto
            aves = {f["arquivo"]: nome_popular_da_foto(f) for f in Pasta(caminho, self.tax).estado()["fotos"]}
        if not d.get("executar"):
            return {"ok": True, **renomear.planejar(caminho, texto, aves)}
        if programa_de_fotos_aberto():
            return {"ok": False, "erro": "Feche os programas de fotos que usam esta pasta (catalogadores, editores) antes de renomear."}
        if self.gravando(caminho):
            return {"ok": False, "erro": "Ainda estou gravando as tags desta pasta. Espere terminar."}
        with GRAVANDO:
            r = renomear.executar(caminho, texto, aves)
        if aves is None:
            self.config["ultimo_texto_renomear"] = texto
            self._salvar()
        a = self.atual  # a pasta aberta (ou uma das subpastas na visão junta) recarrega com os nomes novos
        if a and (a.pasta.lower() == caminho.lower() or isinstance(a, Visao)):
            self.atual = a.recarregar() if isinstance(a, Visao) else Pasta(a.pasta, self.tax)
        return r

    def descartadas_info(self, d: dict):
        """Pasta "Descartadas" aberta: as fotos que estão nela, o tamanho com os .xmp e se cabem na Lixeira do
        Windows (o que passa do limite dela seria apagado de vez)."""
        import descartar
        from taxonomia import espaco_lixeira, tem_lixeira

        a, pasta = self.atual, Path(catalogo.normalizar(d.get("caminho") or ""))
        if not a or isinstance(a, Visao) and a.itens or os.path.normcase(a.pasta) != os.path.normcase(str(pasta)):
            return {"ok": False, "erro": "Abra a pasta de novo (F5)."}
        fotos = [pasta / n for n in catalogo.fotos_da_pasta(str(pasta))]
        if not fotos or not descartar.na_descartadas(fotos[0]):
            return {"ok": False, "erro": "Não há fotos descartadas nesta pasta."}
        if programa_de_fotos_aberto():
            return {"ok": False, "erro": "Feche os programas de fotos que usam esta pasta (catalogadores, editores) antes de enviar."}
        if not tem_lixeira(pasta):
            return {"ok": False, "erro": "Este disco não tem Lixeira: as fotos seriam apagadas de vez, então não enviei."}
        tam = sum(x.stat().st_size for f in fotos for x in {f, *descartar.acompanham(f)})
        livre = espaco_lixeira(pasta)
        if livre is not None and tam > livre:
            gb = lambda b: f"{b / 1e9:.1f} GB".replace(".", ",")
            return {"ok": False, "erro": f"As fotos têm {gb(tam)} e na Lixeira do Windows cabem mais {gb(max(livre, 0))}. "
                                         "O que passa disso o Windows apaga de vez, então não enviei. Esvazie a Lixeira e tente de novo."}
        return {"ok": True, "caminhos": [str(f) for f in fotos], "bytes": tam}

    def _deletar_pasta_ver(self, d: dict) -> tuple[str, dict]:
        """Pode mandar esta pasta para a Lixeira? (caminho, resumo) ou ValueError com o motivo."""
        import descartar
        from taxonomia import espaco_lixeira, tem_lixeira

        c = catalogo.normalizar(d.get("caminho") or "")
        if not d.get("caminho") or not os.path.isdir(c):
            raise ValueError("Pasta não encontrada. Aperte F5 para atualizar.")
        abaixo = lambda x, cima: x.lower().startswith(cima.lower().rstrip("\\/") + os.sep)
        raizes = [catalogo.normalizar(r) for r in self.config["raizes"]]
        if any(r.lower() == c.lower() or abaixo(r, c) for r in raizes) or not any(abaixo(c, r) for r in raizes):
            raise ValueError("Só dá para deletar subpastas. A pasta que você adicionou ao menu sai com “Remover pasta…”, sem apagar as fotos.")
        if os.path.islink(c) or os.path.isjunction(c):
            raise ValueError("Esta pasta é um atalho para outro lugar. Apague pelo Explorer.")
        dentro = lambda x: bool(x) and (x.lower() == c.lower() or abaixo(x, c))
        if (self.job and self.job["rodando"] and dentro(self.job["pasta"])) or any(dentro(x["pasta"]) for x in self.fila):
            raise ValueError("Esta pasta (ou uma subpasta) está sendo identificada ou está na fila. Espere terminar.")
        if (self.cl_job and self.cl_job["rodando"] and dentro(self.cl_job["pasta"])) or any(dentro(x["pasta"]) for x in self.cl_fila):
            raise ValueError("Esta pasta (ou uma subpasta) está sendo classificada ou está na fila. Espere terminar.")
        with self.grav_trava:
            if any(dentro(x) for _, x in list(self.grav_fila) + list(self.grav_agora)):
                raise ValueError("Ainda estou gravando fotos desta pasta. Espere alguns segundos.")
        if programa_de_fotos_aberto():
            raise ValueError("Feche os programas de fotos (catalogadores, editores) antes de deletar a pasta.")
        if not tem_lixeira(Path(c)):
            raise ValueError("Este disco não tem Lixeira: a pasta seria apagada de vez, então não deletei.")
        try:
            r = descartar.resumo_pasta(c)
        except OSError as e:
            raise ValueError(f"Não consegui ler tudo o que há na pasta ({e.strerror or e}), então não deletei.")
        livre = espaco_lixeira(Path(c))
        if livre is not None and r["bytes"] > livre:
            gb = lambda b: f"{b / 1e9:.1f} GB".replace(".", ",")
            raise ValueError(f"A pasta tem {gb(r['bytes'])} e na Lixeira do Windows cabem mais {gb(max(livre, 0))}. "
                             "O que passa disso o Windows apaga de vez, então não deletei. Esvazie a Lixeira e tente de novo.")
        return c, r

    def deletar_pasta_info(self, d: dict):
        """O que sai se a pasta for deletada (a tela mostra antes de perguntar)."""
        try:
            c, r = self._deletar_pasta_ver(d)
        except ValueError as e:
            return {"ok": False, "erro": str(e)}
        return {"ok": True, "caminho": c, "resumo": r}

    def deletar_pasta(self, d: dict):
        """Subpasta inteira para a Lixeira do Windows. {"resumo"} = o que a pessoa viu na pergunta: se a pasta
        mudou de lá para cá, não apaga. Os dados dela no catálogo ficam: restaurada da Lixeira, volta tudo."""
        import descartar

        with GRAVANDO, TRAVA:
            try:
                c, r = self._deletar_pasta_ver(d)
            except ValueError as e:
                return {"ok": False, "erro": str(e)}
            if r != d.get("resumo"):
                return {"ok": False, "erro": "O conteúdo da pasta mudou agora há pouco. Nada foi apagado; tente de novo."}
            foi = descartar.deletar_pasta(c)
            dentro = lambda x: x.lower() == c.lower() or x.lower().startswith(c.lower() + os.sep)
            a = self.atual
            if a and (dentro(a.pasta) or isinstance(a, Visao) and any(dentro(p.pasta) for _, p in a.itens)):
                self.atual = None  # a tela abre a pasta de cima (ou esta de novo, se algo ficou)
        if foi and dentro(self.config.get("ultima") or ""):
            self.config["ultima"] = os.path.dirname(c)
            self._salvar()  # usa a TRAVA: fora dela
        if not foi:
            return {"ok": False, "ficou": True, "erro": "O Windows não mandou a pasta inteira para a Lixeira: algum arquivo dela "
                    "deve estar aberto em outro programa. Feche e tente de novo. O que já tiver saído está na Lixeira."}
        return {"ok": True, "caminho": c}

    def deletar(self, d: dict):
        """Deleta fotos da tela: para a subpasta "Descartadas" ou para a Lixeira (ver descartar.py)."""
        destino = d.get("destino")
        if destino not in ("descartadas", "lixeira"):
            raise ValueError("destino inválido")
        a = self.atual
        if not a:
            return {"ok": False, "erro": "Nenhuma pasta aberta."}
        donos = [a] if not isinstance(a, Visao) else [p for _, p in a.itens] + ([] if a.itens else [a.raiz])
        grupos = {}
        for c in dict.fromkeys(d.get("caminhos") or []):
            dono = next((p for p in donos if c in p.por_caminho
                         or (os.path.dirname(c).lower() == p.pasta.lower()
                             and os.path.basename(c) in catalogo.fotos_da_pasta(p.pasta))), None)
            if dono is None:
                return {"ok": False, "erro": "Foto desconhecida. Aperte F5 para atualizar a tela."}
            if not os.path.isfile(c):
                return {"ok": False, "erro": f"{os.path.basename(c)} não está mais na pasta. Aperte F5 para atualizar a tela."}
            grupos.setdefault(id(dono), (dono, []))[1].append(c)
        if programa_de_fotos_aberto():
            return {"ok": False, "erro": "Feche os programas de fotos que usam esta pasta (catalogadores, editores) antes de deletar."}
        for p, _ in grupos.values():
            if self.job and self.job["rodando"] and self.job["pasta"].lower() == p.pasta.lower():
                return {"ok": False, "erro": "Esta pasta está sendo identificada. Espere terminar."}
        tudo = {c for _, cs in grupos.values() for c in cs}
        with self.grav_trava:  # as que esperavam a vez de gravar saem da fila
            for k in [k for k in self.grav_fila if k[1] in tudo]:
                del self.grav_fila[k]
        out = {"feitas": [], "erros": [], "sem_xmp": []}
        with GRAVANDO:  # se uma gravação está no meio, espera ela acabar
            for p, cs in grupos.values():
                for k, v in p.deletar(cs, destino).items():
                    out[k] += v
        pend = a._pendentes() if isinstance(a, Visao) else len(a._a_gravar())
        return {"ok": True, **out, "pendentes_gravar": pend}

    def reconectar_disco(self, d: dict):
        """Disco religado com outra letra: a pasta {"velho"} (que não está mais lá) agora está em {"novo"}
        (mesmo caminho, outra letra). Leva junto tudo o que o Bem-te-vi sabe dela (catalogo.migrar_dados)."""
        velho = catalogo.normalizar(d.get("velho") or "")
        novo = catalogo.normalizar(d.get("novo") or "")
        if not d.get("velho") or not d.get("novo") or not os.path.isdir(novo):
            return {"ok": False, "erro": "Pasta não encontrada. Aperte F5 para atualizar."}
        if os.path.isdir(velho):
            return {"ok": False, "erro": "A pasta continua no disco de antes; nada a reconectar."}
        if not d.get("renomeada") and os.path.splitdrive(velho)[1].lower() != os.path.splitdrive(novo)[1].lower():
            return {"ok": False, "erro": "Só dá para reconectar a mesma pasta em outro disco."}
        if d.get("renomeada") and (catalogo.pasta_dados(novo) / "resultados.json").exists():
            return {"ok": False, "erro": "Esta pasta já tem identificação própria; nada foi mudado."}
        with TRAVA:
            ocupada = lambda x: catalogo.trocar_prefixo(x, velho, novo) != x
            if (self.job and self.job["rodando"] and ocupada(self.job["pasta"])) or any(ocupada(x["pasta"]) for x in self.fila):
                return {"ok": False, "erro": "Esta pasta está na fila de identificação. Tire da fila antes."}
        catalogo.migrar_dados(velho, novo)
        self.config = catalogo.ler_config()
        if self.atual and catalogo.trocar_prefixo(self.atual.pasta, velho, novo) != self.atual.pasta:
            self.atual = None
        return {"ok": True, "velho": velho, "novo": novo}

    def mudar_pasta(self, d: dict):
        """Renomeia ({"caminho", "nome"}) ou move ({"caminho", "para": pasta de destino}) uma pasta de fotos.
        O que o Bem-te-vi sabe dela e das subpastas vai junto (catalogo.migrar_dados).
        Mesmo disco: instantâneo (só renomeia). Outro disco: copia tudo, confere, põe no lugar e só
        então apaga o original (descartar.preparar/concluir_pasta_outro_disco)."""
        import descartar

        outro_disco, sobra, aviso = False, None, ""
        velho = catalogo.normalizar(d.get("caminho") or "")
        if not d.get("caminho") or not os.path.isdir(velho):
            return {"ok": False, "erro": "Pasta não encontrada. Aperte F5 para atualizar."}
        if os.path.dirname(velho) == velho:
            return {"ok": False, "erro": "Não dá para renomear ou mover um disco inteiro."}
        if "nome" in d:
            nome = (d.get("nome") or "").strip().rstrip(".")
            if not nome or catalogo.NOME_PROIBIDO.search(nome) or nome in (".", ".."):
                return {"ok": False, "erro": 'Nome inválido. Não use \\ / : * ? " < > |'}
            novo = os.path.join(os.path.dirname(velho), nome)
        else:
            para = catalogo.normalizar(d.get("para") or "")
            if not d.get("para") or not os.path.isdir(para):
                return {"ok": False, "erro": "Pasta de destino não encontrada."}
            if para.lower() == velho.lower() or para.lower().startswith(velho.lower() + "\\"):
                return {"ok": False, "erro": "Não dá para mover uma pasta para dentro dela mesma."}
            if os.path.dirname(velho).lower() == para.lower():
                return {"ok": False, "erro": "A pasta já está aí."}
            outro_disco = not descartar.mesmo_disco(velho, para)
            novo = os.path.join(para, os.path.basename(velho))
        if novo == velho:
            return {"ok": True, "novo": novo, **self.info()}
        if os.path.exists(novo) and novo.lower() != velho.lower():
            return {"ok": False, "erro": f"Já existe uma pasta “{os.path.basename(novo)}” aí."}
        dentro = lambda c: bool(c) and (c.lower() == velho.lower() or c.lower().startswith(velho.lower() + "\\"))
        if (self.job and self.job["rodando"] and dentro(self.job["pasta"])) or any(dentro(x["pasta"]) for x in self.fila):
            return {"ok": False, "erro": "Esta pasta (ou uma subpasta) está sendo identificada ou está na fila. Espere terminar."}
        with self.grav_trava:
            if any(dentro(c) for _, c in list(self.grav_fila) + list(self.grav_agora)):
                return {"ok": False, "erro": "Ainda estou gravando fotos desta pasta. Espere alguns segundos."}
        if programa_de_fotos_aberto():
            return {"ok": False, "erro": "Feche os programas de fotos (catalogadores, editores) antes de mudar a pasta."}
        preso = {"ok": False, "erro": "O Windows não deixou: alguma foto ou subpasta está aberta em "
                 "outro programa (ou no Explorer). Feche e tente de novo."}
        parcial = None
        if outro_disco:  # a cópia demora: fica fora das travas (o original continua no lugar)
            try:
                parcial = descartar.preparar_pasta_outro_disco(velho, novo)
            except OSError as e:
                return {"ok": False, "erro": f"Não consegui copiar para o outro disco: {e.strerror or e}. Nada foi mudado."}
        aberta = self.atual and (dentro(self.atual.pasta) or isinstance(self.atual, Visao)
                                 and any(dentro(p.pasta) for _, p in self.atual.itens))
        with GRAVANDO, TRAVA:
            if parcial:
                ocupada = (self.job and self.job["rodando"] and dentro(self.job["pasta"])) or any(dentro(x["pasta"]) for x in self.fila)
                try:
                    if ocupada:
                        raise OSError("a pasta começou a ser identificada")
                    sobra = descartar.concluir_pasta_outro_disco(velho, novo, parcial)
                except PermissionError:
                    shutil.rmtree(parcial, ignore_errors=True)
                    return preso
                except OSError as e:
                    shutil.rmtree(parcial, ignore_errors=True)
                    return {"ok": False, "erro": f"Não movi: {e.strerror or e}. Nada foi mudado."}
            else:
                for i in range(6):
                    try:
                        os.rename(velho, novo)
                        break
                    except PermissionError:
                        if i == 5:
                            return preso
                        time.sleep(0.5)
                    except OSError as e:
                        return {"ok": False, "erro": f"Não consegui: {e.strerror or e}"}
            catalogo.migrar_dados(velho, novo)
            self.config = catalogo.ler_config()
        if sobra and not descartar.apagar_sobra(sobra):
            aviso = (f"A pasta foi copiada inteira para o outro disco, mas alguns arquivos antigos não puderam ser apagados: "
                     f"ficaram em “{sobra}”. Pode apagar essa pasta pelo Explorer.")
        if aberta:  # a pasta aberta mudou de lugar: abre de novo no caminho novo
            nova = catalogo.trocar_prefixo(self.atual.pasta, velho, novo)
            self.atual = self._carregar(nova, isinstance(self.atual, Visao)) if os.path.isdir(nova) else None
            self.config["ultima"] = nova
            self._salvar()
        return {"ok": True, "novo": novo, "velho": velho, "aviso": aviso, **self.info()}

    def restaurar(self, d: dict):
        """Devolve fotos da pasta "Descartadas" (aberta na tela) para a pasta de cima."""
        import descartar

        a = self.atual
        if not a:
            return {"ok": False, "erro": "Nenhuma pasta aberta."}
        donos = [a] if not isinstance(a, Visao) else [p for _, p in a.itens] + ([] if a.itens else [a.raiz])
        fotos = []
        for c in dict.fromkeys(d.get("caminhos") or []):
            if not any(os.path.dirname(c).lower() == p.pasta.lower() for p in donos) or not os.path.isfile(c):
                return {"ok": False, "erro": "Foto desconhecida. Aperte F5 para atualizar a tela."}
            fotos.append(Path(c))
        if programa_de_fotos_aberto():
            return {"ok": False, "erro": "Feche os programas de fotos que usam esta pasta (catalogadores, editores) antes de restaurar."}
        with GRAVANDO:
            r = descartar.restaurar(fotos)
        feitas = [str(f) for f in r["feitas"]]
        for p in donos:
            p.tirar(set(feitas))
        return {"ok": True, "feitas": feitas, "erros": r["erros"], "sem_xmp": []}

    def nova_pasta(self, d: dict):
        """Cria uma subpasta ({"caminho": pasta de cima, "nome"})."""
        cima = catalogo.normalizar(d.get("caminho") or "")
        if not d.get("caminho") or not os.path.isdir(cima):
            return {"ok": False, "erro": "Pasta não encontrada. Aperte F5 para atualizar."}
        nome = (d.get("nome") or "").strip().rstrip(".")
        if not nome or catalogo.NOME_PROIBIDO.search(nome) or nome in (".", ".."):
            return {"ok": False, "erro": 'Nome inválido. Não use \\ / : * ? " < > |'}
        nova = os.path.join(cima, nome)
        if os.path.exists(nova):
            return {"ok": False, "erro": f"Já existe uma pasta “{nome}” aí."}
        try:
            os.mkdir(nova)
        except OSError as e:
            return {"ok": False, "erro": f"Não consegui criar: {e.strerror or e}"}
        return {"ok": True, "nova": nova}

    def mover_fotos(self, d: dict):
        """Move fotos da tela para outra pasta ({"caminhos", "para"}), arrastando para o menu.
        Os .xmp vão junto, nada é sobrescrito (_2, _3...) e o que o Bem-te-vi sabe delas também vai.
        Para outro disco: cada foto é copiada, conferida e só então apagada do lugar antigo."""
        import descartar

        para = catalogo.normalizar(d.get("para") or "")
        if not d.get("para") or not os.path.isdir(para):
            return {"ok": False, "erro": "Pasta de destino não encontrada. Aperte F5 para atualizar."}
        a = self.atual
        if not a:
            return {"ok": False, "erro": "Nenhuma pasta aberta."}
        donos = [a] if not isinstance(a, Visao) else [p for _, p in a.itens] + ([] if a.itens else [a.raiz])
        fotos, pastas = [], set()
        for c in dict.fromkeys(d.get("caminhos") or []):
            if not any(os.path.dirname(c).lower() == p.pasta.lower() for p in donos) or not os.path.isfile(c):
                return {"ok": False, "erro": "Foto desconhecida. Aperte F5 para atualizar a tela."}
            if os.path.dirname(c).lower() != para.lower():
                fotos.append(Path(c))
                pastas.add(os.path.dirname(c).lower())
        if not fotos:
            return {"ok": False, "erro": "As fotos já estão nessa pasta."}
        pastas.add(para.lower())
        ocupada = lambda x: x.lower() in pastas
        if (self.job and self.job["rodando"] and ocupada(self.job["pasta"])) or any(ocupada(x["pasta"]) for x in self.fila):
            return {"ok": False, "erro": "Uma das pastas está sendo identificada ou está na fila. Espere terminar."}
        if programa_de_fotos_aberto():
            return {"ok": False, "erro": "Feche os programas de fotos (catalogadores, editores) antes de mover fotos."}
        tudo = {str(f) for f in fotos}
        with self.grav_trava:  # as que esperavam a vez de gravar saem da fila (a tela manda de novo, no lugar novo)
            for k in [k for k in self.grav_fila if k[1] in tudo]:
                del self.grav_fila[k]
        with GRAVANDO, TRAVA:  # se uma gravação está no meio, espera ela acabar
            r = descartar.mover(fotos, Path(para))
            pares = [(str(v), str(n)) for v, n in r["feitas"]]
            catalogo.levar_dados_fotos(pares)
        feitas, sem_xmp = [v for v, _ in pares], [str(f) for f in r["sem_xmp"]]
        for p in donos:
            p.tirar(set(feitas))
            if sem_xmp and p.identificada and any(p.gravadas.pop(c, None) for c in sem_xmp):
                salvar_json(p.arq_grav, p.gravadas)
        if isinstance(a, Visao) and any(os.path.dirname(n).lower() == p.pasta.lower() for _, n in pares for p in donos):
            self.atual = a.recarregar()  # moveu entre subpastas da mesma visão: relê tudo
        return {"ok": True, "feitas": feitas, "novos": [n for _, n in pares], "erros": r["erros"], "sem_xmp": sem_xmp,
                "recarregar": self.atual is not a}

    def colar(self, d: dict):
        """Cola na pasta ({"caminho"}) os arquivos copiados (Ctrl+C no Explorer ou "Copiar a foto").
        Copia, não move; cada foto leva os .xmp; nada é sobrescrito."""
        import descartar

        para = catalogo.normalizar(d.get("caminho") or "")
        if not d.get("caminho") or not os.path.isdir(para):
            return {"ok": False, "erro": "Pasta não encontrada. Aperte F5 para atualizar."}
        try:
            origens = arquivos_copiados()
        except RuntimeError as e:
            return {"ok": False, "erro": str(e)}
        if not origens:
            return {"ok": False, "erro": "Nada copiado. Copie fotos antes: Ctrl+C no Explorer, ou botão direito na foto → Copiar a foto."}
        if self.job and self.job["rodando"] and self.job["pasta"].lower() == para.lower():
            return {"ok": False, "erro": "Esta pasta está sendo identificada. Espere terminar para colar."}
        r = descartar.colar([Path(p) for p in origens], Path(para))
        return {"ok": True, "fotos": [str(f) for f in r["fotos"]], "outros": r["outros"], "erros": r["erros"]}

    def abrir_explorer(self, d: dict):
        caminho = catalogo.normalizar(d.get("caminho") or "")
        if not os.path.isdir(caminho):
            return {"ok": False, "erro": "Pasta não encontrada."}
        os.startfile(caminho)  # abre a pasta no Explorer do Windows
        return {"ok": True}

    # ---- Identificação (roda o identificar.py em segundo plano) ----

    @staticmethod
    def subpastas_a_identificar(pasta: str) -> list[dict]:
        """Subpastas (em qualquer nível) com fotos soltas e ainda não identificadas, na ordem do nome.
        Ficam de fora as Descartadas, as ocultas e as de sistema."""
        out, base = [], os.path.normcase(os.path.abspath(pasta))
        for raiz, dirs, arqs in os.walk(pasta):
            dirs[:] = sorted((x for x in dirs if not x.startswith(".") and x.lower() not in catalogo.NAO_JUNTAR),
                             key=str.lower)
            if os.path.normcase(os.path.abspath(raiz)) == base:
                continue
            n = sum(1 for a in arqs if catalogo.eh_foto(a))
            if n and not (catalogo.pasta_dados(raiz) / "resultados.json").exists():
                out.append({"caminho": catalogo.normalizar(raiz), "nome": os.path.relpath(raiz, pasta), "fotos": n})
        return out

    def identificar(self, d: dict):
        """Identifica uma pasta; se já houver uma rodando, entra na FILA (uma de cada vez, na ordem).
        Com "subpastas": também cada subpasta ainda não identificada (cada uma entra na fila, com o
        local dela ou o herdado da pasta de cima)."""
        pasta = catalogo.normalizar(d.get("caminho") or "")
        if not os.path.isdir(pasta):
            return {"ok": False, "erro": catalogo.erro_pasta(pasta)}
        if not base_instalada():
            pr = self._progresso_modulo() if self.MODULO["rodando"] == "base" else None
            if pr:
                pct = f" ({round(100 * pr['pct'])}%)" if pr.get("pct") is not None else ""
                return {"ok": False, "erro": f"O reconhecimento ainda está baixando{pct}. Quando terminar, é só pedir de novo. Enquanto isso, dá para ver e organizar as fotos."}
            return {"ok": False, "erro": "Falta baixar o reconhecimento. Confira a internet e clique em Tentar de novo, em ⚙ Configurações > Identificação."}
        if d.get("varias"):  # várias pastas selecionadas no menu: já identificada = só os grupos novos
            if (catalogo.pasta_dados(pasta) / "resultados.json").exists():
                d = dict(d, acrescentar=True, subpastas=False)
            elif not catalogo.fotos_da_pasta(pasta):
                d = dict(d, subpastas=True)  # pasta só de subpastas: as subpastas não identificadas
        if d.get("subpastas") and not d.get("so") and not d.get("novas") and not d.get("acrescentar"):
            subs = self.subpastas_a_identificar(pasta)
            r = {"ok": True}
            if catalogo.fotos_da_pasta(pasta) and not (catalogo.pasta_dados(pasta) / "resultados.json").exists():
                r = self.identificar({**d, "subpastas": False})
                if not r.get("ok"):
                    return r
            elif not subs:
                return {"ok": False, "erro": "Nenhuma subpasta com fotos para identificar."}
            n = 0
            for x in subs:
                n += bool(self.identificar({"caminho": x["caminho"], "grupos": d.get("grupos")}).get("ok"))
            return {**r, "ok": True, "subpastas": n, "na_fila": len(self.fila), "job": self.estado_job()}
        local = (d.get("local") or "").strip()
        if not local and not d.get("so") and not d.get("novas"):  # local escolhido no botão direito (pasta ainda sem identificar)
            local = (Pasta(pasta, self.tax).local_manual or {}).get("rotulo") or ""
        herdado = False
        if local:
            from localidade import resolver_local

            if not resolver_local(local):
                return {"ok": False, "erro": "Não reconheci o local. Ex.: Leandro Ferreira, Leandro Ferreira MG, MG."}
            lm = Pasta(pasta, self.tax).local_manual or {}
            herdado = bool(lm.get("herdado_de")) and lm.get("rotulo") == resolver_local(local)["rotulo"]
            if not herdado:
                self.lembrar_local(local)
        cmd = [sys.executable, "-u", "-W", "ignore", str(AQUI / "identificar.py"), pasta,
               "--sem-perguntas", "--controle"]
        # O que procurar (módulos): o que a pessoa marcou; refazer uma foto / só as novas = o da pasta
        grupos = [g for g in (d.get("grupos") or []) if g in modulos_instalados()]
        if not grupos and (d.get("so") or d.get("novas")):
            grupos = ler_json(catalogo.pasta_dados(pasta) / "resultados.json", {}).get("grupos") or []
        from grupos import COISAS
        especies = [g for g in grupos if g != "pessoas" and g not in COISAS]
        if d.get("grupos") and especies and not d.get("so") and not d.get("acrescentar"):  # padrão das pastas = espécies
            self.config["ultimos_grupos"] = grupos
            catalogo.salvar_config(self.config)
        if grupos:
            cmd += ["--grupos", ",".join(grupos)]
        if local:
            cmd += ["--local", local] + (["--local-herdado"] if herdado else [])
        # Só algumas fotos (botão direito > Procurar nesta foto / nas N fotos selecionadas), mais sensível.
        # "so": um nome ou uma lista; no pedido vira um texto só, nomes separados por "|"
        so = d.get("so")
        sos = [x for x in (so if isinstance(so, list) else [so] if so else []) if x]
        if sos:
            por_sub = {}
            for a in sos:
                por_sub.setdefault(os.path.dirname(a), []).append(os.path.basename(a))
            if len(por_sub) > 1:  # fotos de subpastas diferentes (com "Incluir subpastas"): uma vez em cada
                rs = [self.identificar(dict(d, caminho=os.path.join(pasta, sub) if sub else pasta, so=nomes))
                      for sub, nomes in por_sub.items()]
                ok = [r for r in rs if r.get("ok")]
                return ok[-1] if ok else rs[0]
            sub, sos = next(iter(por_sub.items()))
            if sub:  # foto de subpasta: roda na subpasta
                pasta = os.path.join(pasta, sub)
                cmd[5] = pasta  # [python, -u, -W, ignore, identificar.py, PASTA, ...]
        so = "|".join(sos) or None
        ja_identificada = (catalogo.pasta_dados(pasta) / "resultados.json").exists()
        if so and not all(os.path.isfile(os.path.join(pasta, x)) for x in sos):
            return {"ok": False, "erro": "Foto não encontrada."}
        if so and not ja_identificada:  # pasta nova, só as fotos selecionadas: identificação normal delas;
            area = catalogo.pasta_dados(pasta)  # as outras ficam como "fotos novas", para depois
            area.mkdir(parents=True, exist_ok=True)
            (area / "so_estas.txt").write_text("\n".join(sos), encoding="utf-8")
            cmd += ["--lista", str(area / "so_estas.txt")]
        elif so:
            cmd += [a for x in sos for a in ("--so", x)] + ["--sensivel"]
        elif not catalogo.fotos_da_pasta(pasta):  # ex.: "Refazer" com as subpastas juntas (⧉) numa pasta só de subpastas
            return {"ok": False, "erro": "Esta pasta não tem fotos soltas: as fotos estão nas subpastas. "
                                         "Abra a subpasta para identificar."}
        if ja_identificada and not so and not d.get("novas") and not d.get("acrescentar") and grupos:
            # Identificar de novo uma pasta já identificada com só alguns grupos: os grupos que ela já tinha e
            # não foram marcados NÃO podem sumir (antes sumiam: sem "Aves" marcado, as aves e os rostos
            # saíam e as confirmações caíam nas marcações novas).
            antes = ler_json(catalogo.pasta_dados(pasta) / "resultados.json", {}).get("grupos") or ["aves"]
            fora = [g for g in antes if g not in grupos]
            if fora and "aves" not in grupos:  # refaz só os marcados; o resto fica como está
                d = dict(d, acrescentar=True, refazer_grupos=True)
            elif fora:  # com aves é a identificação completa: os grupos de antes vão junto
                grupos = grupos + fora
                i = cmd.index("--grupos")
                cmd[i + 1] = ",".join(grupos)
        if ja_identificada and not d.get("novas") and (not d.get("acrescentar") or d.get("refazer_grupos")):
            # Cópias exportadas (copias.py): as marcações e confirmações vieram da original
            cps = ler_json(catalogo.pasta_dados(pasta) / "copias.json", {})
            if cps and (not so or any(os.path.join(pasta, x) in cps for x in sos)):
                return {"ok": False, "erro": "Estas fotos são cópias e já têm o cadastro das originais. Para mudar, identifique "
                                             "ou confirme na pasta das originais: as cópias acompanham."}
        if d.get("acrescentar") and ja_identificada:  # grupo a mais numa pasta já identificada (ou só nestas fotos): o resto fica
            cmd = [x for x in cmd if x != "--sensivel"] + ["--acrescentar"] + (["--refazer-grupos"] if d.get("refazer_grupos") else [])
        if not so and d.get("novas"):  # "Atualizar pasta": só as fotos que entraram depois
            if not ja_identificada:
                return {"ok": False, "erro": "Esta pasta ainda não foi identificada."}
            cmd += ["--novas"]
        pedido = {"pasta": pasta, "so": so, "novas": bool(d.get("novas")), "cmd": cmd}
        with TRAVA:
            iguais = lambda p: p["pasta"].lower() == pasta.lower() and p["so"] == so
            def grupos_de(c):
                return c[c.index("--grupos") + 1].split(",") if "--grupos" in c else ["aves"]

            def com_grupos(c, gs):
                c = [x for i, x in enumerate(c) if x != "--grupos" and (i == 0 or c[i - 1] != "--grupos")]
                return c + ["--grupos", ",".join(gs)]

            completo = lambda c: "--acrescentar" not in c and "--novas" not in c
            rodando_aqui = bool(self.job and self.job["rodando"] and iguais(self.job))
            g_rodando = grupos_de(self.job.get("cmd") or []) if rodando_aqui else []
            if (rodando_aqui and completo(cmd) and completo(self.job.get("cmd") or [])
                    and set(grupos_de(cmd)) <= set(g_rodando)):
                return {"ok": False, "erro": "Esta pasta já está sendo identificada com esses grupos."}
            na_fila = next((p for p in self.fila if iguais(p)), None)
            if na_fila:  # a mesma pasta esperando na fila (ex.: com pessoas): junta os grupos num pedido só
                juntos = list(dict.fromkeys(grupos_de(na_fila["cmd"]) + grupos_de(cmd)))
                if completo(na_fila["cmd"]) or completo(cmd):
                    # identificação completa (a da fila ou a nova) com todos os grupos: as aves só entram assim
                    na_fila["cmd"] = com_grupos(na_fila["cmd"] if completo(na_fila["cmd"]) else cmd, juntos)
                else:  # os dois só acrescentam: espera a que está rodando e faz só o que ela não faz
                    juntos = [g for g in juntos if g not in g_rodando] or juntos
                    na_fila["cmd"] = com_grupos(na_fila["cmd"], juntos)
                return {"ok": True, "na_fila": len(self.fila), "juntou": True, "job": self.estado_job()}
            if rodando_aqui:
                if completo(cmd) and (not completo(self.job.get("cmd") or [])
                                      or ("aves" in grupos_de(cmd) and "aves" not in g_rodando)):
                    # rodando só um acréscimo, ou uma 1ª identificação sem aves (ex.: só pessoas), e chegou a
                    # identificação com aves: ela vem depois, completa, com os grupos dos dois (as aves não
                    # entram pelo acréscimo; e a completa sem os grupos que estão rodando os perderia)
                    juntos = list(dict.fromkeys(grupos_de(cmd) + g_rodando))
                    self.fila.append(dict(pedido, cmd=com_grupos(cmd, juntos)))
                    return {"ok": True, "na_fila": len(self.fila), "juntou": True, "job": self.estado_job()}
                # rodando agora: o que faltar entra depois, só os grupos novos (o que está sendo feito fica)
                faltam = [g for g in grupos_de(cmd) if g not in g_rodando]
                if not faltam:
                    return {"ok": False, "erro": "Esta pasta já está sendo identificada com esses grupos."}
                c = [x for x in com_grupos(cmd, faltam) if x not in ("--novas", "--acrescentar", "--refazer-grupos")]
                self.fila.append(dict(pedido, cmd=c + ["--acrescentar"]))
                return {"ok": True, "na_fila": len(self.fila), "juntou": True, "job": self.estado_job()}
            if self.job and self.job["rodando"]:
                self.fila.append(pedido)
                return {"ok": True, "na_fila": len(self.fila), "job": self.estado_job()}
            self._iniciar(pedido)
        return {"ok": True, "job": self.estado_job()}

    def tirar_da_fila(self, d: dict):
        alvo = (d.get("pasta") or "").lower()
        with TRAVA:
            self.fila = [p for p in self.fila if not (p["pasta"].lower() == alvo and p["so"] == d.get("so"))]
        return {"ok": True, "job": self.estado_job()}

    # O reconhecimento roda num processo à parte que fica aberto enquanto houver pastas na fila
    # (os modelos carregam uma vez só). Com "Manter o reconhecimento na memória" (⚙), ele continua
    # aberto depois da fila, até fechar o programa; desligado, fecha no fim da fila e libera a memória.
    res_proc = None

    def manter_modelos(self, d: dict) -> dict:
        if "ligado" in d:
            self.config["manter_modelos"] = bool(d["ligado"])
            with TRAVA:
                catalogo.salvar_config(self.config)
                if not d["ligado"] and not (self.job and self.job["rodando"]):
                    self._fechar_residente()
        p = self.res_proc
        return {"ok": True, "ligado": bool(self.config.get("manter_modelos")),
                "carregado": bool(p and p.poll() is None)}

    def _fechar_residente(self):
        p, self.res_proc = self.res_proc, None
        if p and p.poll() is None:
            try:
                p.stdin.write("sair\n")
                p.stdin.flush()
            except OSError:
                pass

    def _residente(self):
        p = self.res_proc
        if p and p.poll() is None:
            return p
        env = dict(os.environ, PYTHONIOENCODING="utf-8", HF_HUB_DISABLE_SYMLINKS_WARNING="1")
        # stdin = pastas pedidas + pausar/continuar; se esta tela fechar, ele acaba e o processo também
        p = subprocess.Popen([sys.executable, "-u", "-W", "ignore", str(AQUI / "identificar.py"), "--residente"],
                             cwd=AQUI, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                             # prioridade baixa: a identificação usa todo o processador, mas a tela (e o resto
                             # do computador) passa na frente; sozinha ela continua na mesma velocidade
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                             | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        self.res_proc = p
        threading.Thread(target=self._acompanhar, args=(p,), daemon=True).start()
        return p

    def _iniciar(self, pedido: dict):
        pasta, so, cmd = pedido["pasta"], pedido["so"], pedido["cmd"]
        linha = json.dumps({"args": cmd[5:]}, ensure_ascii=False) + "\n"  # [python, -u, -W, ignore, identificar.py, ...]
        carregado = bool(self.res_proc and self.res_proc.poll() is None)
        for _ in range(2):  # processo que morreu sem avisar: abre outro e tenta de novo
            proc = self._residente()
            try:
                proc.stdin.write(linha)
                proc.stdin.flush()
                break
            except OSError:
                self.res_proc, carregado = None, False
        self.job = {"pasta": pasta, "rodando": True, "feitas": 0, "total": 0,
                    "fase": "Começando..." if carregado else "Carregando o reconhecimento na memória...",
                    "ultimas": [], "ok": None, "inicio": time.time(), "proc": proc, "so": so, "cmd": cmd,
                    "pausado": False, "pausa_desde": None, "pausa_total": 0.0}

    def pausar(self, d: dict):
        """Pausa (d["pausar"]=True) ou continua a identificação em andamento.
        A pausa vale ao terminar a foto que está sendo analisada."""
        j = self.job
        if not j or not j["rodando"]:
            return {"ok": False, "erro": "Nenhuma identificação em andamento."}
        quer = bool(d.get("pausar"))
        if quer != j["pausado"]:
            try:
                j["proc"].stdin.write("pausar\n" if quer else "continuar\n")
                j["proc"].stdin.flush()
            except OSError:
                return {"ok": False, "erro": "A identificação já terminou."}
            agora = time.time()
            if quer:
                j["pausa_desde"] = agora
            else:
                j["pausa_total"] += agora - j["pausa_desde"]
                j["pausa_desde"] = None
            j["pausado"] = quer
        return {"ok": True, "job": self.estado_job()}

    def _acompanhar(self, proc):
        """Lê o processo do reconhecimento: progresso da pasta atual e o fim de cada uma."""
        for linha in proc.stdout:
            linha = linha.rstrip()
            job = self.job if self.job and self.job["rodando"] and self.job["proc"] is proc else None
            if not linha or not job:
                continue
            if linha.startswith("@@FIM"):
                self._terminar(job, linha.split()[-1] == "0")
                continue
            job["ultimas"] = (job["ultimas"] + [linha])[-30:]
            m = re.match(r"^\[(\d+)/(\d+)\]", linha)
            if m:
                job["feitas"], job["total"] = int(m.group(1)), int(m.group(2))
                job["fase"] = "Identificando as fotos"
            elif not job["total"]:
                job["fase"] = linha[:200]
        proc.wait()
        if self.res_proc is proc:
            self.res_proc = None
        job = self.job
        if job and job["rodando"] and job["proc"] is proc:  # fechou no meio de uma pasta
            self._terminar(job, False)

    def _terminar(self, job, ok: bool):
        job["ok"] = ok
        job["rodando"] = False
        if job["pausado"]:
            job["pausa_total"] += time.time() - job["pausa_desde"]
            job["pausado"], job["pausa_desde"] = False, None
        job["fase"] = "Pronto." if job["ok"] else "Deu erro. Veja as últimas mensagens."
        # Se a pasta identificada é a que está aberta (ou uma subpasta dela, com "Incluir subpastas"), recarrega
        a = self.atual
        if isinstance(a, Visao) and a.busca:
            if any(p.pasta.lower() == job["pasta"].lower() for _, p in a.itens):
                self.atual = a.recarregar()
        elif a and (a.pasta.lower() == job["pasta"].lower()
                    or (isinstance(a, Visao) and job["pasta"].lower().startswith(a.pasta.lower() + os.sep))):
            self.atual = a.recarregar() if isinstance(a, Visao) else Pasta(a.pasta, self.tax)
        with TRAVA:
            self.n_fim += 1
            self.fins = (self.fins + [{"n": self.n_fim, "pasta": job["pasta"], "ok": job["ok"], "so": job["so"]}])[-10:]
            # Próxima da fila
            while self.fila:
                pedido = self.fila.pop(0)
                if os.path.isdir(pedido["pasta"]):
                    self._iniciar(pedido)
                    break
            else:  # fila acabou: sem "Manter na memória", fecha o reconhecimento e libera a memória
                if not self.config.get("manter_modelos"):
                    self._fechar_residente()

    # ---- Módulos (grupos de seres vivos): ⚙ Configurações > Adicionar módulo ----
    MODULO = {"rodando": None, "erro": None, "erros": {}, "feitos": [], "fila": [], "progresso": None, "medir": None}
    TRAVA_MODULO = threading.Lock()
    TENTATIVAS_MODULO = 3      # sem internet: tenta de novo sozinho
    ESPERA_MODULO = 30         # segundos entre as tentativas
    # Tamanho de cada download grande (para a barra de progresso: medida pelo que já chegou na pasta)
    TAM_MODULO = TAM_DOWNLOAD

    @staticmethod
    def _tamanho(caminho: Path) -> int:
        if caminho.is_file():
            return caminho.stat().st_size
        tot = 0
        for raiz, _, arqs in os.walk(caminho):
            for a in arqs:
                try:
                    tot += os.path.getsize(os.path.join(raiz, a))
                except OSError:
                    pass
        return tot

    def _progresso_modulo(self):
        """{"texto", "pct"} do módulo que está baixando (pct = None quando não dá para medir)."""
        M = self.MODULO
        pr = dict(M["progresso"] or {})
        med = M["medir"]
        if med:
            caminhos, base, total = med
            feito = sum(self._tamanho(c) for c in caminhos if c.exists()) - base
            pr["pct"] = max(0.0, min(0.99, feito / total))
            pr["mb"] = f"{max(0, feito) / 1e6:,.0f} de {total / 1e6:,.0f} MB".replace(",", ".")
        return pr or None

    @staticmethod
    def _erro_simples(e: Exception) -> tuple[str, bool]:
        """(mensagem para a pessoa, é falta de internet?)"""
        txt = str(e)
        rede = any(s in txt.lower() for s in ("connection", "internet", "hub", "timed out", "timeout", "urlopen",
                                                "getaddrinfo", "failed to download", "temporary failure", "10060",
                                                "10054", "11001", "remote end closed", "max retries", "ssl"))
        rede = rede or isinstance(e, (OSError, TimeoutError)) and not isinstance(e, (FileNotFoundError, PermissionError))
        if rede:
            return "sem conexão com a internet (ou o site não respondeu). Confira a internet e clique em Tentar de novo.", True
        return txt, False

    def modulo(self, d: dict):
        """Baixa/prepara os dados de um grupo (vetores do modelo + detector), em segundo plano.
        Pedir outro enquanto um baixa = entra na fila (um por vez, na ordem). {"acao": "tirar"} tira da fila.
        {"acao": "estado"} só devolve a situação. Sem internet: tenta de novo sozinho (3 vezes)."""
        M = self.MODULO
        estado = lambda: {"ok": True, "rodando": M["rodando"], "fila": list(M["fila"]), "erro": M["erro"],
                          "erros": dict(M["erros"]), "progresso": self._progresso_modulo() if M["rodando"] else None,
                          "feitos": len(M["feitos"]), "modulos": modulos(), "extras": modulos_extras(),
                          "base": {"chave": "base", "nome": "Reconhecimento", "icone": "🔍", "tamanho": "1,9 GB",
                                   "instalado": base_instalada()}}
        acao = d.get("acao")
        if acao not in ("adicionar", "tirar", "todos"):
            return estado()
        from grupos import GRUPOS

        extras = {m["chave"]: m for m in modulos_extras()}
        if acao == "todos":  # "Instalar todos" = só os grupos de seres vivos (Espécies)
            chaves = [m["chave"] for m in modulos() if not m["instalado"]
                      and not GRUPOS[m["chave"]].get("pessoa") and not GRUPOS[m["chave"]].get("coisa")]
        else:
            chaves = [d.get("chave")]
        for g in chaves:
            if (g not in GRUPOS and g not in extras and g != "base") or g == "aves":
                return {"ok": False, "erro": "módulo desconhecido"}
        comecar = None
        with self.TRAVA_MODULO:
            for g in chaves:
                if acao == "tirar":
                    if g in M["fila"]:
                        M["fila"].remove(g)
                    self._pendentes_instalacao(tirar=g)
                    continue
                if g == M["rodando"] or g in M["fila"]:
                    continue
                M["erros"].pop(g, None)
                if extras.get(g, {}).get("sem_download"):  # redes (WikiAves...): nada a baixar, só liga
                    import redes

                    redes.ligar(g)
                    M["feitos"].append(g)
                    continue
                if M["rodando"] or comecar:
                    M["fila"].append(g)
                    continue
                comecar = g
                M.update(rodando=g, erro=None, progresso={"texto": "Começando…"}, medir=None)
        if not comecar:
            return estado()

        def internet_liberada():
            # O "sem internet" da identificação nunca vale para os downloads (era o defeito de 10/12)
            for k in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
                os.environ.pop(k, None)
            hc = sys.modules.get("huggingface_hub.constants")
            if hc is not None:
                hc.HF_HUB_OFFLINE = False

        def medir(caminhos: list, total: int, texto: str, desde_zero: bool = False):
            # desde_zero: o download continua de onde parou, então o que já está lá conta
            M["medir"] = (caminhos, 0 if desde_zero else sum(self._tamanho(c) for c in caminhos if c.exists()), total)
            M["progresso"] = {"texto": texto}

        def passo(texto: str, a: float = 0.0, b: float = 1.0):
            """Progresso por etapas (fração 0–1 dentro de [a, b])."""
            M["medir"] = None
            M["progresso"] = {"texto": texto, "pct": a}
            return lambda f: M.__setitem__("progresso", {"texto": texto, "pct": a + (b - a) * max(0.0, min(1.0, f))})

        def preparar_uma_vez(g):
            internet_liberada()
            if g == "base":
                baixar_base(medir)
            else:
                preparar_modulo(g, medir, passo, self.TAM_MODULO)

        def preparar(g):
            nome = "Reconhecimento" if g == "base" else extras[g]["nome"] if g in extras else GRUPOS[g]["nome"]
            for tentativa in range(1, self.TENTATIVAS_MODULO + 1):
                try:
                    preparar_uma_vez(g)
                    M["feitos"].append(g)
                    self._pendentes_instalacao(tirar=g)
                    return
                except Exception as e:
                    print(f"Módulo {g}: tentativa {tentativa}: {e}", flush=True)  # detalhe técnico só no log
                    texto, rede = self._erro_simples(e)
                    if rede and tentativa < self.TENTATIVAS_MODULO:
                        for s in range(self.ESPERA_MODULO, 0, -1):
                            M["medir"] = None
                            M["progresso"] = {"texto": f"Sem conexão. Tento de novo em {s} s "
                                                       f"(tentativa {tentativa + 1} de {self.TENTATIVAS_MODULO})"}
                            time.sleep(1)
                        continue
                    M["erro"] = f"{nome}: {texto}"
                    M["erros"][g] = texto
                    return

        def rodar_fila():
            g = M["rodando"]
            while g:
                preparar(g)
                with self.TRAVA_MODULO:
                    g = M["fila"].pop(0) if M["fila"] else None
                    M.update(rodando=g, progresso={"texto": "Começando…"} if g else None, medir=None)

        threading.Thread(target=rodar_fila, daemon=True).start()
        return estado()

    @staticmethod
    def _pendentes_instalacao(tirar: str | None = None) -> list[str]:
        """Módulos marcados no instalador que ainda faltam (modulos.txt). "tirar" = baixado ou tirado da fila;
        sem mais nenhum, o arquivo sai. O que falhar continua lá e é tentado de novo na próxima vez que abrir."""
        try:
            faltam = ARQ_MODULOS.read_text(encoding="utf-8-sig").split()
        except OSError:
            return []
        if tirar:
            faltam = [x for x in faltam if x != tirar]
            ARQ_MODULOS.write_text("\n".join(faltam), encoding="utf-8") if faltam else ARQ_MODULOS.unlink(missing_ok=True)
        return faltam

    def baixar_pendentes(self) -> None:
        """Ao abrir: baixa o reconhecimento (se faltar) e depois os módulos marcados no instalador, um por vez."""
        prontos = {m["chave"] for m in modulos() + modulos_extras() if m["instalado"]}
        conhecidos = {m["chave"] for m in modulos() + modulos_extras()}
        fila = [] if base_instalada() else ["base"]
        for g in self._pendentes_instalacao():
            if g in prontos or g not in conhecidos:
                self._pendentes_instalacao(tirar=g)
            else:
                fila.append(g)
        for g in dict.fromkeys(fila):
            self.modulo({"acao": "adicionar", "chave": g})

    def estado_job(self):
        j = self.job
        if not j:
            return None
        pausa = j["pausa_total"] + (time.time() - j["pausa_desde"] if j["pausado"] else 0)
        return {k: j.get(k) for k in ("pasta", "rodando", "feitas", "total", "fase", "ok", "pausado", "so")} | {
            "ultimas": j["ultimas"][-8:], "segundos": round(time.time() - j["inicio"] - pausa),
            "fila": [{"pasta": p["pasta"], "so": p["so"], "novas": p["novas"]} for p in self.fila],
            "fim": self.fins}


def criar_handler(app: Catalogo):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _resp(self, cod, corpo: bytes, tipo="application/json; charset=utf-8", cache="no-store"):
            self.send_response(cod)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(corpo)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(corpo)

        def _midia(self, arq: Path):
            """Envia o arquivo aos pedaços, atendendo o "Range" do navegador (avançar/voltar no tocador)."""
            total = arq.stat().st_size
            ini, fim = 0, total - 1
            m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    ini = int(m.group(1))
                    fim = min(int(m.group(2)), total - 1) if m.group(2) else total - 1
                else:  # "bytes=-N": os últimos N bytes
                    ini = max(0, total - int(m.group(2)))
                if ini > fim:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{total}")
                    self.end_headers()
                    return
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {ini}-{fim}/{total}")
            else:
                self.send_response(200)
            self.send_header("Content-Type", TIPO_MIDIA.get(arq.suffix.lower()) or mimetypes.guess_type(arq.name)[0]
                             or "application/octet-stream")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(fim - ini + 1))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            falta = fim - ini + 1
            try:
                with open(arq, "rb") as f:
                    f.seek(ini)
                    while falta > 0:
                        bloco = f.read(min(1 << 20, falta))
                        if not bloco:
                            break
                        self.wfile.write(bloco)
                        falta -= len(bloco)
            except (ConnectionError, OSError):
                pass  # o navegador cancelou (pulou para outro trecho ou fechou o tocador)

        def _json(self, dados, cod=200):
            self._resp(cod, json.dumps(dados, ensure_ascii=False).encode("utf-8"))

        def _pasta(self) -> Pasta:
            if not app.atual:
                raise ValueError("Nenhuma pasta aberta.")
            return app.atual

        def do_GET(self):
            try:
                u = urlparse(self.path)
                q = parse_qs(u.query)
                if u.path in ("/", "/index.html"):
                    return self._resp(200, (AQUI / "confirmar.html").read_bytes(), "text/html; charset=utf-8")
                if u.path == "/bem-te-vi.ico":  # o mesmo ícone do programa (boas-vindas e aba)
                    return self._resp(200, (AQUI / "bem-te-vi.ico").read_bytes(), "image/x-icon", "max-age=3600")
                if u.path == "/api/catalogo":
                    return self._json(app.info())
                if u.path == "/api/arvore":
                    return self._json(catalogo.subpastas(q.get("caminho", [""])[0]))
                if u.path == "/api/job":
                    return self._json(app.estado_job())
                if u.path == "/api/buscar_pastas":
                    return self._json(catalogo.buscar_pastas(app.config["raizes"], q.get("q", [""])[0]))
                if u.path == "/api/estados":
                    from localidade import estados
                    return self._json(estados())
                if u.path == "/api/cidades":
                    from localidade import cidades
                    return self._json(cidades(q.get("uf", [""])[0]))
                if u.path == "/api/info_pasta":
                    return self._json(catalogo.info_pasta(q.get("caminho", [""])[0]))
                if u.path == "/api/miniatura":  # fotos da pasta aberta, antes de identificar
                    pasta = q.get("pasta", [""])[0]
                    if not app.atual or catalogo.normalizar(pasta).lower() != app.atual.pasta.lower():
                        return self._resp(404, b"{}")
                    dados = catalogo.miniatura(app.atual.pasta, q.get("arquivo", [""])[0], q.get("g", ["0"])[0] == "1")
                    return self._resp(200, dados, "image/jpeg", "max-age=86400")
                if u.path == "/api/estado":
                    return self._json(app.atual.estado() if app.atual else {"pasta": None, "fotos": []})
                if u.path == "/api/estrelas_existentes":
                    return self._json(self._pasta().estrelas_existentes())
                if u.path == "/api/midias":  # vídeos e áudios da pasta aberta (lista; nada é lido dos arquivos)
                    return self._json(lista_midias(self._pasta().pasta))
                if u.path == "/api/mini_midia":  # miniatura de um vídeo (gerada na 1ª vez e guardada)
                    try:
                        dados = miniatura_video(self._pasta().pasta, q.get("nome", [""])[0])
                    except Exception:
                        return self._resp(404, b"{}")
                    return self._resp(200, dados, "image/jpeg", "max-age=86400")
                if u.path == "/api/midia":  # tocar um vídeo/áudio: enviado em pedaços (dá para avançar sem ler tudo)
                    return self._midia(arquivo_midia(self._pasta().pasta, q.get("nome", [""])[0]))
                if u.path == "/api/camera":  # ISO, lente... da foto (linha de baixo da foto)
                    caminho = q.get("caminho", [""])[0]
                    p = self._pasta()
                    donos = [p] if not isinstance(p, Visao) else [x for _, x in p.itens]
                    if not any(caminho in getattr(x, "por_caminho", {}) for x in donos):
                        raise ValueError("foto desconhecida")
                    return self._json(dados_camera(caminho))
                if u.path == "/api/foto_grande":  # zoom: a foto no tamanho cheio
                    dados = jpeg_grande(self._foto_da_tela(q.get("caminho", [""])[0]))
                    return self._resp(200, dados, "image/jpeg", "max-age=3600")
                if u.path == "/api/editada":  # prévia editada em outro programa (⚙ → Fotos), já em pé
                    caminho = self._foto_da_tela(q.get("caminho", [""])[0])
                    idx, x = editada_da_foto(caminho, q.get("data", [""])[0] or None)
                    dados = previas_externas.imagem(idx, x, int(q.get("t", ["1600"])[0])) if x else None
                    if not dados:
                        return self._resp(404, b"{}")
                    return self._resp(200, dados, "image/jpeg", "max-age=86400")
                if u.path == "/api/tags_foto":  # painel "Tags desta foto"
                    caminho = q.get("caminho", [""])[0]
                    p = self._pasta()
                    donos = [p] if not isinstance(p, Visao) else [x for _, x in p.itens]
                    dono = next((x for x in donos if caminho in getattr(x, "por_caminho", {})), None)
                    if dono is None:
                        raise ValueError("foto desconhecida")
                    return self._json(dono.tags_foto(caminho))
                if u.path == "/api/gravacao":  # andamento da gravação na hora
                    return self._json(app.gravacao(int(q.get("desde", ["0"])[0])))
                if u.path == "/api/verificar":
                    return self._json(self._pasta().verificar())
                if u.path == "/api/buscar" and q.get("grupo", [""])[0] == "pessoas":  # nomes das pessoas do catálogo
                    import rostos
                    return self._json(rostos.buscar(q.get("q", [""])[0]))
                if u.path == "/api/buscar":  # aves (CBRO) e, com módulos, os outros grupos (espécie, gênero, família, ordem)
                    p, texto = app.atual, q.get("q", [""])[0]
                    aves = [dict(t, nome=app.tax.nome_pt(t["cientifico"]) or t["nome"])
                            for t in app.tax.buscar(texto, p.prioridade if p else set())]
                    aves = app.tax.buscar_niveis(texto) + aves  # gênero/família/ordem das aves (só até esse nível)
                    import bioclip_grupos
                    outros = bioclip_grupos.buscar(texto) if bioclip_grupos.instalados() else []
                    import coisas  # objetos e cenas (só com o módulo)
                    ach = coisas.buscar(texto) if coisas.instalado("cenas") else []
                    return self._json(ach + (aves[:8] + outros if outros else aves) if ach else aves[:8] + outros if outros else aves)
                if u.path.startswith("/cat/"):  # recortes de qualquer pasta (aba Aves: catálogo todo)
                    base = (catalogo.PASTA_CATALOGO / "pastas").resolve()
                    arq = (base / unquote(u.path[len("/cat/"):])).resolve()
                    if base in arq.parents and not arq.is_file() and len(arq.relative_to(base).parts) > 2:
                        partes = arq.relative_to(base).parts
                        refazer_imagem(base / partes[0], "/".join(partes[1:]))
                    if base in arq.parents and arq.is_file():
                        return self._resp(200, arq.read_bytes(), mimetypes.guess_type(arq.name)[0] or "image/jpeg", "max-age=3600")
                    return self._resp(404, b"{}")
                if u.path == "/api/buscar_estado":  # espécies para a caixa do nome na revisão: só as do estado
                    from localidade import carregar_lista
                    uf = (q.get("uf", [""])[0] or "").upper() or None
                    if uf not in _LISTAS:
                        _LISTAS[uf] = carregar_lista(uf, 5)
                    lista = _LISTAS[uf]
                    achados = [t for t in app.tax.buscar(q.get("q", [""])[0], lista, limite=60) if t["cientifico"] in lista][:12]
                    return self._json([dict(t, nome=app.tax.nome_pt(t["cientifico"]) or t["nome"]) for t in achados])
                if u.path.startswith("/saida/") and app.atual:
                    base = app.atual.saida
                    arq = (base / unquote(u.path[len("/saida/"):])).resolve()
                    if base in arq.parents and not arq.is_file():  # catálogo restaurado de uma cópia: refaz
                        refazer_imagem(base, arq.relative_to(base).as_posix())
                    if base in arq.parents and arq.is_file():
                        tipo = mimetypes.guess_type(arq.name)[0] or "application/octet-stream"
                        # Imagens podem ficar no cache do navegador; o endereço leva a pasta e a
                        # data da identificação, então muda quando outra pasta abre ou é refeita.
                        return self._resp(200, arq.read_bytes(), tipo, "max-age=3600")
                self._resp(404, b"{}")
            except Exception as e:
                self._json({"ok": False, "erro": str(e)}, 400)

        def _foto_da_tela(self, caminho: str) -> str:
            """Só fotos da pasta (ou busca) aberta na tela."""
            p = self._pasta()
            donos = [p] if not isinstance(p, Visao) else [x for _, x in p.itens]
            if not caminho or not any(caminho in getattr(x, "por_caminho", {}) for x in donos):
                raise ValueError("foto desconhecida")
            if not os.path.isfile(caminho):
                raise ValueError("a foto não está mais nesta pasta")
            return caminho

        def _atualizacao(self, d: dict) -> dict:
            """Ajuda → Verificar atualização: verificar / baixar / estado / instalar."""
            acao = d.get("acao")
            if acao == "verificar":
                return atualizar.verificar()
            if acao == "baixar":
                return BAIXADOR.comecar()
            if acao == "estado":
                return {"ok": True, **BAIXADOR.estado()}
            if acao == "instalar":
                if app.gravando():
                    return {"ok": False, "erro": "Ainda gravando as tags nas fotos. Espere terminar e tente de novo."}
                BAIXADOR.instalar()
                # Fecha o programa para o instalador poder trocar os arquivos (como o /api/sair)
                threading.Timer(1.0, lambda: (app.parar_gravacao(), app.srv.shutdown())).start()
                return {"ok": True}
            return {"ok": False, "erro": "ação desconhecida"}

        @staticmethod
        def _copiar_foto(caminho: str) -> dict:
            """Copia só a foto (sem o .xmp), para colar numa pasta, e-mail, mensagem..."""
            copiar_arquivos([caminho])
            return {"ok": True, "copiados": [os.path.basename(caminho)]}

        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length", 0))
                d = json.loads(self.rfile.read(n) or b"{}")
                rotas = {
                    "/api/raiz": lambda: app.raiz(d),
                    "/api/abrir": lambda: app.abrir(d),
                    "/api/herdar_copias": lambda: app.herdar_copias(d),
                    "/api/identificar": lambda: app.identificar(d),
                    "/api/modulo": lambda: app.modulo(d),
                    "/api/redes": lambda: app.redes(d),
                    "/api/pausar": lambda: app.pausar(d),
                    "/api/fila": lambda: app.tirar_da_fila(d),
                    "/api/abrir_midia": lambda: (os.startfile(arquivo_midia(self._pasta().pasta, d.get("nome") or "")),
                                                 {"ok": True})[1],
                    "/api/decidir": lambda: self._pasta().decidir(d),
                    "/api/coisa_decidir": lambda: self._pasta().decidir_coisa(d),
                    "/api/apagar_confirmacoes": lambda: app.apagar_confirmacoes(d),
                    "/api/copia": lambda: app.copia(d),
                    # links da Ajuda: abrem no navegador do Windows (só os da lista, nunca um endereço vindo da tela)
                    "/api/abrir_site": lambda: (webbrowser.open(SITES[d.get("qual")]), {"ok": True})[1],
                    # pesquisa geral na internet pelo nome da marcação (abre o navegador; só o texto vai)
                    "/api/pesquisar": lambda: (webbrowser.open("https://www.google.com/search?q="
                                                               + quote(str(d.get("texto") or "")[:200])), {"ok": True})[1],
                    "/api/gravar": lambda: self._pasta().gravar(d),
                    "/api/gravar_auto": lambda: app.gravar_auto(d),
                    "/api/classificar": lambda: app.classificar(d),
                    "/api/local_foto": lambda: (app.lembrar_local(d.get("texto"), so_recentes=True),
                                                self._pasta().definir_local_foto(d))[1],
                    "/api/local": lambda: app.definir_local(d),
                    "/api/reconectar_disco": lambda: app.reconectar_disco(d),
                    "/api/subpastas_a_identificar": lambda: {"ok": True, "subpastas": app.subpastas_a_identificar(
                        catalogo.normalizar(d.get("caminho") or ""))},
                    "/api/estrelas": lambda: self._pasta().definir_estrelas(d),
                    "/api/ave_manual": lambda: self._pasta().ave_manual(d),
                    "/api/conferir": lambda: self._pasta().marcar_conferir(d),
                    "/api/info_fotos": lambda: app.info_fotos(d),
                    "/api/info_definir": lambda: app.definir_info(d),
                    "/api/info_padrao": lambda: app.info_padrao(d),
                    "/api/previas_editadas": lambda: app.previas_editadas(d),
                    "/api/manter_modelos": lambda: app.manter_modelos(d),
                    "/api/separar_midias": lambda: app.separar_midias(d),
                    "/api/explorer": lambda: app.abrir_explorer(d),
                    "/api/buscar_fotos": lambda: app.buscar(d),
                    "/api/revisao": lambda: app.revisao(d),
                    "/api/revisao_decidir": lambda: app.revisao_decidir(d),
                    "/api/renomear_pessoa": lambda: app.renomear_pessoa(d),
                    "/api/pessoas": lambda: app.pessoas(d),
                    "/api/origens": lambda: {"ok": True, "origem": ler_json(Path(__file__).parent / "origem_brasil.json", {})},
                    "/api/pessoa_salvar": lambda: app.pessoa_salvar(d),
                    "/api/grupo_excluir": lambda: app.grupo_excluir(d),
                    "/api/pessoa_foto": lambda: app.pessoa_foto(d),
                    "/api/pets": lambda: app.pets(d),
                    "/api/pet_nome": lambda: app.pet_nome(d),
                    "/api/pet_sugerir": lambda: app.pet_sugerir(d),
                    "/api/rostos_sugestoes": lambda: app.rostos_sugestoes(d),
                    "/api/pet_salvar": lambda: app.pet_salvar(d),
                    "/api/renomear": lambda: app.renomear(d),
                    "/api/deletar": lambda: app.deletar(d),
                    "/api/descartadas_info": lambda: app.descartadas_info(d),
                    "/api/restaurar": lambda: app.restaurar(d),
                    "/api/mover_fotos": lambda: app.mover_fotos(d),
                    "/api/nova_pasta": lambda: app.nova_pasta(d),
                    "/api/colar": lambda: app.colar(d),
                    "/api/mudar_pasta": lambda: app.mudar_pasta(d),
                    "/api/deletar_pasta_info": lambda: app.deletar_pasta_info(d),
                    "/api/deletar_pasta": lambda: app.deletar_pasta(d),
                    "/api/copiar_foto": lambda: self._copiar_foto(self._foto_da_tela(d.get("caminho") or "")),
                    "/api/copiar_jpg": lambda: {"ok": True, "copiados": [copiar_como_jpg(self._foto_da_tela(d.get("caminho") or ""), d.get("versao") or "", d.get("data"))]},
                    "/api/foto_no_explorer": lambda: (mostrar_no_explorer(self._foto_da_tela(d.get("caminho") or "")),
                                                      {"ok": True})[1],
                }
                if self.path in rotas:
                    return self._json(rotas[self.path]())
                if self.path == "/api/atualizacao":
                    return self._json(self._atualizacao(d))
                if self.path == "/api/sair":  # um Bem-te-vi aberto depois assume o lugar deste
                    self._json({"ok": True})
                    print("\nFechado: o Bem-te-vi foi aberto de novo em outra janela. Pode fechar esta.")
                    threading.Thread(target=lambda: (app.parar_gravacao(), app.srv.shutdown()), daemon=True).start()
                    return
            except Exception as e:
                return self._json({"ok": False, "erro": str(e)}, 400)
            self._resp(404, b"{}")

    return H


BAIXADOR = atualizar.Baixador()


def iniciar_servidor(porta: int):
    """Cria o servidor da tela em 127.0.0.1:porta (sem começar a atender). None se a porta estiver
    ocupada por outro programa. O Catalogo fica em srv.app."""
    app = Catalogo()
    import bioclip_grupos

    if bioclip_grupos.instalados():  # nomes dos outros grupos para a busca "Outra espécie" (uns segundos, em segundo plano)
        threading.Thread(target=bioclip_grupos._indice, daemon=True).start()
    # No Windows, "reuse address" deixa duas janelas ocuparem a mesma porta e a tela
    # passa a falar com a antiga. Se já houver um aberto (ex.: janela esquecida),
    # pede para ele fechar e assume.
    ThreadingHTTPServer.allow_reuse_address = False
    srv = None
    for tentativa in range(10):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", porta), criar_handler(app))
            break
        except OSError:
            if tentativa == 0:
                print("Havia um Bem-te-vi aberto em outra janela; fechando o antigo...")
                try:
                    import urllib.request

                    urllib.request.urlopen(urllib.request.Request(
                        f"http://127.0.0.1:{porta}/api/sair", data=b"{}", method="POST"), timeout=5).read()
                except Exception:
                    pass
            time.sleep(0.5)
    if srv is not None:
        app.srv = srv
        srv.app = app
        app.baixar_pendentes()
    return srv


def main():
    ap = argparse.ArgumentParser(description="Bem-te-vi: catálogo de fotos (tela local).")
    ap.add_argument("--porta", type=int, default=8765)
    ap.add_argument("--sem-navegador", action="store_true", help="não abrir o navegador sozinho")
    args = ap.parse_args()

    srv = iniciar_servidor(args.porta)
    if srv is None:
        print("A porta está ocupada por outro programa. Feche as janelas do Bem-te-vi e tente de novo.")
        input("Enter para sair...")
        sys.exit(1)
    url = f"http://127.0.0.1:{args.porta}/"
    print(f"Bem-te-vi aberto em {url}")
    print("Deixe esta janela aberta enquanto usa. Para sair, feche a janela (ou Ctrl+C).")
    if not args.sem_navegador:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
