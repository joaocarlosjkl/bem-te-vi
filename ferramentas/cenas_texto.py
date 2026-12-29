"""Gera coisas_siglip2.npz: os vetores dos textos das cenas (coisas.CENAS) e dos objetos (coisas.ROTULOS)
no SigLIP 2. Precisa do pacote transformers (tokenizador); o programa em si não precisa.
Rodar de novo quando as listas mudarem:
    python ferramentas/cenas_texto.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
import open_clip
import torch

import coisas

m, _, _ = open_clip.create_model_and_transforms(coisas.MODELO_CENAS[0], pretrained=coisas.MODELO_CENAS[1],
                                                cache_dir=str(coisas.PASTA_DADOS))
tok = open_clip.get_tokenizer(coisas.MODELO_CENAS[0])
m.eval()
objs = sorted(r for r, (_, cat) in coisas.ROTULOS.items()
              if cat not in coisas.CAT_SEM_CAIXA and not coisas.FORA_DO_BRASIL.search(r) and not coisas._fora(r))


def vetores(textos):
    with torch.no_grad():
        t = m.encode_text(tok(textos))
        return (t / t.norm(dim=-1, keepdim=True)).numpy().astype("float32")


np.savez(coisas.ARQ_TEXTO, cenas=vetores([f"a photo of {en}" for _, en in coisas.CENAS]),
         objetos=vetores([f"a photo of a {r}" for r in objs]), objetos_rot=np.array(objs))
print(f"{len(coisas.CENAS)} cenas, {len(objs)} objetos -> {coisas.ARQ_TEXTO}")
