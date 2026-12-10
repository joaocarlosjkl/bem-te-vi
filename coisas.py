"""
Bem-te-vi: objetos e cenas (módulos "Objetos" e "Cenas", ao lado dos grupos de seres vivos).

- Objetos: o detector YOLOE "sem texto" (o mesmo dos outros grupos, ~4.500 tipos) marca cada coisa com um
  quadrado; os seres vivos ficam com os grupos (grupos.ROTULOS_DETECTOR). As 3 sugestões: o que o detector
  viu e, depois, o que o SigLIP 2 acha do recorte entre os objetos da lista (ROTULOS).
- Cenas: SigLIP 2 (open_clip "ViT-B-16-SigLIP2-384", Apache-2.0) compara a foto inteira com a lista CENAS.
  A cena vira uma marcação da foto inteira (como a planta que ocupa a foto).
Os vetores dos textos ficam prontos em coisas_siglip2.npz (gerado por ferramentas/cenas_texto.py), para o
programa não precisar do tokenizador. Tags: Coisas|Categoria|Objeto e Cenas|Grupo|Cena (em português).
"""
from pathlib import Path

import numpy as np

AQUI = Path(__file__).parent
PASTA_DADOS = AQUI / "dados_coisas"
ARQ_TEXTO = AQUI / "coisas_siglip2.npz"
MODELO_CENAS = ("ViT-B-16-SigLIP2-384", "webli")
CONF_OBJ = 0.30      # certeza mínima do detector
AREA_OBJ = 0.005     # objeto menor que isso da foto fica de fora
MAX_OBJ = 5
MIN_CENA = 0.15      # cena mais provável abaixo disso: sem marcação de cena
CAT_SEM_CAIXA = {"Cena", "Céu"}       # o detector viu uma cena: quem cuida é o módulo Cenas
# Coisas que não fazem sentido no Brasil (neve, gelo, esqui, hóquei, críquete...): o detector nem procura,
# e o quadrado fica com o tipo mais provável que sobra (ex.: limpa-neve -> caminhão)
import re as _re

FORA_DO_BRASIL = _re.compile(r"snow|(?<!water )ski\b|skiing|^ski |sled|sleigh|icicle|igloo|glacier|iceberg|ice (cave|floe|shelf|"
                             r"sculpture|skating|hockey)|frost\b|frosty|tundra|hockey|cricket|curling|blizzard")
CENA_SEM_MARCA = {"Vida selvagem", "Objetos", "Retrato"}  # bicho/planta, objeto ou pessoa: os outros módulos cuidam

