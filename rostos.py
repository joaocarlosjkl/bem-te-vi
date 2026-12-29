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
CONF_SOZINHO = 0.85   # sem uma pessoa em volta, só rosto com esta certeza (medido: 28 de 28 falsos saem, 126 de 126 certos ficam)
LADO_MIN = 24         # rosto menor que isto (em px, na foto reduzida) fica de fora
ROSTO_MIN_CORPO = 0.06  # rosto menor que 6% do lado da pessoa em volta é desenho na roupa (medido: rostos de verdade >= 0,10; robô da roupa 0,02)
CORPO_CONF = 0.5     # pessoa sem rosto visível (bebê de lado, de costas) vira marcação do corpo com esta certeza
CORPO_AREA = 0.05    # ... e ocupando ao menos 5% da foto (gente pequena ao fundo não vira marcação)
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


def _dentro(a, b) -> float:
    """Parte da caixa `a` que está dentro da `b` (0 a 1)."""
    i = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return i / max((a[2] - a[0]) * (a[3] - a[1]), 1)


def _desenho(caixa, ps) -> bool:
    """Rosto dentro de uma pessoa, mas pequeno demais para ela: figura na roupa, estampa."""
    dentro = [p for p in ps if _dentro(caixa, p) > 0.5]
    if not dentro:
        return False
    lado = max(caixa[2] - caixa[0], caixa[3] - caixa[1])
    return all(lado < ROSTO_MIN_CORPO * max(p[2] - p[0], p[3] - p[1]) for p in dentro)


class Rostos:
    """Acha os rostos de uma foto e calcula o vetor de cada um."""

    def __init__(self):
        import cv2

        self.cv2 = cv2
        self.det = cv2.FaceDetectorYN.create(str(PASTA / "yunet.onnx"), "", (320, 320), CONF_MIN, 0.3, 5000)
        self.rec = cv2.FaceRecognizerSF.create(str(PASTA / "sface.onnx"), "")

    def achar(self, img, detector=None) -> list[dict]:
        """img = foto (PIL, já girada). [{caixa (px da foto), conf, vetor (lista)}], do maior para o menor.
        `detector`: função que devolve o YOLO das aves, que também vê pessoas. Rosto onde ele não vê uma
        pessoa era bico, borboleta, folha, galho: só fica com certeza muito alta (CONF_SOZINHO)."""
        cv2 = self.cv2
        esc = min(1.0, LADO / max(img.size))
        if esc < 1:
            import deteccao

            menor = deteccao.reduzida(img, LADO)  # a mesma cópia reduzida dos detectores
            esc = menor.width / img.width
        else:
            menor = img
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
        if out and detector is not None:
            import deteccao

            ps = deteccao.pessoas(detector(), img)
            out = [r for r in out if r["conf"] >= CONF_SOZINHO or any(_dentro(r["caixa"], p) > 0.5 for p in ps)]
            out = [r for r in out if not _desenho(r["caixa"], ps)]
        out.sort(key=lambda r: -(r["caixa"][2] - r["caixa"][0]) * (r["caixa"][3] - r["caixa"][1]))
        return out[:MAXIMO]

    @staticmethod
    def corpos(img, rostos_achados: list, detector) -> list[dict]:
        """Pessoas que o YOLO vê com certeza, grandes na foto, e sem nenhum rosto achado dentro (bebê de lado,
        pessoa de costas): [{caixa (px), conf}], viram marcação de pessoa sem vetor de rosto."""
        import deteccao

        ps = sorted(deteccao.pessoas(detector(), img), key=lambda p: -(p[2] - p[0]) * (p[3] - p[1]))
        tot = img.width * img.height
        out = []
        for p in ps:
            if len(p) < 5 or p[4] < CORPO_CONF or (p[2] - p[0]) * (p[3] - p[1]) < CORPO_AREA * tot:
                continue
            if any(_dentro(r["caixa"], p) > 0.5 for r in rostos_achados):
                continue
            if any(_dentro(p, o["caixa"]) > 0.7 or _dentro(o["caixa"], p) > 0.7 for o in out):
                continue
            out.append({"caixa": tuple(int(v) for v in p[:4]), "conf": round(float(p[4]), 3)})
        return out[:5]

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
    apagadas = _ler(area / "aves_apagadas.json", {})
    manuais = _ler(area / "aves_manuais.json", {})
    out = []
    for f in res.get("fotos", []):
        c = f.get("caminho")
        # as marcações como a tela vê (Pasta.aves_da_foto): sem as apagadas e com as feitas à mão (também
        # as pessoas trazidas do .xmp antigo); a decisão da 1ª fica em confirmacoes.json, as outras pelo id
        auto = f.get("aves") or [{"caixa": f.get("caixa")}]
        ms = [dict(m, manual=True) for m in manuais.get(c) or []]
        if ms and len(auto) == 1 and not auto[0].get("caixa"):
            auto = []
        fora = set(apagadas.get(c) or [])
        aves = [dict(a, id=str(i + 1)) for i, a in enumerate(auto) if str(i + 1) not in fora] + ms
        for k, a in enumerate(aves):
            if a.get("grupo") != "pessoas":
                continue
            d = dec.get(c) if k == 0 else (ex.get(c) or {}).get(a["id"])
            if d and d.get("status") == "confirmada" and d.get("grupo") == "pessoas":
                out.append((c, a["id"], d))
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


