"""Isola o Python que vem com o Bem-te-vi dos pacotes Python da pessoa (vai para python\\Lib).

O Python carrega este arquivo sozinho ao começar. Sem isto, os pacotes que a pessoa instalou para ela
(pasta do usuário, PYTHONUSERBASE, PYTHONPATH) apareceriam aqui, e o pip da instalação poderia
trocar ou REMOVER esses pacotes. As variáveis saem também para os processos que o programa abre.
"""

import os
import site
import sys


def _isolar():
    fora = [site.getusersitepackages(), *os.environ.get("PYTHONPATH", "").split(os.pathsep)]
    fora = {os.path.normcase(os.path.abspath(p)) for p in fora if p}
    sys.path[:] = [p for p in sys.path if not p or os.path.normcase(os.path.abspath(p)) not in fora]
    site.ENABLE_USER_SITE = False
    for v in ("PYTHONPATH", "PYTHONUSERBASE", "PYTHONHOME", "PYTHONSTARTUP", "PIP_USER", "PIP_TARGET", "PIP_PREFIX"):
        os.environ.pop(v, None)
    os.environ["PYTHONNOUSERSITE"] = "1"


_isolar()
