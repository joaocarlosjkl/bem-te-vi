"""
Arrastar fotos para fora do programa (uma página da internet, um e-mail, uma pasta do Explorer).

O arrastar da tela só vale dentro dela; para sair, quem arrasta é o próprio Windows, com os arquivos,
como no Explorer. Só existe na janela própria (janela.pyw); no navegador, arrastar continua só movendo
as fotos entre as pastas do menu.

JPG (e PNG) vai o próprio arquivo; RAW vai o JPG dele, gravado numa pasta temporária. Sempre como
CÓPIA: nenhum programa recebe permissão para mover ou apagar o original.
"""

import shutil
import tempfile
import threading
import time
from pathlib import Path

VAI_COMO_ESTA = {".jpg", ".jpeg", ".png"}
PASTA = Path(tempfile.gettempdir()) / "Bem-te-vi" / "arrastadas"


class Arrasto:
    """Os arquivos de um arrasto. Os nomes ficam prontos na hora; os JPG dos RAW só são feitos quando o
    mouse sai da janela (mover 200 RAW entre pastas do menu não precisa de nenhum)."""

    def __init__(self, fotos: list[dict], jpg_da_foto, pasta: Path | None = None):
        self.jpg_da_foto = jpg_da_foto
        raiz = pasta or PASTA
        limpar(raiz)
        self.pasta = raiz / f"{time.time_ns()}"
        fotos = [f for f in fotos if f.get("caminho") and Path(f["caminho"]).is_file()]
        usados = {Path(f["caminho"]).name.lower() for f in fotos if self._direto(f)}
        self.arquivos: list[str] = []
        self.fazer: list[tuple[dict, Path]] = []
        for f in fotos:
            if self._direto(f):
                self.arquivos.append(str(Path(f["caminho"])))
                continue
            base, n = Path(f["caminho"]).stem, 1  # RAW + JPG de mesmo nome: os dois vão, com nomes diferentes
            nome = base + ".jpg"
            while nome.lower() in usados:
                n += 1
                nome = f"{base}_{n}.jpg"
            usados.add(nome.lower())
            self.arquivos.append(str(self.pasta / nome))
            self.fazer.append((f, self.pasta / nome))
        self.erro = ""
        self._fio = None
        self._parar = False

    @staticmethod
    def _direto(f: dict) -> bool:
        return Path(f["caminho"]).suffix.lower() in VAI_COMO_ESTA

    def comecar(self) -> None:
        """Começa a fazer os JPG em segundo plano (chamar de novo não faz nada)."""
        if self._fio is None and self.fazer:
            self._fio = threading.Thread(target=self._preparar, daemon=True)
            self._fio.start()

    def _preparar(self) -> None:
        try:
            self.pasta.mkdir(parents=True, exist_ok=True)
            for f, destino in self.fazer:
                if self._parar:
                    return
                destino.write_bytes(self.jpg_da_foto(f["caminho"], "", f.get("data")))
        except Exception as e:
            self.erro = f"Não deu para fazer o JPG da foto: {e}"

    def esperar(self) -> bool:
        """Na hora de soltar fora: espera os JPG. True = pode soltar."""
        self.comecar()
        if self._fio:
            self._fio.join()
        return not self.erro

    def cancelar(self) -> None:
        self._parar = True


def limpar(raiz: Path) -> None:
    """Tira os JPG de arrastos com mais de 1 dia (a página pode demorar a enviar o arquivo)."""
    try:
        for d in raiz.iterdir():
            if d.is_dir() and d.name.isdigit() and time.time() - d.stat().st_mtime > 86400:
                shutil.rmtree(d, ignore_errors=True)
    except OSError:
        pass


def _botao_apertado() -> bool:
    from System.Windows.Forms import Control, MouseButtons
    return Control.MouseButtons == MouseButtons.Left


def _mouse_na_janela(hwnd: int) -> bool:
    """O que está embaixo do mouse é a nossa janela? (outra janela pode estar por cima dela)"""
    import ctypes
    from ctypes import wintypes

    u = ctypes.WinDLL("user32")
    u.WindowFromPoint.argtypes, u.WindowFromPoint.restype = [wintypes.POINT], ctypes.c_void_p
    u.GetAncestor.argtypes, u.GetAncestor.restype = [ctypes.c_void_p, ctypes.c_uint], ctypes.c_void_p
    p = wintypes.POINT()
    u.GetCursorPos(ctypes.byref(p))
    return u.GetAncestor(u.WindowFromPoint(p), 2) == hwnd  # 2 = a janela principal


def arrastar(janela, fotos: list[dict], jpg_da_foto) -> dict:
    """Arrasto do Windows a partir da janela; volta quando a pessoa solta (ou desiste com Esc)."""
    import clr
    clr.AddReference("System.Windows.Forms")
    from System import Action
    from System.Collections.Specialized import StringCollection
    from System.Windows.Forms import DataObject, DragAction, DragDropEffects, QueryContinueDragEventHandler

    a = Arrasto(fotos, jpg_da_foto)
    if not a.arquivos:
        return {"ok": False, "erro": "Não achei o arquivo da foto. O disco está ligado?"}
    form, fim, res = janela.native, threading.Event(), {"ok": True, "soltou": False}
    hwnd = int(str(form.Handle))

    def acompanhar(_, e):
        try:
            if e.Action == DragAction.Cancel or _mouse_na_janela(hwnd):
                return
            if e.Action == DragAction.Drop:
                if not a.esperar():
                    e.Action = DragAction.Cancel
            else:
                a.comecar()
        except Exception as x:
            a.erro = a.erro or str(x)
            e.Action = DragAction.Cancel

    def ir():  # na linha da janela: é onde o Windows aceita começar o arrasto
        ouvinte = QueryContinueDragEventHandler(acompanhar)
        try:
            if not _botao_apertado():  # já soltou: não começa (senão cairia no que estiver embaixo do mouse)
                return
            lista = StringCollection()
            for c in a.arquivos:
                lista.Add(c)
            dados = DataObject()
            dados.SetFileDropList(lista)
            form.QueryContinueDrag += ouvinte
            try:
                res["soltou"] = form.DoDragDrop(dados, DragDropEffects.Copy) == DragDropEffects.Copy
            finally:
                form.QueryContinueDrag -= ouvinte
        except Exception as x:
            a.erro = a.erro or str(x)
        finally:
            a.cancelar()
            fim.set()

    form.BeginInvoke(Action(ir))
    fim.wait()
    if a.erro:
        res.update(ok=False, erro=a.erro)
    return res