_FREQ: dict = {}  # área -> (assinatura dos arquivos, {nome: nº de marcações confirmadas})


def pessoas_frequentes() -> dict[str, int]:
    """{nome: quantas marcações confirmadas} no catálogo todo. Cada área só é relida quando os arquivos dela mudam."""
    total: dict[str, int] = {}
    for area in (catalogo.PASTA_CATALOGO / "pastas").glob("*"):
        assin = []
        for nome in ("resultados.json", "confirmacoes.json", "aves_extras.json", "aves_apagadas.json", "aves_manuais.json"):
            try:
                st = (area / nome).stat()
                assin.append((st.st_mtime_ns, st.st_size))
            except OSError:
                assin.append(None)
        if assin[0] is None:
            continue
        guardado = _FREQ.get(str(area))
        if not guardado or guardado[0] != assin:
            cont: dict[str, int] = {}
            for _, _, d in confirmadas_da_area(area):
                n = d.get("nome") or d.get("cientifico")
                if n:
                    cont[n] = cont.get(n, 0) + 1
            guardado = _FREQ[str(area)] = (assin, cont)
        for n, q in guardado[1].items():
            total[n] = total.get(n, 0) + q
    return total


def pessoas_do_catalogo() -> list[str]:
    """Nomes de todas as pessoas confirmadas no catálogo (para a busca "Nome da pessoa")."""
    return sorted(pessoas_frequentes(), key=lambda n: catalogo_sem_acento(n))


def catalogo_sem_acento(t: str) -> str:
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def buscar(q: str, limite: int = 20) -> list[dict]:
    """Pessoas cujo nome tem o texto (começo de qualquer palavra, sem acento)."""
    q = catalogo_sem_acento(q.strip())
    freq = pessoas_frequentes()
    if not q:  # vazio: as mais frequentes
        return [sugestao(n) | {"n": q_} for n, q_ in sorted(freq.items(), key=lambda x: -x[1])[:limite]]
    out = [n for n in freq
           if any(p.startswith(q) for p in catalogo_sem_acento(n).split()) or catalogo_sem_acento(n).startswith(q)]
    out.sort(key=lambda n: (-freq[n], catalogo_sem_acento(n)))  # as mais frequentes primeiro
    return [sugestao(n) | {"n": freq[n]} for n in out[:limite]]


# ---- Aba Pessoas: rostos do catálogo todo, agrupados por semelhança ----
AGRUPAR_MIN = 0.45  # semelhança com o grupo para entrar nele (mesma régua das sugestões)


def ha_rostos() -> bool:
    """Algum rosto achado no catálogo? (a aba Pessoas só aparece com rostos)"""
    for arq in (catalogo.PASTA_CATALOGO / "pastas").glob(f"*/{ARQ_VETORES}"):
        if _ler(arq, {}):
            return True
    return False