# (caminho na árvore em português, texto em inglês para o modelo)
CENAS = [
    ("Natureza|Montanha", "mountains"), ("Natureza|Serra rochosa", "rocky mountain ridge"), ("Natureza|Cânion", "a canyon"),
    ("Natureza|Campo rupestre", "rocky grassland with shrubs"), ("Natureza|Cerrado", "brazilian savanna, cerrado"),
    ("Natureza|Floresta", "a forest"), ("Natureza|Mata fechada", "dense tropical rainforest"), ("Natureza|Campo", "open grassland field"),
    ("Natureza|Pasto", "cattle pasture"), ("Natureza|Plantação", "a crop plantation"), ("Natureza|Jardim", "a garden"),
    ("Natureza|Gruta", "a cave"), ("Natureza|Pedra", "rocks and boulders"), ("Natureza|Pintura rupestre", "rock art painting on a stone wall"),
    ("Natureza|Trilha", "a hiking trail"), ("Natureza|Estrada de terra", "a dirt road"),
    ("Água|Cachoeira", "a waterfall"), ("Água|Rio", "a river"), ("Água|Riacho", "a small stream"), ("Água|Lago", "a lake"),
    ("Água|Lagoa", "a pond"), ("Água|Poço", "a natural swimming hole"), ("Água|Praia", "a beach"), ("Água|Mar", "the sea"),
    ("Água|Represa", "a dam reservoir"), ("Água|Brejo", "a wetland marsh"),
    ("Céu|Pôr do sol", "a sunset"), ("Céu|Nascer do sol", "a sunrise"), ("Céu|Lua", "the moon"), ("Céu|Céu estrelado", "starry night sky"),
    ("Céu|Nuvens", "clouds in the sky"), ("Céu|Neblina", "fog and mist"), ("Céu|Noite", "a night scene"), ("Céu|Chuva", "rain"),
    ("Céu|Arco-íris", "a rainbow"), ("Céu|Tempestade", "a storm"),
    ("Cidade|Rua", "a city street"), ("Cidade|Prédios", "tall buildings"), ("Cidade|Praça", "a town square"), ("Cidade|Parque", "a city park"),
    ("Cidade|Cidade pequena", "a small town"), ("Cidade|Rodovia", "a highway"),
    ("Construções|Casa", "a house"), ("Construções|Igreja", "a church"), ("Construções|Templo", "a temple"), ("Construções|Ponte", "a bridge"),
    ("Construções|Museu", "a museum exhibition"), ("Construções|Ruínas", "ruins"), ("Construções|Cabana", "a hut"), ("Construções|Fazenda", "a farm"),
    ("Interior|Sala", "a living room"), ("Interior|Cozinha", "a kitchen"), ("Interior|Quarto", "a bedroom"), ("Interior|Restaurante", "a restaurant"),
    ("Interior|Loja", "a shop"),
    ("Eventos|Festa", "a party"), ("Eventos|Aniversário", "a birthday party"), ("Eventos|Casamento", "a wedding"), ("Eventos|Formatura", "a graduation ceremony"),
    ("Eventos|Show", "a concert"), ("Eventos|Cerimônia", "a ritual ceremony"), ("Eventos|Fogos de artifício", "fireworks"), ("Eventos|Fogueira", "a campfire"),
    ("Eventos|Refeição", "people sharing a meal at a table"), ("Eventos|Esporte", "a sports game"),
    ("Comida|Prato de comida", "a plate of food"), ("Comida|Bolo", "a cake"), ("Comida|Bebida", "a drink"), ("Comida|Frutas", "fruits"),
    ("Retrato|Pessoa", "a portrait of a person"), ("Retrato|Grupo de pessoas", "a group of people"), ("Retrato|Bebê", "a baby"),
    ("Vida selvagem|Animal", "a wild animal"), ("Vida selvagem|Ave", "a bird"), ("Vida selvagem|Inseto", "an insect close-up"),
    ("Vida selvagem|Flor", "a flower close-up"), ("Vida selvagem|Planta", "a plant"),
    ("Objetos|Carro", "a car"), ("Objetos|Barco", "a boat"), ("Objetos|Bicicleta", "a bicycle"), ("Objetos|Instrumento musical", "a musical instrument"),
    ("Objetos|Artesanato", "handicraft"), ("Objetos|Arte", "an artwork"), ("Objetos|Escultura", "a sculpture"), ("Objetos|Placa", "a sign"),
]

