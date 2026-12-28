"""
Bem-te-vi: deletar fotos (só quando a pessoa manda).

Dois destinos, escolhidos em ⚙ Configurações:
- "descartadas": move para a subpasta "Descartadas", criada na pasta onde a foto está;
- "lixeira": manda para a Lixeira do Windows. Disco sem Lixeira: recusa, nada é apagado de vez.

Vão junto os .xmp da foto (foto.xmp e foto.CR3.xmp). Outra foto com o mesmo nome (par RAW + JPG) fica.
Nada é sobrescrito: se já houver um arquivo com o mesmo nome em "Descartadas", este ganha _2, _3...
O que o Bem-te-vi sabe da foto (ave, estrelas...) fica guardado: se ela voltar, volta tudo.
"""

import os
import shutil
import time
from pathlib import Path

import catalogo
from taxonomia import para_lixeira, tem_lixeira


def na_descartadas(foto: Path) -> bool:
    return foto.parent.name.lower() == catalogo.PASTA_DESCARTADAS.lower()


def acompanham(foto: Path) -> list[Path]:
    """Os .xmp da foto: foto.xmp e foto.CR3.xmp."""
    return [x for x in (foto.with_suffix(".xmp"), foto.with_name(foto.name + ".xmp")) if x.is_file()]


def _insistir(acao, tentativas: int = 6):
    """A foto pode estar em uso por um instante (ex.: a tela lendo a miniatura): espera e tenta de novo."""
    for i in range(tentativas):
        try:
            return acao()
        except PermissionError:
            if i == tentativas - 1:
                raise
            time.sleep(0.3)


def mesmo_disco(a, b) -> bool:
    return os.path.splitdrive(os.path.abspath(a))[0].lower() == os.path.splitdrive(os.path.abspath(b))[0].lower()


def mover_arquivo(x: Path, y: Path) -> None:
    """Move um arquivo sem nunca sobrescrever. Mesmo disco: só renomeia (instantâneo).
    Outro disco: copia com nome provisório, confere o tamanho e só então apaga o original;
    se o original não puder ser apagado (aberto em outro programa), a cópia sai e nada muda."""
    if mesmo_disco(x, y.parent):
        return _insistir(lambda: os.rename(x, y))  # no Windows, falha se o destino existir
    if y.exists():
        raise FileExistsError(str(y))
    tmp = y.with_name(y.name + ".bemtevi-parcial")
    try:
        shutil.copy2(x, tmp)
        if tmp.stat().st_size != x.stat().st_size:
            raise OSError("cópia incompleta")
        os.rename(tmp, y)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    try:
        _insistir(lambda: os.remove(x))
    except OSError:
        y.unlink(missing_ok=True)
        raise


def _para_descartadas(foto: Path, junto: list[Path]) -> None:
    destino = foto.parent / catalogo.PASTA_DESCARTADAS
    criada = not destino.exists()
    destino.mkdir(exist_ok=True)
    todos, n = [foto, *junto], 1
    while True:  # mesmo número para a foto e os .xmp dela
        novos = [destino / (foto.stem + (f"_{n}" if n > 1 else "") + x.name[len(foto.stem):]) for x in todos]
        if not any(y.exists() for y in novos):
            break
        n += 1
    feitos = []
    try:
        for x, y in zip(todos, novos):
            _insistir(lambda: os.rename(x, y))  # no Windows, falha se o destino existir: nunca sobrescreve
            feitos.append((x, y))
    except OSError:
        for x, y in reversed(feitos):  # ou vai tudo, ou fica tudo
            _insistir(lambda: os.rename(y, x))
        if criada:
            try:
                destino.rmdir()
            except OSError:
                pass
        raise


def deletar(fotos: list[Path], destino: str) -> dict:
    """{"feitas": [fotos que saíram], "erros": [textos], "sem_xmp": [fotos que ficaram sem o .xmp]}."""
    feitas, erros, xmps, lixo = [], [], [], []
    for foto in fotos:
        junto = acompanham(foto)
        if destino == "lixeira" or na_descartadas(foto):  # já estava em Descartadas: vai para a Lixeira
            if tem_lixeira(foto.parent):
                lixo.append((foto, junto))
            else:
                erros.append(f"{foto.name}: este disco não tem Lixeira, então não deletei.")
            continue
        try:
            _para_descartadas(foto, junto)
        except OSError:
            erros.append(f"{foto.name}: não consegui mover (o arquivo pode estar aberto em outro programa).")
            continue
        feitas.append(foto)
        xmps += junto
    if lixo:
        sobraram = para_lixeira([f for f, _ in lixo])  # as fotos; depois, só os .xmp das que foram
        if sobraram:  # em uso por um instante: mais uma tentativa
            time.sleep(1)
            sobraram = para_lixeira(sobraram)
        foram = [(f, j) for f, j in lixo if f not in sobraram]
        erros += [f"{f.name}: não consegui mandar para a Lixeira." for f in sobraram]
        junto = list(dict.fromkeys(x for _, j in foram for x in j if x.exists()))
        ficou = para_lixeira(junto) if junto else []
        erros += [f"{x.name}: a foto foi, mas este arquivo não." for x in ficou]
        feitas += [f for f, _ in foram]
        xmps += [x for x in junto if x not in ficou]
    # Par RAW + JPG: a outra foto ficou, mas sem o foto.xmp que era das duas
    sem_xmp = []
    for x in xmps:
        if x.suffix.lower() == ".xmp" and not catalogo.eh_foto(x.stem):
            for nome in catalogo.fotos_da_pasta(str(x.parent)):
                if os.path.splitext(nome)[0].lower() == x.stem.lower():
                    sem_xmp.append(x.parent / nome)
    return {"feitas": feitas, "erros": erros, "sem_xmp": sem_xmp}