def agrupar(vetores: list, fotos: list[str]) -> list[int]:
    """Agrupa rostos parecidos (centro de cada grupo; dois rostos da mesma foto nunca no mesmo grupo).
    Devolve o número do grupo de cada rosto: 1 = o maior."""
    n = len(vetores)
    if not n:
        return []
    X = np.stack([np.asarray(v, "float32") for v in vetores])
    grupo = [-1] * n
    soma, membros, fotos_g = [], [], []
    for _ in range(2):  # 2ª volta: cada rosto vai para o grupo mais parecido já formado
        for i in range(n):
            if grupo[i] >= 0:  # tira do grupo antes de procurar de novo
                g = grupo[i]
                soma[g] -= X[i]; membros[g].discard(i); fotos_g[g][fotos[i]] -= 1
                grupo[i] = -1
            melhor, mg = AGRUPAR_MIN, -1
            for g in range(len(soma)):
                if not membros[g] or fotos_g[g].get(fotos[i], 0) > 0:
                    continue
                c = soma[g] / (np.linalg.norm(soma[g]) or 1)
                sim = float(c @ X[i])
                if sim >= melhor:
                    melhor, mg = sim, g
            if mg < 0:
                soma.append(np.zeros_like(X[i])); membros.append(set()); fotos_g.append({})
                mg = len(soma) - 1
            grupo[i] = mg
            soma[mg] += X[i]; membros[mg].add(i); fotos_g[mg][fotos[i]] = fotos_g[mg].get(fotos[i], 0) + 1
    ordem = sorted((g for g in range(len(soma)) if membros[g]), key=lambda g: -len(membros[g]))
    novo = {g: j + 1 for j, g in enumerate(ordem)}
    return [novo[g] for g in grupo]


def preparar_revisao(itens: list[dict]) -> None:
    """Rostos ainda sem nome: sugestões de agora (pelos rostos já confirmados no catálogo todo) e o
    número do grupo de rostos parecidos ("Pessoa 1"). Muda os itens; os vetores não saem daqui."""
    vets = {}
    for it in itens:
        a = it.get("area")
        if a and a not in vets:
            vets[a] = _ler(catalogo.PASTA_CATALOGO / "pastas" / a / ARQ_VETORES, {})
    mem = Memoria()
    sem_nome, vs, fs = [], [], []
    for it in itens:
        if it["situacao"] == "confirmada":
            continue
        v = ((vets.get(it.get("area")) or {}).get(it["caminho"]) or {}).get(str(it["ave"]))
        if not v:
            continue
        # pendente: sugestões de agora; rejeitado ("não identificado"): fica sem nome sugerido
        it["sugestoes"] = mem.sugerir(v, top=3, ignorar=it["caminho"])[:3] if it["situacao"] == "pendente" else []
        sem_nome.append(it); vs.append(v); fs.append(it["caminho"].lower())
    gs = agrupar(vs, fs)
    n = {g: gs.count(g) for g in set(gs)}
    for it, g in zip(sem_nome, gs):  # rosto sem nenhum parecido: fica no grupo "aparecem uma vez" (sem número)
        it["rosto_grupo"] = g if n[g] > 1 else None
    sugerir_pelo_grupo(sem_nome, vs, gs, mem)


def sugerir_pelo_grupo(itens: list[dict], vets: list, grupos: list[int], mem) -> None:
    """Grupo de rostos parecidos ("Pessoa 1") em que um rosto já ganhou nome: o grupo todo é a mesma
    pessoa provável, então o nome vira sugestão (para confirmar) em todos os rostos pendentes dele.
    Usa o centro do grupo: rosto que sozinho não chega na régua ainda recebe o nome do grupo."""
    if not len(mem):
        return
    por_g: dict[int, list] = {}
    for it, v, g in zip(itens, vets, grupos):
        por_g.setdefault(g, []).append((it, v))
    for membros in por_g.values():
        if len(membros) < 2:
            continue
        c = np.sum([np.asarray(v, "float32") for _, v in membros], axis=0)
        c /= np.linalg.norm(c) or 1
        sug = mem.sugerir(c, top=1)
        if not sug:
            continue
        s = sug[0] | {"pelo_grupo": True}
        for it, _ in membros:
            if it["situacao"] != "pendente":  # rejeitado ("não identificado") continua sem nome sugerido
                continue
            atuais = it.get("sugestoes") or []
            if any((x.get("nome") or "").lower() == s["nome"].lower() for x in atuais):
                continue
            it["sugestoes"] = atuais[:2] + [s]  # o nome do grupo sempre aparece entre as 3
