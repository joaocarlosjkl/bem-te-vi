"""
Taxonomia (nomes em português, ordem, família, gênero) e gravação das tags no XMP.

- Nomes e classificação: lista do CBRO (aves_cbro.csv, ver ferramentas/cbro.py). Ave de fora do Brasil:
  só o nome científico, com a classificação do modelo.
- Tags: árvore Biota|<Reino>|<Classe>|<Ordem>|<Família>|<Gênero>|<Nome comum (Nome científico)>
  (ex.: Biota|Animalia|Aves|Turdidae...); níveis científicos, só a espécie com o nome popular
  (Classe > Ordem > Família > Gênero > Espécie), gravada no sidecar `foto.xmp` (nome
  lidos pelos programas de fotos) nos campos digiKam:TagsList,
  MicrosoftPhoto:LastKeywordXMP, lr:hierarchicalSubject e dc:subject.
  Cada nível é uma tag distinta.
- A foto NUNCA é alterada (RAW e JPG): as tags vão só para o sidecar .xmp.
  Gravar também dentro do JPG existe (gravar_dentro_do_jpg), mas fica desligado
  (GRAVAR_DENTRO_DO_JPG); ver pode_gravar_dentro.
"""

import csv
import json
import os
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path

# Windows: nenhum programa chamado por nós (ExifTool, tasklist, identificação...) abre janela preta.
# Vale para o processo todo; todo processo que chama o ExifTool importa este módulo.
if os.name == "nt" and not getattr(subprocess.Popen, "_sem_janela", False):
    class _PopenSemJanela(subprocess.Popen):
        _sem_janela = True

        def __init__(self, *a, **k):
            k["creationflags"] = k.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
            super().__init__(*a, **k)

    subprocess.Popen = _PopenSemJanela

PASTA_DADOS = Path(__file__).parent / "dados"
ARQ_CBRO = Path(__file__).parent / "aves_cbro.csv"
ARQ_SINONIMOS = Path(__file__).parent / "aves_sinonimos.csv"
ARQ_EXOTICAS = Path(__file__).parent / "aves_exoticas.csv"  # invasoras, domésticas e de gaiola fora da lista do CBRO
ARQ_AVES_MODELO = PASTA_DADOS / "bioclip_aves.json"  # o mesmo de bioclip_aves.ARQ_NOMES
# Opcional: rótulo de cada família na árvore de tags (ex.: Thraupidae;Thraupidae (Sanhaços, Tiês, Saíras))
ARQ_FAMILIAS = Path(__file__).parent / "familias.csv"

# Raiz da árvore: Biota > Reino > Classe (níveis científicos; só a espécie leva o nome popular).
# Antes da 1.0 a árvore começava em "Aves|..." (ARVORE_ANTERIOR): o programa troca sozinho.
RAIZ = ["Biota", "Animalia", "Aves"]
ARVORE_ANTERIOR = ["Aves"]
EXT_FOTOS = {".cr3", ".cr2", ".nef", ".arw", ".dng", ".orf", ".rw2", ".jpg", ".jpeg", ".tif", ".tiff", ".png"}


@__import__("functools").lru_cache(maxsize=100_000)  # os mesmos nomes voltam a cada foto e a cada busca
def sem_acento(s: str) -> str:
    """Minúsculo, sem acento, com hífen virando espaço (para a busca)."""
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower()
    return " ".join(s.replace("-", " ").split())


