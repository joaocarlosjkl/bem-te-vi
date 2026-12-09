"""
Bem-te-vi: objetos e cenas (módulo Coisas, VERSÃO DE TESTE).

- Objetos: o detector YOLOE "sem texto" (o mesmo dos outros grupos, ~4.500 tipos) marca cada coisa com um
  quadrado. Os seres vivos ficam com os grupos (grupos.ROTULOS_DETECTOR); aqui só o resto.
- Cenas: SigLIP 2 (open_clip "ViT-B-16-SigLIP2-384", Apache-2.0) compara a foto inteira com a lista CENAS.
  Os vetores dos textos ficam prontos em cenas_siglip2.npy (gerado por ferramentas/cenas_texto.py), para
  o programa não precisar do tokenizador.

Roda sobre as prévias (1600 px) de uma pasta já identificada e guarda em coisas.json da área da pasta:
{caminho: {"objetos": [{rotulo, nome, tipo, cat, conf, caixa}], "cenas": [{cena, nome, p}]}}.
Por enquanto nada vai para o .xmp: as decisões (✓ ✗) ficam em coisas_dec.json.
"""
from pathlib import Path

import numpy as np

AQUI = Path(__file__).parent
PASTA_DADOS = AQUI / "dados_coisas"
ARQ_TEXTO = AQUI / "cenas_siglip2.npy"
MODELO_CENAS = ("ViT-B-16-SigLIP2-384", "webli")
CONF_OBJ = 0.25
MAX_OBJ = 12
N_CENAS = 4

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
"""
ROTULOS = {}
for _x in _R.replace("\n", " ").split(";"):
    _p = [s.strip() for s in _x.split("|")]
    if len(_p) == 3 and _p[0]:
        ROTULOS[_p[0]] = (_p[1], _p[2])

_MOD = {}


def _modelo_cenas():
    if "cenas" not in _MOD:
        import os

        import open_clip
        import torch

        if any(PASTA_DADOS.glob("models--*/snapshots/*/*.safetensors")):
            os.environ.setdefault("HF_HUB_OFFLINE", "1")  # já baixado: não consulta o site
        m, _, prep = open_clip.create_model_and_transforms(MODELO_CENAS[0], pretrained=MODELO_CENAS[1],
                                                          cache_dir=str(PASTA_DADOS))
        m.eval()
        txt = torch.from_numpy(np.load(ARQ_TEXTO))
        _MOD["cenas"] = (m, prep, txt)
    return _MOD["cenas"]


def _detector():
    if "det" not in _MOD:
        from ultralytics import YOLOE

        from grupos import ROTULOS_DETECTOR

        import os

        antes = os.environ.pop("TORCH_FORCE_WEIGHTS_ONLY_LOAD", None)  # ver identificar._yolo
        try:
            det = YOLOE(str(AQUI / "yoloe-11l-seg-pf.pt"))
        finally:
            if antes is not None:
                os.environ["TORCH_FORCE_WEIGHTS_ONLY_LOAD"] = antes
        ids = [i for i, n in det.names.items() if n not in ROTULOS_DETECTOR]
        _MOD["det"] = (det, ids)
    return _MOD["det"]


def cenas_instaladas() -> bool:
    return ARQ_TEXTO.exists()


def objetos(img) -> list[dict]:
    """Coisas na foto (não seres vivos), da mais certa para a menos; uma por rótulo."""
    det, ids = _detector()
    r = det.predict(img, classes=ids, conf=CONF_OBJ, imgsz=640, verbose=False)[0]
    if r.boxes is None or len(r.boxes) == 0:
        return []
    w, h = img.size
    vistos, out = set(), []
    for cx, cf, k in sorted(zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist()), key=lambda x: -x[1]):
        rot = det.names[int(k)]
        if rot in vistos:
            continue
        vistos.add(rot)
        nome, cat = ROTULOS.get(rot, (rot, "?"))
        tipo = "parte" if cat == "À parte" else "cena" if cat == "Cena" else "objeto"
        out.append({"rotulo": rot, "nome": nome, "cat": cat, "tipo": tipo, "conf": round(cf, 3),
                    "caixa": [round(cx[0] / w, 4), round(cx[1] / h, 4), round(cx[2] / w, 4), round(cx[3] / h, 4)]})
        if len(out) >= MAX_OBJ:
            break
    return out


def cenas(img) -> list[dict]:
    """As N_CENAS cenas mais prováveis da foto inteira (p = parte de 100% entre as cenas da lista)."""
    import torch

    m, prep, txt = _modelo_cenas()
    with torch.no_grad():
        v = m.encode_image(prep(img).unsqueeze(0))
        v = v / v.norm(dim=-1, keepdim=True)
        lg = (v @ txt.T * m.logit_scale.exp() + m.logit_bias)[0]
        p = torch.softmax(lg, 0)
    o = p.argsort(descending=True)[:N_CENAS]
    return [{"cena": CENAS[i][0], "nome": CENAS[i][0].split("|")[1], "p": round(float(p[i]), 3)} for i in o.tolist()]


def analisar(img) -> dict:
    return {"objetos": objetos(img), "cenas": cenas(img) if cenas_instaladas() else []}
