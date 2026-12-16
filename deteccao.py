"""
Bem-te-vi: o que os detectores acham em cada foto, guardado enquanto a foto está sendo identificada.

Várias partes precisam da mesma foto reduzida e das mesmas caixas (outros seres vivos, objetos, rostos).
Aqui cada coisa é calculada UMA vez por foto e fica presa à própria imagem (some junto com ela).
"""

from PIL import Image

CONF_YOLOE = 0.10  # guarda também as caixas fracas (servem para ajustar a marcação); quem usa filtra


def _guarda(img) -> dict:
    if not hasattr(img, "_bemtevi"):
        img._bemtevi = {}
    return img._bemtevi


def reduzida(img: Image.Image, lado: int = 1600) -> Image.Image:
    """Cópia da foto com o maior lado em `lado` px (LANCZOS). Não altere: é a mesma para todos."""
    g = _guarda(img)
    if ("menor", lado) not in g:
        menor = img.copy()
        menor.thumbnail((lado, lado), Image.LANCZOS)
        g["menor", lado] = menor
    return g["menor", lado]


_NOMES: dict = {}


def nomes(detector) -> dict:
    """{número: rótulo} do detector. `detector.names` é recalculado a cada leitura (lento): guarda-se uma vez."""
    if id(detector) not in _NOMES:
        _NOMES[id(detector)] = dict(detector.names)
    return _NOMES[id(detector)]


def _sem_repetidas(itens: list, limite: float = 0.7) -> list:
    """Do mais certo para o menos, sem as caixas quase iguais a uma já aceita (o mesmo corte do detector)."""
    area = lambda c: max(0.0, c[2] - c[0]) * max(0.0, c[3] - c[1])
    out = []
    for x in itens:
        c = x[0]
        for y in out:
            a = y[0]
            i = area([max(c[0], a[0]), max(c[1], a[1]), min(c[2], a[2]), min(c[3], a[3])])
            if i > limite * (area(c) + area(a) - i):
                break
        else:
            out.append(x)
    return out


def caixas_yoloe(detector, img: Image.Image) -> list[tuple]:
    """Tudo o que o detector de vocabulário próprio viu: [(caixa em px da foto, confiança, rótulo)].
    Seres vivos e objetos numa passada só. O detector normalmente fica com UMA caixa por lugar, de qualquer tipo, e
    uma "pedra" escondia a abelha: aqui as repetidas saem dentro de cada conjunto (vivos; objetos), em separado."""
    g = _guarda(img)
    if "yoloe" not in g:
        import coisas
        from grupos import ROTULOS_DETECTOR

        rotulos = nomes(detector)
        ids = sorted({i for i, n in rotulos.items() if n in ROTULOS_DETECTOR} | set(coisas._ids(detector)))
        menor = reduzida(img)
        esc = img.width / menor.width
        r = detector.predict(menor, classes=ids, conf=CONF_YOLOE, imgsz=640, agnostic_nms=False, verbose=False)[0]
        todas = [] if r.boxes is None else [
            ([v * esc for v in cx], cf, rotulos[int(k)])
            for cx, cf, k in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist())]
        todas.sort(key=lambda x: -x[1])
        g["yoloe"] = (_sem_repetidas([x for x in todas if x[2] in ROTULOS_DETECTOR])
                      + _sem_repetidas([x for x in todas if x[2] not in ROTULOS_DETECTOR]))
    return g["yoloe"]


PESSOA, AVE = 0, 14  # classes do YOLO das aves
CONF_PESSOA = 0.25


def guardar_pessoas(img, caixas: list) -> None:
    _guarda(img)["pessoas"] = caixas


def pessoas(detector, img) -> list:
    """Caixas [x1, y1, x2, y2, confiança] (px da foto) das pessoas vistas pelo YOLO: as guardadas na passada das aves, ou uma passada agora."""
    g = _guarda(img)
    if "pessoas" not in g:
        menor = reduzida(img)
        esc = img.width / menor.width
        r = detector.predict(menor, classes=[PESSOA], conf=CONF_PESSOA, imgsz=640, verbose=False)[0]
        g["pessoas"] = [[v * esc for v in cx] + [cf] for cx, cf in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist())
                        ] if r.boxes is not None else []
    return g["pessoas"]