def maiuscula(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


# Níveis em que dá para confirmar sem chegar à espécie
NIVEIS_PARCIAIS = ("genero", "familia", "ordem", "classe", "filo")


class Taxonomia:
    def __init__(self):
        self.por_cientifico: dict[str, dict] = {}
        self.rotulo_familia = {}
        # Nome antigo, ou de outra fonte (modelo, GBIF, gravado por versões anteriores) -> nome do CBRO
        with open(ARQ_SINONIMOS, encoding="utf-8") as f:
            self.sinonimos = {l["nome"]: l["cbro"] for l in csv.DictReader(f, delimiter=";")}
        with open(ARQ_CBRO, encoding="utf-8") as f:
            for l in csv.DictReader(f, delimiter=";"):
                self.por_cientifico[l["cientifico"]] = {
                    "cientifico": l["cientifico"], "nome": l["nome"], "nome_busca": l["nome"],
                    "ordem": l["ordem"], "familia": l["familia"], "traduzido": True}
        # Aves de fora do Brasil: as que o modelo conhece, só com o nome científico; as exóticas comuns no
        # Brasil (criação, gaiola, invasoras) com o nome popular (aves_exoticas.csv, feito à mão)
        with open(ARQ_EXOTICAS, encoding="utf-8") as f:
            exoticas = {l["cientifico"]: l["nome"] for l in csv.DictReader(f, delimiter=";")}
        if ARQ_AVES_MODELO.exists():
            import json

            from grupos import cientifico

            for tx, _ in json.loads(ARQ_AVES_MODELO.read_text(encoding="utf-8"))["nomes"]:
                s = cientifico(tx[5], tx[6])
                if s not in self.por_cientifico and s not in self.sinonimos:
                    self.por_cientifico[s] = {"cientifico": s, "nome": exoticas.get(s, s), "nome_busca": exoticas.get(s, s),
                                              "ordem": tx[3], "familia": tx[4], "traduzido": s in exoticas}
        if ARQ_FAMILIAS.exists():
            with open(ARQ_FAMILIAS, encoding="utf-8-sig") as f:
                for l in csv.reader(f, delimiter=";"):
                    if len(l) >= 2 and l[0].strip() and not l[0].startswith("#"):
                        self.rotulo_familia[l[0].strip()] = l[1].strip()

    def resolver(self, cientifico: str) -> dict | None:
        """Registro da ave: pelo nome do CBRO, por um nome antigo dela (aves_sinonimos.csv) ou, sendo de
        fora do Brasil, pelo nome do modelo."""
        return self.por_cientifico.get(self.sinonimos.get(cientifico, cientifico))

    def nome_pt(self, cientifico: str) -> str:
        """Nome em português (CBRO ou aves_exoticas.csv), ou "" se a espécie é de fora do Brasil."""
        t = self.resolver(cientifico)
        return t["nome"] if t and t.get("traduzido") else ""

    def atualizar_nomes(self, obj) -> int:
        """Põe o nome e a classificação de hoje nas sugestões e decisões de aves guardadas antes
        (no lugar, em listas e dicionários). Devolve quantas mudaram."""
        n = 0
        if isinstance(obj, list):
            return sum(self.atualizar_nomes(v) for v in obj)
        if not isinstance(obj, dict):
            return 0
        if isinstance(obj.get("cientifico"), str) and obj.get("grupo") in (None, "", "aves") and not obj.get("nivel") \
                and obj.get("reino") in (None, "", "Animalia") and obj.get("classe") in (None, "", "Aves"):
            t = self.resolver(obj["cientifico"])
            novo = {k: t[k] for k in ("cientifico", "nome", "ordem", "familia")} if t else (
                {"nome": obj["cientifico"]} if obj.get("nome_en") and obj.get("nome") == obj["nome_en"] else {})
            if "nome_pt" in obj and t:
                novo["nome_pt"] = t["traduzido"]
            if any(obj.get(k) != v for k, v in novo.items()):
                obj.update(novo)
                n += 1
        return n + sum(self.atualizar_nomes(v) for v in obj.values() if isinstance(v, (dict, list)))

    def mesmas_especies(self, antes: list[str] | None, agora: list[str]) -> bool:
        """As tags `antes` e `agora` são das mesmas espécies e só o nome delas mudou?"""
        import re

        def especies(tags):
            out = set()
            for t in tags or []:
                m = re.search(r"(?:^|\()([A-Z][a-z]+ [a-z\-]+)\)?$", t.split("|")[-1])
                if m and t.startswith(("Biota|", "Aves|")):
                    out.add(self.sinonimos.get(m.group(1), m.group(1)))
            return out

        a = especies(antes)
        return bool(a) and a == especies(agora)

    def buscar_niveis(self, texto: str, limite: int = 4) -> list[dict]:
        """Gênero, família e ordem das aves pelo começo do nome científico ("Turdus", "Thraupidae"):
        para confirmar só até esse nível na busca "Outra espécie"."""
        q = sem_acento(texto.strip()).lower()
        if len(q) < 3:
            return []
        if not hasattr(self, "_niveis"):
            self._niveis = {}
            for t in self.por_cientifico.values():
                ge = t["cientifico"].split()[0]
                for nivel, v in (("genero", ge), ("familia", t["familia"]), ("ordem", t["ordem"])):
                    if v and v.lower() not in self._niveis:
                        self._niveis[v.lower()] = {
                            "cientifico": v, "nome": v, "nivel": nivel, "grupo": "aves", "reino": "Animalia",
                            "classe": "Aves", "ordem": t["ordem"], "familia": "" if nivel == "ordem" else t["familia"],
                            "genero": ge if nivel == "genero" else ""}
        achados = sorted((k for k in self._niveis if k.startswith(q)), key=len)[:limite]
        return [dict(self._niveis[k]) for k in achados]

    def buscar(self, texto: str, prioridade: set | None = None, limite: int = 12) -> list[dict]:
        """Busca por nome comum ou científico (sem ligar para acento/maiúscula)."""
        q = sem_acento(texto.strip())
        if len(q) < 2:
            return []
        if not hasattr(self, "_indice"):  # nomes já sem acento, preparados uma vez (era 0,2 s por busca)
            self._indice = [(sem_acento(t["nome_busca"]), sem_acento(t["cientifico"]), t) for t in self.por_cientifico.values()]
        achados = []
        for alvo_n, alvo_c, t in self._indice:
            if q in alvo_n or q in alvo_c:
                pontos = (0 if alvo_n.startswith(q) or alvo_c.startswith(q) else 1,
                          0 if prioridade and t["cientifico"] in prioridade else 1, len(alvo_n))
                achados.append((pontos, t))
        achados.sort(key=lambda x: x[0])
        return [t for _, t in achados[:limite]]

    def caminho_tags(self, cientifico: str, nome_pt: str = "", ordem: str = "", familia: str = "",
                     reino: str | None = None, classe: str | None = None, genero: str | None = None,
                     nivel: str | None = None, filo: str | None = None) -> list[str]:
        """Lista de tags (do mais geral ao mais específico) para gravar. Cada item é um caminho "A|B|C".
        Outros grupos (com `reino`): Biota|Reino|Classe|Ordem|Família|Gênero|Espécie, tudo científico
        (nível vazio no modelo é pulado). `nivel` (só até um nível: "genero", "familia", "ordem", "classe"
        ou "filo"): a árvore termina nesse nível. O filo normalmente não entra na árvore; confirmado só até
        ele, vira Biota|Reino|Filo."""
        if reino in ("Coisas", "Cenas"):  # objetos e cenas (coisas.py): Coisas|Categoria|Objeto, em português
            limpa = lambda s: (s or "").replace("/", "-").replace("|", "-").strip()
            niveis = [n for n in map(limpa, [reino, classe, maiuscula(nome_pt or cientifico)]) if n]
            return ["|".join(niveis[:i]) for i in range(1, len(niveis) + 1)]
        if reino:
            limpa = lambda s: (s or "").replace("/", "-").replace("|", "-").strip()
            if nivel in NIVEIS_PARCIAIS:
                corte = {"filo": [filo or cientifico], "classe": [classe or cientifico], "ordem": [classe, ordem],
                         "familia": [classe, ordem, familia], "genero": [classe, ordem, familia, genero or cientifico]}[nivel]
                niveis = [n for n in map(limpa, ["Biota", reino] + corte) if n]
                return ["|".join(niveis[:i]) for i in range(1, len(niveis) + 1)]
            especie = f"{maiuscula(nome_pt)} ({cientifico})" if nome_pt and nome_pt != cientifico else cientifico
            niveis = [n for n in map(limpa, ["Biota", reino, classe, ordem, familia, genero or cientifico.split()[0]]) if n]
            niveis.append(limpa(especie))
            return ["|".join(niveis[:i]) for i in range(1, len(niveis) + 1)]
        if nivel in NIVEIS_PARCIAIS:  # ave confirmada só até um nível (escolha da pessoa)
            limpa = lambda s: (s or "").replace("/", "-").replace("|", "-").strip()
            rot_fam = self.rotulo_familia.get(familia, familia)
            if nivel == "filo":
                niveis = RAIZ[:2] + [limpa(filo or cientifico)]
            else:
                corte = {"classe": [], "ordem": [ordem], "familia": [ordem, rot_fam],
                         "genero": [ordem, rot_fam, genero or cientifico]}[nivel]
                niveis = RAIZ + [n for n in map(limpa, corte) if n]
            return ["|".join(niveis[:i]) for i in range(1, len(niveis) + 1)]
        t = self.por_cientifico.get(cientifico, {})
        ordem = t.get("ordem") or ordem
        familia = t.get("familia") or familia
        nome_pt = nome_pt or t.get("nome", "")
        nome_pt = "" if nome_pt == cientifico else nome_pt  # ave de fora do Brasil: só o científico
        genero = cientifico.split()[0]
        rot_fam = self.rotulo_familia.get(familia, familia)
        especie = f"{maiuscula(nome_pt)} ({cientifico})" if nome_pt else cientifico
        # "/" e "|" separam níveis nos campos de tag: não podem aparecer dentro de um nível
        limpa = lambda s: s.replace("/", "-").replace("|", "-").strip()
        ordem, rot_fam, genero, especie = map(limpa, (ordem, rot_fam, genero, especie))
        # Classe > Ordem > Família > Gênero > Espécie, cada nível como tag distinta
        niveis = RAIZ + [ordem, rot_fam, genero, especie]
        return ["|".join(niveis[:i]) for i in range(1, len(niveis) + 1)]


# Espécies que o modelo (BioCLIP) não separa direito: quando ele sugere a da esquerda, a tela mostra
# um alerta e oferece a da direita como opção. Chave = nome científico que o MODELO usa.
# Para acrescentar casos: (espécie alternativa, texto do alerta).
DESMEMBRADAS = {
    "Icterus cayanensis": ("Icterus pyrrhopterus",
                           "O modelo não separa o inhapim do encontro (hoje são espécies diferentes). "
                           "Fora da Amazônia, costuma ser o encontro."),
    "Icterus icterus": ("Icterus jamacaii",
                        "O modelo confunde o corrupião com o sofrê (I. icterus, do norte). "
                        "No Nordeste, Sudeste e Centro-Oeste, costuma ser o corrupião."),
    "Icterus gularis": ("Icterus jamacaii", "Espécie de fora do Brasil: o modelo pode estar confundindo com o corrupião."),
    "Icterus pectoralis": ("Icterus jamacaii", "Espécie de fora do Brasil: o modelo pode estar confundindo com o corrupião."),
}


def alertas_desmembradas(tax: "Taxonomia") -> dict:
    """Para a tela: {nome do modelo: {"texto", "alternativa": {cientifico, nome, ordem, familia}}}."""
    out = {}
    for modelo, (alt, texto) in DESMEMBRADAS.items():
        t = tax.resolver(alt)
        r = tax.resolver(modelo)
        if not t or (r and r["cientifico"] == t["cientifico"]):  # o nome do modelo já vira a espécie certa
            continue
        a = {"cientifico": t["cientifico"], "nome": tax.nome_pt(t["cientifico"]) or t["nome"],
             "ordem": t.get("ordem", ""), "familia": t.get("familia", ""), "nome_pt": True}
        out[modelo] = {"texto": texto, "alternativa": a}
        # também pelo nome já convertido
        if r and r["cientifico"] != modelo:
            out[r["cientifico"]] = out[modelo]
    return out


def sidecar(foto: Path) -> Path:
    """foto.CR3 -> foto.xmp (o nome de sidecar mais aceito pelos programas de fotos)."""
    return foto.with_suffix(".xmp")


def tem_lixeira(pasta: Path) -> bool:
    """O disco desta pasta tem Lixeira ligada? (pendrive, rede ou Lixeira desligada: não; o arquivo sumiria de vez)"""
    if os.name != "nt":
        return False
    import ctypes
    import winreg

    k32 = ctypes.windll.kernel32
    raiz, volume = ctypes.create_unicode_buffer(1024), ctypes.create_unicode_buffer(100)
    if not k32.GetVolumePathNameW(str(Path(pasta).resolve()), raiz, 1024):
        return False
    if k32.GetDriveTypeW(raiz.value) != 3 or not k32.GetVolumeNameForVolumeMountPointW(raiz.value, volume, 100):  # 3 = disco fixo
        return False

    def ligado(chave, nome):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, chave) as k:
                return bool(winreg.QueryValueEx(k, nome)[0])
        except OSError:
            return False

    base = r"Software\Microsoft\Windows\CurrentVersion"
    guid = volume.value[volume.value.index("{"):].rstrip("\\")
    return not (ligado(base + rf"\Explorer\BitBucket\Volume\{guid}", "NukeOnDelete")
                or ligado(base + r"\Policies\Explorer", "NoRecycleFiles"))


