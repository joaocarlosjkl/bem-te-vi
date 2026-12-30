"""
Bem-te-vi: estrelas automáticas ("⭐ Classificar…" no botão direito da pasta).

MÓDULO "Estrelas automáticas" (⚙ → Adicionar módulo; ~1,7 GB): a nota vem de um modelo de "beleza da
foto" (aesthetic-predictor-v2-5, AGPL-3.0: uma cabeça pequena sobre o SigLIP so400m do Google, Apache
2.0), olhando a FOTO INTEIRA (a prévia do catálogo). Num teste cego com as notas do autor, bateu bem
melhor que a conta antiga. A nota (cerca de 1 a 10) vira estrelas por LIMITES_BELEZA. Sem o módulo,
"⭐ Classificar…" não aparece. A conta antiga (abaixo) fica no código, sem uso na tela.

Conta antiga: a nota de cada foto vem da QUALIDADE do assunto marcado (hoje, a ave principal; sem marcação, a foto
inteira), medida na imagem que o catálogo já tem (recorte da ave ou prévia), sem abrir o RAW:
- nitidez: energia dos detalhes finos (Laplaciano) nos trechos mais nítidos do assunto, num tamanho
  padrão (assunto pequeno, ampliado, perde nitidez: conta também o tamanho);
- luz: estouro (branco) e sombra (preto) no assunto, e brilho médio longe demais do meio;
- tamanho: área do assunto na foto.
Espécie rara no estado (poucos registros no GBIF) ou que ainda não aparece no resto do acervo nunca
fica abaixo de NOTA_MIN_RARA. Cada foto de uma sequência vale pela sua qualidade (não há "a melhor").

Aprender: quando a pessoa BAIXA uma estrela dada pelo programa, a nota (qualidade) daquela foto entra
em aprendizado_estrelas.json (no catálogo; vai na cópia de segurança); com exemplos suficientes, o limite de cada estrela sobe
para que fotos parecidas recebam menos. Subir uma estrela não ensina nada (pode ser importância, não
qualidade).

Só leitura das imagens do catálogo; quem grava as estrelas é a Pasta (estrelas.json + gravação na hora).
"""

import json
import os
from datetime import datetime
from pathlib import Path

import numpy as np

import catalogo

# ---------------------------------------------------------------- beleza da foto (módulo)
PASTA_BELEZA = Path(__file__).parent / "dados_estrelas"
REPO_SIGLIP = "timm/vit_so400m_patch14_siglip_384.webli"  # só a parte de imagem do SigLIP (1,7 GB)
URL_CABECA = "https://github.com/discus0434/aesthetic-predictor-v2-5/raw/main/models/aesthetic_predictor_v2_5.pth"
ARQ_SIGLIP = PASTA_BELEZA / "model.safetensors"
ARQ_CABECA = PASTA_BELEZA / "aesthetic_predictor_v2_5.pth"
# Nota do modelo -> 1 a 5 estrelas (abaixo do 1º = 0, provável descarte). Calibrado com 40 fotos que o
# autor classificou às cegas: 20 iguais, 35 com no máximo 1 estrela de diferença.
LIMITES_BELEZA = [3.5, 4.5, 4.7, 5.4, 6.1]
_BELEZA: dict = {}


def beleza_instalada() -> bool:
    return ARQ_SIGLIP.exists() and ARQ_CABECA.exists()


def preparar_beleza() -> None:
    """Baixa o modelo (uma vez só): o SigLIP do Hugging Face e a cabeça de 2,5 MB do GitHub do autor."""
    import urllib.request

    from huggingface_hub import hf_hub_download

    PASTA_BELEZA.mkdir(parents=True, exist_ok=True)
    if not ARQ_SIGLIP.exists():
        print("Baixando o modelo de beleza da foto (1,7 GB, uma vez só)...", flush=True)
        hf_hub_download(REPO_SIGLIP, "model.safetensors", local_dir=PASTA_BELEZA,
                        revision="b6a8abdb7fbca2e68e04e5aa9f814b136e7d6e49")  # versão fixa (a testada)
    if not ARQ_CABECA.exists():
        tmp = ARQ_CABECA.with_suffix(".parcial")
        urllib.request.urlretrieve(URL_CABECA, tmp)
        tmp.replace(ARQ_CABECA)