# Rótulos do detector: nome em português e categoria. "Cena" = o detector viu uma cena (fica junto das cenas);
# "À parte" = ações, abstratos, pessoas, partes do corpo (teste: só para ver se servem). Rótulo sem tradução
# aparece em inglês.
_R = """
agriculture|agricultura|À parte; alcove|nicho|Construção; amphitheater|anfiteatro|Construção; antler|chifre|À parte;
apple|maçã|Comida; aqua|água-marinha|À parte; archaelogical excavation|escavação arqueológica|Cena; artifact|artefato|Objeto;
autumn leave|folha seca|Natureza; baby bottle|mamadeira|Objeto; backyard|quintal|Cena; bait|isca|Objeto; balloon|balão|Festa;
barrel|barril|Objeto; beach|praia|Cena; beak|bico|À parte; bicycle|bicicleta|Veículo; birthday card|cartão de aniversário|Festa;
boat|barco|Veículo; boat house|casa de barcos|Construção; boulder|rocha|Natureza; bracelet|pulseira|Roupa e acessório;
bread|pão|Comida; bubble|bolha|À parte; bubble gum|chiclete|Comida; bureau|cômoda|Móvel; cake|bolo|Comida; canvas|tela de pintura|Arte;
car|carro|Veículo; ceiling|teto|Construção; chair|cadeira|Móvel; charm|pingente|Roupa e acessório; checkbook|talão de cheques|Objeto;
clogs|tamancos|Roupa e acessório; close-up|close|À parte; cloud|nuvem|Céu; computer room|sala de computadores|Cena; concert hall|sala de concerto|Cena;
countryside|zona rural|Cena; crape|crepe|Roupa e acessório; creek|riacho|Cena; cricket ball|bola de críquete|Esporte; cup|xícara|Utensílio;
cymbal|prato (instrumento)|Instrumento musical; darkness|escuridão|À parte; decorative picture|quadro decorativo|Arte; desert|deserto|Cena;
dinning table|mesa de jantar|Móvel; dirt field|terreno de terra|Cena; dot|ponto|À parte; driftwood|madeira à deriva|Natureza; drum|tambor|Instrumento musical;
dust|poeira|À parte; ear|orelha|À parte; elevator|elevador|Construção; ember|brasa|Fogo; erosion|erosão|Natureza; eye|olho|À parte;
face towel|toalha de rosto|Objeto; feather|pena|Natureza; fence|cerca|Construção; field|campo|Cena; fire pit|fogueira|Fogo; flare|reflexo de luz|À parte;
flip-flop|chinelo|Roupa e acessório; floral arrangement|arranjo de flores|Arte; footprint|pegada|Natureza; fridge|geladeira|Eletrodoméstico;
fruit|fruta|Comida; fruit dish|fruteira|Utensílio; gift box|caixa de presente|Festa; glass building|prédio de vidro|Construção; glasses|óculos|Roupa e acessório;
grandfather|avô|À parte; grandparent|avós|À parte; grassland|campo aberto|Cena; grotto|gruta|Cena; grove|bosque|Cena; habitat|habitat|À parte;
hail|granizo|Céu; hammock|rede|Móvel; handbag|bolsa|Roupa e acessório; hardwood|madeira|Natureza; hassock|pufe|Móvel; hat|chapéu|Roupa e acessório;
hayfield|campo de feno|Cena; hedge|cerca viva|Natureza; hill station|vila na serra|Cena; hole|buraco|Natureza; ice sculpture|escultura de gelo|Arte;
icicle|pingente de gelo|Natureza; infant bed|berço|Móvel; jeans|calça jeans|Roupa e acessório; jelly bean|jujuba|Comida; keyboard|teclado|Eletrônico;
khaki|cáqui|À parte; kite|pipa|Brinquedo; knot|nó|Objeto; limb|galho|Natureza; moon|lua|Céu; mountain path|trilha na montanha|Cena;
mountain view|vista da montanha|Cena; museum|museu|Construção; music stool|banco de piano|Móvel; nature|natureza|À parte; nature reserve|reserva natural|Cena;
necklace|colar|Roupa e acessório; night|noite|Céu; office desk|mesa de escritório|Móvel; oilrig|plataforma de petróleo|Construção;
orchestra pit|fosso da orquestra|Cena; outcrop|afloramento rochoso|Natureza; path|caminho|Cena; pegleg|perna de pau|À parte; pen|caneta|Objeto;
person|pessoa|À parte; plane|avião|Veículo; plantation|plantação|Cena; playroom|brinquedoteca|Cena; plaza|praça|Cena; plume|penacho|Natureza;
pocket bread|pão sírio|Comida; pole|poste|Construção; projection screen|tela de projeção|Eletrônico; puppet|fantoche|Brinquedo; rake|ancinho|Ferramenta;
residence|residência|Construção; ring|anel|Roupa e acessório; rise building|prédio alto|Construção; rock arch|arco de pedra|Natureza; rock face|paredão de pedra|Natureza;
rodeo arena|arena de rodeio|Cena; rosemary|alecrim|Comida; ruins|ruínas|Construção; sand|areia|Natureza; sand bar|banco de areia|Natureza;
scenery|paisagem|Cena; seashell|concha|Natureza; sharpener|apontador|Objeto; shelf|prateleira|Móvel; shelter|abrigo|Construção; shield|escudo|Objeto;
shorts|bermuda|Roupa e acessório; sibling|irmãos|À parte; skateboard|skate|Esporte; sky|céu|Céu; sleepwear|pijama|Roupa e acessório;
slipper|pantufa|Roupa e acessório; smartphone|celular|Eletrônico; smoke|fumaça|Fogo; snowball|bola de neve|Natureza; snowplow|limpa-neve|Veículo;
sparkler|estrelinha|Festa; speaker|caixa de som|Eletrônico; sphere|esfera|À parte; spider web|teia de aranha|Natureza; stab|facada|À parte;
street light|poste de luz|Construção; stuffed toy|bicho de pelúcia|Brinquedo; stump|toco|Natureza; subwoofer|caixa de som (grave)|Eletrônico;
sunglasses|óculos de sol|Roupa e acessório; surfboard|prancha de surfe|Esporte; suv|caminhonete|Veículo; swimming hole|poço|Cena; switch|interruptor|Construção;
telegraph pole|poste|Construção; tent|barraca|Objeto; thicket|matagal|Cena; tile wall|parede de azulejo|Construção; toothpick|palito|Objeto;
toy|brinquedo|Brinquedo; tree farm|reflorestamento|Cena; tree root|raiz|Natureza; trio|trio|À parte; tripod|tripé|Objeto; typewriter|máquina de escrever|Objeto;
umbrella|guarda-chuva|Objeto; vase|vaso|Objeto; vegetable|legume|Comida; vegetable garden|horta|Cena; waste container|lixeira|Objeto;
watch|relógio|Roupa e acessório; water|água|Natureza; water drop|gota d'água|Natureza; waterfall|cachoeira|Cena; waterway|curso d'água|Cena;
weapon|arma|Objeto; wet|molhado|À parte; wetland|área alagada|Cena; wheat|trigo|Comida; windmill|moinho de vento|Construção; wing|asa|À parte;
winter scene|cena de inverno|Cena; workshop|oficina|Cena; wound|ferida|À parte; table|mesa|Móvel; bottle|garrafa|Utensílio; book|livro|Objeto;
bench|banco|Móvel; house|casa|Construção; building|prédio|Construção; bridge|ponte|Construção; church|igreja|Construção; window|janela|Construção;
door|porta|Construção; wall|parede|Construção; roof|telhado|Construção; road|estrada|Cena; street|rua|Cena; mountain|montanha|Cena; hill|morro|Cena;
river|rio|Cena; lake|lago|Cena; sea|mar|Cena; sunset|pôr do sol|Céu; sunrise|nascer do sol|Céu; fire|fogo|Fogo; candle|vela|Objeto;
guitar|violão|Instrumento musical; camera|câmera|Eletrônico; laptop|notebook|Eletrônico; motorcycle|moto|Veículo; truck|caminhão|Veículo; bus|ônibus|Veículo;
quarry|pedreira|Cena; water ski|esqui aquático|Esporte; backpack|mochila|Roupa e acessório; bowl|tigela|Utensílio; plate|prato|Utensílio;
glass|copo|Utensílio; wine glass|taça|Utensílio; knife|faca|Utensílio; spoon|colher|Utensílio; fork|garfo|Utensílio; pot|panela|Utensílio;
television|televisão|Eletrônico; clock|relógio de parede|Objeto; lamp|luminária|Objeto; sofa|sofá|Móvel; bed|cama|Móvel; desk|escrivaninha|Móvel;
cabinet|armário|Móvel; train|trem|Veículo; airplane|avião|Veículo; helicopter|helicóptero|Veículo; tractor|trator|Veículo; canoe|canoa|Veículo;
kayak|caiaque|Veículo; horse cart|carroça|Veículo; ball|bola|Esporte; soccer ball|bola de futebol|Esporte; flag|bandeira|Objeto; sign|placa|Objeto;
painting|pintura|Arte; sculpture|escultura|Arte; statue|estátua|Arte; mask|máscara|Arte; basket|cesto|Objeto; box|caixa|Objeto; rope|corda|Objeto;
bag|sacola|Objeto; bucket|balde|Objeto; ladder|escada de mão|Objeto; stairs|escada|Construção; fountain|chafariz|Construção; tower|torre|Construção;
lighthouse|farol|Construção; well|poço d'água|Construção; gate|portão|Construção; dress|vestido|Roupa e acessório; shirt|camisa|Roupa e acessório;
shoe|sapato|Roupa e acessório; cap|boné|Roupa e acessório; binoculars|binóculo|Objeto; telescope|telescópio|Objeto; flashlight|lanterna|Objeto;
firework|fogos de artifício|Festa; candle holder|castiçal|Objeto; rug|tapete|Objeto; pillow|travesseiro|Objeto; blanket|cobertor|Objeto;
pizza|pizza|Comida; sandwich|sanduíche|Comida; coffee|café|Comida; beer|cerveja|Comida; wine|vinho|Comida; ice cream|sorvete|Comida;
cheese|queijo|Comida; meat|carne|Comida; rice|arroz|Comida; corn|milho|Comida; banana|banana|Comida; orange|laranja|Comida; grape|uva|Comida;
"""
# Nome da categoria na árvore das tags (Coisas|Veículos|Carro)
_PLURAL = {"Veículo": "Veículos", "Móvel": "Móveis", "Utensílio": "Utensílios", "Brinquedo": "Brinquedos",
           "Eletrônico": "Eletrônicos", "Eletrodoméstico": "Eletrodomésticos", "Ferramenta": "Ferramentas",
           "Instrumento musical": "Instrumentos musicais", "Construção": "Construções", "Objeto": "Outros objetos",
           "Festa": "Festas", "Roupa e acessório": "Roupas e acessórios"}