def espaco_lixeira(pasta: Path) -> int | None:
    """Quantos bytes ainda cabem na Lixeira do disco desta pasta (limite do Windows menos o que já está lá).
    None = não deu para saber."""
    if os.name != "nt":
        return None
    import ctypes
    import winreg

    class SHQUERYRBINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint32), ("i64Size", ctypes.c_int64), ("i64NumItems", ctypes.c_int64)]

    k32 = ctypes.windll.kernel32
    raiz, volume = ctypes.create_unicode_buffer(1024), ctypes.create_unicode_buffer(100)
    if not k32.GetVolumePathNameW(str(Path(pasta).resolve()), raiz, 1024) or not k32.GetVolumeNameForVolumeMountPointW(raiz.value, volume, 100):
        return None
    guid = volume.value[volume.value.index("{"):].rstrip("\\")
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume\{guid}") as k:
            limite = int(winreg.QueryValueEx(k, "MaxCapacity")[0]) * 1024 * 1024
    except (OSError, ValueError):
        return None
    info = SHQUERYRBINFO(cbSize=ctypes.sizeof(SHQUERYRBINFO))
    if ctypes.windll.shell32.SHQueryRecycleBinW(raiz.value, ctypes.byref(info)) != 0:
        return None
    return limite - info.i64Size


def para_lixeira(arquivo: Path | list[Path]) -> list[Path]:
    """Manda o arquivo para a Lixeira do Windows (dá para recuperar). Fora do Windows, apaga.
    Com uma lista: manda todos de uma vez e devolve os que não foram."""
    varios = arquivo if isinstance(arquivo, list) else [arquivo]
    if os.name != "nt":
        for a in varios:
            a.unlink()
        return []
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]

    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
    FOF_WANTNUKEWARNING = 0x4000  # se fosse apagar de vez, o Windows pergunta antes
    op = SHFILEOPSTRUCTW(None, FO_DELETE, "\0".join(str(a.absolute()) for a in varios) + "\0", None,
                         FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI | FOF_WANTNUKEWARNING,
                         False, None, None)
    erro = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if isinstance(arquivo, list):
        return [a for a in varios if a.exists()]
    if erro != 0 or arquivo.exists():
        raise RuntimeError(f"não consegui mandar {arquivo.name} para a Lixeira")
    return []


def sidecar_extra(foto: Path) -> Path | None:
    """O outro sidecar que alguns programas criam (foto.CR3 -> foto.CR3.xmp), se existir.
    O Bem-te-vi mantém um só: este vai para o backup quando a foto é gravada."""
    extra = foto.with_name(foto.name + ".xmp")
    return extra if extra.exists() and extra.resolve() != sidecar(foto).resolve() else None


def especie_das_tags(tags: list[str], tax: "Taxonomia") -> dict | None:
    """Espécie que já está nas tags de uma foto (Biota|Animalia|Aves|..., Aves|... ou Biota|Animais|Aves|...).

    Pega a tag de ave mais funda e reconhece "Nome (Nome científico)" ou só o nome comum.
    """
    import re

    aves = [t.replace("/", "|").split("|") for t in tags]
    aves = sorted((n for n in aves if eh_tag_ave(n)), key=len, reverse=True)
    for niveis in aves:
        folha = niveis[-1].strip()
        m = re.search(r"\(([A-Z][a-z]+ [a-z\-]+)\)\s*$", folha)
        t = tax.resolver(m.group(1)) if m else None
        if not t:
            nome = sem_acento(re.sub(r"\s*\(.*\)\s*$", "", folha))
            if not hasattr(tax, "_por_nome"):  # nome comum sem acento -> espécie (montado uma vez)
                tax._por_nome = {}
                for x in tax.por_cientifico.values():
                    tax._por_nome.setdefault(sem_acento(x["nome"]), x)
            t = tax._por_nome.get(nome)
        if t:
            return {"cientifico": t["cientifico"], "nome": tax.nome_pt(t["cientifico"]) or t["nome"],
                    "ordem": t.get("ordem", ""), "familia": t.get("familia", ""), "tag": "|".join(niveis)}
    return None


# O que já foi lido de cada .xmp, enquanto o programa está aberto: {caminho: (data, tamanho, dados)}.
# Trocar de pasta não chama o exiftool de novo se nenhum .xmp mudou (cada chamada custa ~0,4 s).
_CACHE_XMP: dict[str, tuple] = {}
# Também guardado em disco (a tela define o arquivo): ao abrir o programa de novo, a 1ª abertura de
# cada pasta não precisa reler todos os .xmp (eram 2–4 s numa pasta de ~350 fotos).
ARQ_CACHE_XMP: Path | None = None
_cache_disco = {"carregado": False}
_TRAVA_CACHE = __import__("threading").Lock()


def _carregar_cache_xmp():
    import json

    _cache_disco["carregado"] = True
    if ARQ_CACHE_XMP is None:
        return
    try:
        for c, v in json.loads(ARQ_CACHE_XMP.read_text(encoding="utf-8")).items():
            _CACHE_XMP.setdefault(c, tuple(v))
    except (OSError, ValueError):
        pass


def _salvar_cache_xmp():
    import json

    if ARQ_CACHE_XMP is None:
        return
    with _TRAVA_CACHE:
        try:
            ARQ_CACHE_XMP.parent.mkdir(parents=True, exist_ok=True)
            tmp = ARQ_CACHE_XMP.with_name(ARQ_CACHE_XMP.name + f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(_CACHE_XMP, ensure_ascii=False), encoding="utf-8")
            tmp.replace(ARQ_CACHE_XMP)
        except OSError:
            pass


def listar_arquivos(pastas) -> dict[str, tuple[float, int]]:
    """{caminho normalizado: (data, tamanho)} dos arquivos das pastas: uma listagem por pasta (no
    Windows ela já traz data e tamanho, iguais aos do os.stat) no lugar de um os.stat por arquivo,
    que pesava em pastas com milhares de fotos (a maioria dos .xmp procurados nem existe)."""
    out = {}
    for p in set(pastas):
        try:
            with os.scandir(p) as it:
                for e in it:
                    try:
                        if e.is_file():
                            st = e.stat()
                            out[os.path.normcase(os.path.abspath(e.path))] = (st.st_mtime, st.st_size)
                    except OSError:
                        pass
        except OSError:
            pass
    return out


