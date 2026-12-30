"""
Bem-te-vi: catálogo — pastas de fotos, configuração e área de dados de cada pasta.

- catalogo/config.json: pastas-raiz escolhidas pelo usuário e a última pasta aberta.
- catalogo/pastas/<nome>_<código>/: arquivos de trabalho de cada pasta de fotos
  (resultados, decisões, recortes, prévias). Nada disso vai para dentro do acervo;
  nas pastas de fotos só entra o foto.xmp, quando o usuário manda gravar.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import sistema

AQUI = Path(__file__).parent
PASTA_CATALOGO = sistema.pasta_catalogo()  # Windows: <programa>\catalogo; Linux: ~/.local/share/bem-te-vi
ARQ_CONFIG = PASTA_CATALOGO / "config.json"

EXT_RAW = {".cr3", ".cr2", ".nef", ".arw", ".dng", ".orf", ".rw2"}
EXT_JPG = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
EXT_FOTOS = EXT_RAW | EXT_JPG
EXT_VIDEO = {".mp4", ".mov", ".avi", ".mts", ".m2ts", ".mkv", ".wmv", ".3gp", ".m4v", ".mpg", ".mpeg", ".webm"}
EXT_AUDIO = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".wma", ".amr", ".opus"}
# Subpastas criadas pelo botão "Mover vídeos e áudios para subpastas"
PASTA_VIDEO, PASTA_AUDIO = "Vídeos", "Áudios"
# Pastas que não aparecem na árvore
IGNORAR = {"backup_xmp", "$recycle.bin", "system volume information"}
# Subpasta das fotos deletadas: aparece na árvore, mas não entra no ⧉ (subpastas juntas) nem na busca no catálogo
PASTA_DESCARTADAS = "Descartadas"
NAO_JUNTAR = IGNORAR | {PASTA_DESCARTADAS.lower()}


def trocar_arquivo(tmp, destino):
    """Põe o arquivo novo (tmp) no lugar do destino. No Windows a troca é recusada ("Acesso negado")
    enquanto outro programa está com o destino aberto por um instante (antivírus, indexador da
    busca, a cópia de segurança lendo): tenta de novo por até 1 s antes de desistir."""
    import time
    for i in range(20):
        try:
            os.replace(tmp, destino)
            return
        except PermissionError:
            if i == 19:
                raise
            time.sleep(0.05)


def _ler_json(arq: Path, padrao):
    try:
        return json.loads(arq.read_text(encoding="utf-8-sig"))  # aceita arquivo salvo com BOM (Bloco de Notas)
    except (FileNotFoundError, json.JSONDecodeError):
        return padrao


_RE_PASTA = re.compile(r'\A\s*\{\s*"pasta"\s*:\s*("(?:[^"\\]|\\.)*")')


def pasta_do_resultado(arq: Path) -> str | None:
    """A pasta de fotos de um resultados.json. "pasta" é o 1º campo: lê só o começo do arquivo
    (a aba Aves e a busca no catálogo liam o arquivo inteiro de cada pasta só para isso). Se o
    começo não for o esperado, lê o arquivo todo, como antes."""
    try:
        with open(arq, encoding="utf-8-sig") as f:
            m = _RE_PASTA.match(f.read(4096))
        if m:
            return json.loads(m.group(1))
    except (OSError, ValueError):
        pass
    return _ler_json(arq, {}).get("pasta")


def ler_config() -> dict:
    c = _ler_json(ARQ_CONFIG, {})
    c.setdefault("raizes", [])
    c.setdefault("ultima", None)
    return c


def salvar_config(c: dict):
    PASTA_CATALOGO.mkdir(exist_ok=True)
    tmp = ARQ_CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
    trocar_arquivo(tmp, ARQ_CONFIG)


def normalizar(caminho: str) -> str:
    return str(Path(os.path.abspath(caminho)))


def pasta_dados(pasta: str | Path) -> Path:
    """Área de dados do Bem-te-vi para uma pasta de fotos (sempre a mesma para o mesmo caminho)."""
    p = normalizar(str(pasta))
    cod = hashlib.sha1(os.path.normcase(p).encode("utf-8")).hexdigest()[:10]
    nome = re.sub(r"[^\w\- ]", "_", Path(p).name)[:40].strip() or "raiz"
    return PASTA_CATALOGO / "pastas" / f"{nome}_{cod}"


def local_herdado(pasta: str) -> tuple[dict | None, bool]:
    """Local que a pasta herda da pasta de cima mais próxima que tenha um, e se alguém mandou tirar
    o local em alguma pasta no caminho (aí, sem outro local, as tags de local saem)."""
    tirado = False
    for cima in Path(normalizar(pasta)).parents:
        j = _ler_json(pasta_dados(cima) / "local_manual.json", {}) or {}
        if j.get("uf"):
            return dict(j, herdado_de=str(cima)), tirado
        tirado = tirado or bool(j.get("tirado"))
    return None, tirado


def eh_foto(nome: str) -> bool:
    return os.path.splitext(nome)[1].lower() in EXT_FOTOS


def fotos_fora(dados: Path) -> set[str]:
    """Caminhos das fotos deletadas pela tela que continuam fora da pasta (se a foto volta, deixa de contar)."""
    return {c for c in _ler_json(dados / "descartadas.json", {}) if not os.path.exists(c)}


_CACHE_SEM_MARCACAO = {}


def sem_marcacao(dados: Path) -> set[str]:
    """Fotos da pasta sem nenhuma marcação (nenhuma ave achada nem marcada à mão): não precisam de
    decisão. Guardado pela data dos arquivos (o resultados.json pode ser grande)."""
    arqs = [dados / "resultados.json", dados / "aves_manuais.json", dados / "aves_apagadas.json"]
    chave = tuple(os.path.getmtime(a) if a.exists() else 0 for a in arqs)
    c = _CACHE_SEM_MARCACAO.get(str(dados))
    if c and c[0] == chave:
        return c[1]
    res, manuais, apagadas = _ler_json(arqs[0], {}), _ler_json(arqs[1], {}), _ler_json(arqs[2], {})
    nada = set()
    for f in res.get("fotos") or []:
        aves = f.get("aves") or [{"caixa": f.get("caixa")}]
        fora = set(apagadas.get(f["caminho"], []))
        if not manuais.get(f["caminho"]) and not any(a.get("caixa") and str(i + 1) not in fora for i, a in enumerate(aves)):
            nada.add(f["caminho"])
    _CACHE_SEM_MARCACAO[str(dados)] = (chave, nada)
    return nada


_CACHE_RESOLVIDAS = {}


def fotos_resolvidas(dados: Path) -> set[str]:
    """Fotos que não precisam de mais nada: todas as marcações de bicho ou planta decididas (a 1ª em
    confirmacoes.json, as outras em aves_extras.json) ou nenhuma marcação. Pessoas não contam.
    Mesma regra de confirmar.marcacoes_pendentes e da tela; as marcações como em Pasta.aves_da_foto."""
    nomes = ["resultados.json", "aves_manuais.json", "aves_apagadas.json", "confirmacoes.json", "aves_extras.json"]
    arqs = [dados / n for n in nomes]
    chave = tuple(os.path.getmtime(a) if a.exists() else 0 for a in arqs)
    c = _CACHE_RESOLVIDAS.get(str(dados))
    if c and c[0] == chave:
        return c[1]
    res, manuais, apagadas, conf, ext = (_ler_json(a, {}) for a in arqs)
    ok = set()
    for f in res.get("fotos") or []:
        cam = f["caminho"]
        auto = f.get("aves") or [{"caixa": f.get("caixa")}]
        man = manuais.get(cam) or []
        if man and len(auto) == 1 and not auto[0].get("caixa"):
            auto = []
        fora = set(apagadas.get(cam, []))
        marcas = [(str(i + 1), a) for i, a in enumerate(auto) if str(i + 1) not in fora] + [(m.get("id"), m) for m in man]
        pend = any(a.get("caixa") and a.get("grupo") != "pessoas" and not (conf.get(cam) if k == 0 else (ext.get(cam) or {}).get(i))
                   for k, (i, a) in enumerate(marcas))
        if not f.get("erro") and pend:
            continue
        ok.add(cam)
    _CACHE_RESOLVIDAS[str(dados)] = (chave, ok)
    return ok


def disco_desconectado(caminho: str) -> bool:
    """O disco da pasta (ex.: um HD externo) não está ligado agora?"""
    return sistema.disco_desconectado(normalizar(caminho))


def achar_em_outro_disco(caminho: str) -> str | None:
    """Disco religado com outra letra (era F:, voltou como E:): o mesmo caminho em outro disco ligado."""
    disco, resto = sistema.partes_disco(normalizar(caminho))
    if not disco or not resto.strip("\\/"):
        return None
    for outro in sistema.outros_discos(disco):
        if os.path.isdir(outro + resto):
            return normalizar(outro + resto)
    return None


def achar_renomeada(caminho: str) -> dict | None:
    """Pasta ainda sem dados que parece ser uma pasta já identificada que foi renomeada ou movida FORA do
    Bem-te-vi (ex.: pelo explorador ou por outro programa de fotos): a pasta antiga não existe mais e as
    fotos têm os mesmos nomes. Devolve {"velho", "novo", "iguais", "total"}; "velho"/"novo" já são o nível que
    mudou (renomear a pasta de cima leva junto as subpastas). Nada é mudado aqui."""
    caminho = normalizar(caminho)
    if (pasta_dados(caminho) / "resultados.json").exists():
        return None
    try:
        atuais = {e.name.lower() for e in os.scandir(caminho) if e.is_file() and Path(e.name).suffix.lower() in EXT_FOTOS}
    except OSError:
        return None
    if len(atuais) < 3:
        return None
    melhor = None
    for arq in (PASTA_CATALOGO / "pastas").glob("*/resultados.json"):
        velho = pasta_do_resultado(arq)
        if not velho or os.path.isdir(velho) or disco_desconectado(velho):
            continue
        if sistema.partes_disco(velho)[0].lower() != sistema.partes_disco(caminho)[0].lower():
            continue
        nomes = {f.get("arquivo", "").lower() for f in (_ler_json(arq, {}).get("fotos") or [])}
        iguais = len(nomes & atuais)
        if iguais >= 3 and iguais >= 0.6 * min(len(nomes), len(atuais)) and (not melhor or iguais > melhor["iguais"]):
            melhor = {"velho": normalizar(velho), "iguais": iguais, "total": len(nomes)}
    if not melhor:
        return None
    # o nível que mudou: tira do fim as partes iguais (Pasta\Sub renomeada para Nova\Sub = Pasta -> Nova)
    v, n = Path(melhor["velho"]).parts, Path(caminho).parts
    k = 0
    while k < min(len(v), len(n)) - 1 and v[-1 - k].lower() == n[-1 - k].lower():
        k += 1
    velho, novo = str(Path(*v[:len(v) - k])), str(Path(*n[:len(n) - k]))
    if os.path.isdir(velho):  # o nível de cima ainda existe: só esta pasta mudou
        velho, novo = melhor["velho"], caminho
    return dict(melhor, velho=normalizar(velho), novo=normalizar(novo), pasta_antiga=melhor["velho"])


def erro_pasta(caminho: str) -> str:
    """Mensagem para pasta que não está no disco: disco desconectado ou pasta que sumiu."""
    if disco_desconectado(caminho):
        return (f"O disco desta pasta ({sistema.partes_disco(normalizar(caminho))[0]}) não está conectado. "
                "Conecte o disco e aperte F5. As marcações continuam guardadas.")
    return f"Pasta não encontrada: {caminho}. Aperte F5 para atualizar."


def _resumo(caminho: str) -> dict:
    """Informações de uma pasta para a árvore: fotos, subpastas, se já foi identificada e quantas decididas."""
    fotos, tem_sub, pode_juntar = 0, False, False
    try:
        with os.scandir(caminho) as it:
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        if not e.name.startswith(".") and e.name.lower() not in IGNORAR:
                            tem_sub = True
                            pode_juntar = pode_juntar or e.name.lower() not in NAO_JUNTAR
                    elif eh_foto(e.name):
                        fotos += 1
                except OSError:
                    pass
        acessivel = True
    except OSError:
        acessivel = False
    dados = pasta_dados(caminho)
    identificada = (dados / "resultados.json").exists()
    # "decididas" = resolvidas: todas as marcações de bicho ou planta decididas, ou nenhuma marcação
    decididas = len(fotos_resolvidas(dados) - fotos_fora(dados)) if identificada else 0
    return {"caminho": normalizar(caminho), "nome": Path(caminho).name or caminho, "fotos": fotos,
            "tem_sub": tem_sub, "pode_juntar": pode_juntar, "identificada": identificada, "decididas": decididas, "acessivel": acessivel,
            **({"desconectado": True, "achado_em": achar_em_outro_disco(caminho)} if not acessivel and disco_desconectado(caminho) else {})}


def fotos_da_pasta(caminho: str) -> list[str]:
    """Nomes das fotos direto na pasta (sem subpastas), em ordem de nome."""
    try:
        with os.scandir(caminho) as it:
            return sorted((e.name for e in it if e.is_file() and eh_foto(e.name)), key=str.lower)
    except OSError:
        return []


def _tipo_midia(nome: str) -> str | None:
    ext = os.path.splitext(nome)[1].lower()
    return "video" if ext in EXT_VIDEO else "audio" if ext in EXT_AUDIO else None


def lista_midias(caminho: str) -> list[dict]:
    """Vídeos e áudios direto na pasta: [{"nome", "tipo", "tamanho", "mtime"}] em ordem de nome (só olha o nome, rápido)."""
    out = []
    try:
        with os.scandir(caminho) as it:
            for e in it:
                t = e.is_file() and _tipo_midia(e.name)
                if t:
                    st = e.stat()
                    out.append({"nome": e.name, "tipo": t, "tamanho": st.st_size, "mtime": st.st_mtime})
    except OSError:
        pass
    return sorted(out, key=lambda m: m["nome"].lower())


def midias_da_pasta(caminho: str) -> dict:
    """Quantos vídeos e áudios estão direto na pasta."""
    n = {"video": 0, "audio": 0}
    try:
        with os.scandir(caminho) as it:
            for e in it:
                t = e.is_file() and _tipo_midia(e.name)
                if t:
                    n[t] += 1
    except OSError:
        pass
    return n


def separar_midias(caminho: str) -> dict:
    """Move os vídeos e áudios da pasta para as subpastas "Vídeos" e "Áudios" (cria se precisar).

    Vão junto os arquivos que acompanham cada um: video.MP4.xmp, video.THM/.LRV e video.xmp
    (este só se nenhuma foto tiver o mesmo nome). Nada é apagado nem sobrescrito: se já existir
    um arquivo com o mesmo nome no destino, aquele fica onde está e aparece em "pulados".
    """
    import shutil

    pasta = Path(normalizar(caminho))
    arquivos = [e for e in pasta.iterdir() if e.is_file()]
    por_nome = {a.name.lower(): a for a in arquivos}
    stems_fotos = {a.stem.lower() for a in arquivos if eh_foto(a.name)}
    movidos, pulados = [], []
    for a in arquivos:
        tipo = _tipo_midia(a.name)
        if not tipo or not a.exists():
            continue
        destino = pasta / (PASTA_VIDEO if tipo == "video" else PASTA_AUDIO)
        junto = [a]
        for nome in (a.name + ".xmp", a.stem + ".thm", a.stem + ".lrv"):
            if nome.lower() in por_nome:
                junto.append(por_nome[nome.lower()])
        if a.stem.lower() not in stems_fotos and (a.stem + ".xmp").lower() in por_nome:
            junto.append(por_nome[(a.stem + ".xmp").lower()])
        junto = [x for x in dict.fromkeys(junto) if x.exists()]  # (dois vídeos com o mesmo .THM)
        if any((destino / x.name).exists() for x in junto):
            pulados.append(a.name)
            continue
        destino.mkdir(exist_ok=True)
        for x in junto:
            shutil.move(str(x), str(destino / x.name))
        movidos.append(a.name)
    return {"movidos": movidos, "pulados": pulados}


def miniatura(pasta: str, arquivo: str, grande: bool = False) -> bytes:
    """JPEG reduzido de uma foto da pasta (para ver as fotos antes de identificar).

    Só lê a foto. Fica guardado em catalogo/pastas/<pasta>/miniaturas/ e é refeito se a foto mudar.
    """
    import io
    import threading

    from identificar import abrir_imagem

    if not arquivo or arquivo != os.path.basename(arquivo) or not eh_foto(arquivo):
        raise ValueError("arquivo inválido")
    foto = Path(normalizar(pasta)) / arquivo
    tam = 1600 if grande else 360
    destino = pasta_dados(pasta) / "miniaturas" / ("g" if grande else "p") / (arquivo + ".jpg")
    try:
        if destino.stat().st_mtime >= foto.stat().st_mtime:
            return destino.read_bytes()
    except OSError:
        pass
    img = abrir_imagem(foto, reduzir=tam)
    img.thumbnail((tam, tam))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    dados = buf.getvalue()
    try:
        destino.parent.mkdir(parents=True, exist_ok=True)
        tmp = destino.with_name(f"{destino.name}.{threading.get_ident()}.tmp")
        tmp.write_bytes(dados)
        tmp.replace(destino)
    except OSError:
        pass  # sem cache desta vez; a imagem vai assim mesmo
    return dados


def fotos_identificadas(caminho: str) -> set[str]:
    """Nomes das fotos que já estão no resultados.json da pasta (vazio se não identificada)."""
    r = _ler_json(pasta_dados(caminho) / "resultados.json", {})
    return {f["arquivo"] for f in r.get("fotos", [])}


def info_pasta(caminho: str) -> dict:
    """Para o menu do botão direito: fotos, se já foi identificada, fotos novas e vídeos/áudios."""
    caminho = normalizar(caminho)
    no_disco = fotos_da_pasta(caminho)
    ja = fotos_identificadas(caminho)
    identificada = (pasta_dados(caminho) / "resultados.json").exists()
    return {"caminho": caminho, "fotos": len(no_disco), "identificada": identificada,
            "novas": len([a for a in no_disco if a not in ja]) if identificada else 0,
            "midias": midias_da_pasta(caminho)}


def buscar_pastas(raizes: list[str], texto: str, limite: int = 60, segundos: float = 4.0) -> list[dict]:
    """Pastas (dentro das pastas-raiz) cujo nome contém o texto, sem ligar para acento/maiúscula."""
    import time
    import unicodedata

    norm = lambda s: "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")
    q = norm(texto.strip())
    if len(q) < 2:
        return []
    fim = time.time() + segundos
    achadas = []
    for raiz in raizes:
        from collections import deque

        fila = deque([raiz])  # por níveis: as pastas mais "de cima" aparecem primeiro
        while fila and len(achadas) < limite and time.time() < fim:
            atual = fila.popleft()
            try:
                with os.scandir(atual) as it:
                    subs = sorted((e.path for e in it if e.is_dir(follow_symlinks=False)
                                   and not e.name.startswith(".") and e.name.lower() not in IGNORAR),
                                  key=lambda p: Path(p).name.lower())
            except OSError:
                continue
            for s in subs:
                if q in norm(Path(s).name):
                    r = _resumo(s)
                    r["onde"] = str(Path(s).parent)
                    achadas.append(r)
            fila.extend(subs)
    return achadas[:limite]


def subpastas(caminho: str) -> list[dict]:
    try:
        with os.scandir(caminho) as it:
            nomes = sorted((e.path for e in it if e.is_dir(follow_symlinks=False)
                            and not e.name.startswith(".") and e.name.lower() not in IGNORAR),
                           key=lambda p: Path(p).name.lower())
    except OSError:
        return []
    return [_resumo(p) for p in nomes]


def raizes(config: dict) -> list[dict]:
    return [_resumo(r) for r in config["raizes"]]


def _rodar_janela(codigo: str, *args: str) -> str:
    """Roda um pedacinho de Python à parte (janela do Windows) e devolve o que ele imprimiu.
    A saída vai SEMPRE em UTF-8: sem isso, num Windows comum, acentos do caminho chegavam estragados
    ("Jo�o") e a pasta "não existia"."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, "-c", codigo, *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env)
    return (r.stdout or "").strip()


