"""Tudo o que depende do sistema (Windows ou Linux) fica aqui; o resto do programa só chama estas funções.

Lixeira, área de transferência (copiar/colar arquivos), abrir pasta/arquivo, programas abertos,
"mesmo disco", onde fica o ExifTool e onde fica o catálogo.
"""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

WINDOWS = os.name == "nt"
LINUX = sys.platform.startswith("linux")
AQUI = Path(__file__).parent  # igual ao catalogo.py (sem resolver atalhos)


# ---------------------------------------------------------------- catálogo

def pasta_catalogo() -> Path:
    """Onde o programa guarda o que lembra. Windows: <programa>\\catalogo (como sempre foi).
    Linux: na pasta de dados do usuário (~/.local/share/bem-te-vi/catalogo), lugar padrão do Linux."""
    if WINDOWS:
        return AQUI / "catalogo"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "bem-te-vi" / "catalogo"


# ---------------------------------------------------------------- programas abertos

def processos_abertos() -> set[str]:
    """Nomes dos programas abertos agora, em minúsculas (Windows: "lightroom.exe"; Linux: "digikam")."""
    if WINDOWS:
        return _processos_windows()
    nomes = set()
    try:
        for e in os.scandir("/proc"):
            if e.name.isdigit():
                try:
                    with open(f"/proc/{e.name}/comm", encoding="utf-8", errors="replace") as f:
                        nomes.add(f.read().strip().lower())
                except OSError:
                    pass
    except OSError:
        pass
    return nomes


def _processos_windows() -> set[str]:
    """Pergunta direto ao Windows: alguns milésimos de segundo (o comando tasklist levava meio segundo)."""
    try:
        import ctypes
        from ctypes import wintypes

        class Entrada(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                        ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                        ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
                        ("szExeFile", wintypes.WCHAR * 260)]

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entrada)]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        foto = k.CreateToolhelp32Snapshot(0x2, 0)
        nomes, e = set(), Entrada()
        e.dwSize = ctypes.sizeof(Entrada)
        try:
            ok = k.Process32FirstW(foto, ctypes.byref(e))
            while ok:
                nomes.add(e.szExeFile.lower())
                ok = k.Process32NextW(foto, ctypes.byref(e))
        finally:
            k.CloseHandle(foto)
        if nomes:
            return nomes
    except Exception:
        pass
    try:  # reserva
        r = subprocess.run(["tasklist", "/NH", "/FO", "CSV"], capture_output=True, text=True, errors="replace")
        return {l.split('","')[0].strip('"').lower() for l in r.stdout.splitlines() if l}
    except Exception:
        return set()


# ---------------------------------------------------------------- abrir pasta / arquivo

def abrir(caminho: str) -> None:
    """Abre o arquivo ou a pasta com o programa padrão (como um clique duplo)."""
    if WINDOWS:
        os.startfile(caminho)  # noqa: S606
    else:
        subprocess.Popen(["xdg-open", caminho], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def abrir_pasta(caminho: str) -> None:
    """Abre a pasta no gerenciador de arquivos (no Windows, pelo explorer: a janela vem para a frente)."""
    if WINDOWS:
        subprocess.Popen(f'explorer "{caminho}"')
    else:
        abrir(caminho)


def mostrar_arquivo(caminho: str) -> None:
    """Abre a pasta do arquivo no gerenciador de arquivos, com ele selecionado (quando o sistema deixa)."""
    if WINDOWS:
        subprocess.Popen(f'explorer /select,"{caminho}"')
        return
    # Padrão do Linux (Nautilus, Dolphin, Nemo, Caja...): seleciona o arquivo. Sem ele, só abre a pasta.
    if shutil.which("gdbus"):
        r = subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1",
                            "--object-path", "/org/freedesktop/FileManager1",
                            "--method", "org.freedesktop.FileManager1.ShowItems",
                            "['" + Path(caminho).absolute().as_uri().replace("'", "%27") + "']", ""],
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=5)
        if r.returncode == 0:
            return
    abrir(str(Path(caminho).parent))


