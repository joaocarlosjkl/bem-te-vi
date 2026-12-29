"""
Bem-te-vi: catálogo de fotos — identificar.

Para cada foto da pasta:
  1. lê a prévia JPEG embutida no RAW (CR3/NEF...) ou abre o JPG;
  2. procura aves com YOLO (classe "bird" do COCO) e recorta a maior;
  3. pede ao BioCLIP 2 as espécies mais prováveis, priorizando as da localidade
     (estado -> Brasil -> "fora do esperado");
  4. grava na pasta de saída: recortes, prévias, resultados.csv, resultados.json
     (lido pela tela de confirmação) e relatorio.html.

NÃO altera nada na pasta das fotos.

Uso:
  python identificar.py "<pasta>"                      (pergunta a localidade)
  python identificar.py "<pasta>" --local "Leandro Ferreira"
  python identificar.py "<pasta>" --estado MG --limite 20
"""

import argparse
import csv
import html
import io
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import os

# Instalado (Python junto do programa): o modelo BioCLIP fica em modelos\, dentro da pasta do
# programa (sai junto ao desinstalar). Tem que vir antes de qualquer import do huggingface.
if (Path(__file__).parent / "python").is_dir():
    os.environ.setdefault("HF_HOME", str(Path(__file__).parent / "modelos"))


def _modelo_ja_baixado() -> bool:
    """O BioCLIP já está no cache do huggingface (então não precisa perguntar nada à internet)."""
    hub = os.environ.get("HF_HUB_CACHE") or os.path.join(
        os.environ.get("HF_HOME") or os.path.join(Path.home(), ".cache", "huggingface"), "hub")
    # o arquivo grande (1,7 GB) inteiro: num download interrompido só os pequenos já chegaram
    return any(a.stat().st_size > 1_000_000_000 for a in (Path(hub) / "models--imageomics--bioclip-2" / "snapshots").glob("*/*") if a.is_file())


# Modelo já baixado: funciona sem internet e não perde tempo conferindo versão no site do modelo.
# Tem que vir antes de qualquer import do huggingface (ele lê isso ao ser importado).
# SÓ quando este arquivo é o programa rodando (a identificação): importado pelo programa principal, isso
# deixava o programa todo "sem internet" e o download dos módulos (Objetos, Cenas, Estrelas) falhava.
if __name__ == "__main__" and _modelo_ja_baixado():
    os.environ.setdefault("HF_HUB_OFFLINE", "1")

from PIL import Image

# Fotos de celular de 200 megapixels (16320x12240) passam do limite padrão do Pillow (179 Mpx, proteção contra
# arquivo malicioso) e ficavam sem prévia e sem identificação: limite de 1 bilhão de pixels
Image.MAX_IMAGE_PIXELS = 1_000_000_000

# O ultralytics instala pacotes sozinho quando acha que falta algum: aqui nunca (o ambiente é o do programa)
os.environ.setdefault("YOLO_AUTOINSTALL", "False")

import deteccao
from catalogo import EXT_JPG, EXT_RAW, pasta_dados
COCO_BIRD = 14  # índice da classe "bird" no COCO
ROTACAO_RAW = {3: 180, 5: 90, 6: 270}  # rawpy sizes.flip -> graus (sentido anti-horário do PIL)


def abrir_imagem(caminho: Path, reduzir: int | None = None) -> Image.Image:
    """Abre a foto (só leitura). Para RAW usa a prévia JPEG embutida (rápido e suficiente).

    `reduzir`: tamanho aproximado desejado; o JPEG já é lido reduzido (bem mais rápido,
    usado nas miniaturas). None = tamanho cheio (usado na identificação).
    """
    ext = caminho.suffix.lower()
    if ext in EXT_JPG:
        from PIL import ImageOps

        im = Image.open(caminho)
        if reduzir:
            im.draft("RGB", (reduzir, reduzir))
        return ImageOps.exif_transpose(im).convert("RGB")
    import rawpy

    with rawpy.imread(str(caminho)) as raw:
        flip = raw.sizes.flip
        try:
            thumb = raw.extract_thumb()
            if thumb.format == rawpy.ThumbFormat.JPEG:
                img = Image.open(io.BytesIO(thumb.data))
                if reduzir:
                    img.draft("RGB", (reduzir, reduzir))
                img = img.convert("RGB")
            else:
                img = Image.fromarray(thumb.data).convert("RGB")
        except (rawpy.LibRawNoThumbnailError, rawpy.LibRawUnsupportedThumbnailError):
            return Image.fromarray(raw.postprocess(half_size=True)).convert("RGB")
    if flip in ROTACAO_RAW:
        img = img.rotate(ROTACAO_RAW[flip], expand=True)
    # A prévia embutida traz a marca de orientação da câmera; a foto já foi girada acima. Sem tirar a marca, o
    # detector (ultralytics) girava de novo: em foto vertical as marcações saíam fora do lugar.
    img.info.pop("exif", None)
    return img


def detectar(detector, img: Image.Image, conf_min: float) -> list[tuple[list, float]]:
    """Aves na foto: [([x1, y1, x2, y2] na foto original, confiança), ...].

    O detector trabalha com a imagem em 640 px e, ao reduzir uma foto de 6000 px de uma vez, sem
    suavizar, as aves pequenas somem. Por isso a foto é reduzida antes, com suavização, para 1600 px.
    Se nada for achado, ou só aves pequenas (a maior com menos de 2% da foto: pode haver outras),
    2ª tentativa com a imagem maior (1280 px): ~1 s a mais, só nessas fotos. Vale a que achou mais aves.
    """
    def rodar(lado: int, tam: int):
        menor = deteccao.reduzida(img, lado)
        esc = img.width / menor.width
        res = detector.predict(menor, classes=[deteccao.PESSOA, COCO_BIRD], conf=conf_min, imgsz=tam, verbose=False)[0]
        achadas = [([v * esc for v in cx], cf, int(k)) for cx, cf, k in
                   zip(res.boxes.xyxy.tolist(), res.boxes.conf.tolist(), res.boxes.cls.tolist())] if res.boxes is not None else []
        if tam == 640:  # as pessoas servem para conferir os rostos (rostos.py)
            deteccao.guardar_pessoas(img, [cx + [cf] for cx, cf, k in achadas
                                           if k == deteccao.PESSOA and cf >= deteccao.CONF_PESSOA])
        return [(cx, cf) for cx, cf, k in achadas if k == COCO_BIRD]

    a = rodar(1600, 640)
    area = lambda c: max(0.0, c[2] - c[0]) * max(0.0, c[3] - c[1])
    if a and max(area(c) for c, _ in a) >= AREA_AVE_PEQUENA * img.width * img.height:
        return a
    b = rodar(1280, 1280)
    return b if len(b) > len(a) else a


SEQ_MIN = 0.4  # 1ª sugestão da média da sequência abaixo disso: a sequência não vale (cada foto por si)
AREA_AVE_PEQUENA = 0.02  # fração da foto: abaixo disso, a detecção tenta de novo com a imagem maior


PERTO_DA_MELHOR = 0.85


def recortar_aves(detector, img: Image.Image, conf_min: float, conf_extra: float = 0.40,
                  area_min: float = 0.10, max_aves: int = 10, margem: float = 0.15):
    """Recorta as aves da foto, da maior para a menor: [(recorte, confiança, caixa), ...].
    Sem ave detectada: [(img, None, None)] (a foto inteira vai para o classificador).

    Folha, galho e terra às vezes passam por ave com certeza baixa e caixa grande: havendo alguma ave com
    certeza >= conf_extra, as abaixo disso saem. A principal é a maior entre as de certeza parecida com a
    da melhor (PERTO_DA_MELHOR); as maiores e menos certas viram extras. As outras entram se: confiança >= conf_extra, área >= area_min
    da área da maior (ignora as minúsculas do fundo) e não estão quase dentro de outra já
    aceita (o detector às vezes marca a mesma ave duas vezes).
    """
    itens = detectar(detector, img, conf_min)
    if not itens:
        return [(img, None, None)]
    area = lambda c: max(0.0, c[2] - c[0]) * max(0.0, c[3] - c[1])
    melhor = max(cf for _, cf in itens)
    if melhor >= conf_extra:  # com a melhor ave também pouco certa (contraluz, longe), aceita um pouco menos
        conf_extra = min(conf_extra, max(0.35, 0.6 * melhor))
        itens = [x for x in itens if x[1] >= conf_extra]
    itens = sorted(itens, key=lambda x: area(x[0]), reverse=True)
    principal = next(x for x in itens if x[1] >= PERTO_DA_MELHOR * melhor)
    aceitas = [principal]
    for cx, conf in itens:
        if cx is principal[0]:
            continue
        if len(aceitas) >= max_aves or conf < conf_extra or area(cx) < area_min * area(aceitas[0][0]):
            continue
        dentro = False
        for ax, _ in aceitas:
            inter = [max(cx[0], ax[0]), max(cx[1], ax[1]), min(cx[2], ax[2]), min(cx[3], ax[3])]
            # a nova quase toda dentro de uma aceita, ou uma aceita (não minúscula) quase toda dentro da nova:
            # a mesma ave marcada duas vezes (a corruíra com uma caixa justa e outra larga)
            if area(inter) > 0.6 * area(cx) or (area(inter) > 0.8 * area(ax) and area(ax) >= 0.3 * area(cx)):
                dentro = True
                break
        if not dentro:
            aceitas.append((cx, conf))
    out = []
    for (x1, y1, x2, y2), conf in aceitas:
        w, h = x2 - x1, y2 - y1
        x1, y1 = max(0, x1 - w * margem), max(0, y1 - h * margem)
        x2, y2 = min(img.width, x2 + w * margem), min(img.height, y2 + h * margem)
        caixa = (int(x1), int(y1), int(x2), int(y2))
        out.append((img.crop(caixa), conf, caixa))
    return out