def escolher_pasta_windows(titulo: str = "Bem-te-vi: escolha uma pasta de fotos") -> str:
    """Abre a janela do Windows para escolher uma pasta. Devolve '' se cancelar."""
    if not sistema.WINDOWS:
        escolhida = sistema.escolher_pasta_linux(titulo)
        return normalizar(escolhida) if escolhida else ""
    codigo = ("import sys, tkinter as tk; from tkinter import filedialog; r = tk.Tk(); r.withdraw(); "
              "r.attributes('-topmost', True); print(filedialog.askdirectory(title=sys.argv[1]) or '')")
    escolhida = _rodar_janela(codigo, titulo)
    return normalizar(escolhida) if escolhida else ""


def escolher_arquivo_windows(titulo: str, tipos: list) -> str:
    """Janela do Windows para escolher um arquivo (tipos = [(nome, "*.ext")]). '' se cancelar."""
    if not sistema.WINDOWS:
        escolhido = sistema.escolher_arquivo_linux(titulo, tipos)
        return normalizar(escolhido) if escolhido else ""
    import json as _json
    codigo = ("import sys, json, tkinter as tk; from tkinter import filedialog; r = tk.Tk(); r.withdraw(); "
              "r.attributes('-topmost', True); print(filedialog.askopenfilename(title=sys.argv[1], "
              "filetypes=[tuple(t) for t in json.loads(sys.argv[2])]) or '')")
    escolhido = _rodar_janela(codigo, titulo, _json.dumps(tipos))
    return normalizar(escolhido) if escolhido else ""