def ler_xmp_varios(xmps: list[Path], exiftool: str | None = None, stats: dict | None = None) -> dict[str, dict]:
    """Tags hierárquicas e estrelas de vários .xmp numa chamada só do exiftool (só leitura).
    {caminho normalizado: {"tags": [...], "estrelas": n ou None}}. Usa o que já foi lido se o
    arquivo não mudou. `stats`: o que listar_arquivos devolveu para as pastas desses .xmp (sem ele,
    um os.stat por arquivo)."""
    import json

    if not _cache_disco["carregado"]:
        _carregar_cache_xmp()
    out, ler = {}, []
    for x in xmps:
        c = os.path.normcase(os.path.abspath(str(x)))
        if stats is not None:
            st = stats.get(c)
            if st is None:
                continue
        else:
            try:
                s = os.stat(x)
            except OSError:
                continue
            st = (s.st_mtime, s.st_size)
        guardado = _CACHE_XMP.get(c)
        if guardado and guardado[0] == st[0] and guardado[1] == st[1] and guardado[2].get("v") == VERSAO_CACHE_XMP:
            out[c] = guardado[2]
        else:
            ler.append((x, c, st))
    if not ler:
        return out
    try:
        r = rodar_exiftool(["-j", "-n", "-G1", "-XMP-lr:HierarchicalSubject", "-XMP-digiKam:TagsList",
                            "-XMP-microsoft:LastKeywordXMP", *[f"-{c}" for c in CAMPOS_ESTRELAS[:3]],
                            *[f"-{c}" for c in CAMPOS_INFO_LER],
                            *[str(x) for x, _, _ in ler]], exiftool)
        dados = json.loads(r.stdout or "[]")
    except Exception:
        return out
    lidos = {}
    for d in dados:
        tags = []
        for c in ("XMP-lr:HierarchicalSubject", "XMP-digiKam:TagsList", "XMP-microsoft:LastKeywordXMP"):
            v = d.get(c)
            tags += [str(x) for x in (v if isinstance(v, list) else [v])] if v is not None else []
        lidos[os.path.normcase(os.path.abspath(d.get("SourceFile", "")))] = {"tags": tags, "estrelas": estrelas_de(d),
                                                                            "info": info_de(d), "v": VERSAO_CACHE_XMP}
    for x, c, st in ler:
        if c in lidos:
            _CACHE_XMP[c] = (st[0], st[1], lidos[c])
            out[c] = lidos[c]
    if lidos:
        _salvar_cache_xmp()
    return out


def _args_tags(tags: list[str], op: str, jpg: bool = False) -> list[str]:
    a = []
    for t in tags:
        partes = t.split("|")
        campos = [("XMP-digiKam:TagsList", "/".join(partes)),
                  ("XMP-microsoft:LastKeywordXMP", "/".join(partes)),
                  ("XMP-lr:HierarchicalSubject", "|".join(partes)),
                  ("XMP-dc:Subject", partes[-1])]
        if jpg:  # dentro do JPG muitos programas também usam as palavras-chave IPTC
            campos.append(("IPTC:Keywords", partes[-1]))
        for campo, valor in campos:
            a.append(f"-{campo}{op}={valor}")
    return a


# campo -> separador de níveis; None = só o último nível (nome solto); "*" = todos os níveis soltos
CAMPOS_TAGS = {
    "XMP-digiKam:TagsList": "/",
    "XMP-microsoft:LastKeywordXMP": "/",
    "XMP-lr:HierarchicalSubject": "|",
    "XMP-dc:Subject": None,
}
# Dentro do JPG há mais dois: palavras-chave IPTC e uma lista antiga (lr:WeightedFlatSubject)
CAMPOS_TAGS_JPG = {**CAMPOS_TAGS, "IPTC:Keywords": None, "XMP-lr:WeightedFlatSubject": "*"}

# Só estes podem ser alterados por dentro. RAW (CR3, NEF...) NUNCA: só o sidecar .xmp.
EXT_GRAVAR_DENTRO = {".jpg", ".jpeg"}


def pode_gravar_dentro(foto: Path) -> bool:
    """Só JPG poderia receber as tags dentro do arquivo. RAW nunca."""
    return foto.suffix.lower() in EXT_GRAVAR_DENTRO


# Desligado: o JPG segue o mesmo padrão do RAW (o arquivo não muda; as tags vão só para o foto.xmp).
GRAVAR_DENTRO_DO_JPG = False


def grava_dentro(foto: Path) -> bool:
    """Esta foto recebe as tags também dentro do arquivo? (só JPG, e só se GRAVAR_DENTRO_DO_JPG)"""
    return GRAVAR_DENTRO_DO_JPG and pode_gravar_dentro(foto)


def _config_exiftool() -> str:
    """O exiftool lê o photoshop:LabelColor (nome da cor em inglês, gravado pelos programas de fotos),
    mas não sabe gravá-lo: este arquivo de configuração ensina o campo (só para as gravações de cor)."""
    arq = Path(tempfile.gettempdir()) / "Bem-te-vi" / "exiftool_cores.config"
    texto = ("%Image::ExifTool::UserDefined = (\n"
             "    'Image::ExifTool::XMP::photoshop' => { LabelColor => { } },\n);\n1;\n")
    if not arq.exists() or arq.read_text(encoding="utf-8") != texto:
        arq.parent.mkdir(parents=True, exist_ok=True)
        arq.write_text(texto, encoding="utf-8")
    return str(arq)


