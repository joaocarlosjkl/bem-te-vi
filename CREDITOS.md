# Créditos e licenças

© 2026 João Carlos Lopes Ferreira (veja `AUTORES.md`).

Bem-te-vi é software livre sob a **GNU AGPL-3.0** (arquivo `LICENSE`), sem nenhuma garantia.
Ele usa os programas, modelos e dados abaixo, cada um com a sua licença.

## Modelos

| O quê | Para quê | Licença | Fonte |
|---|---|---|---|
| BioCLIP 2 (Imageomics) | sugerir a espécie | MIT | https://huggingface.co/imageomics/bioclip-2 |
| TreeOfLife-200M, vetores de texto das espécies (só os blocos dos grupos escolhidos são baixados) | lista de espécies do BioCLIP | CC0-1.0 | https://huggingface.co/datasets/imageomics/TreeOfLife-200M |
| YOLO11 (Ultralytics) | achar as aves na foto | AGPL-3.0 | https://github.com/ultralytics/ultralytics |
| YOLOE (Ultralytics), `yoloe-11l-seg-pf.pt` | achar outros seres vivos (módulos de outros grupos) | AGPL-3.0 | https://github.com/ultralytics/ultralytics |
| YuNet (OpenCV Zoo, Shiqi Yu), `face_detection_yunet_2023mar.onnx` | achar rostos (módulo Pessoas) | MIT | https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet |
| SFace (OpenCV Zoo), `face_recognition_sface_2021dec.onnx` | reconhecer rostos já nomeados (módulo Pessoas) | Apache-2.0 | https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface |
| Aesthetic Predictor V2.5 (discus0434), cabeça `aesthetic_predictor_v2_5.pth` | estrelas automáticas: beleza da foto (módulo Estrelas automáticas) | AGPL-3.0 | https://github.com/discus0434/aesthetic-predictor-v2-5 |
| SigLIP 2 (Google), `ViT-B-16-SigLIP2-384` pelo open_clip | objetos e cenas (módulos Objetos e Cenas) | Apache-2.0 | https://huggingface.co/timm/ViT-B-16-SigLIP2-384 |
| SigLIP so400m (Google), versão do timm `vit_so400m_patch14_siglip_384.webli` | estrelas automáticas: base do modelo de beleza da foto | Apache-2.0 | https://huggingface.co/timm/vit_so400m_patch14_siglip_384.webli |

BioCLIP 2: Gu, J. et al. *BioCLIP 2: Emergent Properties from Scaling Hierarchical Contrastive
Learning*. NeurIPS 2025. https://arxiv.org/abs/2505.23883

## Dados

- **CBRO** (Comitê Brasileiro de Registros Ornitológicos): nomes em português e classificação das
  aves do Brasil (arquivo `aves_cbro.csv`, tirado da planilha da lista de 2021, com as resoluções
  de 2025 do comitê). Licença CC BY 4.0. Fonte: Pacheco, J. F. et al. (2021). *Lista comentada das
  aves do Brasil pelo Comitê Brasileiro de Registros Ornitológicos – segunda edição*. Ornithology
  Research, 29(2). https://doi.org/10.1007/s43388-021-00058-x (planilha:
  https://zenodo.org/records/5138368; resoluções: http://www.cbro.org.br/resolucoes/)
  As aves de criação, de gaiola e invasoras que não estão nessa lista (`aves_exoticas.csv`) não são
  do CBRO: lista própria, com parte dos nomes do iNaturalist.
- **GBIF** (Global Biodiversity Information Facility): ocorrências de aves e, nos módulos, dos
  outros animais por estado, usadas para montar as listas de espécies esperadas. Fonte:
  [GBIF.org](https://www.gbif.org). Os registros vêm de muitas instituições, cada uma com a sua
  licença (CC0, CC BY ou CC BY-NC).
- **Flora e Funga do Brasil** (Jardim Botânico do Rio de Janeiro): estados onde ocorre cada
  espécie de planta e de fungo e os nomes populares, nos módulos Plantas e Fungos. Licença
  CC BY. Fonte: Flora e Funga do Brasil, Jardim Botânico do Rio de Janeiro,
  https://floradobrasil.jbrj.gov.br
- **Catálogo Taxonômico da Fauna do Brasil** (Jardim Botânico do Rio de Janeiro): estados onde
  ocorre cada espécie de animal, nos módulos de animais. Licença CC BY 4.0.
  Fonte: Brazilian Zoology Group, Catálogo Taxonômico da Fauna do Brasil,
  https://ipt.jbrj.gov.br/jbrj/resource?r=catalogo_taxonomico_da_fauna_do_brasil
- **iNaturalist**: nomes populares em português dos outros animais com registro no Brasil (e das
  plantas e fungos que a Flora e Funga não nomeia; arquivo
  `nomes_inaturalist.json`, tirado da taxonomia publicada pelo iNaturalist). Fonte: iNaturalist
  contributors, iNaturalist Taxonomy, https://www.inaturalist.org/taxa
- **Wikidata**: nomes populares de plantas e fungos que faltam nas outras fontes. Licença CC0.
  Fonte: https://www.wikidata.org
- **IBGE**: lista de municípios e malha municipal (para transformar GPS em cidade). Dados
  públicos abertos (Lei 12.527/2011). Fonte: IBGE, https://servicodados.ibge.gov.br

As listas do GBIF, da Flora e Funga, do Catálogo da Fauna, do Wikidata e do IBGE vão dentro do
instalador (com a data e a versão de cada uma em `dados\listas_versoes.json`).

## Programas e bibliotecas

| O quê | Licença |
|---|---|
| ExifTool (Phil Harvey) | mesmos termos do Perl (Artistic ou GPL) |
| Python (compilação python-build-standalone, Astral) | PSF License (inclui OpenSSL: Apache-2.0; Tcl/Tk: BSD; e outras, ver `python\` no programa instalado) |
| Inno Setup (Jordan Russell) | licença do Inno Setup (uso livre, inclusive comercial) — só monta o instalador |
| Runtime do Visual C++ (Microsoft) | baixado do site da Microsoft durante a instalação, se faltar; não vai dentro do instalador |
| PyTorch, torchvision | BSD-3-Clause (e componentes de terceiros, ver as licenças que acompanham) |
| pybioclip, open_clip | MIT |
| pywebview (janela do programa) | BSD-3-Clause; no Windows usa o WebView2 da Microsoft, que já vem nele |
| pythonnet, bottle, QtPy | MIT |
| PyQt6 e PyQt6-WebEngine (Riverbank), janela do programa no Linux | GPL-3.0 |
| Qt 6 (The Qt Company), no Linux | LGPL-3.0; o Qt WebEngine inclui o Chromium (BSD-3-Clause e outras) |
| ultralytics, ultralytics-thop, ultralytics-platform | AGPL-3.0 |
| OpenCV (opencv-python) | Apache-2.0 (inclui FFmpeg, LGPL-2.1) |
| rawpy | MIT (inclui LibRaw, LGPL-2.1 ou CDDL-1.0) |
| Pillow | MIT-CMU |
| NumPy | BSD-3-Clause |
| demais bibliotecas instaladas pelo `requirements-lock.txt` | MIT, BSD, Apache-2.0, MPL-2.0 ou PSF |

O texto completo de cada licença acompanha a respectiva biblioteca (pasta `*.dist-info`) e vai
junto no instalador.