# ---------------------------------------------------------------- área de transferência (arquivos)

def _uris(caminhos: list[str]) -> str:
    return "".join(Path(c).absolute().as_uri() + "\r\n" for c in caminhos)


def copiar_arquivos(caminhos: list[str]) -> None:
    """Põe os arquivos na área de transferência, como o Ctrl+C do gerenciador de arquivos."""
    if WINDOWS:
        # os caminhos vão por variável de ambiente, sem passar pela linha de comando (acentos e espaços intactos)
        env = dict(os.environ, BEMTEVI_COPIAR=chr(10).join(caminhos))
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                            "Set-Clipboard -LiteralPath ($env:BEMTEVI_COPIAR -split \"`n\")"],
                           env=env, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise RuntimeError("não deu para copiar: " + (r.stderr.strip().splitlines() or ["erro"])[-1])
        return
    texto = _uris(caminhos).encode("utf-8")
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        cmd = ["wl-copy", "--type", "text/uri-list"]
    elif os.environ.get("DISPLAY") and shutil.which("xclip"):
        cmd = ["xclip", "-selection", "clipboard", "-t", "text/uri-list", "-i"]
    else:
        raise RuntimeError("para copiar arquivos neste Linux, instale o wl-clipboard (ou o xclip)")
    # wl-copy/xclip ficam rodando para "segurar" o que foi copiado: não esperar por eles
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    p.stdin.write(texto)
    p.stdin.close()
    time.sleep(0.1)
    if p.poll() not in (None, 0):
        raise RuntimeError("não deu para copiar")


def arquivos_copiados() -> list[str]:
    """Arquivos que estão na área de transferência (copiados no gerenciador de arquivos, por exemplo)."""
    if WINDOWS:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                            "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
                            "Get-Clipboard -Format FileDropList | ForEach-Object { $_.FullName }"],
                           capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise RuntimeError("não deu para ler o que foi copiado: " + (r.stderr.strip().splitlines() or ["erro"])[-1])
        return [x.strip() for x in r.stdout.splitlines() if x.strip()]
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
        tipos = lambda t: ["wl-paste", "--no-newline", "--type", t]
    elif os.environ.get("DISPLAY") and shutil.which("xclip"):
        tipos = lambda t: ["xclip", "-selection", "clipboard", "-t", t, "-o"]
    else:
        raise RuntimeError("para colar arquivos neste Linux, instale o wl-clipboard (ou o xclip)")
    for tipo in ("text/uri-list", "x-special/gnome-copied-files"):
        try:
            r = subprocess.run(tipos(tipo), capture_output=True, stdin=subprocess.DEVNULL, timeout=5)
        except subprocess.TimeoutExpired:
            continue
        if r.returncode == 0 and r.stdout.strip():
            out = []
            for linha in r.stdout.decode("utf-8", "replace").splitlines():
                linha = linha.strip()
                if linha.startswith("file://"):
                    out.append(unquote(urlparse(linha).path))
            if out:
                return out
    return []


# ---------------------------------------------------------------- disco

def _ponto_de_montagem(p: Path) -> Path:
    p = p.absolute()
    while not p.exists() and p != p.parent:
        p = p.parent
    dev = p.stat().st_dev
    while p != p.parent and p.parent.stat().st_dev == dev:
        p = p.parent
    return p


_MONTADOS = ("/run/media/*/*", "/media/*/*", "/mnt/*")  # onde o Linux põe HD externo, pendrive e cartão