def rodar_exiftool(args: list[str], exiftool: str | None = None) -> subprocess.CompletedProcess:
    """Roda o exiftool com os argumentos num arquivo UTF-8. Caminhos e tags com acento
    (ex.: "Viagem São João") chegam certos; na linha de comando, o Windows os estraga."""
    with tempfile.NamedTemporaryFile("w", suffix=".args", delete=False, encoding="utf-8") as f:
        # IPTC em UTF-8 mesmo quando o arquivo não diz (muitos programas gravam assim); sem isso,
        # "Saíra" lido de um JPG sem a marca de charset vira "SaÃ­ra" e a tag antiga não sai
        f.write("\n".join(["-charset", "filename=utf8", "-charset", "iptc=utf8", *args]))
        arq = f.name
    cfg = ["-config", _config_exiftool()] if any(str(x).startswith("-XMP-photoshop:LabelColor=") for x in args) else []
    try:
        return subprocess.run([exiftool or achar_exiftool(), *cfg, "-@", arq], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    finally:
        Path(arq).unlink(missing_ok=True)


# Informações da foto (aba 📝 Informações): campo do Bem-te-vi -> campo do .xmp (padrões Dublin Core e IPTC,
# os que os programas de fotos mostram como Criador, Copyright, Título, Legenda e Sublocal/Lugar).
CAMPOS_INFO = {"autor": "XMP-dc:Creator", "copyright": "XMP-dc:Rights", "titulo": "XMP-dc:Title",
               "legenda": "XMP-dc:Description", "lugar": "XMP-iptcCore:Location",
               # bandeira e cor como os programas de fotos gravam no .xmp (mesmos campos e valores)
               "bandeira": "XMP-xmpDM:Pick", "cor": "XMP-xmp:Label"}
# Lidos junto (não são campos próprios): o nome da cor em inglês, que vale em qualquer idioma
CAMPOS_INFO_LER = [*CAMPOS_INFO.values(), "XMP-photoshop:LabelColor"]
# Cores: chave interna -> (nome gravado em xmp:Label, nome em photoshop:LabelColor). O nome em
# português é o que o programa de fotos em português grava; na leitura vale também o inglês.
CORES = {"vermelho": ("Vermelho", "red"), "amarelo": ("Amarelo", "yellow"), "verde": ("Verde", "green"),
         "azul": ("Azul", "blue"), "roxo": ("Roxo", "purple")}
_COR_POR_NOME = {n.lower(): k for k, (pt, en) in CORES.items() for n in (pt, en, k)}
VERSAO_CACHE_XMP = 2  # sobe quando a leitura passa a trazer campos novos (o cache antigo é relido)


def _bandeira_de(v) -> str | None:
    n = _num(v)
    return None if n is None or int(n) == 0 else ("1" if n > 0 else "-1")


def _cor_de(label, label_color=None) -> str | None:
    for v in (label, label_color):
        k = _COR_POR_NOME.get(str(v or "").strip().lower())
        if k:
            return k
    return None


def info_de(d: dict) -> dict:
    """{campo: texto} das informações lidas pelo exiftool (-G1). Autor com vários nomes: "A; B"."""
    out = {}
    if b := _bandeira_de(d.get(CAMPOS_INFO["bandeira"])):
        out["bandeira"] = b
    if c := _cor_de(d.get(CAMPOS_INFO["cor"]), d.get("XMP-photoshop:LabelColor")):
        out["cor"] = c
    for k, tag in CAMPOS_INFO.items():
        if k in ("bandeira", "cor"):
            continue
        v = d.get(tag)
        if v is None or v == "":
            continue
        out[k] = "; ".join(str(x) for x in v) if isinstance(v, list) else str(v)
    return out


def texto_info(v) -> str:
    """Uma linha só (o arquivo de argumentos do exiftool é uma linha por argumento)."""
    return " ".join(str(v or "").split())


def _args_info(info: dict) -> list[str]:
    """"" = apaga o campo. Autor com "; " vira vários nomes (como o exiftool lê)."""
    a = []
    for k, v in info.items():
        tag, v = CAMPOS_INFO[k], texto_info(v)
        if k == "bandeira":  # como o programa de fotos: escolhida = 1 + Good true; rejeitada = -1 + Good false
            b = v if v in ("1", "-1") else "0"
            a += [f"-{tag}={b}", "-XMP-xmpDM:Good=" + {"1": "true", "-1": "false"}.get(b, "")]
        elif k == "cor":  # nome da cor nos dois campos; "" tira
            pt, en = CORES.get(v, ("", ""))
            a += [f"-{tag}={pt}", f"-XMP-photoshop:LabelColor={en}"]
        elif k == "autor" and v:
            nomes = [x.strip() for x in v.split(";") if x.strip()]
            a += [f"-{tag}={x}" for x in nomes]  # vários "=" no mesmo comando: a lista fica exatamente esta
        else:
            a.append(f"-{tag}={v}")
    return a


# Estrelas: os campos mais usados, em ordem de prioridade (xmp:Rating primeiro).
# Os de % (MicrosoftPhoto e EXIF RatingPercent) usam 1/25/50/75/99.
CAMPOS_ESTRELAS = ["XMP-xmp:Rating", "XMP-acdsee:Rating", "XMP-microsoft:RatingPercent",
                   "IFD0:Rating", "IFD0:RatingPercent"]
PCT_ESTRELAS = {0: 0, 1: 1, 2: 25, 3: 50, 4: 75, 5: 99}


def _num(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def estrelas_de(d: dict) -> int | None:
    """Estrelas (0 a 5) a partir dos campos lidos pelo exiftool (-G1 -n). None se nenhum existe.
    -1 (rejeitada, em alguns programas) vira 0."""
    for campo in CAMPOS_ESTRELAS:
        v = _num(d.get(campo))
        if v is None:
            continue
        if campo.endswith("Percent"):
            v = 0 if v <= 0 else 1 if v < 13 else 2 if v < 38 else 3 if v < 63 else 4 if v < 88 else 5
        return max(0, min(5, int(round(v))))
    return None


def ler_xmp(xmp: Path, exiftool: str | None = None, info: dict | None = None) -> tuple[dict[str, list[str]], int | None]:
    """Tags (por campo) e estrelas que já estão no .xmp, ou dentro do JPG (só leitura).
    ({}, None) se não existe. `info` (dict): recebe também as informações (autor, legenda...)."""
    import json

    if not xmp.exists():
        return {}, None
    campos = CAMPOS_TAGS_JPG if pode_gravar_dentro(xmp) else CAMPOS_TAGS
    r = rodar_exiftool(["-j", "-n", "-struct", "-G1", *[f"-{c}" for c in campos],
                        *[f"-{c}" for c in CAMPOS_ESTRELAS],
                        *([f"-{c}" for c in CAMPOS_INFO_LER] if info is not None else []), str(xmp)], exiftool)
    if r.returncode != 0:
        raise RuntimeError(f"exiftool não conseguiu ler {xmp.name}: {r.stderr.strip()}")
    d = (json.loads(r.stdout or "[]") or [{}])[0]
    out = {}
    for campo in campos:
        v = d.get(campo)
        if v is None:
            continue
        out[campo] = [str(x) for x in (v if isinstance(v, list) else [v])]
    if info is not None:
        info.update(info_de(d))
    return out, estrelas_de(d)


def ler_tags_xmp(xmp: Path, exiftool: str | None = None) -> dict[str, list[str]]:
    """Tags que já estão no .xmp, por campo (só leitura). {} se o arquivo não existe."""
    return ler_xmp(xmp, exiftool)[0]


def eh_tag_ave(niveis: list[str]) -> bool:
    """Tag de ave: a árvore atual (Biota|Animalia|Aves|...), a anterior do Bem-te-vi (Aves|...)
    ou a de outros acervos (Biota|Animais|Aves|...)."""
    return (niveis[:3] in (["Biota", "Animalia", "Aves"], ["Biota", "Animais", "Aves"])
            or niveis[:1] == ARVORE_ANTERIOR)


def eh_tag_bemtevi(tag: str) -> bool:
    """Tag da árvore de ave que o Bem-te-vi grava, qualquer nível: a atual (Biota, Biota|Animalia,
    Biota|Animalia|Aves|...) ou a anterior (Aves|...). A de outros acervos (Biota|Animais|Aves|...) não."""
    n = tag.replace("/", "|").split("|")
    return n == RAIZ[:len(n)] or n[:len(RAIZ)] == RAIZ or n[:1] == ARVORE_ANTERIOR


def especies_do_bemtevi(tags: list[str], tax: "Taxonomia") -> list[dict]:
    """Espécies que o próprio Bem-te-vi gravou nas tags: só as folhas completas da árvore dele
    (Biota|Animalia|Aves|Ordem|Família|Gênero|Espécie, ou a anterior Aves|Ordem|Família|Gênero|Espécie).
    A folha é "Nome popular (Nome científico)" ou só o nome científico. Outras árvores não contam."""
    import re

    out = []
    for t in dict.fromkeys(x.replace("/", "|") for x in tags):
        n = t.split("|")
        if not ((n[:len(RAIZ)] == RAIZ and len(n) == len(RAIZ) + 4) or (n[:1] == ARVORE_ANTERIOR and len(n) == 5)):
            continue
        folha = n[-1].strip()
        m = re.search(r"\(([A-Z][a-z]+(?: [a-z\-]+){1,2})\)\s*$", folha) or re.fullmatch(r"([A-Z][a-z]+(?: [a-z\-]+){1,2})", folha)
        r = tax.resolver(m.group(1)) if m else None
        if r and all(e["cientifico"] != r["cientifico"] for e in out):
            out.append({"cientifico": r["cientifico"], "nome": tax.nome_pt(r["cientifico"]) or r.get("nome", ""),
                        "ordem": r.get("ordem", ""), "familia": r.get("familia", "")})
    return out


def casar_especies(especies: list[dict], aves: list[dict]) -> dict | None:
    """Espécies gravadas na foto -> aves achadas agora: {id da ave: espécie}, ou None na dúvida.
    Uma ave e uma espécie: casam. Várias: cada espécie vai para a ave que a tem mais acima nas sugestões
    (empate: a ave principal, se estiver no empate; senão, dúvida). Toda espécie precisa achar uma ave."""
    if not especies or not aves or len(especies) > len(aves):
        return None
    if len(aves) == 1:
        return {aves[0]["id"]: especies[0]}

    def posicao(a, e):
        cs = [s.get("cientifico") for s in a.get("sugestoes") or []] + [(a.get("alerta_fora") or {}).get("cientifico")]
        return cs.index(e["cientifico"]) if e["cientifico"] in cs else None

    pares = sorted((p, i, j) for i, e in enumerate(especies) for j, a in enumerate(aves)
                   if (p := posicao(a, e)) is not None)
    out, feitas, usadas = {}, set(), set()
    for p, i, j in pares:
        if i in feitas or j in usadas:
            continue
        empate = [j2 for p2, i2, j2 in pares if p2 == p and i2 == i and j2 not in usadas]
        if len(empate) > 1:
            if 0 not in empate:
                return None
            j = 0
        out[aves[j]["id"]] = especies[i]
        feitas.add(i)
        usadas.add(j)
    return out if len(feitas) == len(especies) else None


def tem_arvore_anterior(tags: list[str]) -> bool:
    """Tags gravadas pelo Bem-te-vi com a árvore anterior (Aves|...): precisam ser regravadas."""
    return any(t.split("|")[:1] == ARVORE_ANTERIOR for t in tags or [])


# Níveis de cima que só saem se nada mais ficar embaixo deles (ex.: um mamífero na mesma foto)
PAIS_BIOTA = (("Biota", "Animalia"), ("Biota", "Animais"), ("Biota",))


def tags_ave_a_remover(existentes: dict[str, list[str]], campos: dict | None = None) -> list[str]:
    """Argumentos do exiftool que tiram as tags de ave que já estão no .xmp (ou dentro do JPG).

    Tira tudo de Biota|Animalia|Aves e Biota|Animais|Aves para baixo (e a árvore anterior Aves|...).
    Biota|Animalia, Biota|Animais e Biota saem só se não sobrar outra tag embaixo deles (ex.: um mamífero na mesma foto). No dc:Subject
    e no IPTC sai o nome solto (ex.: "Aves", "Saíra-amarela (...)"), se nenhuma tag que fica usar
    o mesmo nome. Todas as outras tags (locais, pessoas, eventos...) ficam.
    """
    campos = campos or CAMPOS_TAGS
    caminhos = set()
    for campo, sep in campos.items():
        if sep and sep != "*":
            caminhos |= {tuple(t.split(sep)) for t in existentes.get(campo, [])}
    sair = {c for c in caminhos if eh_tag_ave(list(c))}
    ficam = caminhos - sair
    for pai in PAIS_BIOTA:
        if pai in ficam and not any(len(c) > len(pai) and c[:len(pai)] == pai for c in ficam):
            ficam.discard(pai)
            sair.add(pai)
    folhas_ficam = {c[-1] for c in ficam}
    niveis_ficam = {n for c in ficam for n in c}
    args = []
    for campo, sep in campos.items():
        atuais = set(existentes.get(campo, []))
        if sep == "*":  # lista solta com os nomes de todos os níveis
            for v in sorted({n for c in sair for n in c}):
                if v in atuais and v not in niveis_ficam:
                    args.append(f"-{campo}-={v}")
            continue
        for c in sorted(sair):
            valor = c[-1] if sep is None else sep.join(c)
            if valor in atuais and (sep is not None or valor not in folhas_ficam):
                args.append(f"-{campo}-={valor}")
    return args


def tags_ave_da_foto(existentes: dict[str, list[str]]) -> list[str]:
    """As tags de ave que sairiam ao gravar ("A|B|C", da raiz para a folha), com Biota e Biota|Animais
    quando também sairiam. Servem para devolver tudo se a pessoa desfizer a confirmação."""
    caminhos = {tuple(t.split(sep)) for campo, sep in CAMPOS_TAGS.items() if sep for t in existentes.get(campo, [])}
    sair = {c for c in caminhos if eh_tag_ave(list(c))}
    ficam = caminhos - sair
    for pai in PAIS_BIOTA:
        if sair and pai in ficam and not any(len(c) > len(pai) and c[:len(pai)] == pai for c in ficam):
            ficam.discard(pai)
            sair.add(pai)
    return ["|".join(c) for c in sorted(sair, key=lambda c: (len(c), c))]


def achar_exiftool() -> str:
    """Caminho do exiftool: o que vem com o instalador, no PATH ou no local padrão de instalação."""
    import shutil as _sh

    junto = Path(__file__).parent / "exiftool" / "exiftool.exe"
    if junto.exists():
        return str(junto)
    padrao = Path(r"C:\Program Files\exiftool\exiftool.exe")
    return _sh.which("exiftool") or (str(padrao) if padrao.exists() else "exiftool")


def tags_sem_ave(existentes: dict[str, list[str]], incluir_aves: bool = False) -> list[str]:
    """Argumentos do exiftool que acrescentam as tags de `existentes` que NÃO são de ave
    (usado para trazer as tags do outro sidecar antes de mandá-lo para o backup).
    `incluir_aves`: traz todas (quando a gravação não mexe na espécie, ex.: só estrelas)."""
    sai = set() if incluir_aves else set(tags_ave_a_remover(existentes))
    args = []
    for campo, valores in existentes.items():
        for v in valores:
            if f"-{campo}-={v}" not in sai:
                args += [f"-{campo}-={v}", f"-{campo}+={v}"]  # tira antes de pôr: evita duplicar
    return args


def _operacoes(atuais: dict, novas: list[str], antigas: list[str], estrelas: int | None,
               mexer_tags: bool, jpg: bool, limpar_aves: bool = True) -> list[str]:
    """Argumentos do exiftool para trocar as tags e as estrelas (no .xmp ou dentro do JPG)."""
    ops = []
    if mexer_tags:
        remover = [t for t in antigas if t not in novas]
        ops += _args_tags(remover, "-", jpg)
        # Tags de ave que já estavam (árvore antiga ou outra espécie): saem
        if limpar_aves:
            ops += tags_ave_a_remover(atuais, CAMPOS_TAGS_JPG if jpg else CAMPOS_TAGS)
        ops += _args_tags(novas, "-", jpg)  # tira antes de pôr: evita duplicar
        ops += _args_tags(novas, "+", jpg)
        if jpg and novas:
            ops.append("-IPTC:CodedCharacterSet=UTF8")  # acentos certos nas palavras-chave IPTC
    if estrelas is not None:  # os campos de estrelas mais usados (no JPG, também no EXIF)
        ops += [f"-XMP-xmp:Rating={estrelas}", f"-XMP-acdsee:Rating={estrelas}",
                f"-XMP-microsoft:RatingPercent={PCT_ESTRELAS.get(estrelas, 0)}"]
        if jpg:
            ops += [f"-IFD0:Rating={estrelas}", f"-IFD0:RatingPercent={PCT_ESTRELAS.get(estrelas, 0)}"]
    return ops


def _sem_repetir(ops: list[str]) -> list[str]:
    """O exiftool aplica todos os "+=" depois dos "-=": um mesmo valor acrescentado duas vezes
    (ex.: veio do outro sidecar e também das tags novas) ficaria duplicado."""
    vistos, out = set(), []
    for a in ops:
        if a.split("=", 1)[0].endswith("+"):
            if a in vistos:
                continue
            vistos.add(a)
        out.append(a)
    return out


def gravar_dentro_do_jpg(foto: Path, novas: list[str], antigas: list[str], pasta_backup: Path | None,
                         estrelas: int | None, mexer_tags: bool, exiftool: str | None = None) -> bool:
    """Grava as mesmas tags/estrelas DENTRO do JPG (só metadados; a imagem não muda).
    Alguns programas só leem os metadados de dentro do JPG. RAW é recusado sempre."""
    if not pode_gravar_dentro(foto):
        raise RuntimeError(f"Recusado: só JPG pode ser alterado por dentro ({foto.name})")
    atuais, _ = ler_xmp(foto, exiftool)
    ops = _sem_repetir(_operacoes(atuais, novas, antigas, estrelas, mexer_tags, jpg=True))
    if not ops:
        return False
    if pasta_backup is not None:
        pasta_backup.mkdir(parents=True, exist_ok=True)
        shutil.copy2(foto, pasta_backup / foto.name)
    r = rodar_exiftool(["-overwrite_original", "-m", *ops, str(foto)], exiftool)
    if r.returncode != 0 or "error" in (r.stderr or "").lower():
        raise RuntimeError(f"exiftool falhou dentro de {foto.name}: {r.stderr.strip() or r.stdout.strip()}")
    return True


# ---- Regiões de rosto (padrão MWG, lido por catalogadores e editores) ----
def _esc_struct(v) -> str:
    """Valor dentro de uma estrutura do exiftool: , [ ] { } | precisam de | antes."""
    s = str(v)
    for ch in "|,[]{}":
        s = s.replace(ch, "|" + ch)
    return s


def _struct(v) -> str:
    if isinstance(v, dict):
        return "{" + ",".join(f"{k}={_struct(x)}" for k, x in v.items()) + "}"
    if isinstance(v, list):
        return "[" + ",".join(_struct(x) for x in v) + "]"
    return _esc_struct(v)


def caixa_guardada(caixa, orientacao) -> tuple:
    """Caixa [x1, y1, x2, y2] (0 a 1) da foto como ela aparece (já girada) -> na imagem como está
    gravada no arquivo, sem girar: é assim que as regiões MWG ficam nos .xmp (foto em pé da câmera)."""
    x1, y1, x2, y2 = caixa
    if orientacao == 3:
        pts = [(1 - x1, 1 - y1), (1 - x2, 1 - y2)]
    elif orientacao == 6:
        pts = [(y1, 1 - x1), (y2, 1 - x2)]
    elif orientacao == 8:
        pts = [(1 - y1, x1), (1 - y2, x2)]
    else:
        pts = [(x1, y1), (x2, y2)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def caixa_da_tela(caixa, orientacao) -> list:
    """O contrário de caixa_guardada: caixa da imagem gravada no arquivo (sem girar) -> da foto como aparece."""
    x1, y1, x2, y2 = caixa
    if orientacao == 3:
        pts = [(1 - x1, 1 - y1), (1 - x2, 1 - y2)]
    elif orientacao == 6:
        pts = [(1 - y1, x1), (1 - y2, x2)]
    elif orientacao == 8:
        pts = [(y1, 1 - x1), (y2, 1 - x2)]
    else:
        pts = [(x1, y1), (x2, y2)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return [round(min(xs), 4), round(min(ys), 4), round(max(xs), 4), round(max(ys), 4)]


def eh_tag_pessoa(niveis) -> bool:
    return bool(niveis) and niveis[0] == "Pessoas"


def tags_pessoas_a_remover(existentes: dict[str, list[str]], campos: dict | None = None) -> list[str]:
    """Argumentos do exiftool que tiram as tags de pessoa que já estão no .xmp (Pessoas e tudo embaixo,
    com os grupos antigos: Pessoas|Família...|Nome). No dc:Subject saem os nomes soltos desses níveis, se
    nenhuma outra tag que fica usar o mesmo nome. As de agora (Pessoas|Nome) são postas de novo depois."""
    campos = campos or CAMPOS_TAGS
    caminhos = set()
    for campo, sep in campos.items():
        if sep and sep != "*":
            caminhos |= {tuple(t.split(sep)) for t in existentes.get(campo, [])}
    sair = {c for c in caminhos if eh_tag_pessoa(c)}
    niveis_ficam = {n for c in caminhos - sair for n in c}
    soltos = {n for c in sair for n in c} - niveis_ficam
    args = []
    for campo, sep in campos.items():
        for v in existentes.get(campo, []):
            if (sep is None or sep == "*") and v in soltos:
                args.append(f"-{campo}-={v}")
            elif sep and sep != "*" and eh_tag_pessoa(v.split(sep)):
                args.append(f"-{campo}-={v}")
    return args


def sem_tags_pessoas(existentes: dict[str, list[str]]) -> dict[str, list[str]]:
    """As mesmas tags sem as de pessoa (e sem os nomes soltos delas): para não trazer do outro sidecar."""
    tirar = set(tags_pessoas_a_remover(existentes))
    return {campo: [v for v in vs if f"-{campo}-={v}" not in tirar] for campo, vs in existentes.items()}


def ler_pessoas_antigas(fotos: list[str], exiftool: str | None = None) -> dict:
    """Pessoas que já estão nos .xmp das fotos (de outros programas ou de antes): tags Pessoas|...
    e rostos com nome (regiões MWG e as do formato da Microsoft). Só leitura.
    {foto: {"tags": ["Pessoas|...", ...], "regioes": [{"nome", "caixa" (como aparece), "fonte"}], "ori": n}}"""
    import json

    def lista(v):
        return v if isinstance(v, list) else ([] if v is None else [v])

    def tem_pessoa(x):  # ler o texto do .xmp é rápido; o ExifTool só para os que têm pessoas ou rostos
        try:
            with open(x, "rb") as f:
                t = f.read()
        except OSError:
            return False
        return b"Pessoas" in t or b"RegionInfo" in t or b"PersonDisplayName" in t

    xmps = {}
    for c in fotos:
        for x in (os.path.splitext(c)[0] + ".xmp", c + ".xmp"):
            if os.path.exists(x) and tem_pessoa(x):
                xmps.setdefault(c, []).append(x)
    if not xmps:
        return {}
    oris = {}
    r = rodar_exiftool(["-j", "-n", "-q", "-q", "-Orientation", *xmps], exiftool)  # orientação da própria foto
    for d in json.loads(r.stdout or "[]"):
        oris[os.path.normcase(os.path.abspath(d.get("SourceFile", "")))] = int(d.get("Orientation") or 1)
    todos = [x for xs in xmps.values() for x in xs]
    r = rodar_exiftool(["-j", "-n", "-q", "-q", "-struct", "-XMP-mwg-rs:RegionInfo", "-XMP-MP:RegionInfoMP",
                        "-XMP-lr:HierarchicalSubject", "-XMP-digiKam:TagsList", *todos], exiftool)
    lidos = {os.path.normcase(os.path.abspath(d.get("SourceFile", ""))): d for d in json.loads(r.stdout or "[]")}
    out = {}
    for c, xs in xmps.items():
        ori = oris.get(os.path.normcase(os.path.abspath(c)), 1)
        tags, regs = [], []
        for x in xs:
            d = lidos.get(os.path.normcase(os.path.abspath(x)), {})
            ts = [str(t) for t in lista(d.get("HierarchicalSubject"))] + [str(t).replace("/", "|") for t in lista(d.get("TagsList"))]
            tags += [t for t in ts if eh_tag_pessoa(t.split("|"))]
            for g in lista((d.get("RegionInfo") or {}).get("RegionList") if isinstance(d.get("RegionInfo"), dict) else None):
                a, nome = g.get("Area") or {}, str(g.get("Name") or "").strip()
                try:
                    cx, cy, w, h = (float(a[k]) for k in ("X", "Y", "W", "H"))
                except (KeyError, TypeError, ValueError):
                    continue
                if nome and (g.get("Type") or "Face") == "Face":
                    regs.append({"nome": nome, "caixa": caixa_da_tela((cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), ori),
                                 "fonte": "mwg"})
            mp = d.get("RegionInfoMP") or {}
            for g in lista(mp.get("Regions") if isinstance(mp, dict) else None):
                nome = str(g.get("PersonDisplayName") or "").strip()
                try:
                    x0, y0, w, h = (float(v) for v in str(g.get("Rectangle")).split(","))
                except (TypeError, ValueError):
                    continue
                if nome:
                    regs.append({"nome": nome, "caixa": caixa_da_tela((x0, y0, x0 + w, y0 + h), ori), "fonte": "mp"})
        if tags or regs:
            out[c] = {"tags": list(dict.fromkeys(tags)), "regioes": regs, "ori": ori}
    return out


def args_regioes(foto: Path, xmp: Path, regioes: list, antes: list, exiftool: str | None = None,
                 limpar: bool = False) -> list[str]:
    """Argumentos para gravar as regiões de rosto com o nome (XMP-mwg-rs:RegionInfo).
    `regioes`: [{"nome", "caixa"}] confirmadas agora; `antes`: caixas que gravamos da outra vez.
    Regiões que já estavam no .xmp (de outros programas) ficam, a não ser as que caem no mesmo rosto.
    `limpar`: os rostos antigos já foram lidos pelo programa (pessoas importadas): todos saem.
    [] = nada muda."""
    r = rodar_exiftool(["-j", "-n", "-Orientation", "-Composite:ImageSize", str(foto)], exiftool)
    try:
        d = json.loads(r.stdout)[0]
    except Exception:
        d = {}
    ori = int(d.get("Orientation") or 1)
    tam = [int(float(x)) for x in str(d.get("ImageSize") or "").replace("x", " ").split()[:2]]
    existentes, dims = [], None
    if xmp.exists():
        r = rodar_exiftool(["-j", "-struct", "-XMP-mwg-rs:RegionInfo", str(xmp)], exiftool)
        try:
            ri = json.loads(r.stdout)[0].get("RegionInfo") or {}
        except Exception:
            ri = {}
        existentes = list(ri.get("RegionList") or [])
        dims = ri.get("AppliedToDimensions")
    nossas = [(x["nome"], caixa_guardada(x["caixa"], ori)) for x in regioes if x.get("caixa")]
    velhas = [caixa_guardada(c, ori) for c in antes or []]

    def mesmo_rosto(area) -> bool:
        try:
            cx, cy = float(area["X"]), float(area["Y"])
        except (KeyError, TypeError, ValueError):
            return False
        return any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in [c for _, c in nossas] + velhas)

    ficam = [g for g in existentes if not mesmo_rosto(g.get("Area") or {})
             and not (limpar and (g.get("Name") or (g.get("Type") or "Face") == "Face"))]
    if not nossas and len(ficam) == len(existentes):
        return []
    lista = ficam + [{"Area": {"X": round((b[0] + b[2]) / 2, 6), "Y": round((b[1] + b[3]) / 2, 6),
                               "W": round(b[2] - b[0], 6), "H": round(b[3] - b[1], 6), "Unit": "normalized"},
                      "Name": nome, "Type": "Face"} for nome, b in nossas]
    if not lista:
        return ["-XMP-mwg-rs:RegionInfo="]
    if len(tam) == 2:
        dims = {"W": tam[0], "H": tam[1], "Unit": "pixel"}
    info = ({"AppliedToDimensions": dims} if dims else {}) | {"RegionList": lista}
    return ["-XMP-mwg-rs:RegionInfo=" + _struct(info)]


def gravar_xmp(foto: Path, novas: list[str], antigas: list[str], pasta_backup: Path | None,
               exiftool: str | None = None, pasta_extra: Path | None = None,
               estrelas: int | None = None, mexer_tags: bool = True, limpar_aves: bool = True,
               ao_tirar_aves=None, info: dict | None = None, padrao: dict | None = None,
               regioes: list | None = None, regioes_antes: list | None = None,
               tirar_pessoas: bool = False) -> str:
    """Grava as tags (e as estrelas) no sidecar foto.xmp. RAW nunca é alterado; JPG recebe
    o mesmo também dentro do arquivo só se GRAVAR_DENTRO_DO_JPG (desligado).

    `estrelas`: 0 a 5 (None = não mexe). `mexer_tags=False`: só estrelas; as tags ficam como estão.

    `limpar_aves=False`: põe/tira só as nossas tags (ex.: o local de uma foto ainda não confirmada);
    as tags de ave que já estavam na foto ficam.
    `ao_tirar_aves(lista)`: chamada ANTES de gravar, com as tags de ave que não são nossas e vão sair.
    `info`: {campo: texto} de CAMPOS_INFO escolhidos na tela ("" = apagar o campo).
    `padrao`: {"autor", "copyright"} de Configurações: entram só se a foto ainda não tem esse campo,
    e só quando o .xmp já vai ser gravado por outro motivo (nunca troca o autor de outra pessoa).

    `tirar_pessoas`: as pessoas antigas da foto (tags Pessoas|... com os grupos e rostos com nome) já foram
    lidas pelo programa: saem do .xmp; ficam só as de agora (Pessoas|Nome e os rostos confirmados).

    `antigas`: tags que NÓS gravamos antes e devem sair (ex.: local trocado).
    Tags de ave que já estejam no .xmp saem sempre (ver tags_ave_a_remover): a foto fica só
    com a espécie confirmada agora (ou sem ave). As outras tags ficam.
    Antes de alterar um .xmp que já existe, guarda uma cópia em `pasta_backup`
    (None = sem backup).
    Um sidecar só: se existir também foto.CR3.xmp (criado por alguns programas), as tags dele que não
    são de ave vêm para o foto.xmp (ou ele vira o foto.xmp, se este não existir) e ele vai para
    `pasta_extra` (padrão: <pasta da foto>\\backup_xmp\\<data_hora>\\).
    Devolve o caminho do .xmp gravado.
    """
    from datetime import datetime

    xmp = sidecar(foto)
    if xmp.suffix.lower() != ".xmp" or xmp.resolve() == foto.resolve():
        raise RuntimeError(f"Recusado: destino não é um .xmp ({xmp})")
    extra = sidecar_extra(foto)
    if xmp.exists() and pasta_backup is not None:
        pasta_backup.mkdir(parents=True, exist_ok=True)
        shutil.copy2(xmp, pasta_backup / xmp.name)

    tags = []
    criado_do_extra = False
    estrelas_extra = None
    info_extra, info_atual = {}, {}
    aves_antes = []
    if extra is not None:
        if xmp.exists():
            tags_extra, estrelas_extra = ler_xmp(extra, exiftool, info_extra)
            aves_antes += tags_ave_da_foto(tags_extra)
            if tirar_pessoas:
                tags_extra = sem_tags_pessoas(tags_extra)
            tags += tags_sem_ave(tags_extra, incluir_aves=not (mexer_tags and limpar_aves))
        else:
            shutil.copy2(extra, xmp)  # guarda tudo o que o outro tinha (nota, rótulos, rostos...)
            criado_do_extra = True

    tags_atuais, estrelas_atuais = ler_xmp(xmp, exiftool, info_atual)
    aves_antes += tags_ave_da_foto(tags_atuais)
    if mexer_tags and limpar_aves and ao_tirar_aves:
        # As que não são nossas. Os níveis de cima (Biota, Biota|Animais...) contam mesmo se a árvore
        # nova também os usa: estavam na foto antes e voltam se a confirmação for desfeita.
        topo = {"|".join(p) for p in PAIS_BIOTA}
        de_fora = [t for t in dict.fromkeys(aves_antes) if t not in antigas and (t not in novas or t in topo)]
        if de_fora:
            ao_tirar_aves(de_fora)
    estrelas_escolhidas = estrelas
    # Estrelas: as escolhidas agora; se não escolheu e só o outro sidecar tinha, vêm de lá
    if estrelas is None and estrelas_atuais is None and estrelas_extra is not None:
        estrelas = estrelas_extra
    tags += _operacoes(tags_atuais, novas, antigas, estrelas, mexer_tags, jpg=False, limpar_aves=limpar_aves)
    if tirar_pessoas:
        tags += tags_pessoas_a_remover(tags_atuais)
    info = {k: texto_info(v) for k, v in (info or {}).items() if k in CAMPOS_INFO}
    info = {k: v for k, v in info.items() if v != info_atual.get(k, "")}  # o que já está igual não é regravado
    # Rostos com nome (só quando a foto tem pessoa confirmada agora ou tinha da outra vez)
    reg = (args_regioes(foto, xmp, regioes or [], regioes_antes or [], exiftool, limpar=tirar_pessoas)
           if (regioes or regioes_antes or tirar_pessoas) else [])
    if tirar_pessoas and xmp.exists():
        reg.append("-XMP-MP:RegionInfoMP=")  # rostos no formato da Microsoft: já lidos pelo programa
    if not xmp.exists() and not ((mexer_tags and novas) or estrelas or any(info.values()) or reg):
        if grava_dentro(foto) and mexer_tags:  # ex.: "sem ave" sem local: ainda limpa as aves do JPG
            gravar_dentro_do_jpg(foto, novas, antigas, pasta_backup, estrelas_escolhidas, mexer_tags, exiftool)
        return ""  # nada a gravar nem a limpar no sidecar
    # Informações do outro sidecar que o foto.xmp não tem vêm junto. O padrão (autor e copyright de
    # Configurações) só entra em foto SEM autor: foto com autor (de outra pessoa ou escolhido na tela)
    # não recebe nem o autor nem o copyright do padrão.
    extras_info = {k: v for k, v in info_extra.items() if k not in info_atual and k not in info}
    tem_autor = any("autor" in x for x in (info_atual, info_extra)) or "autor" in info
    padrao_info = {} if tem_autor else {
        k: texto_info(v) for k, v in (padrao or {}).items()
        if k in ("autor", "copyright") and texto_info(v) and k not in info_atual and k not in info_extra and k not in info}
    if tags or info or extras_info or reg:
        tags += _args_info({**padrao_info, **extras_info, **info})
    tags += reg
    tags = _sem_repetir(tags)
    r = rodar_exiftool(["-overwrite_original", "-m", *tags, str(xmp)], exiftool) if tags else None
    if r is not None and (r.returncode != 0 or "error" in (r.stderr or "").lower()):
        if criado_do_extra:
            xmp.unlink(missing_ok=True)  # volta como estava
        raise RuntimeError(f"exiftool falhou em {xmp.name}: {r.stderr.strip() or r.stdout.strip()}")
    if extra is not None:
        if pasta_extra is None:  # o 2º sidecar já foi juntado ao foto.xmp: vai para a Lixeira (recuperável)
            para_lixeira(extra)
        else:
            pasta_extra.mkdir(parents=True, exist_ok=True)
            shutil.move(str(extra), str(pasta_extra / extra.name))
    # JPG: o mesmo também dentro do arquivo (alguns programas só leem de dentro do JPG)
    if grava_dentro(foto):
        gravar_dentro_do_jpg(foto, novas, antigas, pasta_backup, estrelas_escolhidas, mexer_tags, exiftool)
    return str(xmp)