def escolher_copia_windows() -> str:
    """Janela do Windows para escolher um arquivo de cópia de segurança (.zip). '' se cancelar."""
    if not sistema.WINDOWS:
        escolhido = sistema.escolher_arquivo_linux("Bem-te-vi: escolha a cópia de segurança", [
            ("Cópia do Bem-te-vi", "Bem-te-vi-copia-*.zip"), ("Arquivos zip", "*.zip")])
        return normalizar(escolhido) if escolhido else ""
    codigo = ("import tkinter as tk; from tkinter import filedialog; r = tk.Tk(); r.withdraw(); "
              "r.attributes('-topmost', True); print(filedialog.askopenfilename(title='Bem-te-vi: escolha a cópia de segurança', "
              "filetypes=[('Cópia do Bem-te-vi', 'Bem-te-vi-copia-*.zip'), ('Arquivos zip', '*.zip')]) or '')")
    escolhido = _rodar_janela(codigo)
    return normalizar(escolhido) if escolhido else ""


# ---------- Renomear / mover pastas: o catálogo acompanha o caminho novo ----------
NOME_PROIBIDO = re.compile(r'[\\/:*?"<>|]')


def trocar_prefixo(s: str, velho: str, novo: str) -> str:
    """Troca o começo do caminho `s` de `velho` para `novo` (sem diferença de maiúsculas; se o
    texto estava todo em minúsculas, como nos índices, o novo também fica)."""
    if not isinstance(s, str):
        return s
    sl, vl = s.lower(), velho.lower()
    if sl != vl and not sl.startswith(vl.rstrip(os.sep) + os.sep):
        return s
    base = novo.lower() if s[:len(velho)] == vl and velho != vl else novo
    return base + s[len(velho):]