def partes_disco(caminho: str) -> tuple[str, str]:
    """(disco, resto do caminho). Windows: ("F:", "\\Fotos"); Linux: ("/media/ana/HD", "/Fotos"),
    ou ("", caminho) no disco do sistema."""
    if WINDOWS:
        return os.path.splitdrive(caminho)
    p = caminho.split("/")
    for molde in _MONTADOS:
        n = molde.count("/") + 1
        if len(p) >= n and p[1:n] and all(m == "*" or m == x for m, x in zip(molde.split("/"), p)) and all(p[1:n]):
            return "/".join(p[:n]), "".join("/" + x for x in p[n:])
    return "", caminho


def disco_desconectado(caminho: str) -> bool:
    """O disco da pasta (ex.: um HD externo) não está ligado agora?"""
    disco, _ = partes_disco(caminho)
    if not disco:
        return False
    if WINDOWS:
        return not os.path.exists(disco + os.sep)
    # a pasta onde o disco é montado pode continuar lá, vazia, com ele desligado
    return not os.path.exists(caminho) and not os.path.ismount(disco)


def outros_discos(disco: str) -> list[str]:
    """Os outros lugares onde o mesmo disco pode estar agora (outra letra; no Linux, outro nome de montagem)."""
    if WINDOWS:
        return [l + ":" for l in "CDEFGHIJKLMNOPQRSTUVWXYZ" if l + ":" != disco.upper()] if len(disco) == 2 else []
    import glob
    return [d for molde in _MONTADOS for d in sorted(glob.glob(molde)) if d != disco and os.path.ismount(d)]


def mesmo_disco(a: str, b: str) -> bool:
    """Os dois caminhos estão no mesmo disco? (mover = renomear, sem copiar)"""
    if WINDOWS:
        return os.path.splitdrive(os.path.abspath(a))[0].lower() == os.path.splitdrive(os.path.abspath(b))[0].lower()

    def dev(c):
        p = Path(c).absolute()
        while not p.exists() and p != p.parent:
            p = p.parent
        return p.stat().st_dev
    return dev(a) == dev(b)


# ---------------------------------------------------------------- Lixeira

def _lixeira_linux(pasta: Path) -> Path | None:
    """Pasta da Lixeira (padrão freedesktop) para arquivos deste disco, ou None se não houver uma segura."""
    casa = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "Trash"
    try:
        dev = pasta.absolute().stat().st_dev
        casa.mkdir(parents=True, exist_ok=True)
        if casa.stat().st_dev == dev:
            return casa
        topo = _ponto_de_montagem(pasta)
        uid = os.getuid()
        geral = topo / ".Trash"  # $topdir/.Trash/$uid: só se tiver o "sticky bit" e não for atalho
        if geral.is_dir() and not geral.is_symlink() and geral.stat().st_mode & 0o1000:
            try:
                (geral / str(uid)).mkdir(mode=0o700, exist_ok=True)
                return geral / str(uid)
            except OSError:
                pass
        propria = topo / f".Trash-{uid}"
        propria.mkdir(mode=0o700, exist_ok=True)
        if propria.stat().st_dev == dev and not propria.is_symlink():
            return propria
    except OSError:
        pass
    return None


def tem_lixeira(pasta: Path) -> bool:
    """O disco desta pasta tem Lixeira ligada? (sem Lixeira o arquivo sumiria de vez)"""
    if WINDOWS:
        return _tem_lixeira_windows(pasta)
    return _lixeira_linux(Path(pasta)) is not None


def _tem_lixeira_windows(pasta: Path) -> bool:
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


def para_lixeira(arquivo: Path | list[Path]) -> list[Path]:
    """Manda para a Lixeira (dá para recuperar). Com uma lista: manda todos e devolve os que não foram."""
    varios = arquivo if isinstance(arquivo, list) else [arquivo]
    if WINDOWS:
        erro = _lixeira_windows(varios)
    else:
        erro = 0
        for a in varios:
            try:
                _um_para_lixeira_linux(Path(a))
            except OSError:
                erro = 1
    if isinstance(arquivo, list):
        return [a for a in varios if a.exists()]
    if erro != 0 or arquivo.exists():
        raise RuntimeError(f"não consegui mandar {arquivo.name} para a Lixeira")
    return []