# Detector dos outros grupos (mamíferos, insetos, plantas, fungos...): YOLOE "sem texto" da Ultralytics
# (mesma licença do YOLO das aves), com vocabulário próprio de ~4.500 tipos; só os de ser vivo contam
# (grupos.ROTULOS_DETECTOR). As aves continuam com o detector de sempre.
YOLOE_MODELO = "yoloe-11l-seg-pf.pt"
# Nada achado pelos detectores: a foto inteira só vira marcação de outro grupo se o modelo tiver
# esta certeza do grupo. Medido em 07/12: paisagens e pessoas com verde atrás ficam em 0,3–0,7;
# planta/fungo/bicho que ocupa a foto, quase sempre acima de 0,8.
FOTO_INTEIRA_MIN = 0.80
# Marcação cuja 1ª sugestão tem chance abaixo disto não é mostrada (nos testes, as
# abaixo de 2% nos outros grupos e de ~20% nas aves eram céu, pedra, galho, teia...).
MIN_MARCA_OUTROS = 0.02
MIN_MARCA_AVE = 0.12

# Modelos já carregados neste processo. No modo residente (--residente) o processo fica aberto entre
# uma pasta e outra, e as pastas seguintes não carregam tudo de novo.
_MODELOS: dict = {}


def _modelo(chave, fazer):
    if chave not in _MODELOS:
        _MODELOS[chave] = fazer()
    return _MODELOS[chave]


def _yolo(classe, arq: str):
    """YOLO/YOLOE já carregado ou carregado agora. O pybioclip liga TORCH_FORCE_WEIGHTS_ONLY_LOAD ao ser
    importado, e isso impede o torch de abrir o arquivo do Ultralytics: no modo residente o bioclip pode
    já estar importado (pasta anterior), então a variável sai enquanto o detector carrega."""
    def fazer():
        antes = os.environ.pop("TORCH_FORCE_WEIGHTS_ONLY_LOAD", None)
        try:
            return classe(arq)
        finally:
            if antes is not None:
                os.environ["TORCH_FORCE_WEIGHTS_ONLY_LOAD"] = antes
    return _modelo((classe.__name__, arq), fazer)


def _bioclip():
    from bioclip_aves import classificador

    return _modelo("bioclip", classificador)


def yolo_aves():
    """O YOLO das aves (também vê pessoas), para conferir os rostos. Já fica carregado quando há aves pedidas."""
    from ultralytics import YOLO

    return _yolo(YOLO, str(Path(__file__).parent / "yolo11x.pt"))


def detectar_outros(detector, img: Image.Image, ids: list[int], aves: list, conf_min: float = 0.25,
                    maximo: int = 10, area_min: float = 0.10, margem: float = 0.10):
    """Seres vivos que não são aves: [(recorte, confiança, caixa, rótulo), ...], do maior para o menor.
    Fica de fora o que cai em cima de uma ave já achada (`aves`: caixas na foto original)."""
    from grupos import ROTULOS_DETECTOR

    rotulos = deteccao.nomes(detector)
    meus = {rotulos[i] for i in ids}
    area = lambda c: max(0.0, c[2] - c[0]) * max(0.0, c[3] - c[1])
    inter = lambda a, b: area([max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])])
    itens = [x for x in deteccao.caixas_yoloe(detector, img) if x[1] >= conf_min and x[2] in meus]
    itens.sort(key=lambda x: area(x[0]), reverse=True)
    # Moldura: caixa do tamanho da foto ("orange tree" 98-100%), que escondia a flor, o fruto ou o bicho achados
    # dentro dela. Havendo algo dentro, vale o de dentro; a moldura fica guardada (ver arrumar_plantas).
    moldura = next((x for x in itens if area(x[0]) >= MOLDURA * img.width * img.height), None)
    dentro = [x for x in itens if MOLDURA * img.width * img.height > area(x[0])]
    if moldura and dentro:
        itens = sorted(sorted(dentro, key=lambda x: -x[1])[:6], key=lambda x: area(x[0]), reverse=True)
    img._bemtevi["moldura"] = moldura if moldura and dentro and not aves else None
    aceitas = []
    for cx, cf, rot in itens:
        if ROTULOS_DETECTOR.get(rot) == "aves" and aves:
            continue
        if any(inter(cx, a) > 0.5 * min(area(cx), area(a)) for a in aves):
            continue
        if aceitas and area(cx) < area_min * area(aceitas[0][0]):
            continue
        if any(inter(cx, a[0]) > 0.6 * area(cx) for a in aceitas):
            continue
        aceitas.append((cx, cf, rot))
        if len(aceitas) >= maximo:
            break
    out = []
    for (x1, y1, x2, y2), cf, rot in aceitas:
        w, h = x2 - x1, y2 - y1
        caixa = (int(max(0, x1 - w * margem)), int(max(0, y1 - h * margem)),
                 int(min(img.width, x2 + w * margem)), int(min(img.height, y2 + h * margem)))
        if caixa[2] <= caixa[0] or caixa[3] <= caixa[1]:  # fora da foto: não derruba a foto inteira
            continue
        out.append((img.crop(caixa), cf, caixa, rot))
    return out


MOLDURA = 0.85          # caixa de outro grupo com esta parte da foto = "a foto toda"
MESMA_PLANTA = 0.80     # semelhança dos recortes para duas flores/frutos serem da mesma planta
# Bicho na foto toda (sem um bicho recortado): nas revisões, nenhuma certa abaixo de 0,13; eram carro, parede, fachada...
MIN_BICHO_FOTO_TODA = 0.12
MIN_FOTO_TODA = 0.09    # planta na foto toda: chance mínima da 1ª sugestão (paisagem fica abaixo)
PLANTAS = ("plantas", "fungos")


def arrumar_plantas(marcas: list, img: Image.Image, geral) -> list:
    """Flores, frutos e folhas da mesma planta viram UMA marcação (cada coco do cacho era uma espécie).

    `marcas`: [{rec, conf, caixa, rot, vetor}]. Planta/fungo com o mesmo tipo visto pelo detector, ou muito
    parecidos, juntam-se num quadrado só, e a sugestão sai da média deles. Se o detector também tinha visto a
    planta na foto toda (moldura), vale a sugestão mais certa entre as duas; sem nada que preste dentro dela, volta a ser a marcação."""
    from grupos import ROTULOS_DETECTOR

    moldura = getattr(img, "_bemtevi", {}).get("moldura")
    for m in marcas:
        m["g"] = geral.grupo_sem_aves(m["vetor"], ROTULOS_DETECTOR.get(m["rot"]))
    plantas = sorted((m for m in marcas if m["g"] in PLANTAS), key=lambda m: -(m["conf"] or 0))
    resto = [m for m in marcas if m["g"] not in PLANTAS]
    juntos = []
    tam = lambda c: (c[2] - c[0]) * (c[3] - c[1])
    uniao = lambda ms: (min(x["caixa"][0] for x in ms), min(x["caixa"][1] for x in ms),
                        max(x["caixa"][2] for x in ms), max(x["caixa"][3] for x in ms))
    for m in plantas:
        for j in juntos:
            # longe uma da outra (o quadrado das duas seria quase só fundo): ficam separadas
            if tam(uniao(j + [m])) <= 4 * sum(tam(x["caixa"]) for x in j + [m]) and any((m["rot"] and m["rot"] == x["rot"]) or float(m["vetor"] @ x["vetor"]) >= MESMA_PLANTA for x in j):
                j.append(m)
                break
        else:
            juntos.append([m])
    if moldura:
        juntos = [j for k, j in enumerate(juntos) if k == 0 or j[0]["conf"] >= 0.5]
        # bicho achado dentro da moldura com pouca certeza (do detector e da espécie) era galho ou folha
        resto = [m for m in resto if (m["conf"] or 0) >= 0.5 or geral.sugerir(m["vetor"], 1)[0]["score"] >= 0.3]
        cx = tuple(int(v) for v in moldura[0])
        rec = deteccao.reduzida(img)
        v = geral.vetor(rec)
        inteira = {"rec": rec, "conf": moldura[1], "caixa": cx, "rot": moldura[2], "vetor": v}
        if not juntos and not resto:
            return [inteira]
    out = []
    for j in juntos:
        m = dict(j[0])
        if len(j) > 1:
            m["caixa"] = uniao(j)
            m["rec"] = img.crop(m["caixa"])
        vs = [x["vetor"] for x in j[:4]]
        if len(vs) > 1:
            m["vetores"] = vs
        if moldura and len(juntos) == 1 and not resto and geral.grupo_sem_aves(v) in PLANTAS:
            # às vezes a planta se reconhece melhor pela foto toda que pela flor: vale a mais certa
            a, b = geral.sugerir(vs if len(vs) > 1 else vs[0], 1), geral.sugerir(v, 1)
            if b[0]["score"] > a[0]["score"]:
                m["vetor"] = v
                m.pop("vetores", None)
        out.append(m)
    return sem_dentro(resto + out, geral)


def sem_dentro(marcas: list, geral) -> list:
    """Mesmo bicho/planta marcado duas vezes, uma caixa dentro da outra (a abelha, a planta com a flor):
    do mesmo grupo e a menor >= 70% dentro da maior, fica a marcação em que a espécie sai mais certa.
    Bicho bem menor que o outro (inseto num boi) continua; planta dentro de planta sai sempre."""
    tam = lambda c: max(0.0, c[2] - c[0]) * max(0.0, c[3] - c[1])
    nota = lambda m: geral.sugerir(m.get("vetores") or m["vetor"], 1)[0]["score"]
    ms = sorted(marcas, key=lambda m: -tam(m["caixa"]))
    fora = set()
    for i, a in enumerate(ms):
        for j in range(i + 1, len(ms)):
            b = ms[j]
            if i in fora or j in fora or a.get("g") != b.get("g") or not a["caixa"] or not b["caixa"]:
                continue
            ca, cb = a["caixa"], b["caixa"]
            inter = tam([max(ca[0], cb[0]), max(ca[1], cb[1]), min(ca[2], cb[2]), min(ca[3], cb[3])])
            if inter < 0.7 * tam(cb) or (a["g"] not in PLANTAS and tam(cb) < 0.3 * tam(ca)):
                continue
            fora.add(j if nota(a) >= nota(b) else i)
    return [m for k, m in enumerate(ms) if k not in fora]