def _trocar_em(obj, velho: str, novo: str):
    if isinstance(obj, dict):
        return {trocar_prefixo(k, velho, novo): _trocar_em(v, velho, novo) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_trocar_em(x, velho, novo) for x in obj]
    return trocar_prefixo(obj, velho, novo)


def _reescrever(arq: Path, velho: str, novo: str):
    """Troca os caminhos dentro de um .json ou .jsonl (só se algo mudar)."""
    texto = arq.read_text(encoding="utf-8-sig")
    if velho.lower() not in texto.lower().replace("\\\\", "\\"):
        return
    if arq.suffix == ".jsonl":
        linhas = [json.dumps(_trocar_em(json.loads(l), velho, novo), ensure_ascii=False) if l.strip() else l
                  for l in texto.splitlines()]
        saida = "\n".join(linhas) + ("\n" if texto.endswith("\n") else "")
    else:
        saida = json.dumps(_trocar_em(json.loads(texto), velho, novo), ensure_ascii=False, indent=1)
    tmp = arq.with_suffix(arq.suffix + ".tmp")
    tmp.write_text(saida, encoding="utf-8")
    trocar_arquivo(tmp, arq)


def migrar_dados(velho: str, novo: str) -> int:
    """Depois de a pasta `velho` virar `novo` no disco (renomeada ou movida): leva junto o que o
    Bem-te-vi sabe dela e das subpastas (áreas de dados com o nome novo e caminhos trocados dentro),
    a configuração (raízes, última pasta) e o índice dos .xmp. Devolve quantas áreas foram levadas."""
    velho, novo = normalizar(velho), normalizar(novo)
    n = 0
    for raiz, dirs, _ in os.walk(novo):
        dirs[:] = [x for x in dirs if not x.startswith(".") and x.lower() not in IGNORAR]
        antes = velho + raiz[len(novo):]
        de, para = pasta_dados(antes), pasta_dados(raiz)
        if not de.is_dir():
            continue
        for arq in list(de.glob("*.json")) + list(de.glob("*.jsonl")):
            _reescrever(arq, velho, novo)
        if de != para:
            if para.exists():  # sobra de uma pasta que já esteve nesse caminho: guardada de lado, sem apagar
                import time
                para.rename(para.with_name(f"{para.name}_antiga_{time.strftime('%Y%m%d_%H%M%S')}"))
            de.rename(para)
        elif de.name != para.name:  # só mudou maiúscula/minúscula
            de.rename(para)
        n += 1
    c = ler_config()
    c["raizes"] = [trocar_prefixo(r, velho, novo) for r in c["raizes"]]
    c["ultima"] = trocar_prefixo(c["ultima"], velho, novo) if c.get("ultima") else c.get("ultima")
    salvar_config(c)
    cache = PASTA_CATALOGO / "cache_xmp.json"
    if cache.exists():
        try:
            _reescrever(cache, velho, novo)
        except (OSError, json.JSONDecodeError):
            cache.unlink(missing_ok=True)  # é só um atalho: some e se refaz
    return n