def espaco_lixeira(pasta: Path) -> int | None:
    """Quantos bytes ainda cabem na Lixeira do disco desta pasta (limite do Windows menos o que já está lá).
    None = não deu para saber (no Linux a Lixeira não tem limite fixo)."""
    if not WINDOWS:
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


def _um_para_lixeira_linux(a: Path) -> None:
    """Padrão freedesktop: o arquivo vai para Trash/files e um .trashinfo em Trash/info diz de onde veio
    (o gerenciador de arquivos mostra na Lixeira e restaura)."""
    lixeira = _lixeira_linux(a.parent)
    if lixeira is None:
        raise OSError("sem Lixeira neste disco")
    (lixeira / "files").mkdir(parents=True, exist_ok=True)
    (lixeira / "info").mkdir(parents=True, exist_ok=True)
    origem = str(a.absolute())
    if lixeira.name != "Trash":  # Lixeira do próprio disco: caminho relativo ao disco
        origem = os.path.relpath(origem, _ponto_de_montagem(a.parent))
    nome, n = a.name, 1
    while True:
        try:
            fd = os.open(lixeira / "info" / (nome + ".trashinfo"), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            break
        except FileExistsError:
            n += 1
            nome = f"{a.stem}.{n}{a.suffix}"
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("[Trash Info]\nPath=" + quote(origem) + "\nDeletionDate=" + time.strftime("%Y-%m-%dT%H:%M:%S") + "\n")
    try:
        os.rename(a, lixeira / "files" / nome)
    except OSError:
        (lixeira / "info" / (nome + ".trashinfo")).unlink(missing_ok=True)
        raise


def _lixeira_windows(varios: list[Path]) -> int:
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
    return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))


# ---------------------------------------------------------------- ExifTool

def achar_exiftool() -> str:
    """Caminho do exiftool: o que vem com o programa, no PATH ou no local padrão de instalação."""
    if WINDOWS:
        junto = AQUI / "exiftool" / "exiftool.exe"
        padrao = Path(r"C:\Program Files\exiftool\exiftool.exe")
    else:
        junto = AQUI / "exiftool" / "exiftool"  # versão em Perl (o Linux já traz o Perl)
        padrao = Path("/usr/bin/exiftool")
    if junto.exists():
        return str(junto)
    return shutil.which("exiftool") or (str(padrao) if padrao.exists() else "exiftool")


# ---------------------------------------------------------------- janelas para escolher pasta/arquivo (Linux)
# No Windows quem faz isso é o catalogo.py (tkinter, que lá usa a janela do próprio Windows).
# No Linux a do tkinter é antiga e difícil de usar: vai a do Qt (que já vem junto, para a janela própria),
# abrindo na pasta pessoal; sem Qt, a do sistema (zenity/kdialog); por último, a do tkinter.

_QT = ("import sys; from PyQt6.QtWidgets import QApplication, QFileDialog; "
       "from PyQt6.QtCore import QLibraryInfo, QTranslator; a = QApplication(sys.argv[:1]); t = QTranslator(); "
       "t.load('qtbase_pt_BR', QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)) and a.installTranslator(t); ")
_QT_PASTA = _QT + "print(QFileDialog.getExistingDirectory(None, sys.argv[1], sys.argv[2]) or '')"
_QT_ARQUIVO = _QT + "print(QFileDialog.getOpenFileName(None, sys.argv[1], sys.argv[2], sys.argv[3])[0] or '')"


