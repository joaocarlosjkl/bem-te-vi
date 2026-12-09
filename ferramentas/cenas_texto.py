"""Gera cenas_siglip2.npy: os vetores dos textos das cenas (coisas.CENAS) no SigLIP 2.
Precisa do pacote transformers (tokenizador); o programa em si não precisa. Rodar de novo quando a lista mudar:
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
with torch.no_grad():
    t = m.encode_text(tok([f"a photo of {en}" for _, en in coisas.CENAS]))
    t = t / t.norm(dim=-1, keepdim=True)
np.save(coisas.ARQ_TEXTO, t.numpy().astype("float32"))
print(f"{len(coisas.CENAS)} cenas -> {coisas.ARQ_TEXTO}")