ROTULOS = {}
for _x in _R.replace("\n", " ").split(";"):
    _p = [s.strip() for s in _x.split("|")]
    if len(_p) == 3 and _p[0]:
        ROTULOS[_p[0]] = (_p[1], _PLURAL.get(_p[2], _p[2]))

# Pessoas, bichos e plantas têm módulos próprios: o módulo Objetos não marca nada disso. Ficam de fora
# a categoria "À parte" (pessoas, partes do corpo...), as partes de bicho/planta abaixo e os rótulos sem
# tradução que são pessoa, bicho, planta ou corpo (coisas_fora.json, tirado do WordNet).
SERES_VIVOS = {"person", "rosemary"}
# Vestígios e pedaços de bicho/planta SÃO marcados (o bicho/planta inteiro não), em Natureza
VESTIGIOS = {"feather": "pena", "footprint": "pegada", "spider web": "teia de aranha", "autumn leave": "folha seca",
             "limb": "galho", "stump": "toco", "tree root": "raiz", "hedge": "cerca viva", "plume": "penacho",
             "seashell": "concha", "nest": "ninho", "bird nest": "ninho de passarinho", "bone": "osso", "skull": "crânio",
             "egg": "ovo", "fossil": "fóssil", "skeleton": "esqueleto", "antler": "chifre"}
