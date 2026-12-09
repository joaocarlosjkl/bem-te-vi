"""
Bem-te-vi: rostos de pessoas (módulo "Pessoas").

Achar o rosto: YuNet (OpenCV Zoo, licença MIT). Reconhecer quem é: SFace (OpenCV Zoo, Apache 2.0).
Os dois rodam pelo OpenCV que o programa já usa; os modelos ficam em dados_rostos/ (~37 MB).

Cada rosto vira um "vetor" (128 números) que só serve para comparar rostos. Esses vetores são dado
pessoal: ficam SÓ no catálogo deste computador (catalogo/pastas/<pasta>/rostos.json), nunca no .xmp.
O nome sugerido vem dos rostos que a pessoa já confirmou no catálogo (o rosto confirmado mais parecido).
"""

import hashlib
import json
import urllib.request
from pathlib import Path

import numpy as np

import catalogo

PASTA = Path(__file__).parent / "dados_rostos"
URL = "https://github.com/opencv/opencv_zoo/raw/{rev}/models/{dir}/{arq}"
REVISAO = "main"
MODELOS = {
    "yunet.onnx": ("face_detection_yunet", "face_detection_yunet_2023mar.onnx",
                   "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
    "sface.onnx": ("face_recognition_sface", "face_recognition_sface_2021dec.onnx",
                   "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"),
}
LADO = 1600           # a foto é reduzida a este tamanho para achar os rostos (maior não melhorou no teste)
CONF_MIN = 0.6        # certeza mínima do YuNet para contar como rosto
LADO_MIN = 24         # rosto menor que isto (em px, na foto reduzida) fica de fora
MAXIMO = 30           # rostos por foto, no máximo
SEMELHANCA_MIN = 0.45  # abaixo disso o nome não é sugerido (teste: 140 sugeridos, 130 certos)
MARGEM = 0.35         # folga em volta do rosto no recorte mostrado na tela
ARQ_VETORES = "rostos.json"


def instalado() -> bool:
    return all((PASTA / a).exists() for a in MODELOS)


def preparar() -> None:
    """Baixa os dois modelos (uma vez só) e confere o SHA-256."""
    PASTA.mkdir(exist_ok=True)
    for arq, (d, nome, sha) in MODELOS.items():
        alvo = PASTA / arq
        if alvo.exists() and hashlib.sha256(alvo.read_bytes()).hexdigest() == sha:
            continue
        print(f"Baixando {nome}...")
        tmp = alvo.with_suffix(".parcial")
        urllib.request.urlretrieve(URL.format(rev=REVISAO, dir=d, arq=nome), tmp)
        if hashlib.sha256(tmp.read_bytes()).hexdigest() != sha:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"o arquivo {nome} veio diferente do esperado")
        tmp.replace(alvo)
    print("  Pessoas: pronto.")


class Rostos:
    """Acha os rostos de uma foto e calcula o vetor de cada um."""

    def __init__(self):
        import cv2

        self.cv2 = cv2
        self.det = cv2.FaceDetectorYN.create(str(PASTA / "yunet.onnx"), "", (320, 320), CONF_MIN, 0.3, 5000)
        self.rec = cv2.FaceRecognizerSF.create(str(PASTA / "sface.onnx"), "")

    def achar(self, img) -> list[dict]:
        """img = foto (PIL, já girada). [{caixa (px da foto), conf, vetor (lista)}], do maior para o menor."""
        cv2 = self.cv2
        esc = min(1.0, LADO / max(img.size))
        menor = img.resize((round(img.width * esc), round(img.height * esc))) if esc < 1 else img
        im = cv2.cvtColor(np.asarray(menor.convert("RGB")), cv2.COLOR_RGB2BGR)
        h, w = im.shape[:2]
        self.det.setInputSize((w, h))
        _, fs = self.det.detect(im)
        out = []
        for f in ([] if fs is None else fs):
            if min(f[2], f[3]) < LADO_MIN:
                continue
            v = self.rec.feature(self.rec.alignCrop(im, f)).flatten().astype("float32")
            v /= float(np.linalg.norm(v)) or 1.0
            x, y, fw, fh = (float(a) / esc for a in f[:4])
            out.append({"caixa": (max(0, int(x)), max(0, int(y)), min(img.width, int(x + fw)), min(img.height, int(y + fh))),
                        "conf": round(float(f[-1]), 3), "vetor": [round(float(a), 5) for a in v]})
        out.sort(key=lambda r: -(r["caixa"][2] - r["caixa"][0]) * (r["caixa"][3] - r["caixa"][1]))
        return out[:MAXIMO]

    @staticmethod
    def recorte(img, caixa):
        """Recorte do rosto com folga (para a tela)."""
        x1, y1, x2, y2 = caixa
        mw, mh = (x2 - x1) * MARGEM, (y2 - y1) * MARGEM
        return img.crop((int(max(0, x1 - mw)), int(max(0, y1 - mh)), int(min(img.width, x2 + mw)),
                         int(min(img.height, y2 + mh))))