def _rodar(cmd: list[str]) -> tuple[bool, str]:
    """(funcionou, o que imprimiu). Cancelar também conta como funcionou (saída vazia)."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    except OSError:
        return False, ""
    return r.returncode in (0, 1) and "Traceback" not in (r.stderr or ""), (r.stdout or "").strip()


def escolher_pasta_linux(titulo: str) -> str:
    casa = str(Path.home())
    ok, saida = _rodar([sys.executable, "-c", _QT_PASTA, titulo, casa])
    if ok:
        return saida
    if shutil.which("zenity"):
        return _rodar(["zenity", "--file-selection", "--directory", "--title", titulo, "--filename", casa + "/"])[1]
    if shutil.which("kdialog"):
        return _rodar(["kdialog", "--title", titulo, "--getexistingdirectory", casa])[1]
    codigo = ("import sys, tkinter as tk; from tkinter import filedialog; r = tk.Tk(); r.withdraw(); "
              "print(filedialog.askdirectory(title=sys.argv[1], initialdir=sys.argv[2]) or '')")
    return _rodar([sys.executable, "-c", codigo, titulo, casa])[1]


def escolher_arquivo_linux(titulo: str, tipos: list) -> str:
    """tipos = [(nome, "*.ext")]"""
    casa = str(Path.home())
    ok, saida = _rodar([sys.executable, "-c", _QT_ARQUIVO, titulo, casa, ";;".join(f"{n} ({p})" for n, p in tipos)])
    if ok:
        return saida
    if shutil.which("zenity"):
        return _rodar(["zenity", "--file-selection", "--title", titulo,
                       *[f"--file-filter={n} | {p}" for n, p in tipos]])[1]
    codigo = ("import sys, tkinter as tk; from tkinter import filedialog; r = tk.Tk(); r.withdraw(); "
              "print(filedialog.askopenfilename(title=sys.argv[1], initialdir=sys.argv[2], "
              "filetypes=[tuple(x.split('|')) for x in sys.argv[3:]]) or '')")
    return _rodar([sys.executable, "-c", codigo, titulo, casa, *[f"{n}|{p}" for n, p in tipos]])[1]


# ---------------------------------------------------------------- textos

_TEXTOS_LINUX = [  # os textos do programa são escritos para o Windows; no Linux trocam estas expressões, nesta ordem
    ("Abrir no Explorer", "Abrir a pasta"),
    ("(ou no Explorer)", "(ou no gerenciador de arquivos)"),
    ("no Explorer", "no gerenciador de arquivos"),
    ("Lixeira do Windows", "Lixeira"),
    ("janela do Windows", "janela que abriu"),
    ("O Windows", "O sistema"),
    ("ao Windows", "ao sistema"),
    ("do Windows", "do sistema"),
    ("no Windows", "no sistema"),
]


def textos(t: str) -> str:
    """O texto da tela (ou de um aviso) com os nomes que valem neste sistema."""
    if not WINDOWS:
        for de, para in _TEXTOS_LINUX:
            t = t.replace(de, para)
    return t


# ---------------------------------------------------------------- processos

def prioridade_baixa(pid: int) -> None:
    """Linux: o processo passa a dar a vez aos outros (a tela não trava durante a identificação)."""
    if not WINDOWS:
        try:
            os.setpriority(os.PRIO_PROCESS, pid, 5)
        except OSError:
            pass


def acabar_com(pid: int) -> None:
    """Se o programa `pid` (que abriu este) fechar, este processo também termina."""
    import threading

    if not WINDOWS:
        def vigiar():
            while os.getppid() == pid:
                time.sleep(1)
            os._exit(1)
        threading.Thread(target=vigiar, daemon=True).start()
        return
    import ctypes

    k32 = ctypes.windll.kernel32
    k32.OpenProcess.restype = ctypes.c_void_p
    h = k32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE

    def esperar():
        k32.WaitForSingleObject(ctypes.c_void_p(h), 0xFFFFFFFF)
        os._exit(1)

    if h:
        threading.Thread(target=esperar, daemon=True).start()


_TERMINAIS = [("ptyxis", ["--"]), ("kgx", ["--"]), ("gnome-terminal", ["--"]), ("konsole", ["-e"]),
              ("xfce4-terminal", ["-x"]), ("mate-terminal", ["-x"]), ("tilix", ["-e"]), ("lxterminal", ["-e"]),
              ("x-terminal-emulator", ["-e"]), ("alacritty", ["-e"]), ("kitty", []), ("foot", []), ("xterm", ["-e"])]


def abrir_em_terminal(cmd: list[str]) -> bool:
    """Linux: roda o comando numa janela de terminal (para a pessoa ver o andamento). False = não há terminal."""
    for nome, antes in _TERMINAIS:
        if shutil.which(nome):
            try:
                p = subprocess.Popen([nome, *antes, *cmd], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, start_new_session=True, cwd=str(Path.home()))
            except OSError:
                continue
            try:
                if p.wait(1.5) != 0:  # não abriu: tenta o próximo
                    continue
            except subprocess.TimeoutExpired:
                pass
            return True
    return False


# ---------------------------------------------------------------- janela própria (Linux)

def qt_abre() -> bool:
    """Linux: a janela própria (Qt) funciona neste computador? False = falta alguma biblioteca do sistema."""
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    if _sem_isolamento():
        # Ubuntu 24.04+ e outros não deixam o motor de páginas montar a área isolada dele, e a janela não
        # abriria. Ela só mostra a tela do próprio programa (127.0.0.1), nunca páginas da internet.
        os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
    # Biblioteca faltando faz o Qt derrubar o processo inteiro: testa antes, num processo à parte
    r = subprocess.run([sys.executable, "-c", "import sys; from PyQt6.QtWebEngineWidgets import QWebEngineView; "
                        "from PyQt6.QtWidgets import QApplication; QApplication(sys.argv[:1])"],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    if r.returncode:
        print("Qt não abriu: " + (r.stderr or "").strip()[-600:])
        return False
    return True


def preparar_qt() -> bool:
    """Linux: deixa o Qt pronto para a janela própria (nome e ícone na barra de tarefas, botões em português).
    False = o Qt não abre neste computador: usar o navegador."""
    if not qt_abre():
        return False
    from PyQt6 import QtWebEngineWidgets  # noqa: F401 — tem que vir antes do QApplication
    from PyQt6.QtCore import QLibraryInfo, QTranslator
    from PyQt6.QtGui import QGuiApplication
    from PyQt6.QtWidgets import QApplication

    QGuiApplication.setDesktopFileName("bem-te-vi")  # liga a janela ao atalho do menu (ícone na barra)
    app = QApplication(["bem-te-vi"])
    app.setApplicationName("bem-te-vi")
    app.setApplicationDisplayName("")
    t = QTranslator(app)
    if t.load("qtbase_pt_BR", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(t)
    preparar_qt.app = app  # não deixar o Python jogar fora
    return True


def _sem_isolamento() -> bool:
    def ler(arq):
        try:
            return Path("/proc/sys", arq).read_text().strip()
        except OSError:
            return ""
    return (ler("kernel/apparmor_restrict_unprivileged_userns") == "1" or ler("kernel/unprivileged_userns_clone") == "0"
            or ler("user/max_user_namespaces") == "0")


def guardar_preferencias_da_janela() -> None:
    """Linux: o Qt só passa as preferências da tela para o disco uns segundos depois de mudarem, ou quando a
    página é desfeita. Desfaz a página ao fechar, para a última mudança não se perder."""
    if WINDOWS:
        return
    try:
        from PyQt6 import sip
        from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
        from PyQt6.QtWidgets import QApplication
        import gc

        for tipo in (QWebEnginePage, QWebEngineProfile):  # a página antes do perfil dela
            for o in [o for o in gc.get_objects() if isinstance(o, tipo)]:
                if not sip.isdeleted(o):
                    sip.delete(o)
        for _ in range(20):
            QApplication.processEvents()
            time.sleep(0.02)
    except Exception as e:
        print(f"preferências da janela: {e}")