for _r, _pt in VESTIGIOS.items():
    ROTULOS[_r] = (_pt, "Natureza")
# Vistos nos testes, sem tradução antes
ROTULOS.update({"harbor": ("porto", "Construções"), "log": ("lenha", "Natureza"), "wood": ("madeira", "Natureza"),
                "driftwood": ("madeira", "Natureza"), "plywood": ("compensado", "Outros objetos")})
_FORA = None


def _fora(rotulo: str) -> bool:
    global _FORA
    if _FORA is None:
        import json

        arq = AQUI / "coisas_fora.json"
        _FORA = set(json.loads(arq.read_text(encoding="utf-8"))) if arq.exists() else set()
    if rotulo in SERES_VIVOS or ROTULOS.get(rotulo, ("", ""))[1] == "À parte":
        return True
    return rotulo not in ROTULOS and rotulo in _FORA  # os traduzidos já foram escolhidos à mão


_MOD = {}


def _modelo_siglip():
    """SigLIP 2 + vetores dos textos {"cenas", "objetos"} (uma vez por processo)."""
    if "siglip" not in _MOD:
        import os

        import open_clip
        import torch

        if modelo_baixado():
            os.environ.setdefault("HF_HUB_OFFLINE", "1")  # já baixado: não consulta o site
        m, _, prep = open_clip.create_model_and_transforms(MODELO_CENAS[0], pretrained=MODELO_CENAS[1],
                                                          cache_dir=str(PASTA_DADOS))
        m.eval()
        z = np.load(ARQ_TEXTO)
        _MOD["siglip"] = (m, prep, torch.from_numpy(z["cenas"]), torch.from_numpy(z["objetos"]), [str(x) for x in z["objetos_rot"]])
    return _MOD["siglip"]


def modelo_baixado() -> bool:
    return any(PASTA_DADOS.glob("models--*/snapshots/*/*.safetensors"))


def instalado(grupo: str) -> bool:
    ok = modelo_baixado() and ARQ_TEXTO.exists()
    return ok and (grupo != "objetos" or (AQUI / "yoloe-11l-seg-pf.pt").exists())