def sobra_perto_da_ave(m: dict, top: list, ave: dict) -> bool:
    """Foto de ave: os outros achados quase sempre são folha, galho ou sujeira. `ave`: {area} da maior ave certa.
    Compara os tamanhos (bicho ou planta minúsculos perto da ave não fazem sentido) e pede mais certeza."""
    cx = m["caixa"]
    area = (cx[2] - cx[0]) * (cx[3] - cx[1])
    if top and top[0].get("grupo") == "mamiferos":
        return area < ave["area"]  # boi e cavalo com a garça nas costas ficam
    return area < 0.2 * ave["area"] or (m["conf"] or 0) < 0.6 or not top or top[0].get("score", 0) < 0.3


class Sugestor:
    """BioCLIP 2 restrito a aves, com prioridade para as listas de localidade.

    Ordem: espécies do estado -> espécies do Brasil -> qualquer ave ("fora do esperado").
    Uma lista é usada se a soma das probabilidades das espécies dela passar de `limiar`.
    """

    def __init__(self, classificador, listas: list[tuple[str, set]], limiar: float, conf_fora: float):
        import torch

        self.torch = torch
        self.clf = classificador
        nomes = classificador.txt_names  # [[reino, filo, classe, ordem, família, gênero, epíteto], comum]
        idx_aves = [i for i, n in enumerate(nomes) if n[0][2] == "Aves"]
        self.idx_aves = torch.tensor(idx_aves)
        self.especies = [f"{nomes[i][0][-2]} {nomes[i][0][-1]}" for i in idx_aves]
        self.comuns = [nomes[i][1] for i in idx_aves]
        self.ordens = [nomes[i][0][3] for i in idx_aves]
        self.familias = [nomes[i][0][4] for i in idx_aves]
        self.listas = []
        for rotulo, conjunto in listas:
            pos = [j for j, e in enumerate(self.especies) if e in conjunto]
            if pos:
                print(f"  Lista de aves pronta: {rotulo}")
                self.listas.append((rotulo, torch.tensor(pos)))
        self.limiar = limiar
        self.conf_fora = conf_fora

    def analisar(self, img):
        """Devolve (p, eh_ave, vetor): probabilidades entre as aves, se o modelo viu uma ave,
        e o vetor normalizado da imagem (usado para comparar fotos seguidas)."""
        with self.torch.no_grad():
            vetor = self.clf.create_image_features([self.clf.ensure_rgb_image(img)], normalize=True)
            probs = self.clf.create_probabilities(vetor, self.clf.get_txt_embeddings()).detach().cpu()[0]
        # Com o classificador só de aves (bioclip_aves.py) não dá para saber: fica None
        eh_ave = (self.clf.txt_names[int(probs.argmax())][0][2] == "Aves"
                  if len(self.idx_aves) < len(self.clf.txt_names) else None)
        p = probs[self.idx_aves]
        return p / p.sum(), eh_ave, vetor.detach().cpu()[0]

    def sugerir(self, img, k: int) -> dict:
        p, eh_ave, _ = self.analisar(img)
        return {"eh_ave": eh_ave, **self.escolher(p, k)}

    def escolher(self, p, k: int) -> dict:
        """Aplica as listas de localidade às probabilidades `p` (de uma foto ou da média de uma sequência)."""
        rotulo, pos = "fora do esperado", None
        for r, idx in self.listas:
            if p[idx].sum() >= self.limiar:
                rotulo, pos = r, idx
                break
        q = p if pos is None else self.torch.zeros_like(p).index_copy_(0, pos, p[pos])
        massa = float(q.sum())
        top = (q / massa).topk(k)

        # Ave de fora da lista escolhida, mas com o modelo muito seguro: avisa (raridade?)
        alerta = None
        j = int(p.argmax())
        if pos is not None and j not in set(pos.tolist()) and p[j] >= self.conf_fora:
            alerta = self._item(j, float(p[j]))

        return {
            "lista": rotulo,
            "massa_lista": massa,
            "alerta_fora": alerta,
            "top": [self._item(int(i), float(s)) for s, i in zip(top.values, top.indices)],
        }

    def _item(self, j: int, score: float) -> dict:
        return {"cientifico": self.especies[j], "nome_en": self.comuns[j], "score": score,
                "ordem": self.ordens[j], "familia": self.familias[j]}


def escolher_local(args, fotos: list[Path], locais_gps: list[dict]) -> dict | None:
    """Localidade da pasta (para a lista de espécies e para as fotos sem GPS).

    --local / --estado; senão, se a maioria das fotos tem GPS, o município mais comum;
    senão pergunta (Enter = sem local, lista do Brasil).
    """
    from collections import Counter

    from localidade import resolver_local

    if args.estado:
        return resolver_local(args.estado) or sys.exit(f"Estado desconhecido: {args.estado}")
    if (args.local is None or args.local_herdado) and locais_gps and len(locais_gps) >= len(fotos) / 2:
        rot, _ = Counter(l["rotulo"] for l in locais_gps).most_common(1)[0]
        local = next(l for l in locais_gps if l["rotulo"] == rot)
        print(f"Localidade pelo GPS das fotos: {local['rotulo']} ({len(locais_gps)} de {len(fotos)} fotos com GPS)")
        return local
    texto = args.local
    # Pela tela (--sem-perguntas) não há quem responda; no Windows, isatty() engana com stdin nulo
    if texto is None and not args.sem_perguntas and sys.stdin.isatty():
        while True:
            try:
                texto = input("Localidade das fotos (cidade ou estado; Enter = sem local, lista do Brasil): ").strip()
            except EOFError:
                texto = ""
            if not texto or resolver_local(texto):
                break
            print("  Não reconheci. Tente de novo (ex.: Leandro Ferreira, MG, Minas Gerais).")
    if texto:
        local = resolver_local(texto)
        if not local:
            sys.exit(f"Localidade não reconhecida: {texto}")
        return dict(local, fonte="herdado") if args.local_herdado else local
    # O local não é deduzido do nome dos arquivos ou das pastas: dá muito engano
    # (ex.: "Serra Sagrada" viraria o município de Serra-ES). Sem GPS e sem local escolhido: lista do Brasil.
    print("Sem GPS e sem local escolhido: usando a lista do Brasil. Escolha o local na tela para melhorar.")
    return None


def controle_pela_tela(trabalhos=None):
    """Pausar/continuar pedidos pela tela do Bem-te-vi (linhas "pausar"/"continuar" no stdin).
    `trabalhos` (modo residente): fila que recebe cada pasta pedida (linha JSON) e None quando o stdin acaba.

    Devolve uma função para chamar antes de cada foto: espera enquanto estiver pausado.
    Se a tela fechar, o stdin acaba e a identificação para (não fica um processo perdido).
    """
    import os
    import threading

    # Tira o canal do stdin padrão: no Windows, um programa filho (ex.: exiftool) que herde
    # um canal com leitura pendente trava. Os filhos passam a receber uma entrada vazia.
    canal = open(os.dup(0), encoding="utf-8", errors="replace")
    nulo = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nulo, 0)
    os.close(nulo)
    if os.name == "nt":
        import ctypes
        import msvcrt

        ctypes.windll.kernel32.SetStdHandle(-10, msvcrt.get_osfhandle(0))  # STD_INPUT_HANDLE
    sys.stdin = open(os.devnull, encoding="utf-8")

    rodar = threading.Event()
    rodar.set()
    fim = threading.Event()

    def ler():
        for linha in canal:
            c = linha.strip()
            if c == "pausar":
                rodar.clear()
            elif c == "continuar":
                rodar.set()
            elif trabalhos is not None and c.startswith("{"):
                try:
                    trabalhos.put(json.loads(c))
                except ValueError:
                    print(f"Pedido inválido: {c[:80]}", flush=True)
            elif trabalhos is not None and c == "sair":
                break
        fim.set()
        rodar.set()
        if trabalhos is not None:
            trabalhos.put(None)

    threading.Thread(target=ler, daemon=True).start()

    def checar():
        if not rodar.is_set():
            print("Pausado.", flush=True)
            rodar.wait()
            if not fim.is_set():
                print("Continuando...", flush=True)
        if fim.is_set():
            sys.exit("A tela do Bem-te-vi foi fechada: identificação interrompida.")

    checar.rodar, checar.fim = rodar, fim
    return checar


FIM_RESIDENTE = "@@FIM"  # linha que o modo residente escreve ao terminar cada pasta: "@@FIM 0" (ok) ou "@@FIM 1"


def residente():
    """Fica aberto esperando pastas pelo stdin (uma linha JSON por pasta: {"args": [...]}, os mesmos
    argumentos da linha de comando). Os modelos carregam na 1ª pasta e ficam na memória para as próximas.
    "sair" ou o fim do stdin (a tela fechou) encerram o processo e liberam a memória."""
    import gc
    import queue
    import traceback

    trabalhos = queue.Queue()
    checar = controle_pela_tela(trabalhos)
    while True:
        pedido = trabalhos.get()
        if pedido is None:
            break
        checar.rodar.set()  # pausa não passa de uma pasta para a outra
        erro = 0
        try:
            main(pedido["args"], checar)
        except SystemExit as e:
            if e.code not in (None, 0):
                print(e.code if isinstance(e.code, str) else f"Erro {e.code}", flush=True)
                erro = 1
        except Exception:
            traceback.print_exc(file=sys.stdout)
            erro = 1
        print(f"{FIM_RESIDENTE} {erro}", flush=True)
        gc.collect()
        if checar.fim.is_set():
            break


