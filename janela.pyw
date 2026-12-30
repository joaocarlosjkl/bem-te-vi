"""
Bem-te-vi em janela própria, como um programa comum (sem navegador e sem a janela preta).

A tela é a mesma (confirmar.html + servidor local do confirmar.py), mostrada pelo pywebview:
no Windows com o WebView2 (já vem no Windows 10/11); no Linux com o Qt (vem junto com o programa).
Fechar a janela fecha o programa. O que o programa escreveria na janela preta vai para
catalogo/bemtevi.log. Sem a janela própria, abre no navegador.
"""

import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

AQUI = Path(__file__).parent
PORTA = 8766  # a mesma da versão 1 (as preferências da tela continuam); o Bem-te-vi.bat usa outra
# Cópia "de uso" (uso.json ao lado): porta própria, para abrir junto com a instalada sem fechar uma à outra
try:
    import json as _json
    USO = _json.loads((AQUI / "uso.json").read_text(encoding="utf-8"))
    PORTA = int(USO.get("porta") or PORTA)
except (OSError, ValueError):
    USO = None
if os.environ.get("BEMTEVI_PORTA"):  # testes e desenvolvimento: porta própria, sem fechar a instalada
    PORTA = int(os.environ["BEMTEVI_PORTA"])

os.chdir(AQUI)
sys.path.insert(0, str(AQUI))
import sistema  # noqa: E402

CATALOGO = sistema.pasta_catalogo()
CATALOGO.mkdir(parents=True, exist_ok=True)
# pythonw não tem console: sem isto, qualquer print/aviso derrubaria o servidor
_log = open(CATALOGO / "bemtevi.log", "a", encoding="utf-8", buffering=1)
sys.stdout = sys.stderr = _log


def preparar_se_preciso():
    """Instalado mas a preparação não terminou (internet caiu?): roda de novo, numa janela visível."""
    python = AQUI / "python" / ("python.exe" if sistema.WINDOWS else "bin/python3")
    if not python.exists() or (AQUI / "instalado.ok").exists():
        return
    if sistema.WINDOWS:
        subprocess.run([str(python), str(AQUI / "preparar.py")], cwd=AQUI, creationflags=subprocess.CREATE_NEW_CONSOLE)
    elif sistema.abrir_em_terminal([str(python), str(AQUI / "preparar.py"), "--abrir"]):
        sys.exit()  # o terminal mostra o andamento e, no fim, abre o programa
    else:
        subprocess.run([str(python), str(AQUI / "preparar.py")], cwd=AQUI, env=dict(os.environ, BEMTEVI_SEM_PAUSA="1"),
                       stdin=subprocess.DEVNULL, stdout=_log, stderr=_log)


def main():
    preparar_se_preciso()
    import confirmar

    titulo = f"Bem-te-vi {confirmar.VERSAO}: catálogo de fotos" + (f" ({USO.get('nome') or 'uso'})" if USO else "")
    srv = confirmar.iniciar_servidor(PORTA)
    if srv is None:
        aviso = "O Bem-te-vi não conseguiu abrir. Reinicie o computador e tente de novo."
        print(aviso)
        if sistema.WINDOWS:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, aviso, titulo, 0x10)
        return
    url = f"http://127.0.0.1:{PORTA}/"
    try:
        if not sistema.WINDOWS and not sistema.preparar_qt():
            raise ImportError("Qt")
        import webview
    except ImportError as e:
        print(f"Janela própria indisponível ({e}); abrindo no navegador.")
        webbrowser.open(url)
        srv.serve_forever()
        return

    # Ícone e agrupamento próprios na barra de tarefas (senão aparece como "Python")
    if sistema.WINDOWS:
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BemTeVi.CatalogoDeFotos" + (".Uso" if USO else ""))
        except Exception:
            pass

    barra = {"escura": True}  # muda pelo tema escolhido na tela

    class Api:  # chamado pela tela
        def barra_titulo(self, escura=True):  # Configurações → Aparência
            barra["escura"] = bool(escura)
            barra_escura()

        def arrastar_fotos(self, fotos):  # miniaturas arrastadas: podem ir para fora do programa
            import arrastar
            return arrastar.arrastar(janela, fotos, confirmar.jpg_da_foto)

    if not sistema.WINDOWS:  # só no Windows; sem esta função a tela usa o arrasto do navegador (mover no menu)
        del Api.arrastar_fotos

    janela = webview.create_window(titulo, url, width=1440, height=900, min_size=(1000, 640), maximized=True,
                                   background_color="#16181b", text_select=True, js_api=Api())

    def atender():
        srv.serve_forever()  # termina se outro Bem-te-vi abrir (/api/sair): fecha esta janela
        try:
            janela.destroy()
        except Exception:
            pass

    threading.Thread(target=atender, daemon=True).start()

    fechando = {"espera": False, "pode": False}

    def terminar_de_gravar():
        """Fecha a janela só depois de gravar o que faltava (no máximo 10 minutos)."""
        fim = time.time() + 600
        while srv.app.gravando() and time.time() < fim:
            time.sleep(0.2)
        fechando["pode"] = True
        janela.destroy()

    def ao_fechar():
        app = srv.app
        if fechando["pode"]:
            return True
        if fechando["espera"]:
            return False
        rodando = (app.job and app.job.get("rodando")) or app.fila
        if rodando and not janela.create_confirmation_dialog(
                titulo, "Há uma identificação em andamento. Se fechar, ela para (dá para continuar depois).\n\nFechar mesmo assim?"):
            return False
        if app.gravando():  # some da tela, termina de gravar e aí fecha
            fechando["espera"] = True
            threading.Thread(target=lambda: (janela.hide(), terminar_de_gravar()), daemon=True).start()
            return False
        return True

    def barra_escura(*_):
        """Barra de título escura (ou clara, no modo claro), como o resto da tela (Windows 10 20H1+ e 11).
        No Linux quem desenha a barra é o próprio sistema (segue o tema dele)."""
        if not sistema.WINDOWS:
            return
        try:
            import ctypes

            hwnd = int(str(janela.native.Handle))
            valor = ctypes.c_int(1 if barra["escura"] else 0)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(valor), ctypes.sizeof(valor))
        except Exception as e:
            print(f"barra escura: {e}")

    janela.events.closing += ao_fechar
    janela.events.shown += barra_escura
    icone = AQUI / "bem-te-vi.ico"
    try:
        webview.start(private_mode=False, storage_path=str(CATALOGO / "janela"),
                      icon=str(icone) if icone.exists() else None,
                      gui=None if sistema.WINDOWS else "qt")  # Linux: o Qt que vem junto (não depende do sistema)
    except Exception as e:  # sem WebView2/Qt: navegador
        print(f"Janela própria indisponível ({e}); abrindo no navegador.")
        webbrowser.open(url)
        threading.Event().wait()
    sistema.guardar_preferencias_da_janela()
    os._exit(0)  # encerra também o servidor e a identificação em andamento


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback

        traceback.print_exc()
        raise