def preparar():
    """Baixa o SigLIP 2 (módulos Objetos e Cenas; ~1,5 GB, uma vez só)."""
    if not modelo_baixado():
        import open_clip

        print("Baixando o modelo de objetos e cenas (~1,5 GB, uma vez só)...")
        open_clip.create_model_and_transforms(MODELO_CENAS[0], pretrained=MODELO_CENAS[1], cache_dir=str(PASTA_DADOS))


def _probs(img, qual: str):
    import torch

    m, prep, tc, to, _ = _modelo_siglip()
    with torch.no_grad():
        v = m.encode_image(prep(img.convert("RGB")).unsqueeze(0))
        v = v / v.norm(dim=-1, keepdim=True)
        t = tc if qual == "cenas" else to
        return torch.softmax((v @ t.T * m.logit_scale.exp() + m.logit_bias)[0], 0)


def _item(grupo: str, nome: str, cat: str, score: float, rotulo: str = "") -> dict:
    """Sugestão no mesmo formato das espécies dos outros grupos (a tela e a decisão tratam igual)."""
    reino = "Coisas" if grupo == "objetos" else "Cenas"
    return {"cientifico": nome, "nome": nome, "nome_pt": True, "nome_en": "", "score": round(float(score), 4),
            "grupo": grupo, "reino": reino, "classe": cat, "ordem": "", "familia": "", "genero": "", "filo": "",
            "rotulo": rotulo}


def sugerir_objeto(rec, rotulo: str, conf: float, top: int = 3) -> list[dict]:
    """1ª = o que o detector viu; depois as mais prováveis pelo SigLIP no recorte (sem repetir)."""
    _, _, _, _, rots = _modelo_siglip()
    p = _probs(rec, "objetos")
    nome, cat = ROTULOS.get(rotulo, (rotulo, "Objetos"))
    out = [_item("objetos", nome, cat if cat != "?" else "Objetos", conf, rotulo)]
    for i in p.argsort(descending=True).tolist():
        r = rots[i]
        n, c = ROTULOS[r]
        if n != nome and all(n != o["nome"] for o in out):
            out.append(_item("objetos", n, c, p[i], r))
        if len(out) >= top:
            break
    return out


def sugerir_cena(img, top: int = 3) -> list[dict]:
    """Cenas mais prováveis, sem as que os outros módulos cuidam (bicho, planta, objeto, retrato): numa foto
    de estrada com um bicho, "Animal" ganhava e a estrada sumia."""
    p = _probs(img, "cenas")
    out = []
    for i in p.argsort(descending=True).tolist():
        cat, nome = CENAS[i][0].split("|")
        if cat in CENA_SEM_MARCA or nome in CENA_SEM_MARCA:
            continue
        out.append(_item("cenas", nome, cat, p[i], CENAS[i][1]))
        if len(out) == top:
            break
    return out


def _ids(det) -> list[int]:
    from grupos import ROTULOS_DETECTOR

    chave = ("ids", id(det))
    if chave not in _MOD:
        _MOD[chave] = [i for i, n in det.names.items() if n not in ROTULOS_DETECTOR and not FORA_DO_BRASIL.search(n)
                       and not _fora(n)
                       and ROTULOS.get(n, ("", ""))[1] not in CAT_SEM_CAIXA]
    return _MOD[chave]


def achar_objetos(det, img, ocupadas: list) -> list[tuple]:
    """Objetos na foto: [(recorte, conf, caixa em pixels, rótulo)], do mais certo para o menos; um por rótulo.
    Fica de fora o que cai em cima de uma marcação já achada (`ocupadas`: caixas em pixels)."""
    from PIL import Image

    menor = img.copy()
    menor.thumbnail((1600, 1600), Image.LANCZOS)
    esc = img.width / menor.width
    r = det.predict(menor, classes=_ids(det), conf=CONF_OBJ, imgsz=640, verbose=False)[0]
    if r.boxes is None or len(r.boxes) == 0:
        return []
    area = lambda c: max(0.0, c[2] - c[0]) * max(0.0, c[3] - c[1])
    inter = lambda a, b: area([max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])])
    ocupadas = [o for o in ocupadas if area(o) < 0.8 * img.width * img.height]  # a foto inteira (planta, cena) não conta
    vistos, out = set(), []
    for cx, cf, k in sorted(zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist()), key=lambda x: -x[1]):
        rot = det.names[int(k)]
        cx = [v * esc for v in cx]
        if rot in vistos or area(cx) < AREA_OBJ * img.width * img.height:
            continue
        if any(inter(cx, o) > 0.5 * min(area(cx), area(o)) for o in ocupadas):
            continue
        vistos.add(rot)
        w, h = cx[2] - cx[0], cx[3] - cx[1]
        caixa = (int(max(0, cx[0])), int(max(0, cx[1])), int(min(img.width, cx[2])), int(min(img.height, cx[3])))
        corte = (int(max(0, cx[0] - .1 * w)), int(max(0, cx[1] - .1 * h)), int(min(img.width, cx[2] + .1 * w)), int(min(img.height, cx[3] + .1 * h)))
        out.append((img.crop(corte), cf, caixa, rot))
        if len(out) >= MAX_OBJ:
            break
    return out