def main(argv=None, checar=None):
    ap = argparse.ArgumentParser(description="Sugere a espécie de ave em cada foto de uma pasta.")
    ap.add_argument("pasta", type=Path, nargs="?", help="pasta com as fotos (se faltar, pergunta)")
    ap.add_argument("--saida", type=Path, default=None,
                    help="pasta de resultados (padrão: a área da pasta no catálogo, catalogo/pastas/...)")
    ap.add_argument("--limite", type=int, default=0, help="processar só as N primeiras fotos (0 = todas)")
    ap.add_argument("--top", type=int, default=10, help="quantas sugestões por marcação (a tela mostra 3 e rola para as outras)")
    ap.add_argument("--conf-ave", type=float, default=0.25, help="confiança mínima da detecção de ave")
    ap.add_argument("--conf-extra", type=float, default=0.40,
                    help="confiança mínima para contar uma 2ª, 3ª... ave na mesma foto")
    ap.add_argument("--yolo", default="yolo11x.pt", help="modelo YOLO (yolo11n.pt é mais rápido)")
    ap.add_argument("--local", help='localidade: cidade ou estado (ex.: "Leandro Ferreira", "MG")')
    ap.add_argument("--local-herdado", action="store_true",
                    help="o --local veio da pasta de cima (a maioria das fotos com GPS vale mais)")
    ap.add_argument("--estado", help="sigla do estado (ex.: MG); atalho para --local")
    ap.add_argument("--min-registros", type=int, default=5,
                    help="registros mínimos no GBIF para a espécie entrar numa lista (padrão: 5)")
    ap.add_argument("--limiar-lista", type=float, default=0.05,
                    help="usa a lista se a soma das probabilidades dela passar disso (padrão: 0.05)")
    ap.add_argument("--conf-fora", type=float, default=0.80,
                    help="avisa espécie fora da lista se o modelo tiver pelo menos essa confiança")
    ap.add_argument("--seg-seq", type=float, default=None,
                    help="segundos máximos entre fotos da mesma sequência (padrão: metadados.SEG_MAX)")
    ap.add_argument("--sim-seq", type=float, default=None,
                    help="semelhança mínima entre recortes da mesma sequência, 0 a 1 (padrão: metadados.SIM_MIN)")
    ap.add_argument("--sem-perguntas", action="store_true",
                    help="não perguntar nada (usado quando roda pela tela do Bem-te-vi)")
    ap.add_argument("--area-min", type=float, default=0.10,
                    help="2ª, 3ª... ave só conta se a área for pelo menos isto da área da maior")
    ap.add_argument("--so", action="append", help="refaz só esta foto (nome do arquivo) numa pasta já identificada; pode repetir")
    ap.add_argument("--lista", type=Path,
                    help="arquivo de texto com os nomes das fotos a identificar (uma por linha); usado pelos testes")
    ap.add_argument("--sem-juiz", action="store_true",
                    help="não conferir as marcações com os grupos instalados que não foram pedidos (testes)")
    ap.add_argument("--sem-memoria", action="store_true",
                    help="não usar a memória das confirmações (fotos que o usuário já confirmou)")
    ap.add_argument("--memoria-exclui-pasta", action="store_true",
                    help="a memória não usa as confirmações desta pasta (teste de acerto honesto)")
    ap.add_argument("--novas", action="store_true",
                    help="identifica só as fotos que entraram depois (pasta já identificada); o resto fica")
    ap.add_argument("--sensivel", action="store_true",
                    help="detecção mais sensível (aves pequenas/escondidas); usado ao refazer uma foto")
    ap.add_argument("--refazer-grupos", action="store_true",
                    help="com --acrescentar: identifica de novo os grupos pedidos mesmo já feitos (troca as marcações deles)")
    ap.add_argument("--acrescentar", action="store_true",
                    help="pasta já identificada: procura SÓ os --grupos novos e acrescenta; o que já existe fica")
    ap.add_argument("--grupos", default="aves",
                    help="o que procurar, separado por vírgula (ex.: aves,mamiferos,plantas); padrão: aves")
    ap.add_argument("--controle", action="store_true",
                    help="aceitar pausar/continuar pelo stdin (usado pela tela do Bem-te-vi)")
    args = ap.parse_args(argv)
    checar_pausa = checar or (controle_pela_tela() if args.controle else (lambda: None))
    import metadados

    args.seg_seq = metadados.SEG_MAX if args.seg_seq is None else args.seg_seq
    args.sim_seq = metadados.SIM_MIN if args.sim_seq is None else args.sim_seq

    if args.pasta is None:
        if not sys.stdin.isatty():
            sys.exit("Informe a pasta das fotos.")
        args.pasta = Path(input("Pasta das fotos: ").strip().strip('"'))
    if not args.pasta.is_dir():
        sys.exit(f"Pasta não encontrada: {args.pasta}")
    if args.saida is None:
        args.saida = pasta_dados(args.pasta)
    args.saida.mkdir(parents=True, exist_ok=True)

    if args.acrescentar:
        return acrescentar_grupos(args, checar_pausa)
    if args.sensivel:
        args.conf_ave, args.conf_extra, args.area_min = min(args.conf_ave, 0.10), 0.15, 0.02
    anterior = None
    if args.so:  # só uma foto, numa pasta já identificada: o resto do resultados.json fica
        anterior = json.loads((args.saida / "resultados.json").read_text(encoding="utf-8"))
        fotos = [args.pasta / a for a in args.so]
        for x in fotos:
            if not x.is_file():
                sys.exit(f"Foto não encontrada: {x}")
    elif args.novas:  # "Atualizar pasta": só as fotos que ainda não estão no resultados.json
        anterior = json.loads((args.saida / "resultados.json").read_text(encoding="utf-8"))
        ja = {r["arquivo"] for r in anterior["fotos"]}
        fotos = sorted(p for p in args.pasta.iterdir() if p.suffix.lower() in EXT_RAW | EXT_JPG and p.name not in ja)
        if not fotos:
            print("Nenhuma foto nova nesta pasta.")
            return
    else:
        fotos = sorted(p for p in args.pasta.iterdir() if p.suffix.lower() in EXT_RAW | EXT_JPG)
    if args.lista:  # só as fotos da lista (testes de acerto)
        nomes = {l.strip().lower() for l in args.lista.read_text(encoding="utf-8").splitlines() if l.strip()}
        fotos = [f for f in fotos if f.name.lower() in nomes]
    if args.limite:
        fotos = fotos[: args.limite]
    if not fotos:
        sys.exit("Nenhuma foto encontrada.")

    from localidade import local_da_coordenada
    from metadados import agrupar, ler_metadados

    print("Lendo data e GPS das fotos...")
    meta = ler_metadados(fotos)
    # Ordem de captura (para achar as sequências); sem data, fica pelo nome
    fotos.sort(key=lambda f: (meta[f]["data"] is None, meta[f]["data"] or datetime.min, f.name))
    cache_gps = {}
    for f in fotos:
        g = meta[f]["gps"]
        if g:
            chave = (round(g[0], 3), round(g[1], 3))
            if chave not in cache_gps:
                cache_gps[chave] = local_da_coordenada(*g)
            meta[f]["local"] = cache_gps[chave]
    locais_gps = [meta[f]["local"] for f in fotos if meta[f].get("local")]

    local = anterior.get("local") if anterior else escolher_local(args, fotos, locais_gps)

    from localidade import carregar_lista
    from taxonomia import Taxonomia

    tax = _modelo("taxonomia", Taxonomia)
    listas = []
    if local:
        listas.append((local["uf"], carregar_lista(local["uf"], args.min_registros)))
    listas.append(("Brasil", carregar_lista(None, args.min_registros)))

    print("Preparando o reconhecimento (pode demorar um pouco, aguarde)...")
    from ultralytics import YOLO

    # O YOLO tem que carregar ANTES de importar o bioclip: o pybioclip liga
    # TORCH_FORCE_WEIGHTS_ONLY_LOAD=true ao ser importado, e isso impede o torch
    # de abrir o checkpoint do Ultralytics.
    detector = _yolo(YOLO, args.yolo)
    from grupos import GRUPOS, ROTULOS_DETECTOR

    grupos_pedidos = [g.strip() for g in args.grupos.split(",") if g.strip() in GRUPOS] or ["aves"]
    com_aves = "aves" in grupos_pedidos
    import bioclip_grupos
    import rostos

    # Pessoas (rostos): modelos próprios, pequenos; o nome sugerido vem dos rostos já confirmados no catálogo
    com_pessoas = "pessoas" in grupos_pedidos and rostos.instalado()
    achar_rostos = _modelo("rostos", rostos.Rostos) if com_pessoas else None
    memoria_rostos = rostos.Memoria() if com_pessoas else None
    vetores_rostos = {}  # {caminho: {id da marcação: vetor}} -> rostos.json (só no catálogo)
    vetores_extras = {}  # {caminho: {id: vetor}} das 2ª, 3ª... aves -> vetores_extras.json (memória das confirmações)

    outros = [g for g in grupos_pedidos if g != "aves" and g in bioclip_grupos.instalados()]
    import coisas
    from grupos import COISAS

    coisas_ped = [g for g in grupos_pedidos if g in COISAS and coisas.instalado(g)]  # objetos e cenas
    detector_outros, ids_outros = None, []
    if outros or "objetos" in coisas_ped:
        from ultralytics import YOLOE

        detector_outros = _yolo(YOLOE, str(Path(__file__).parent / YOLOE_MODELO))
        ids_outros = [i for i, n in detector_outros.names.items() if ROTULOS_DETECTOR.get(n) in outros + ["aves"]]
    sugestor = Sugestor(_bioclip(),  # BioCLIP 2 só com as aves (ver bioclip_aves.py)
                        listas, args.limiar_lista, args.conf_fora)
    geral = bioclip_grupos.Classificador(sugestor.clf, (["aves"] if com_aves else []) + outros,
                                         local["uf"] if local else None, args.limiar_lista,
                                         args.conf_fora) if outros else None
    procurados = [g for g in grupos_pedidos if g == "aves"] + outros + coisas_ped + (["pessoas"] if com_pessoas else [])
    # Confere cada marcação contra TODOS os grupos instalados (ver bioclip_grupos.Juiz): borboleta com só
    # aves pedidas não vira ave. Guardado no processo residente (a amostra dos grupos é montada uma vez).
    vivos_pedidos = (["aves"] if com_aves else []) + outros
    juiz = (bioclip_grupos.Juiz(sugestor.clf, vivos_pedidos) if vivos_pedidos else None) if not args.sem_juiz else None
    if juiz:
        print("Conferindo cada marcação com todos os grupos instalados.")
    print(f"Identificando: {', '.join(GRUPOS[g]['nome'] for g in procurados)}.")

    # Memória: as fotos que o usuário já confirmou ajudam a sugerir (ver memoria.py)
    from memoria import Memoria, misturar

    memoria = None if args.sem_memoria else Memoria(exclui_pasta=str(args.pasta) if args.memoria_exclui_pasta else None)
    if memoria is not None:
        print(f"Memória: {len(memoria)} aves já confirmadas ajudam nas sugestões.")
    N_CAND = 10  # candidatas do modelo antes de misturar com a memória

    def sugerir_com_memoria(p_ou_s, vetores, caminho=None):
        """Top do modelo (já com as listas do local) + memória das confirmações -> top final."""
        s = p_ou_s if isinstance(p_ou_s, dict) else sugestor.escolher(p_ou_s, N_CAND)
        cands = []
        for x in map(com_nome, s["top"]):  # dois nomes do modelo para a mesma espécie do CBRO: soma
            igual = next((c for c in cands if c["cientifico"] == x["cientifico"]), None)
            if igual:
                igual["score"] += x["score"]
            else:
                cands.append(x)
        cands.sort(key=lambda c: -c["score"])
        if memoria is not None and len(memoria):
            cands = misturar(cands, memoria.votos(vetores, ignorar=caminho), args.top)
        return s, cands[: args.top]

    pasta_recortes = args.saida / "recortes"
    pasta_previas = args.saida / "previas"
    pasta_recortes.mkdir(parents=True, exist_ok=True)
    pasta_previas.mkdir(parents=True, exist_ok=True)

    def com_nome(item):
        """Completa com o nome em português e a classificação do CBRO (ave de fora: só o científico)."""
        item = dict(item)
        item["cientifico_modelo"] = item["cientifico"]
        t = tax.resolver(item["cientifico"])
        if t:
            item.update(cientifico=t["cientifico"], ordem=t["ordem"], familia=t["familia"])
        pt = tax.nome_pt(item["cientifico"])
        item["nome"] = pt or item["cientifico"]
        item["nome_pt"] = bool(pt)
        return item

    def dados_foto(foto):
        m = meta[foto]
        return {"data": m["data"].isoformat(timespec="milliseconds") if m["data"] else None,
                "gps": m["gps"], "local_foto": m.get("local")}

    probs, vetores = [], []  # por foto, na mesma ordem (None se deu erro)
    registros = []  # para o JSON da tela de confirmação
    linhas = []     # para o CSV e o relatório
    inicio = time.time()
    # Enquanto uma foto é identificada, a próxima já vai sendo lida do disco e as imagens da tela vão sendo gravadas
    from concurrent.futures import ThreadPoolExecutor

    leitor, gravador, gravacoes = ThreadPoolExecutor(1), ThreadPoolExecutor(2), []
    proxima = None
    for n, foto in enumerate(fotos, 1):
        checar_pausa()
        t0 = time.time()
        desta = proxima or leitor.submit(abrir_imagem, foto)
        proxima = leitor.submit(abrir_imagem, fotos[n]) if n < len(fotos) else None
        try:
            img = desta.result()
            pct_caixa = lambda c: [round(c[0] / img.width, 4), round(c[1] / img.height, 4),
                                   round(c[2] / img.width, 4), round(c[3] / img.height, 4)] if c else None
            # Aves (detector de sempre) e outros seres vivos (detector novo). Cada marcação:
            # {rec, conf, caixa, rot, vetor, p (só ave)}; as aves vêm primeiro (a 1ª é a principal).
            achadas = recortar_aves(detector, img, args.conf_ave, args.conf_extra, args.area_min) if com_aves else []
            achadas = [x for x in achadas if x[2] is not None]  # sem ave: nada (a foto inteira é vista abaixo)
            m_aves, m_outros = [], []
            fora_do_pedido = 0
            for rec, cf, cx in achadas:
                p_a, eh, v_a = sugestor.analisar(rec)
                if juiz and juiz.fora(v_a):  # é de um grupo que não foi pedido (inseto, planta...): não marca
                    fora_do_pedido += 1
                    continue
                # O detector de aves às vezes marca borboleta, folha...: o modelo decide o grupo
                if geral and geral.grupo(v_a, "aves") != "aves":
                    m_outros.append({"rec": rec, "conf": cf, "caixa": cx, "rot": None, "vetor": v_a})
                else:
                    m_aves.append({"rec": rec, "conf": cf, "caixa": cx, "p": p_a, "eh": eh, "vetor": v_a})
            # Só o que é mesmo ave ocupa o lugar: o fruto que o detector de aves achou era motivo para o outro
            # detector não marcar a planta
            achados_outros = (detectar_outros(detector_outros, img, ids_outros, [m["caixa"] for m in m_aves],
                                              min(args.conf_ave, 0.25)) if detector_outros and outros else [])
            tam = lambda c: (c[2] - c[0]) * (c[3] - c[1])
            junto = lambda a, b: (max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
                                  > 0.5 * min(tam(a), tam(b)))
            for rec, cf, cx, rot in achados_outros:
                repetida = next((m for m in m_outros if m["rot"] is None and junto(m["caixa"], cx)), None)
                v_o = geral.vetor(rec)
                if repetida:  # os dois detectores acharam o mesmo: fica a caixa em que a espécie sai mais certa
                    if geral.sugerir(repetida["vetor"], 1)[0]["score"] >= geral.sugerir(v_o, 1, ROTULOS_DETECTOR.get(rot))[0]["score"]:
                        continue
                    m_outros.remove(repetida)
                if juiz and juiz.fora(v_o):
                    fora_do_pedido += 1
                    continue
                m_outros.append({"rec": rec, "conf": cf, "caixa": cx, "rot": rot, "vetor": v_o})
            if m_outros:
                m_outros = arrumar_plantas(m_outros, img, geral)
            area = lambda m: (m["caixa"][2] - m["caixa"][0]) * (m["caixa"][3] - m["caixa"][1])
            m_outros.sort(key=area, reverse=True)
            # Objetos e cena (coisas.py): depois dos seres vivos, sem cair em cima deles
            # (não viram marcação: ficam no campo "coisas" da foto)
            m_coisas = coisas.registros(coisas.marcacoes(
                detector_outros, img, coisas_ped, [m["caixa"] for m in m_aves + m_outros if m["caixa"]], args.top),
                img.width, img.height) if coisas_ped else []
            if not m_aves and not m_outros:  # nada achado: a foto inteira (ave, se pedida e for o grupo mais provável)
                p_a, eh, v_a = sugestor.analisar(img) if com_aves else (None, None, None)
                if geral:
                    v_a = v_a if v_a is not None else geral.vetor(img)
                inteira_fora = bool(juiz and (fora_do_pedido or juiz.fora(v_a)))  # ex.: só insetos na foto
                if inteira_fora and com_aves:  # fica sem marcação (como "nenhuma ave")
                    m_aves.append({"rec": img, "conf": None, "caixa": None, "p": p_a, "eh": eh, "vetor": v_a})
                elif inteira_fora and geral:
                    m_outros.append({"rec": img, "conf": None, "caixa": None, "rot": None, "vetor": v_a})
                elif com_aves and (not geral or geral.grupo(v_a) == "aves"):
                    m_aves.append({"rec": img, "conf": None, "caixa": None, "p": p_a, "eh": eh, "vetor": v_a})
                elif geral and geral.certeza_grupo(v_a) >= FOTO_INTEIRA_MIN:
                    # a foto inteira vira a marcação (planta que ocupa a foto, por exemplo): quadrado = a foto toda
                    m_outros.append({"rec": img, "conf": None, "caixa": (0, 0, img.width, img.height), "rot": None, "vetor": v_a})
                elif com_aves:  # paisagem, pessoa com verde atrás...: fica sem marcação (como "nenhuma ave")
                    m_aves.append({"rec": img, "conf": None, "caixa": None, "p": p_a, "eh": eh, "vetor": v_a})
                elif geral:  # sem aves pedidas: idem, sem quadrado (a tela mostra a foto sem marcação)
                    m_outros.append({"rec": img, "conf": None, "caixa": None, "rot": None, "vetor": v_a})
            marcas = m_aves + m_outros

            gravacoes.append(gravador.submit(deteccao.reduzida(img).save, pasta_previas / f"{foto.stem}.jpg", quality=85))
            aves = []
            s = {"eh_ave": None, "lista": None, "massa_lista": 0.0, "alerta_fora": None}
            # Primeiro as sugestões de cada marcação; marcação com certeza muito baixa sai (nos testes eram
            # céu, pedra, galho...). Se nada sobrar, a foto fica sem marcação.
            calc, ave_certa = [], {}
            for m in marcas:
                if "p" in m:  # ave: listas do local + memória das confirmações, como sempre
                    s_k, top_k = sugerir_com_memoria(m["p"], [m["vetor"]], str(foto.resolve()) if not calc else None)
                    s_k = {"eh_ave": m["eh"], **s_k}
                    al = com_nome(s_k["alerta_fora"]) if s_k["alerta_fora"] else None
                    extra = {"lista": s_k["lista"], "alerta_fora": al}
                    minimo = MIN_MARCA_AVE
                elif geral is None:  # só objetos/cenas pedidos e nada achado: foto sem marcação
                    top_k = []
                    s_k = {"eh_ave": None, "lista": None, "massa_lista": 0.0, "alerta_fora": None}
                    extra = {"lista": None, "alerta_fora": None, "grupo": None, "detector": None}
                    minimo = 0
                else:
                    top_k = geral.sugerir(m.get("vetores") or m["vetor"], args.top, ROTULOS_DETECTOR.get(m["rot"]))
                    s_k = {"eh_ave": None, "massa_lista": 0.0, **geral.ultimo}  # lista usada (estado/Brasil)
                    extra = {**geral.ultimo, "grupo": top_k[0]["grupo"] if top_k else None, "detector": m["rot"]}
                    minimo = MIN_MARCA_OUTROS
                    if m["caixa"] and area(m) >= MOLDURA * img.width * img.height and top_k:
                        minimo = MIN_FOTO_TODA if top_k[0]["grupo"] in PLANTAS else MIN_BICHO_FOTO_TODA
                nota = top_k[0].get("score", 0) if top_k else 0
                fraca = m["caixa"] is not None and nota < minimo
                if "p" in m and m["caixa"] is not None:
                    # galho ou folha tomados por ave: pouca certeza do detector E da espécie; e, perto de uma ave
                    # bem mais certa, pede-se mais da espécie
                    melhor = max(x["conf"] or 0 for x in m_aves)
                    fraca = fraca or (m["conf"] < 0.5 and nota < (0.3 if m["conf"] < 0.3 else 0.25)) or (m["conf"] < 0.6 * melhor and nota < 0.5)
                    if not fraca and (m["conf"] >= 0.75 or (m["conf"] >= 0.5 and nota >= 0.4)):
                        ave_certa["area"] = max(ave_certa.get("area", 0), area(m))
                elif ave_certa and m["caixa"] is not None:
                    fraca = fraca or sobra_perto_da_ave(m, top_k, ave_certa)
                calc.append((m, s_k, top_k, extra, fraca))
            fortes = [c for c in calc if not c[4]]
            # Rostos: entram depois dos seres vivos, como marcações do grupo "pessoas"
            achados_rostos = achar_rostos.achar(img, yolo_aves) if achar_rostos else []
            corpos = achar_rostos.corpos(img, achados_rostos, yolo_aves) if achar_rostos else []
            if achados_rostos or corpos:  # com pessoa, a "foto inteira sem quadrado" não fica
                fortes = [c for c in fortes if c[0]["caixa"] is not None]
            elif not fortes:  # tudo fraco: sem marcação (a 1ª fica, sem quadrado, como "nenhuma ave")
                if calc:
                    m, s_k, top_k, extra, _ = calc[0]
                    fortes = [(dict(m, caixa=None, rec=img, conf=None), s_k, top_k, extra, False)]
                else:  # só pessoas pedidas e nenhum rosto
                    fortes = [({"rec": img, "conf": None, "caixa": None, "vetor": None},
                               {"eh_ave": None, "lista": None, "massa_lista": 0.0, "alerta_fora": None}, [],
                               {"lista": None, "alerta_fora": None}, False)]
            vazio = {"eh_ave": None, "lista": None, "massa_lista": 0.0, "alerta_fora": None}
            caminho_foto = str(foto.resolve())
            for r in achados_rostos:
                sug = memoria_rostos.sugerir(r["vetor"], args.top, ignorar=caminho_foto)
                fortes.append(({"rec": rostos.Rostos.recorte(img, r["caixa"]), "conf": r["conf"], "caixa": r["caixa"],
                                "vetor": None, "vetor_rosto": r["vetor"]}, vazio, sug,
                               {"grupo": "pessoas", "lista": None, "alerta_fora": None}, False))
            for r in corpos:  # pessoa sem rosto visível: marcação do corpo, sem sugestão de nome
                fortes.append(({"rec": rostos.Rostos.recorte(img, r["caixa"]), "conf": r["conf"], "caixa": r["caixa"],
                                "vetor": None}, vazio, [],
                               {"grupo": "pessoas", "corpo": True, "lista": None, "alerta_fora": None}, False))
            for k, (m, s_k, top_k, extra, _) in enumerate(fortes, 1):
                if m.get("vetor_rosto"):
                    vetores_rostos.setdefault(caminho_foto, {})[str(k)] = m["vetor_rosto"]
                if k > 1 and "p" in m and m.get("vetor") is not None:  # ave extra: o vetor dela, para a memória
                    vetores_extras.setdefault(caminho_foto, {})[str(k)] = [round(x, 4) for x in m["vetor"].tolist()]
                rec = deteccao.reduzida(img).copy() if m["rec"] is img else m["rec"]
                rec.thumbnail((1024, 1024))
                arq_k = pasta_recortes / (f"{foto.stem}.jpg" if k == 1 else f"{foto.stem}_ave{k}.jpg")
                gravacoes.append(gravador.submit(rec.save, arq_k, quality=90))
                aves.append({"caixa": pct_caixa(m["caixa"]), "recorte": f"recortes/{arq_k.name}", "conf": m["conf"],
                             **extra, "sugestoes": top_k})
                if k == 1:
                    s, top, alerta = s_k, top_k, aves[0]["alerta_fora"]
                    arq_recorte, conf, caixa_pct = arq_k, m["conf"], aves[0]["caixa"]
                    probs.append(m.get("p"))
                    vetores.append(m["vetor"])
            registros.append({
                "arquivo": foto.name,
                "caminho": str(foto.resolve()),
                **dados_foto(foto),
                "previa": f"previas/{foto.stem}.jpg",
                "recorte": f"recortes/{arq_recorte.name}",
                "conf_deteccao": conf,
                "caixa": caixa_pct,
                "classificador_viu_ave": s["eh_ave"],
                "lista": s["lista"],
                "massa_lista": s["massa_lista"],
                "alerta_fora": alerta,
                "sugestoes": top,
                "aves": aves,
                **({"coisas": m_coisas} if coisas_ped else {}),
            })

            linha = {
                "arquivo": foto.name,
                "ave_detectada": "sim" if conf is not None else "não",
                "conf_deteccao": f"{conf:.2f}" if conf is not None else "",
                "classificador_viu_ave": {True: "sim", False: "não"}.get(s["eh_ave"], ""),
                "lista": s["lista"] or "",
                "massa_lista": f"{s['massa_lista']:.2f}",
                "alerta_fora": f"{alerta['cientifico']} ({alerta['score']:.2f})" if alerta else "",
                "recorte": f"recortes/{arq_recorte.name}",
            }
            for i in range(args.top):
                p = top[i] if i < len(top) else {}
                linha[f"especie_{i+1}"] = p.get("cientifico", "")
                linha[f"nome_{i+1}"] = p.get("nome", "")
                linha[f"nome_en_{i+1}"] = p.get("nome_en", "")
                linha[f"score_{i+1}"] = f"{p['score']:.2f}" if p else ""
            linhas.append(linha)
            mais = "".join(f" + ave {k}: {a['sugestoes'][0]['nome']}" for k, a in enumerate(aves[1:], 2) if a["sugestoes"])
            print(f"[{n}/{len(fotos)}] {foto.name}: {linha['nome_1']} - {linha['especie_1']} ({linha['score_1']}) "
                  f"[{linha['lista']} {linha['massa_lista']}]{mais}"
                  f"{' ALERTA ' + linha['alerta_fora'] if linha['alerta_fora'] else ''} {time.time() - t0:.1f}s")
        except Exception as e:  # uma foto com problema não derruba o lote
            print(f"[{n}/{len(fotos)}] {foto.name}: ERRO {e}")
            linhas.append({"arquivo": foto.name, "erro": str(e)})
            registros.append({"arquivo": foto.name, "caminho": str(foto.resolve()), **dados_foto(foto), "erro": str(e)})
            probs.append(None)
            vetores.append(None)

    for g in gravacoes:
        try:
            g.result()
        except Exception as e:  # sem a imagem guardada, a tela refaz a partir da foto
            print(f"Não consegui guardar uma prévia: {e}")
    leitor.shutdown()
    gravador.shutdown()

    import numpy as np

    if anterior and args.so:  # só estas fotos: troca o registro delas e mantém o resto (sequência, decisões...)
        arq_v = args.saida / "vetores.npy"
        v_todos = np.load(arq_v) if arq_v.exists() else None
        for novo, vet in zip(registros, vetores):
            i = next((k for k, r in enumerate(anterior["fotos"]) if r["arquivo"] == novo["arquivo"]), None)
            if i is None:
                novo["grupo"] = None
                anterior["fotos"].append(novo)
            else:
                novo["grupo"] = anterior["fotos"][i].get("grupo")
                anterior["fotos"][i] = novo
                if vet is not None and v_todos is not None and i < len(v_todos) and v_todos.shape[1] == vet.shape[0]:
                    v_todos[i] = vet.numpy()
        if v_todos is not None:
            np.save(arq_v, v_todos)
        anterior["gerado_em"] = datetime.now().isoformat(timespec="seconds")  # imagens novas na tela
        (args.saida / "resultados.json").write_text(json.dumps(anterior, ensure_ascii=False, indent=1), encoding="utf-8")
        trocadas = {r["caminho"].lower() for r in registros}
        salvar_vetores_rostos(args.saida, vetores_rostos, trocar=[r["caminho"] for r in registros])
        salvar_vetores_extras(args.saida, vetores_extras, trocar=[r["caminho"] for r in registros])
        # Marcações apagadas antes valiam para os quadrados antigos: com a busca nova, os quadrados
        # novos aparecem todos (senão a ave achada de novo ficava escondida pelo mesmo número)
        arq_ap = args.saida / "aves_apagadas.json"
        if arq_ap.exists():
            ap = json.loads(arq_ap.read_text(encoding="utf-8"))
            resto = {c: v for c, v in ap.items() if c.lower() not in trocadas}
            if len(resto) != len(ap):
                arq_ap.write_text(json.dumps(resto, ensure_ascii=False, indent=1), encoding="utf-8")
        for novo in registros:
            print(f"Pronto: {novo['arquivo']} com {len(novo.get('aves') or [])} marcação(ões).")
        return

    # Vetores dos recortes, na ordem do resultados.json (para reajustar as sequências sem rodar de novo)

    dim = next((v.shape[0] for v in vetores if v is not None), 1)
    mat = np.stack([v.numpy() if v is not None else np.zeros(dim, "float32") for v in vetores])
    if not anterior:
        np.save(args.saida / "vetores.npy", mat)

    # Sequências (rajadas da mesma ave): a sugestão do grupo usa a média de todas as fotos dele
    gr_fotos = [((r.get("aves") or [{}])[0].get("grupo") or "aves") if "erro" not in r else None for r in registros]
    sug1 = [(r.get("sugestoes") or [{}])[0] for r in registros]
    esp_fotos = [x.get("cientifico") if g == "aves" and r.get("caixa") and x.get("score", 0) >= 0.4 else None
                 for r, g, x in zip(registros, gr_fotos, sug1)]
    nums = agrupar([meta[f]["data"] for f in fotos], vetores, args.seg_seq, args.sim_seq, gr_fotos, especies=esp_fotos)
    grupos = {}
    for r, g, p, v in zip(registros, nums, probs, vetores):
        r["grupo"] = g
        grupos.setdefault(g, []).append((r, p, v))
    seqs = {}
    for g, itens in grupos.items():
        # só as fotos em que a 1ª marcação é ave entram na média das aves (abelha na flor: o classificador de
        # aves também roda no recorte, e a sequência dava nome de ave ao inseto: joão-de-barro na abelha)
        ps = [p for r, p, _ in itens if p is not None and not (r.get("aves") or [{}])[0].get("grupo")]
        if len(itens) >= 2 and not ps and geral:  # outro grupo (planta...): média das probabilidades das fotos
            vs = [v for r, _, v in itens if v is not None and (r.get("aves") or [{}])[0].get("grupo")]
            gs = {(r.get("aves") or [{}])[0].get("grupo") for r, _, _ in itens}
            if len(vs) >= 2 and len(gs) == 1:  # abelha numa foto e a flor na outra: cada uma por si
                sug = geral.sugerir(vs, args.top)
                seqs[str(g)] = {"fotos": [r["arquivo"] for r, _, _ in itens], **geral.ultimo, "sugestoes": sug}
            continue
        if len(itens) < 2 or not ps:
            continue
        import torch

        # Média das fotos da sequência + memória (votos de todas as fotos dela)
        s, top_seq = sugerir_com_memoria(torch.stack(ps).mean(0), [v for _, _, v in itens if v is not None])
        if not top_seq or top_seq[0].get("score", 0) < SEQ_MIN:
            # a média também está em dúvida (ex.: flor com abelha junto da ave): cada foto fica com a sua
            # sugestão; senão a espécie de uma foto (garça na flor) passava para todas. (O número do grupo fica:
            # as fotos continuam empilhadas como rajada na grade)
            continue
        seqs[str(g)] = {
            "fotos": [r["arquivo"] for r, _, _ in itens],
            "lista": s["lista"],
            "alerta_fora": com_nome(s["alerta_fora"]) if s["alerta_fora"] else None,
            "sugestoes": top_seq,
        }
    # As outras aves da foto (2ª, 3ª...) seguem a espécie da sequência quando estão em dúvida e ela está entre
    # as sugestões delas (a tela já faz isso com a principal)
    for g, itens in grupos.items():
        x = (seqs.get(str(g)) or {}).get("sugestoes") or []
        if not x or x[0].get("grupo") or x[0].get("score", 0) < 0.5:
            continue
        for r, _, _ in itens:
            principal = ((r.get("aves") or [{}])[0].get("sugestoes") or [{}])[0].get("cientifico")
            if principal and principal != x[0]["cientifico"]:
                # a 1ª ave desta foto é de outra espécie (duas aves brigando, por exemplo): a sequência
                # não é desta ave; as outras ficam com a sugestão delas
                continue
            for a in (r.get("aves") or [])[1:]:
                sg = a["sugestoes"]
                j = next((i for i, y in enumerate(sg) if y["cientifico"] == x[0]["cientifico"]), 0)
                if not a.get("grupo") and j and sg[0].get("score", 0) < 0.5:
                    sg.insert(0, sg.pop(j))
    em_seq = sum(len(s["fotos"]) for s in seqs.values())
    print(f"\nSequências: {len(seqs)} (com {em_seq} fotos); {len(fotos) - em_seq} fotos avulsas.")

    if anterior and args.novas:  # junta as novas às que já estavam (decisões e sequências antigas ficam)
        base = 1 + max([r["grupo"] for r in anterior["fotos"] if r.get("grupo") is not None] + [-1])
        for r in registros:
            r["grupo"] = r["grupo"] + base if r.get("grupo") is not None else None
        for g, s in seqs.items():
            anterior.setdefault("sequencias", {})[str(int(g) + base)] = s
        arq_v = args.saida / "vetores.npy"
        velhos = np.load(arq_v) if arq_v.exists() else None
        if velhos is None or len(velhos) != len(anterior["fotos"]) or velhos.shape[1] != mat.shape[1]:
            velhos = np.zeros((len(anterior["fotos"]), mat.shape[1]), "float32")
        todos = list(zip(anterior["fotos"] + registros, list(velhos) + list(mat)))
        todos.sort(key=lambda x: (x[0].get("data") is None, x[0].get("data") or "", x[0]["arquivo"]))  # ordem de captura
        anterior["fotos"] = [r for r, _ in todos]
        np.save(arq_v, np.stack([v for _, v in todos]))
        anterior["gerado_em"] = datetime.now().isoformat(timespec="seconds")
        (args.saida / "resultados.json").write_text(json.dumps(anterior, ensure_ascii=False, indent=1), encoding="utf-8")
        salvar_vetores_rostos(args.saida, vetores_rostos, trocar=[r["caminho"] for r in registros])
        salvar_vetores_extras(args.saida, vetores_extras, trocar=[r["caminho"] for r in registros])
        from metadados import ler_dentro_das_fotos

        ler_dentro_das_fotos(fotos, args.saida / "dentro_das_fotos.json")
        print(f"\nPronto: {len(registros)} foto(s) nova(s) acrescentada(s); agora são {len(anterior['fotos'])}.")
        return

    campos = []
    for l in linhas:
        for c in l:
            if c not in campos:
                campos.append(c)
    with open(args.saida / "resultados.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=campos, delimiter=";")
        w.writeheader()
        w.writerows(linhas)

    (args.saida / "resultados.json").write_text(json.dumps({
        "pasta": str(args.pasta.resolve()),
        "local": local,
        "grupos": procurados,
        "gerado_em": datetime.now().isoformat(timespec="seconds"),
        "fotos": registros,
        "sequencias": seqs,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    salvar_vetores_rostos(args.saida, vetores_rostos, tudo=True)
    salvar_vetores_extras(args.saida, vetores_extras, tudo=True)

    # Estrelas e tags que já estão dentro das fotos (outros programas/câmera): lidas agora para a tela abrir rápido
    from metadados import ler_dentro_das_fotos

    print("Lendo as estrelas e tags que já existem dentro das fotos...")
    ler_dentro_das_fotos(fotos, args.saida / "dentro_das_fotos.json")

    gerar_relatorio(linhas, args.saida / "relatorio.html", args.top)
    print(f"\nPronto: {len(linhas)} fotos em {time.time() - inicio:.0f}s.")
    print(f"Relatório: {args.saida / 'relatorio.html'}")
    print("Para confirmar as espécies, abra o Bem-te-vi.bat.")


def salvar_vetores_extras(saida: Path, novos: dict, trocar: list | None = None, tudo: bool = False):
    """Vetores das aves extras (2ª, 3ª...) em <área da pasta>/vetores_extras.json: a memória das confirmações
    aprende também com elas (a ave principal fica no vetores.npy). Mesmas regras do salvar_vetores_rostos."""
    arq = saida / "vetores_extras.json"
    try:
        dados = {} if tudo else json.loads(arq.read_text(encoding="utf-8"))
    except Exception:
        dados = {}
    for c in trocar or []:
        dados.pop(c, None)
    dados.update(novos)
    if dados or arq.exists():
        tmp = arq.with_suffix(".tmp")
        tmp.write_text(json.dumps(dados), encoding="utf-8")
        tmp.replace(arq)


ARQ_APAGAR = "apagar_marcacoes.json"  # marcações refeitas (--refazer-grupos) que o programa vai apagar


def salvar_vetores_rostos(saida: Path, novos: dict, trocar: list | None = None, tudo: bool = False):
    """Vetores dos rostos em <área da pasta>/rostos.json (dado pessoal: só no catálogo, nunca no .xmp).
    `tudo`: a pasta foi identificada de novo (troca o arquivo); `trocar`: só estas fotos mudaram."""
    import rostos

    arq = saida / rostos.ARQ_VETORES
    dados = {} if tudo else rostos._ler(arq, {})
    for c in trocar or []:
        dados.pop(c, None)
    dados.update(novos)
    if dados or arq.exists():
        tmp = arq.with_suffix(".tmp")
        tmp.write_text(json.dumps(dados), encoding="utf-8")
        tmp.replace(arq)


def acrescentar_grupos(args, checar_pausa):
    """Módulo novo numa pasta já identificada: procura só os grupos pedidos e ACRESCENTA as marcações
    no fim de cada foto. As aves e as outras marcações (e as decisões, que seguem o número de cada uma)
    ficam como estão. Foto sem nenhuma marcação (a "ave" era a foto inteira, sem quadrado) ganha as novas
    no lugar dela."""
    import bioclip_grupos
    from grupos import GRUPOS, ROTULOS_DETECTOR

    arq = args.saida / "resultados.json"
    res = json.loads(arq.read_text(encoding="utf-8"))
    ja = set(res.get("grupos") or ["aves"])
    import coisas
    import rostos
    from grupos import COISAS

    # De novo (--refazer-grupos, ou só algumas fotos com --so): os grupos pedidos mesmo que já feitos; as
    # marcações deles nessas fotos saem antes e entram as novas (as outras marcações ficam)
    refazer = bool(args.refazer_grupos or args.so)
    pedidos = [g for g in args.grupos.split(",") if g in GRUPOS and g != "aves"]
    novos = [g for g in pedidos if (refazer or g not in ja)
             and (g in bioclip_grupos.instalados() or (g in COISAS and coisas.instalado(g)))]
    novos_coisas = [g for g in novos if g in COISAS]
    com_pessoas = "pessoas" in pedidos and (refazer or "pessoas" not in ja) and rostos.instalado()
    tirar = set(novos) | ({"pessoas"} if com_pessoas else set())
    if not novos and not com_pessoas:
        print("Nenhum grupo novo para identificar.")
        return
    nomes = [GRUPOS[g]["nome"] for g in novos] + (["Pessoas"] if com_pessoas else [])
    print(f"Identificando só: {', '.join(nomes)} (o que já foi feito fica).")
    print("Preparando o reconhecimento (pode demorar um pouco, aguarde)...")
    detector = geral = None
    if novos:
        from ultralytics import YOLOE

        detector = _yolo(YOLOE, str(Path(__file__).parent / YOLOE_MODELO))  # antes do bioclip (ver main)
        ids = [i for i, n in detector.names.items() if ROTULOS_DETECTOR.get(n) in novos]
        uf = (res.get("local") or {}).get("uf")
        vivos = [g for g in novos if g not in COISAS]
        geral = bioclip_grupos.Classificador(_bioclip(), vivos, uf, args.limiar_lista, args.conf_fora) if vivos else None
    juiz = None
    if geral and not args.sem_juiz:  # ver bioclip_grupos.Juiz: os grupos da pasta (antigos + novos) são os pedidos
        da_pasta = [g for g in dict.fromkeys(list(res.get("grupos") or ["aves"]) + novos)
                    if g in GRUPOS and g not in COISAS and not GRUPOS[g].get("pessoa")]
        juiz = bioclip_grupos.Juiz(_bioclip(), da_pasta)
    achar_rostos = _modelo("rostos", rostos.Rostos) if com_pessoas else None
    memoria_rostos = rostos.Memoria() if com_pessoas else None
    vetores_rostos = {}
    pasta_recortes = args.saida / "recortes"
    pasta_recortes.mkdir(parents=True, exist_ok=True)
    so = {x.lower() for x in args.so or []}
    fotos = [f for f in res["fotos"] if "erro" not in f and Path(f["caminho"]).is_file()
             and (not so or f["arquivo"].lower() in so)]
    apagar = {}  # {caminho: [números das marcações antigas que saem]}: aplicado pelo programa (Pasta)
    for n, f in enumerate(fotos, 1):
        checar_pausa()
        t0 = time.time()
        try:
            img = abrir_imagem(Path(f["caminho"]))
            aves = f.get("aves") or []
            sair = [str(i + 1) for i, a in enumerate(aves) if refazer and a.get("grupo") in tirar and a.get("caixa")]
            if sair:  # as marcações antigas desses grupos saem da tela: ficam APAGADAS no lugar delas (como o
                # "Apagar marcação"), para as outras não mudarem de número; as decisões seguem o número de cada uma
                apagar[f["caminho"]] = sair
            vazia = len(aves) == 1 and not aves[0].get("caixa")  # nenhuma marcação: a "ave" era a foto inteira
            existentes = [[c[0] * img.width, c[1] * img.height, c[2] * img.width, c[3] * img.height]
                          for i, c in enumerate(a.get("caixa") for a in aves) if c and str(i + 1) not in sair]
            achados = detectar_outros(detector, img, ids, existentes, min(args.conf_ave, 0.25)) if geral else []
            if novos_coisas:  # objetos e cena: campo "coisas" da foto (troca o que havia), sem cair nas marcações
                f["coisas"] = coisas.registros(coisas.marcacoes(detector, img, novos_coisas, existentes, args.top),
                                               img.width, img.height)
                if f["coisas"]:
                    print(f"[{n}/{len(fotos)}] {f['arquivo']}: " + ", ".join(x["sugestoes"][0]["nome"] for x in f["coisas"]))
            novas, marcas = [], []
            for rec, cf, cx, rot in achados:
                v = geral.vetor(rec)
                if juiz and juiz.fora(v):  # de um grupo que não foi pedido: não marca
                    continue
                marcas.append({"rec": rec, "conf": cf, "caixa": cx, "rot": rot, "vetor": v})
            # a maior ave certa da foto (confere as marcações novas, como na identificação completa)
            certas = [(c[2] - c[0]) * (c[3] - c[1]) * img.width * img.height for a, c in
                      ((a, a.get("caixa")) for a in aves) if c and (a.get("grupo") or "aves") == "aves"
                      and ((a.get("conf") or 0) >= 0.75 or ((a.get("conf") or 0) >= 0.5 and a["sugestoes"]
                                                      and a["sugestoes"][0].get("score", 0) >= 0.4))]
            for m in (arrumar_plantas(marcas, img, geral) if marcas else []):
                cx, rot = m["caixa"], m["rot"]
                top = geral.sugerir(m.get("vetores") or m["vetor"], args.top, ROTULOS_DETECTOR.get(rot))
                toda = (cx[2] - cx[0]) * (cx[3] - cx[1]) >= MOLDURA * img.width * img.height
                minimo = MIN_MARCA_OUTROS if not (toda and top) else MIN_FOTO_TODA if top[0]["grupo"] in PLANTAS else MIN_BICHO_FOTO_TODA
                if (top and top[0]["grupo"] in novos and top[0].get("score", 0) >= minimo
                        and not (certas and sobra_perto_da_ave(m, top, {"area": max(certas)}))):
                    novas.append((m["rec"].copy(), m["conf"], cx, rot, top, dict(geral.ultimo)))
            achados_rostos = achar_rostos.achar(img, yolo_aves) if achar_rostos else []
            for r in achados_rostos:
                top = memoria_rostos.sugerir(r["vetor"], args.top, ignorar=f["caminho"])
                novas.append((rostos.Rostos.recorte(img, r["caixa"]), r["conf"], r["caixa"], None, top,
                              {"lista": None, "alerta_fora": None, "grupo": "pessoas", "vetor_rosto": r["vetor"]}))
            for r in (achar_rostos.corpos(img, achados_rostos, yolo_aves) if achar_rostos else []):
                novas.append((rostos.Rostos.recorte(img, r["caixa"]), r["conf"], r["caixa"], None, [],
                              {"lista": None, "alerta_fora": None, "grupo": "pessoas", "corpo": True}))
            if not novas:
                if not f.get("coisas"):
                    print(f"[{n}/{len(fotos)}] {f['arquivo']}: nada novo {time.time() - t0:.1f}s")
                continue
            base = [] if vazia else aves
            for k, (rec, cf, cx, rot, top, ult) in enumerate(novas, len(base) + 1):
                rec.thumbnail((1024, 1024))
                nome = f"{Path(f['arquivo']).stem}.jpg" if k == 1 else f"{Path(f['arquivo']).stem}_ave{k}.jpg"
                rec.save(pasta_recortes / nome, quality=90)
                caixa = [round(cx[0] / img.width, 4), round(cx[1] / img.height, 4),
                         round(cx[2] / img.width, 4), round(cx[3] / img.height, 4)]
                v_rosto = ult.pop("vetor_rosto", None)
                if v_rosto:
                    vetores_rostos.setdefault(f["caminho"], {})[str(k)] = v_rosto
                base.append({"caixa": caixa, "recorte": f"recortes/{nome}", "conf": cf, **ult, "sugestoes": top,
                             "grupo": "pessoas" if v_rosto or ult.get("grupo") == "pessoas" else top[0]["grupo"],
                             "detector": rot})
            f["aves"] = base
            if vazia:  # os campos de cima repetem a 1ª marcação
                f.update(caixa=base[0]["caixa"], recorte=base[0]["recorte"], conf_deteccao=base[0]["conf"],
                         sugestoes=base[0]["sugestoes"], alerta_fora=base[0]["alerta_fora"], lista=base[0]["lista"])
            print(f"[{n}/{len(fotos)}] {f['arquivo']}: + " + ", ".join(t[4][0]["nome"] if t[4] else "rosto" for t in novas)
                  + f" {time.time() - t0:.1f}s")
        except Exception as e:  # uma foto com problema não derruba o lote
            print(f"[{n}/{len(fotos)}] {f['arquivo']}: ERRO {e}")
    if not args.so:  # só algumas fotos: a pasta não passa a contar como feita nesses grupos
        res["grupos"] = sorted(ja) + [g for g in novos + (["pessoas"] if com_pessoas else []) if g not in ja]
    res["gerado_em"] = datetime.now().isoformat(timespec="seconds")  # imagens novas na tela
    if apagar:  # antes do resultados.json: os números valem tanto no antigo quanto no novo
        arq_ap = args.saida / ARQ_APAGAR
        junto = json.loads(arq_ap.read_text(encoding="utf-8")) if arq_ap.exists() else {}
        for c, ids in apagar.items():
            junto[c] = list(dict.fromkeys((junto.get(c) or []) + ids))
        arq_ap.write_text(json.dumps(junto, ensure_ascii=False), encoding="utf-8")
    arq.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    salvar_vetores_rostos(args.saida, vetores_rostos)
    print("")
    print(f"Pronto: {len(fotos)} fotos.")


def gerar_relatorio(linhas, destino: Path, top: int):
    cards = []
    for l in linhas:
        if "erro" in l:
            cards.append(f"<div class=c><b>{html.escape(l['arquivo'])}</b><p class=e>Erro: {html.escape(l['erro'])}</p></div>")
            continue
        sug = "".join(
            f"<li>{html.escape(l.get(f'nome_{i}', ''))} <i>{html.escape(l.get(f'especie_{i}', ''))}</i>"
            f" <span>{l.get(f'score_{i}', '')}</span></li>"
            for i in range(1, top + 1) if l.get(f"especie_{i}")
        )
        aviso = "" if l["ave_detectada"] == "sim" else "<p class=e>Nenhuma ave detectada: foto inteira</p>"
        aviso += f"<p><span>Lista: {html.escape(l.get('lista') or '')}</span></p>"
        if l.get("alerta_fora"):
            aviso += f"<p class=e>Fora do esperado, mas provável: <i>{html.escape(l['alerta_fora'])}</i></p>"
        cards.append(
            f"<div class=c><img src='{html.escape(l['recorte'])}' loading=lazy>"
            f"<b>{html.escape(l['arquivo'])}</b>{aviso}<ol>{sug}</ol></div>"
        )
    destino.write_text(
        "<!doctype html><meta charset=utf-8><title>Bem-te-vi</title><style>"
        "body{font-family:system-ui;background:#16181a;color:#e8eaec;margin:24px}"
        ".g{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:16px}"
        ".c{background:#1c1f22;border:1px solid #2a2e32;border-radius:10px;padding:12px;font-size:13px}"
        ".c img{width:100%;height:200px;object-fit:contain;background:#0e1011;border-radius:6px}"
        "ol{padding-left:18px}span{color:#9aa1a8}.e{color:#f0c27a}"
        "</style><h1>Bem-te-vi: catálogo de fotos</h1><div class=g>" + "".join(cards) + "</div>",
        encoding="utf-8",
    )


if __name__ == "__main__":
    residente() if sys.argv[1:] == ["--residente"] else main()