def _modelo_beleza():
    """(SigLIP, cabeça), carregados uma vez (cerca de 10 s)."""
    if "m" not in _BELEZA:
        import timm
        import torch
        from safetensors.torch import load_file

        m = timm.create_model(REPO_SIGLIP.split("/")[1], pretrained=False, num_classes=0)
        faltam = m.load_state_dict(load_file(str(ARQ_SIGLIP)), strict=False).missing_keys
        if faltam:
            raise RuntimeError(f"modelo de beleza incompleto ({len(faltam)} partes faltando)")
        m.eval()
        cab = torch.nn.Sequential(torch.nn.Linear(1152, 1024), torch.nn.Dropout(0.5), torch.nn.Linear(1024, 128),
                                  torch.nn.Dropout(0.5), torch.nn.Linear(128, 64), torch.nn.Dropout(0.5),
                                  torch.nn.Linear(64, 16), torch.nn.Dropout(0.2), torch.nn.Linear(16, 1))
        sd = torch.load(ARQ_CABECA, map_location="cpu", weights_only=True)
        cab.load_state_dict({k.replace("scoring_head.", ""): v for k, v in sd.items()})
        cab.eval()
        torch.set_num_threads(os.cpu_count() or 4)
        _BELEZA["m"] = (m, cab)
    return _BELEZA["m"]


def nota_beleza(img) -> float:
    """Nota de beleza da foto inteira (cerca de 1 a 10; ~1,8 s por foto no processador)."""
    import torch
    from PIL import Image

    m, cab = _modelo_beleza()
    im = img.convert("RGB").resize((384, 384), Image.BICUBIC)  # como o SiglipImageProcessor
    x = torch.from_numpy(np.asarray(im, dtype=np.float32) / 255.0).permute(2, 0, 1)[None]
    x = (x - 0.5) / 0.5
    with torch.inference_mode():
        e = m(x)
        e = e / e.norm(dim=-1, keepdim=True)
        return float(cab(e).squeeze())

LADO = 512  # tamanho padrão do assunto para medir a nitidez
MARGEM = 0.15  # folga que o recorte da ave tem de cada lado (identificar.recortar_aves)
# Limites da nota de qualidade (0 a 1) para 1, 2, 3, 4 e 5 estrelas (abaixo do 1º = 0: provável descarte, ~5% das fotos)
LIMITES = [0.34, 0.46, 0.64, 0.76, 0.85]
NOTA_MIN_RARA = 3
RARA_REGISTROS = 50  # espécie com menos registros que isso no estado (GBIF) é rara no local
MIN_EXEMPLOS = 3  # correções da pessoa para mexer num limite
ARQ_APRENDIZADO = "aprendizado_estrelas.json"
APRENDER = False  # aprender com as estrelas baixadas pela pessoa: desligado por enquanto (testar mais adiante)