def restaurar(fotos: list[Path]) -> dict:
    """Devolve fotos de "Descartadas" para a pasta de cima, com os .xmp. Nada é sobrescrito: se já
    houver um arquivo com o mesmo nome lá, a foto volta com _2, _3...
    {"feitas": [fotos que saíram de Descartadas], "erros": [textos]}."""
    feitas, erros = [], []
    for foto in fotos:
        if not na_descartadas(foto):
            erros.append(f"{foto.name}: só dá para restaurar fotos da pasta “{catalogo.PASTA_DESCARTADAS}”.")
            continue
        destino = foto.parent.parent
        todos, n = [foto, *acompanham(foto)], 1
        while True:
            novos = [destino / (foto.stem + (f"_{n}" if n > 1 else "") + x.name[len(foto.stem):]) for x in todos]
            if not any(y.exists() for y in novos):
                break
            n += 1
        movidos = []
        try:
            for x, y in zip(todos, novos):
                _insistir(lambda: os.rename(x, y))
                movidos.append((x, y))
        except OSError:
            for x, y in reversed(movidos):
                _insistir(lambda: os.rename(y, x))
            erros.append(f"{foto.name}: não consegui mover (o arquivo pode estar aberto em outro programa).")
            continue
        feitas.append(foto)
    return {"feitas": feitas, "erros": erros}


def _arquivos(pasta: str) -> dict:
    """{caminho relativo: (tamanho, data)} de tudo dentro da pasta."""
    tudo = {}
    for raiz, _, nomes in os.walk(pasta):
        for n in nomes:
            c = os.path.join(raiz, n)
            st = os.stat(c)
            tudo[os.path.relpath(c, pasta)] = (st.st_size, int(st.st_mtime))
    return tudo


def _iguais(a: dict, b: dict) -> bool:
    """Mesmos arquivos, mesmos tamanhos e datas (até 2 s de diferença: alguns discos guardam a hora assim)."""
    return a.keys() == b.keys() and all(a[k][0] == b[k][0] and abs(a[k][1] - b[k][1]) <= 2 for k in a)


def preparar_pasta_outro_disco(velho: str, novo: str) -> str:
    """1ª etapa de mover uma pasta para outro disco: copia tudo para "<novo>.bemtevi-parcial" e confere.
    Demora (é cópia de verdade); o original continua no lugar. Devolve o caminho da cópia."""
    parcial = novo + ".bemtevi-parcial"
    if os.path.exists(parcial):  # sobra de uma tentativa que não terminou
        shutil.rmtree(parcial)
    try:
        total = sum(t for t, _ in _arquivos(velho).values())
        livre = shutil.disk_usage(os.path.dirname(novo)).free
        if total + 200e6 > livre:
            raise OSError(f"não cabe no outro disco ({total / 1e9:.1f} GB; livres {livre / 1e9:.1f} GB)")
        shutil.copytree(velho, parcial, copy_function=shutil.copy2)
        if not _iguais(_arquivos(parcial), _arquivos(velho)):
            raise OSError("a cópia não ficou igual ao original")
    except BaseException:
        shutil.rmtree(parcial, ignore_errors=True)
        raise
    return parcial


def concluir_pasta_outro_disco(velho: str, novo: str, parcial: str) -> str:
    """2ª etapa (rápida): põe a cópia no lugar. O original é renomeado antes (o Windows recusa se algum
    arquivo estiver aberto) e conferido de novo: mudou algo durante a cópia → desfaz e recusa.
    Devolve o caminho do original renomeado, para apagar depois (apagar_sobra)."""
    sobra = velho + ".bemtevi-movendo"
    try:
        os.rename(velho, sobra)
    except OSError:
        shutil.rmtree(parcial, ignore_errors=True)
        raise
    try:
        if not _iguais(_arquivos(sobra), _arquivos(parcial)):
            raise OSError("arquivos da pasta mudaram durante a cópia; tente de novo")
        os.rename(parcial, novo)
    except BaseException:
        os.rename(sobra, velho)
        shutil.rmtree(parcial, ignore_errors=True)
        raise
    return sobra


def apagar_sobra(sobra: str) -> bool:
    """Apaga o original (já copiado e conferido). False se sobrou algo (arquivo preso)."""
    shutil.rmtree(sobra, ignore_errors=True)
    return not os.path.exists(sobra)