def marcacoes(det, img, grupos: list[str], ocupadas: list, top: int = 3) -> list[dict]:
    """Marcações de objetos e cena para identificar.py: {rec, conf, caixa (pixels), rot, grupo, sugestoes}."""
    out = []
    if "objetos" in grupos and det is not None:
        for rec, cf, cx, rot in achar_objetos(det, img, ocupadas):
            out.append({"rec": rec, "conf": cf, "caixa": cx, "rot": rot, "grupo": "objetos",
                        "sugestoes": sugerir_objeto(rec, rot, cf, top)})
    if "cenas" in grupos:
        menor = img.copy()
        menor.thumbnail((800, 800))
        sug = sugerir_cena(menor, top)
        # até 2 cenas (fogueira E cabana; estrada E chuva...): cada uma com as outras como alternativa
        for k, s in enumerate(sug[:2]):
            if s["score"] >= MIN_CENA:
                out.append({"rec": menor, "conf": None, "caixa": (0, 0, img.width, img.height), "rot": None,
                            "grupo": "cenas", "sugestoes": [s] + [x for j, x in enumerate(sug) if j != k]})
    return out


def registros(marcas: list[dict], largura: int, altura: int) -> list[dict]:
    """Objetos e cena achados, como vão para o resultados.json (campo "coisas" da foto; não são marcações:
    a tela só informa e a pessoa confirma ou rejeita). id: "o1", "o2"... objetos; "c1" a cena."""
    out, n = [], 0
    for m in marcas:
        cx = m["caixa"]
        if m["grupo"] == "cenas":
            id_, caixa = f"c{sum(1 for x in out if x['grupo'] == 'cenas') + 1}", None
        else:
            n += 1
            id_ = f"o{n}"
            caixa = [round(cx[0] / largura, 4), round(cx[1] / altura, 4), round(cx[2] / largura, 4), round(cx[3] / altura, 4)]
        out.append({"id": id_, "grupo": m["grupo"], "caixa": caixa, "conf": m["conf"], "detector": m["rot"],
                    "sugestoes": m["sugestoes"]})
    return out


def buscar(texto: str, limite: int = 8) -> list[dict]:
    """Objetos e cenas cujo nome em português começa (em alguma palavra) com o texto ("Outra espécie")."""
    import unicodedata

    sa = lambda x: "".join(c for c in unicodedata.normalize("NFD", x.lower()) if unicodedata.category(c) != "Mn")
    q = sa(texto.strip())
    if len(q) < 2:
        return []
    out, vistos = [], set()
    for nome, cat, grupo in ([(n, c, "objetos") for r, (n, c) in ROTULOS.items() if c not in CAT_SEM_CAIXA and not FORA_DO_BRASIL.search(r) and not _fora(r)]
                             + [(c.split("|")[1], c.split("|")[0], "cenas") for c, _ in CENAS if c.split("|")[0] not in CENA_SEM_MARCA]):
        if (grupo, nome) in vistos:
            continue
        palavras = sa(nome).replace("-", " ").split()
        if sa(nome).startswith(q) or any(p.startswith(q) for p in palavras):
            vistos.add((grupo, nome))
            out.append(dict(_item(grupo, maiuscula_1(nome), cat, 0), score=None))
    out.sort(key=lambda x: (not sa(x["nome"]).startswith(q), x["nome"]))
    return out[:limite]


def maiuscula_1(s: str) -> str:
    return s[:1].upper() + s[1:]