# ---------- Mover fotos entre pastas: o que o Bem-te-vi sabe de cada uma vai junto ----------
POR_FOTO = ("confirmacoes.json", "gravadas.json", "estrelas.json", "aves_extras.json", "aves_manuais.json",
            "conferir.json", "aves_apagadas.json", "locais_fotos.json", "aves_antes.json", "info.json", "estrelas_auto.json",
            "rostos.json", "coisas_dec.json", "vetores_extras.json", "pessoas_xmp.json", "coisas_manuais.json", "copias.json")


def _salvar_json(arq: Path, dados):
    arq.parent.mkdir(parents=True, exist_ok=True)
    tmp = arq.with_suffix(arq.suffix + ".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
    trocar_arquivo(tmp, arq)


def levar_dados_fotos(pares: list[tuple[str, str]]):
    """Depois de mover fotos (caminho antigo → novo, em outra pasta): copia para a área de dados da
    pasta nova o que o Bem-te-vi sabe de cada uma (ave, estrelas, quadrados...). Se a pasta nova já foi
    identificada, a foto entra lá já identificada (com as imagens e o vetor dela); se não, os dados
    esperam a identificação. Na pasta antiga a foto só fica "fora" (como as deletadas): se voltar,
    volta com tudo."""
    import shutil
    from datetime import datetime

    grupos = {}
    for v, n in pares:
        grupos.setdefault((os.path.dirname(v), os.path.dirname(n)), []).append((v, n))
    for (pv, pn), lista in grupos.items():
        de, para = pasta_dados(pv), pasta_dados(pn)
        caminhos = dict(lista)
        # Fotos fora da pasta antiga
        fora = _ler_json(de / "descartadas.json", {})
        fora.update({v: datetime.now().isoformat(timespec="seconds") for v in caminhos})
        if de.is_dir():
            _salvar_json(de / "descartadas.json", fora)
        # A pasta nova pode ter esta foto como "deletada" de antes: deixa de valer
        f_novo = _ler_json(para / "descartadas.json", None)
        if f_novo and any(n in f_novo for n in caminhos.values()):
            _salvar_json(para / "descartadas.json", {k: x for k, x in f_novo.items() if k not in caminhos.values()})
        if not de.is_dir():
            continue
        for nome in POR_FOTO:
            d = _ler_json(de / nome, None)
            if not isinstance(d, dict) or not any(v in d for v in caminhos):
                continue
            alvo = _ler_json(para / nome, {})
            for v, n in caminhos.items():
                if v in d:
                    x = json.loads(json.dumps(d[v]))
                    if nome == "gravadas.json" and isinstance(x, dict) and x.get("xmp"):
                        xmp = Path(x["xmp"])
                        x["xmp"] = str(Path(n).with_suffix(".xmp") if xmp.name.lower() == Path(v).stem.lower() + ".xmp"
                                       else Path(pn) / xmp.name)
                    alvo[n] = x
            _salvar_json(para / nome, alvo)
        res_de = _ler_json(de / "resultados.json", None)
        res_para = _ler_json(para / "resultados.json", None)
        if not res_de or not res_para:
            continue
        idx = {r["caminho"]: i for i, r in enumerate(res_de.get("fotos", []))}
        ja = {r["caminho"].lower() for r in res_para.get("fotos", [])}
        import numpy as np

        def vetores(area, res):  # só valem se estiverem na mesma ordem do resultados.json
            try:
                V = np.load(area / "vetores.npy")
                return V if len(V) == len(res.get("fotos", [])) else None
            except Exception:
                return None

        V_de, V_para = vetores(de, res_de), vetores(para, res_para)
        if V_de is not None and V_para is not None and V_de.shape[1] != V_para.shape[1]:
            V_de = None
        novos, vets = [], []
        for v, n in caminhos.items():
            i = idx.get(v)
            if i is None or n.lower() in ja:
                continue
            r = json.loads(json.dumps(res_de["fotos"][i]))
            st_v, st_n = Path(v).stem, Path(n).stem

            def img(rel):  # copia previas/recortes com o nome novo
                if not rel:
                    return rel
                d_, f_ = rel.rsplit("/", 1)
                f_n = st_n + f_[len(st_v):] if f_.startswith(st_v) else f_
                if (de / d_ / f_).exists() and not (para / d_ / f_n).exists():
                    (para / d_).mkdir(parents=True, exist_ok=True)
                    shutil.copy2(de / d_ / f_, para / d_ / f_n)
                return f"{d_}/{f_n}"

            r["arquivo"], r["caminho"], r["grupo"] = Path(n).name, n, None
            r["previa"], r["recorte"] = img(r.get("previa")), img(r.get("recorte"))
            for a in r.get("aves") or []:
                a["recorte"] = img(a.get("recorte"))
            for sub in ("p", "g"):
                m = de / "miniaturas" / sub / (Path(v).name + ".jpg")
                if m.exists():
                    (para / "miniaturas" / sub).mkdir(parents=True, exist_ok=True)
                    shutil.copy2(m, para / "miniaturas" / sub / (Path(n).name + ".jpg"))
            novos.append(r)
            if V_para is not None:
                vets.append(V_de[i] if V_de is not None else np.zeros(V_para.shape[1], V_para.dtype))
        if not novos:
            continue
        ordem = lambda r: (r.get("data") is None, r.get("data") or "", r["arquivo"])  # ordem de captura
        todos = list(zip(res_para["fotos"] + novos, list(V_para) + vets if V_para is not None else [None] * (len(res_para["fotos"]) + len(novos))))
        todos.sort(key=lambda x: ordem(x[0]))
        res_para["fotos"] = [r for r, _ in todos]
        if V_para is not None:
            np.save(para / "vetores.npy", np.stack([x for _, x in todos]))
        res_para["gerado_em"] = datetime.now().isoformat(timespec="seconds")
        _salvar_json(para / "resultados.json", res_para)