def _ler(arq: Path, padrao):
    try:
        return json.loads(arq.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return padrao


def confirmadas_da_area(area: Path) -> list[tuple[str, str, dict]]:
    """[(caminho, id da marcação, decisão)] das pessoas confirmadas numa área do catálogo."""
    res = _ler(area / "resultados.json", {})
    dec = _ler(area / "confirmacoes.json", {})
    ex = _ler(area / "aves_extras.json", {})
    out = []
    for f in res.get("fotos", []):
        c = f.get("caminho")
        aves = f.get("aves") or []
        for k, a in enumerate(aves, 1):
            if a.get("grupo") != "pessoas":
                continue
            d = dec.get(c) if k == 1 else (ex.get(c) or {}).get(str(k))
            if d and d.get("status") == "confirmada" and d.get("grupo") == "pessoas":
                out.append((c, str(k), d))
    return out


class Memoria:
    """Rostos já confirmados no catálogo todo: sugere o nome pelo rosto confirmado mais parecido."""

    def __init__(self):
        vets, self.nomes, self.caminhos = [], [], []
        for area in (catalogo.PASTA_CATALOGO / "pastas").glob("*"):
            vs = _ler(area / ARQ_VETORES, {})
            if not vs:
                continue
            for c, k, d in confirmadas_da_area(area):
                v = (vs.get(c) or {}).get(k)
                if v:
                    vets.append(np.asarray(v, "float32"))
                    self.nomes.append(d.get("nome") or d.get("cientifico"))
                    self.caminhos.append(c.lower())
        self.X = np.stack(vets) if vets else None

    def __len__(self):
        return 0 if self.X is None else len(self.X)

    def sugerir(self, vetor, top: int = 5, ignorar: str | None = None) -> list[dict]:
        """Pessoas mais parecidas (uma vez cada), só acima de SEMELHANCA_MIN."""
        if self.X is None:
            return []
        sims = self.X @ np.asarray(vetor, "float32")
        melhor = {}
        for j in np.argsort(-sims):
            if sims[j] < SEMELHANCA_MIN or len(melhor) >= top:
                break
            if ignorar and self.caminhos[j] == ignorar.lower():
                continue
            melhor.setdefault(self.nomes[j], float(sims[j]))
        return [sugestao(n, s) for n, s in melhor.items()]


def sugestao(nome: str, score: float | None = None) -> dict:
    """Item no mesmo formato das sugestões de espécie (a tela usa o mesmo painel)."""
    return {"cientifico": nome, "nome": nome, "grupo": "pessoas", "score": round(score, 3) if score is not None else None,
            "nome_pt": True}


def pessoas_do_catalogo() -> list[str]:
    """Nomes de todas as pessoas confirmadas no catálogo (para a busca "Nome da pessoa")."""
    nomes = set()
    for area in (catalogo.PASTA_CATALOGO / "pastas").glob("*"):
        if (area / "resultados.json").exists():
            for _, _, d in confirmadas_da_area(area):
                nomes.add(d.get("nome") or d.get("cientifico"))
    return sorted((n for n in nomes if n), key=lambda n: catalogo_sem_acento(n))


def catalogo_sem_acento(t: str) -> str:
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def buscar(q: str, limite: int = 20) -> list[dict]:
    """Pessoas cujo nome tem o texto (começo de qualquer palavra, sem acento)."""
    q = catalogo_sem_acento(q.strip())
    if not q:
        return []
    out = [n for n in pessoas_do_catalogo()
           if any(p.startswith(q) for p in catalogo_sem_acento(n).split()) or catalogo_sem_acento(n).startswith(q)]
    return [sugestao(n) for n in out[:limite]]