# ---------------------------------------------------------------- medir
def _cinza(img, lado: int = LADO) -> np.ndarray:
    import cv2

    a = np.asarray(img.convert("L"), dtype=np.float32) / 255.0
    h, w = a.shape
    k = lado / max(h, w)
    if abs(k - 1) > 0.01:
        a = cv2.resize(a, (max(1, round(w * k)), max(1, round(h * k))),
                       interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
    return a


def medir(img, com_margem: bool) -> dict:
    """Medidas do assunto. `img`: o recorte (com a folga de MARGEM) ou a foto inteira (com_margem=False)."""
    import cv2

    g = _cinza(img)
    h, w = g.shape
    if com_margem:  # só o miolo: a ave, sem a folga de fundo
        fx, fy = round(w * MARGEM / (1 + 2 * MARGEM)), round(h * MARGEM / (1 + 2 * MARGEM))
        g = g[fy:h - fy or None, fx:w - fx or None]
    h, w = g.shape
    suave = cv2.GaussianBlur(g, (0, 0), 0.8)  # tira um pouco do ruído antes de medir os detalhes
    lap = cv2.Laplacian(suave, cv2.CV_32F, ksize=3)
    # Blocos de 32 px: a nitidez vale pelos trechos mais nítidos (olho, penas), não pelo fundo desfocado
    b = 32
    energias, rel = [], []
    for y in range(0, max(1, h - b + 1), b):
        for x in range(0, max(1, w - b + 1), b):
            bl, gl = lap[y:y + b, x:x + b], g[y:y + b, x:x + b]
            dp = float(gl.std())
            if dp < 0.02:  # bloco liso (céu, parede): não diz nada da nitidez
                continue
            e = float((bl * bl).mean())
            energias.append(e)
            rel.append(e / (dp * dp + 0.001))
    if energias:
        k = max(3, len(energias) // 10)
        energia = float(np.mean(sorted(energias)[-k:]))
        relativa = float(np.mean(sorted(rel)[-k:]))
    else:
        energia = relativa = 0.0
    return {"energia": energia, "relativa": relativa,
            "brilho": float(g.mean()), "estouro": float((g >= 0.98).mean()), "escuro": float((g <= 0.02).mean()),
            "contraste": float(g.std())}


def nota_qualidade(m: dict, area: float | None) -> float:
    """Junta as medidas numa nota de 0 a 1 (sem a raridade)."""
    # nitidez: escala logarítmica da energia dos detalhes (calibrada nas fotos de teste)
    nit = np.clip((np.log10(m["energia"] + 1e-9) + 2.5) / 1.5, 0, 1)
    luz = 1.0 - min(1.0, 4 * m["estouro"] + 3 * m["escuro"]) * 0.6 - max(0.0, abs(m["brilho"] - 0.45) - 0.25) * 1.2
    if area is None:  # foto inteira (sem marcação): o tamanho não conta
        return float(np.clip(0.8 * nit + 0.2 * max(0.0, luz), 0, 1))
    tam = float(np.clip((np.log10(max(area, 1e-5)) + 2.7) / 2.0, 0, 1))  # 0,2% da foto → 0; 20% → 1
    return float(np.clip(0.6 * nit + 0.15 * max(0.0, luz) + 0.25 * tam, 0, 1))


def estrelas_da_nota(q: float, limites: list[float]) -> int:
    return sum(1 for t in limites if q >= t)


# ---------------------------------------------------------------- imagem do assunto
def assunto(saida: Path, f: dict, ave: dict | None):
    """(imagem PIL, com_margem, área do assunto na foto ou None) a partir das imagens do catálogo."""
    from PIL import Image

    cx = (ave or {}).get("caixa")
    if ave and ave.get("recorte") and (saida / ave["recorte"]).exists():
        img = Image.open(saida / ave["recorte"])
        img.load()
    else:
        p = saida / (f.get("previa") or "")
        if not f.get("previa") or not p.exists():
            return None
        img = Image.open(p)
        img.load()
        if cx:  # ave marcada à mão (sem recorte): corta da prévia, com a mesma folga
            x1, y1, x2, y2 = cx
            mw, mh = (x2 - x1) * MARGEM, (y2 - y1) * MARGEM
            box = [max(0, x1 - mw) * img.width, max(0, y1 - mh) * img.height,
                   min(1, x2 + mw) * img.width, min(1, y2 + mh) * img.height]
            if box[2] - box[0] < 8 or box[3] - box[1] < 8:
                return None
            img = img.crop(tuple(round(v) for v in box))
            return img, True, (x2 - x1) * (y2 - y1)  # a caixa à mão é a própria ave (sem folga)
        return img, False, None
    if not cx:
        return img, False, None
    x1, y1, x2, y2 = cx  # a caixa guardada já inclui a folga
    area = (x2 - x1) * (y2 - y1) / (1 + 2 * MARGEM) ** 2
    return img, True, area


# ---------------------------------------------------------------- aprender
def arq_aprendizado() -> Path:
    return catalogo.PASTA_CATALOGO / ARQ_APRENDIZADO


def anotar_correcao(caminho: str, auto: dict, pessoa: int):
    """A pessoa baixou uma estrela dada pelo programa: guarda o exemplo."""
    if not APRENDER:
        return
    linha = {"caminho": caminho, "q": auto.get("q"), "programa": auto.get("n"), "pessoa": pessoa,
             "em": datetime.now().isoformat(timespec="seconds")}
    arq = arq_aprendizado()
    arq.parent.mkdir(parents=True, exist_ok=True)
    tmp = arq.with_name(arq.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(exemplos() + [linha], ensure_ascii=False, indent=1), encoding="utf-8")
    catalogo.trocar_arquivo(tmp, arq)


def exemplos() -> list[dict]:
    try:
        d = json.loads(arq_aprendizado().read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def limites_aprendidos() -> list[float]:
    """LIMITES ajustados pelas correções: se fotos com nota q foram baixadas para u estrelas, o limite
    da estrela u+1 (e acima) sobe para além dessas notas (o 3º maior exemplo, para um engano só não
    mudar tudo). Sem correções suficientes, ficam os LIMITES."""
    lim = list(LIMITES)
    if not APRENDER:
        return lim
    ex = [(float(x["q"]), int(x["pessoa"])) for x in exemplos() if x.get("q") is not None and x.get("pessoa") is not None]
    for i in range(len(lim)):
        estrela = i + 1  # lim[i] = limite para ganhar `estrela`
        qs = sorted(q for q, u in ex if 0 <= u < estrela)
        if len(qs) >= MIN_EXEMPLOS:
            lim[i] = max(lim[i], min(0.99, qs[-MIN_EXEMPLOS] + 0.01))
    for i in range(1, len(lim)):  # continuam em ordem
        lim[i] = max(lim[i], lim[i - 1] + 0.01)
    return lim


# ---------------------------------------------------------------- raridade
_REGISTROS: dict = {}


def registros_no_estado(uf: str | None) -> dict:
    """{nome científico: registros no estado} da lista do GBIF (já baixada na identificação)."""
    if uf not in _REGISTROS:
        import csv

        from localidade import PASTA_DADOS
        arq = PASTA_DADOS / (f"gbif_aves_{uf.upper()}.csv" if uf else "gbif_aves_BR.csv")
        try:
            with open(arq, encoding="utf-8") as fh:
                _REGISTROS[uf] = {l["especie"]: int(l["registros"]) for l in csv.DictReader(fh, delimiter=";")}
        except (OSError, ValueError, KeyError):
            _REGISTROS[uf] = {}
    return _REGISTROS[uf]


def especies_no_acervo(fora_de: set[str], tax) -> set[str]:
    """Espécies que já aparecem no acervo FORA das pastas `fora_de` (caminhos em minúsculas):
    confirmadas no catálogo e as que estão nas tags dos .xmp já lidos (cache_xmp)."""
    from taxonomia import especie_das_tags

    out = set()
    fora = tuple(p.rstrip("\\/") + os.sep for p in fora_de)
    for arq in (catalogo.PASTA_CATALOGO / "pastas").glob("*/resultados.json"):
        p = (catalogo.pasta_do_resultado(arq) or "").lower()
        if not p or (p + os.sep).startswith(fora) or p in fora_de:
            continue
        for nome in ("confirmacoes.json", "aves_extras.json"):
            try:
                d = json.loads((arq.parent / nome).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            decs = d.values() if nome == "confirmacoes.json" else [x for v in d.values() for x in (v or {}).values()]
            out.update(x["cientifico"] for x in decs if (x or {}).get("status") == "confirmada" and x.get("cientifico"))
    try:
        cache = json.loads((catalogo.PASTA_CATALOGO / "cache_xmp.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    vistos = {}
    for c, v in cache.items():
        if c.startswith(fora) or not isinstance(v, list) or len(v) < 3:
            continue
        tags = (v[2] or {}).get("tags") or []
        folhas = tuple(sorted(t for t in tags if "(" in t))  # só as tags com "(científico)" podem ser espécie
        if not folhas:
            continue
        if folhas not in vistos:
            e = especie_das_tags(list(folhas), tax)
            vistos[folhas] = e.get("cientifico") if e else None
        if vistos[folhas]:
            out.add(vistos[folhas])
    return out


def raridade(e: dict, registros: dict, acervo: set | None) -> str | None:
    """"local" (poucos registros no estado), "acervo" (1º registro: não aparece no resto do acervo) ou None."""
    cient = (e or {}).get("cientifico")
    if not cient:
        return None
    if registros:
        n = registros.get(cient)
        if n is None and e.get("cientifico_modelo"):
            n = registros.get(e["cientifico_modelo"])
        if (n or 0) < RARA_REGISTROS:
            return "local"
    if acervo is not None and cient not in acervo:
        return "acervo"
    return None
