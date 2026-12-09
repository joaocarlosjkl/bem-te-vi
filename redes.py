"""Módulos de redes e sites de observação: preparar fotos para enviar (a pessoa envia pelo site).

WikiAves: o programa NÃO entra no site nem envia nada (os termos do site proíbem robôs). Ele só gera
os JPGs dentro das regras do site (JPG, até 8 MB, menor lado >= 400 px, com o EXIF da câmera, sem
marca d'água), separados por município (no site, cada envio começa escolhendo o local), abre a
pasta e a página de envio. Espécie, município e data aparecem na tela para a pessoa preencher.
"""
import io
import os
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path

import catalogo

URL_WIKIAVES = "https://www.wikiaves.com.br/registro_indicarlocal.php"
MAX_BYTES = 8 * 1024 * 1024  # limite do WikiAves por foto
MIN_LADO = 400
REDES = {"wikiaves": {"nome": "WikiAves", "icone": "🐦",
                      "dica": "Botão direito na foto ou nas fotos selecionadas: “Preparar para o WikiAves…”"}}


def ligados() -> set[str]:
    return set(catalogo.ler_config().get("redes") or [])


def ligar(chave: str) -> None:
    c = catalogo.ler_config()
    c["redes"] = sorted(set(c.get("redes") or []) | {chave})
    catalogo.salvar_config(c)


def pasta_base() -> Path:
    """Pasta temporária (usada só nos testes, sem pasta escolhida)."""
    return Path(tempfile.gettempdir()) / "Bem-te-vi" / "wikiaves"


def destino() -> str:
    """Pasta escolhida pela pessoa para criar as preparações ('' = ainda não escolheu)."""
    d = catalogo.ler_config().get("wikiaves_pasta") or ""
    return d if d and os.path.isdir(d) else ""


def definir_destino(pasta: str) -> None:
    c = catalogo.ler_config()
    c["wikiaves_pasta"] = pasta
    catalogo.salvar_config(c)


def _limpar_antigas(base: Path, dias: int = 7) -> None:
    """Preparações de mais de uma semana saem (são cópias; as fotos originais não são tocadas)."""
    if not base.is_dir():
        return
    for p in base.iterdir():
        try:
            if p.is_dir() and time.time() - p.stat().st_mtime > dias * 86400:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


def _nome_pasta(texto: str) -> str:
    return "".join(ch for ch in texto if ch not in '<>:"/\\|?*').strip() or "Sem local"


def jpg_para_wikiaves(caminho: str, destino: Path) -> dict:
    """Grava `destino` (.jpg) a partir da foto: JPG = cópia; RAW = o JPEG da câmera guardado nele.
    Com o EXIF da foto original (o site tira a data dele). Maior que 8 MB: reduz até caber."""
    from PIL import Image, ImageOps

    from confirmar import jpeg_grande
    from taxonomia import rodar_exiftool

    ext = Path(caminho).suffix.lower()
    eh_jpg = ext in (".jpg", ".jpeg")
    dados = Path(caminho).read_bytes() if eh_jpg else jpeg_grande(caminho)
    reduzida = False
    if len(dados) > MAX_BYTES:
        img = Image.open(io.BytesIO(dados))
        img = ImageOps.exif_transpose(img).convert("RGB")
        q, escala = 92, 1.0
        while True:
            im = img if escala == 1.0 else img.resize((round(img.width * escala), round(img.height * escala)), Image.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=q)
            if buf.tell() <= MAX_BYTES or min(im.size) * 0.85 < MIN_LADO:
                break
            if q > 85:
                q -= 4
            else:
                escala *= 0.85
        dados, reduzida = buf.getvalue(), True
    destino.write_bytes(dados)
    if not eh_jpg or reduzida:  # EXIF da original; a imagem já está de pé (orientação = normal)
        rodar_exiftool(["-overwrite_original", "-TagsFromFile", caminho, "-EXIF:all",
                        "-Orientation#=1", str(destino)])
    with Image.open(destino) as im:
        w, h = im.size
    return {"largura": w, "altura": h, "bytes": destino.stat().st_size, "pequena": min(w, h) < MIN_LADO}


def preparar_wikiaves(fotos: list[dict], base: Path | None = None) -> dict:
    """fotos: [{"caminho", "local": {uf, municipio...} | None, "especies": [{nome, cientifico}], "data"}].
    Cria, dentro de `base`, a pasta "WikiAves <data hora>" com uma subpasta por município.
    Na pasta escolhida pela pessoa nada é apagado; só a temporária (testes) é limpa."""
    from localidade import nome_uf

    if base is None:
        base = pasta_base()
        _limpar_antigas(base)
    raiz = Path(base) / ("WikiAves " + datetime.now().strftime("%Y-%m-%d %H%M%S"))
    grupos: dict[str, dict] = {}
    for f in fotos:
        loc = f.get("local") or {}
        uf = loc.get("uf") or ""
        rotulo = f"{loc['municipio']} - {uf}" if loc.get("municipio") and uf else (nome_uf(uf) if uf else "Sem local")
        g = grupos.setdefault(rotulo, {"local": rotulo, "municipio": loc.get("municipio") or "",
                                       "estado": loc.get("uf_nome") or (nome_uf(uf) if uf else ""),
                                       "pasta": str(raiz / _nome_pasta(rotulo)), "fotos": []})
        pasta = Path(g["pasta"])
        pasta.mkdir(parents=True, exist_ok=True)
        nome = Path(f["caminho"]).stem + ".jpg"
        n = 2
        while (pasta / nome).exists():  # nomes iguais de pastas diferentes
            nome = f"{Path(f['caminho']).stem}_{n}.jpg"
            n += 1
        item = {"arquivo": nome, "original": f["caminho"], "especies": f.get("especies") or [], "data": f.get("data")}
        try:
            item.update(jpg_para_wikiaves(f["caminho"], pasta / nome))
        except Exception as e:
            item["erro"] = str(e)
        g["fotos"].append(item)
    return {"ok": True, "pasta": str(raiz), "grupos": list(grupos.values()), "url": URL_WIKIAVES}
