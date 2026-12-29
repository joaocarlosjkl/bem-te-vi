"""
Bem-te-vi: os grupos de seres vivos (módulos).

Cada grupo é um módulo que a pessoa escolhe na instalação e em cada pasta ("O que procurar").
Um grupo junta classes (ou um reino inteiro) da árvore do BioCLIP (TreeOfLife-200M):
  - "classes": nomes no 3º nível da árvore [reino, filo, classe, ...];
  - "reinos": o reino inteiro (plantas, fungos).
Na tela os nomes ficam em português; nas tags, a árvore científica (Biota|Animalia|Mammalia|...).

A aba da esquerda é do REINO (Animais, Plantas, Fungos); dentro dela, cada grupo.
"""

GRUPOS = {
    "aves":         {"nome": "Aves",          "icone": "🪶", "aba": "animais", "reino": "Animalia", "classes": ["Aves"]},
    "mamiferos":    {"nome": "Mamíferos",     "icone": "🐾", "aba": "animais", "reino": "Animalia", "classes": ["Mammalia"]},
    "repteis":      {"nome": "Répteis",       "icone": "🦎", "aba": "animais", "reino": "Animalia",
                     "classes": ["Squamata", "Testudines", "Crocodylia", "Reptilia", "Rhynchocephalia"]},
    "anfibios":     {"nome": "Anfíbios",      "icone": "🐸", "aba": "animais", "reino": "Animalia", "classes": ["Amphibia"]},
    "peixes":       {"nome": "Peixes",        "icone": "🐟", "aba": "animais", "reino": "Animalia",
                     "classes": ["Actinopterygii", "Elasmobranchii", "Sarcopterygii", "Holocephali"]},
    "insetos":      {"nome": "Insetos",       "icone": "🪲", "aba": "animais", "reino": "Animalia", "classes": ["Insecta"]},
    "aracnideos":   {"nome": "Aracnídeos",    "icone": "🕷", "aba": "animais", "reino": "Animalia", "classes": ["Arachnida"]},
    "invertebrados": {"nome": "Outros invertebrados", "icone": "🐌", "aba": "animais", "reino": "Animalia",
                     "classes": ["Gastropoda", "Malacostraca", "Bivalvia", "Diplopoda", "Chilopoda", "Clitellata",
                                 "Cephalopoda", "Anthozoa", "Asteroidea", "Echinoidea", "Scyphozoa", "Hydrozoa"]},
    "plantas":      {"nome": "Plantas",       "icone": "🌿", "aba": "plantas", "reino": "Plantae", "reinos": ["Plantae"]},
    "fungos":       {"nome": "Fungos",        "icone": "🍄", "aba": "fungos", "reino": "Fungi", "reinos": ["Fungi"]},
    # Rostos de pessoas: não é ser vivo do BioCLIP (sem reino/classes); modelos próprios em rostos.py
    "pessoas":      {"nome": "Pessoas",       "icone": "👤", "aba": "pessoas", "pessoa": True},
    # Não são seres vivos (coisas.py): detector + SigLIP 2; tags em português (Coisas|Categoria|Objeto)
    "objetos":      {"nome": "Objetos",       "icone": "🏷", "aba": "coisas", "reino": "Coisas", "coisa": True},
    "cenas":        {"nome": "Cenas",         "icone": "🏞", "aba": "coisas", "reino": "Cenas", "coisa": True},
}
COISAS = {k for k, g in GRUPOS.items() if g.get("coisa")}

ABAS = {"animais": "Animais", "plantas": "Plantas", "fungos": "Fungos", "pessoas": "Pessoas", "coisas": "Coisas"}

# O BioCLIP põe alguns grupos sob "Metazoa" em vez de "Animalia" (ex.: peixes): vale como Animalia.
REINO_IGUAL = {"Metazoa": "Animalia", "Archaeplastida": "Plantae"}


def cientifico(genero: str, epiteto: str) -> str:
    """Nome científico a partir do gênero e do epíteto do modelo. Alguns epítetos vêm com o autor
    ("axillaris (Günther, 1864)") ou são um binômio antigo inteiro ("Clupea lewisii"): fica só o binômio."""
    p = (epiteto or "").split()
    if len(p) >= 2 and p[0][:1].isupper() and p[1][:1].islower():
        return f"{p[0]} {p[1]}"
    return f"{genero} {p[0]}".strip() if p else (genero or "")


def grupo_do_taxon(niveis: list[str]) -> str | None:
    """[reino, filo, classe, ...] -> chave do grupo (ou None se nenhum grupo cobre)."""
    reino = REINO_IGUAL.get(niveis[0], niveis[0]) if niveis else ""
    classe = niveis[2] if len(niveis) > 2 else ""
    for k, g in GRUPOS.items():
        if classe and classe in g.get("classes", ()) and reino == g["reino"]:
            return k
    # Peixes com espinhas (lambari, tilápia, bagre...): o BioCLIP não preenche a classe (Actinopterygii)
    # e põe a ordem direto ("Perciformes", "Siluriformes"...). Sem ordem são fósseis (dinossauros etc.): fora.
    if reino == "Animalia" and len(niveis) > 3 and niveis[1] == "Chordata" and not classe \
            and niveis[3].endswith("formes"):
        return "peixes"
    for k, g in GRUPOS.items():
        if reino in g.get("reinos", ()):
            return k
    return None