def colar(origens: list[Path], destino: Path) -> dict:
    """Copia para a pasta os arquivos copiados antes (Ctrl+C no Explorer ou "Copiar a foto").
    Cada foto leva os .xmp dela. Nada é sobrescrito: nome ocupado vira _2, _3... (colar na mesma
    pasta faz uma cópia). Pastas não são coladas.
    {"fotos": [novos caminhos das fotos], "outros": nº de outros arquivos, "erros": [textos]}."""
    import shutil

    arqs = [p for p in origens if p.is_file()]
    erros = ["Pastas não são coladas, só arquivos."] if any(p.is_dir() for p in origens) else []
    grupos, vistos = [], set()
    for f in arqs:  # fotos primeiro, com os .xmp delas
        if catalogo.eh_foto(f.name):
            g = [f, *[x for x in acompanham(f) if str(x).lower() not in vistos]]
            vistos.update(str(x).lower() for x in g)
            grupos.append(g)
    grupos += [[p] for p in arqs if str(p).lower() not in vistos]
    fotos, outros = [], 0
    for g in grupos:
        base, n = g[0], 1
        while True:
            novos = [destino / (base.stem + (f"_{n}" if n > 1 else "") + x.name[len(base.stem):]) for x in g]
            if not any(y.exists() for y in novos):
                break
            n += 1
        feitos = []
        try:
            for x, y in zip(g, novos):
                shutil.copy2(x, y)
                feitos.append(y)
        except OSError:
            for y in feitos:  # ou vai tudo, ou nada
                try:
                    y.unlink()
                except OSError:
                    pass
            erros.append(f"{base.name}: não consegui copiar.")
            continue
        if catalogo.eh_foto(base.name):
            fotos.append(novos[0])
        else:
            outros += 1
    return {"fotos": fotos, "outros": outros, "erros": erros}


def mover(fotos: list[Path], destino: Path) -> dict:
    """Move fotos (com os .xmp) para outra pasta, no mesmo disco ou em outro. Nada é sobrescrito: se o nome já
    existir lá, a foto chega com _2, _3... Outra foto com o mesmo nome (par RAW + JPG) fica.
    {"feitas": [(caminho antigo, caminho novo)], "erros": [textos], "sem_xmp": [fotos que ficaram sem o .xmp]}."""
    feitas, erros, xmps = [], [], []
    for foto in fotos:
        if foto.parent == destino:
            continue
        junto = acompanham(foto)
        todos, n = [foto, *junto], 1
        while True:
            novos = [destino / (foto.stem + (f"_{n}" if n > 1 else "") + x.name[len(foto.stem):]) for x in todos]
            if not any(y.exists() for y in novos):
                break
            n += 1
        movidos = []
        try:
            for x, y in zip(todos, novos):
                mover_arquivo(x, y)
                movidos.append((x, y))
        except OSError:
            for x, y in reversed(movidos):  # ou vai tudo, ou fica tudo
                mover_arquivo(y, x)
            erros.append(f"{foto.name}: não consegui mover (o arquivo pode estar aberto em outro programa).")
            continue
        feitas.append((foto, novos[0]))
        xmps += junto
    sem_xmp = []
    for x in xmps:  # par RAW + JPG: a outra foto ficou, mas sem o foto.xmp que era das duas
        if x.suffix.lower() == ".xmp" and not catalogo.eh_foto(x.stem):
            for nome in catalogo.fotos_da_pasta(str(x.parent)):
                if os.path.splitext(nome)[0].lower() == x.stem.lower():
                    sem_xmp.append(x.parent / nome)
    return {"feitas": feitas, "erros": erros, "sem_xmp": sem_xmp}


def resumo_pasta(pasta: str) -> dict:
    """O que há na pasta e nas subpastas: fotos, vídeos, áudios, outros arquivos (sem contar os .xmp),
    subpastas e o tamanho de tudo. OSError se alguma parte não puder ser lida."""
    r = {"fotos": 0, "videos": 0, "audios": 0, "xmp": 0, "outros": 0, "subpastas": 0, "bytes": 0}

    def parar(e):
        raise e

    for onde, subs, nomes in os.walk(pasta, onerror=parar):
        r["subpastas"] += len(subs)
        for n in nomes:
            r["bytes"] += os.stat(os.path.join(onde, n)).st_size
            ext = os.path.splitext(n)[1].lower()
            if n.lower() in ("desktop.ini", "thumbs.db"):
                continue
            r["fotos" if ext in catalogo.EXT_FOTOS else "videos" if ext in catalogo.EXT_VIDEO
              else "audios" if ext in catalogo.EXT_AUDIO else "xmp" if ext == ".xmp" else "outros"] += 1
    return r


def deletar_pasta(pasta: str) -> bool:
    """A pasta inteira para a Lixeira do Windows. False = ela (ou parte dela) continua no lugar."""
    return not para_lixeira([Path(pasta)])
