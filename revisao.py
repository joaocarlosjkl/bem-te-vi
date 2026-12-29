"""
Bem-te-vi: revisão das aves do catálogo todo (aba "Aves" da barra da esquerda).

Cada AVE marcada (não cada foto) vira um item: 3 aves numa foto = 3 itens, decididos separadamente.
Estados de cada ave:
- pendente: sem decisão (a tela separa em "Sem confirmação" e "Não identificados" pela confiança);
- rejeitada: "não é essa espécie" (fica só no programa; a tela mostra em Não identificados, para escolher a certa depois);
- ignorada: só sobra a "sem ave" antiga de foto com várias aves; "Ignorar" hoje tira a marcação
  (Pasta.ignoradas_sem_marcacao faz o mesmo com as ignoradas de antes), então a ave sai da revisão;
- confirmada: entra na contagem por espécie.
Foto sem nenhuma marcação (nenhuma ave achada nem marcada à mão) não entra: não há o que revisar.
Nada aqui grava no .xmp: confirmar usa a mesma gravação da tela normal (Pasta.decidir + gravação na hora).
"""

import os
from pathlib import Path

import catalogo

ANTIGAS_IGNORADAS = ("ignorada", "nao_identificado", "sem_ave")
NAOID = 0.5  # certeza do grupo (mamífero? inseto?...) abaixo disso: vai para "Não identificados"


def pastas_identificadas() -> list[str]:
    """Todas as pastas com identificação, menos as "Descartadas" (como a busca no catálogo todo)."""
    vistos, out = set(), []
    for arq in sorted((catalogo.PASTA_CATALOGO / "pastas").glob("*/resultados.json")):
        p = catalogo.pasta_do_resultado(arq)
        if not p or catalogo.PASTA_DESCARTADAS.lower() in (x.lower() for x in Path(p).parts):
            continue
        if os.path.isdir(p) and p.lower() not in vistos:
            vistos.add(p.lower())
            out.append(catalogo.normalizar(p))
    return out


def situacao(dec: dict | None) -> str:
    st = (dec or {}).get("status")
    if not st or st == "precisa_confirmar":
        return "pendente"
    if st == "confirmada":
        return "confirmada"
    if st == "rejeitada":
        return "rejeitada"
    return "ignorada" if st in ANTIGAS_IGNORADAS else "pendente"


def _sug(s: dict | None) -> dict | None:
    if not s:
        return None
    return {k: s.get(k) for k in ("cientifico", "nome", "nome_en", "ordem", "familia", "score", "fora", "desm",
                                  "grupo", "certeza_grupo", "reino", "classe", "genero", "filo", "nivel") if s.get(k) is not None}


def aba_do_grupo(g: str | None) -> str:
    """Aba da esquerda (reino) de um grupo: "animais", "plantas" ou "fungos"."""
    from grupos import GRUPOS

    return GRUPOS.get(g or "aves", GRUPOS["aves"])["aba"]


def itens_da_pasta(P, est: dict) -> list[dict]:
    """Uma entrada por ave marcada. `P` = Pasta; `est` = P.estado()."""
    area = P.saida.name
    out = []
    for f in est.get("fotos") or []:
        aves = f.get("aves") or []
        for k, a in enumerate(aves):
            if not a.get("caixa"):  # sem marcação (nenhuma ave achada): nada a revisar
                continue
            dec = f.get("decisao") if k == 0 else (f.get("decisoes_extras") or {}).get(a.get("id"))
            sit = situacao(dec)
            sugs = [x for x in (a.get("sugestoes") or []) if x]
            if k == 0 and f.get("xmp_especie") and sit == "pendente":
                sugs = [dict(f["xmp_especie"], score=None, do_xmp=True)] + sugs  # já estava nas tags da foto
            lf = f.get("local_usado") or {}
            out.append({
                "pasta": P.pasta, "caminho": f["caminho"], "arquivo": f["arquivo"],
                "ave": a.get("id") or str(k + 1), "principal": k == 0, "n_aves": len(aves),
                "recorte": f"{area}/{a['recorte']}" if a.get("recorte") else None,
                "previa": f"{area}/{f['previa']}" if f.get("previa") else None,
                "caixa": a.get("caixa"), "manual": bool(a.get("manual")),
                "data": f.get("data"), "local": lf.get("rotulo"), "uf": lf.get("uf"),
                "grupo": f"{area}:{f['grupo']}" if f.get("grupo") is not None else None,
                "situacao": sit, "decisao": dec, "area": area,
                "g": a.get("grupo") or "aves", "aba": aba_do_grupo(a.get("grupo")),
                # Outro grupo achado com pouca certeza: "Não identificados", no topo da aba Animais
                "naoid": bool(a.get("grupo")) and a.get("grupo") != "pessoas" and sit == "pendente" and (not sugs or sugs[0].get("certeza_grupo", 1.0) < NAOID),
                "sugestoes": [_sug(x) for x in sugs[:3]],
            })
        for x in f.get("coisas") or []:  # objetos e cena (sem marcação na foto; aqui dá para revisar)
            dec = (f.get("coisas_dec") or {}).get(x["id"])
            lf = f.get("local_usado") or {}
            out.append({
                "pasta": P.pasta, "caminho": f["caminho"], "arquivo": f["arquivo"], "coisa": True,
                "ave": x["id"], "principal": False, "n_aves": len(aves),
                "recorte": None, "previa": f"{area}/{f['previa']}" if f.get("previa") else None,
                "caixa": x.get("caixa") or [0, 0, 1, 1], "manual": False,
                "data": f.get("data"), "local": lf.get("rotulo"), "uf": lf.get("uf"),
                "grupo": None, "situacao": situacao(dec), "decisao": dec,
                "g": x["grupo"], "aba": aba_do_grupo(x["grupo"]), "naoid": False,
                "sugestoes": [_sug(s) for s in (x.get("sugestoes") or [])[:3]],
            })
    return out


def resumo(itens: list[dict]) -> dict:
    """Contagens para a árvore da aba Aves."""
    cont = {"pendente": 0, "rejeitada": 0, "ignorada": 0, "confirmada": 0}
    especies = {}
    for it in itens:
        cont[it["situacao"]] += 1
        if it["situacao"] == "confirmada":
            d = it["decisao"]
            g = d.get("grupo") or it.get("g") or "aves"
            e = especies.setdefault(d.get("cientifico") or d.get("nome"),
                                    {"cientifico": d.get("cientifico"), "nome": d.get("nome"), "n": 0, "g": g})
            e["n"] += 1
    return {"contagem": cont, "especies": sorted(especies.values(), key=lambda e: (e["nome"] or "").lower())}