# Tipos de coisa do detector novo (YOLOE sem texto, vocabulário próprio de ~4.500 tipos) que contam
# como ser vivo, com o grupo provável. O grupo final quem decide é a espécie sugerida pelo BioCLIP;
# esta lista só separa "ser vivo" de objeto, paisagem e pessoa.
_ROT = {
    "aves": """bald eagle|barn owl|bird|blackbird|blue jay|bluebird|bonasa umbellu|canary|cardinal|cock|cockatoo|
        cormorant|crane|crow|duck|duckling|eagle|egret|falcon|flamingo|goose|gull|hen|heron|hornbill|house finch|
        hummingbird|jay|macaw|magpie|mallard|mallard duck|mollymawk|osprey|ostrich|owl|paraquet|parrot|partridge|
        peacock|pelican|penguin|pheasant|pigeon|puffin|quail|raven|robin|seabird|sparrow|starling|stork|swallow|
        swan|toucan|turkey|vulture|water bird|wood duck|woodpecker|chicken""",
    "mamiferos": """alpaca|animal|antelope|ape|armadillo|baboon|baby elephant|badger|bat|bear|bear cub|beast|beaver|
        bengal tiger|bison|black sheep|bobcat|brown bear|buffalo|bull|bunny|calf|camel|carnivore|cat|catamount|cattle|
        cheetah|chimpanzee|chipmunk|cow|coyote|cub|deer|dog|dolphin|donkey|elephant|ewe|fauna|fawn|feline|ferret|fox|
        giraffe|goat|gorilla|grampus|ground squirrel|guinea pig|hamster|harbor seal|hedgehog|herd|hippo|horned cow|
        horse|howler|humpback whale|hyaena|impala|jaguar|kangaroo|koala|lamb|lemur|leopard|lion|livestock|macaque|
        mammal|manatee|mare|marine mammal|meerkat|mole|monkey|moose|mountain gorilla|mountain lion|mouse|mule|
        orangutan|otter|panda|pet|pig|polar bear|polecat|pony|possum|rabbit|raccoon|ram|rat|red panda|reindeer|
        rhinoceros|rodent|roe deer|sea lion|seal|sheep|shrew|sloth|snow leopard|squirrel|squirrel monkey|stallion|
        street dog|tabby|tiger|walrus|warthog|water buffalo|whale|wildebeest|wildlife|wolf|yak|zebra|
        persian cat|siamese|american shorthair|english shorthair|puppy|beagle|bulldog|chihuahua|corgi|dachshund|
        dalmatian|doberman|french bulldog|german shepherd|golden retriever|greyhound|husky|labrador|pitbull|
        pomeranian|poodle|pug|retriever|rottweiler|samoyed|schnauzer|sheepdog|shiba inu|border collie|bichon|
        cocker|newfoundland|guard dog|police dog""",
    "repteis": """chameleon|crocodile|dinosaur|gecko|iguana|lizard|python|reptile|sea turtle|snake|tortoise|turtle|
        box turtle""",
    "anfibios": "frog|salamander|tree frog",
    "peixes": """aquarium fish|blowfish|carp|catfish|clown fish|eel|fish|flatfish|goldfish|koi|perch|rainbow trout|
        ray|salmon|sardine|seabass|seahorse|shark|snapper|stingray|swordfish|trout|tuna|whale shark""",
    "insetos": """ant|bee|beetle|bug|bumblebee|butterfly|caterpillar|cricket|dragonfly|flea|fly|grasshopper|hornet|
        insect|ladybird|larva|mantid|monarch|mosquito|moth|pest|roach|stick insect|swallowtail butterfly|wasp""",
    "aracnideos": "garden spider|scorpion|spider|tick",
    "invertebrados": """abalone|centipede|clam|conch|coral|crab|hermit crab|holothurian|invertebrate|isopod|jackcrab|
        jellyfish|king crab|lobster|marine invertebrate|mussel|octopus|oyster|scallop|sea urchin|shellfish|shrimp|
        slug|snail|sponge|squid|starfish|worm""",
    "plantas": """acorn|algae|aloe vera|apple tree|azalea|bamboo|banana leaf|banana tree|banyan tree|beech tree|
        berry|birch|birch tree|bloom|blossom|bonsai|bougainvillea|branch|bud|bush|buttonwood|cactus|carnation|cedar|
        cherry blossom|cherry tree|christmas tree|chrysanthemum|clivia|clover|coconut tree|cypress|cypress tree|
        daffodil|dahlia|daisy|dandelion|eucalyptus tree|evergreen|fern|fir|fir tree|flower|fruit tree|geranium|
        ginkgo tree|grass|greenery|hawthorn|heather|herb|hibiscus|hibiscus flower|holly|houseplant|hydrangea|iris|
        ivy|jasmine|lavender|leaf|lilac|lily|lotus|magnolia|mangrove|maple|maple leaf|marigold|mistletoe|moss|oak|
        oak tree|olive tree|orange tree|orchid|palm tree|pansy|peony|petal|petunia|pine|pine cone|pitcher plant|plant|
        poinsettia|poppy|redwood|reed|rhododendron|rose|rowan|seaweed|seed|shrub|spruce|succulent|sugar cane|
        sunflower|thistle|tree|tree branch|tree trunk|tulip|twig|vegetation|vine|violet|water lily|weed|wildflower|
        willow|wisteria|chinese rose|autumn tree|stem|sprout|wreath""",
    "fungos": "fungi|lichen|mold|mushroom|truffle",
}
ROTULOS_DETECTOR = {r.strip(): g for g, txt in _ROT.items() for r in txt.split("|") if r.strip()}
