"""
Bem-te-vi: teste de acerto da identificação.

Gabarito = as espécies que o usuário já confirmou (e as fotos que ele marcou "sem ave") nas pastas
do catálogo. Compara com a 1ª sugestão do programa e guarda o resultado com data em
testes/resultados/, comparando com o anterior (o que melhorou, o que piorou).

Uso:
  python testes\\teste_acerto.py            usa as sugestões que já estão no catálogo (rápido)
  python testes\\teste_acerto.py --refazer  identifica de novo só as fotos do gabarito, numa pasta
                                           temporária (o catálogo não é tocado); leva alguns minutos.
                                           É o que mostra o efeito de uma mudança no identificar.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
sys.path.insert(0, str(RAIZ))

import catalogo  # noqa: E402
from taxonomia import Taxonomia  # noqa: E402

TAX = Taxonomia()


def ler(p: Path, padrao):
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, json.JSONDecodeError):
        return padrao


def nome(cient: str) -> str:
    return TAX.nome_pt(cient) or cient


def gabarito() -> list[dict]:
    """Pastas do catálogo com decisões: [{pasta, area, local, itens: [{arquivo, ave, certo}]}]."""
    out = []
    for area in sorted((catalogo.PASTA_CATALOGO / "pastas").iterdir()):
        res = ler(area / "resultados.json", None)
        dec = ler(area / "confirmacoes.json", {})
        if not res or not dec or not os.path.isdir(res.get("pasta", "")):
            continue
        extras = ler(area / "aves_extras.json", {})
        nomes = {f["caminho"]: f["arquivo"] for f in res["fotos"]}
        itens = []
        for c, d in dec.items():
            if c not in nomes or not os.path.exists(c):  # foto deletada
                continue
            if d.get("status") == "confirmada":
                itens.append({"arquivo": nomes[c], "ave": 1, "certo": d["cientifico"]})
            elif d.get("status") == "sem_ave":
                itens.append({"arquivo": nomes[c], "ave": 1, "certo": "SEM_AVE"})
        for c, ex in extras.items():
            for k, d in ex.items():
                if c in nomes and os.path.exists(c) and k.isdigit() and d.get("status") == "confirmada":
                    itens.append({"arquivo": nomes[c], "ave": int(k), "certo": d["cientifico"]})
        if itens:
            # Local como o programa usa hoje: o escolhido pelo usuário ("alterar") ou o da identificação,
            # menos o que tinha vindo do nome dos arquivos (não é mais usado). O GPS das fotos o identificar lê sozinho.
            loc = ler(area / "local_manual.json", None) or res.get("local") or {}
            local = None if loc.get("fonte") == "nome do arquivo" else loc.get("rotulo")
            out.append({"pasta": res["pasta"], "area": area.name, "local": local, "resultados": res, "itens": itens})
    return out


def refazer(g: dict, tmp: Path) -> dict:
    """Identifica de novo só as fotos do gabarito desta pasta (saída numa pasta temporária)."""
    lista = tmp / f"{g['area']}.txt"
    lista.write_text("\n".join(sorted({i["arquivo"] for i in g["itens"]})), encoding="utf-8")
    saida = tmp / g["area"]
    # A memória das confirmações não pode usar a própria pasta (senão a foto "lembra" dela mesma)
    cmd = [sys.executable, "-u", "-W", "ignore", str(RAIZ / "identificar.py"), g["pasta"], "--sem-perguntas",
           "--lista", str(lista), "--saida", str(saida), "--memoria-exclui-pasta"]
    if "--sem-memoria" in sys.argv:
        cmd.append("--sem-memoria")
    if g["local"]:
        cmd += ["--local", g["local"]]
    t = time.time()
    r = subprocess.run(cmd, cwd=RAIZ, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       stdin=subprocess.DEVNULL, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    print(f"  {g['area']}: {len(g['itens'])} itens, {time.time() - t:.0f} s" + ("" if r.returncode == 0 else "  ERRO"))
    if r.returncode != 0:
        print(r.stdout[-1500:], r.stderr[-1500:])
        return {"fotos": [], "sequencias": {}}
    return ler(saida / "resultados.json", {"fotos": [], "sequencias": {}})


def avaliar(g: dict, res: dict) -> list[dict]:
    por_nome = {f["arquivo"]: f for f in res.get("fotos", [])}
    seqs = res.get("sequencias", {})
    out = []
    for it in g["itens"]:
        f = por_nome.get(it["arquivo"])
        r = {"chave": f"{g['area']}|{it['arquivo']}|{it['ave']}", "pasta": g["area"], "arquivo": it["arquivo"],
             "ave": it["ave"], "certo": it["certo"]}
        if not f or f.get("erro"):
            r.update(achou=False, top1=None, top3=[], acerto1=False, acerto3=False)
            out.append(r)
            continue
        aves = f.get("aves") or [{"sugestoes": f.get("sugestoes") or [], "conf": f.get("conf_deteccao")}]
        if it["certo"] == "SEM_AVE":
            sem = f.get("conf_deteccao") is None
            r.update(achou=True, top1="SEM_AVE" if sem else (f.get("sugestoes") or [{}])[0].get("cientifico"),
                     top3=[], acerto1=sem, acerto3=sem)
            out.append(r)
            continue
        if it["ave"] > len(aves):
            r.update(achou=False, top1=None, top3=[], acerto1=False, acerto3=False)
            out.append(r)
            continue
        sug = aves[it["ave"] - 1].get("sugestoes") or []
        top3 = [s["cientifico"] for s in sug[:3]]
        r.update(achou=True, top1=top3[0] if top3 else None, top3=top3, score1=round(sug[0]["score"], 3) if sug else None,
                 acerto1=bool(top3) and top3[0] == it["certo"], acerto3=it["certo"] in top3,
                 sem_deteccao=f.get("conf_deteccao") is None)
        if it["ave"] == 1:  # a tela usa a sugestão da sequência, quando a foto está numa
            s = seqs.get(str(f.get("grupo")))
            if s and len(s.get("fotos", [])) > 1 and s.get("sugestoes"):
                r["top1_seq"] = s["sugestoes"][0]["cientifico"]
                r["acerto1_seq"] = r["top1_seq"] == it["certo"]
        out.append(r)
    return out


def resumo(itens: list[dict]) -> dict:
    esp = [i for i in itens if i["certo"] != "SEM_AVE"]
    sem = [i for i in itens if i["certo"] == "SEM_AVE"]
    pct = lambda a, b: round(100 * a / b, 1) if b else None
    seq = [i for i in esp if "acerto1_seq" in i]
    tela = [i.get("acerto1_seq", i["acerto1"]) for i in esp]  # o que a tela mostra como 1ª opção
    return {"especies": len(esp), "acerto_1a": pct(sum(i["acerto1"] for i in esp), len(esp)),
            "acerto_top3": pct(sum(i["acerto3"] for i in esp), len(esp)),
            "acerto_1a_na_tela": pct(sum(tela), len(esp)),
            "em_sequencia": len(seq), "sem_ave": len(sem), "sem_ave_detectado": pct(sum(i["acerto1"] for i in sem), len(sem))}


def main():
    modo = "refeito" if "--refazer" in sys.argv else "atual"
    print(f"Bem-te-vi: teste de acerto ({'identificando de novo' if modo == 'refeito' else 'sugestões do catálogo'})")
    gs = gabarito()
    itens = []
    with tempfile.TemporaryDirectory(prefix="bemtevi_acerto_") as tmp:
        for g in gs:
            res = refazer(g, Path(tmp)) if modo == "refeito" else g["resultados"]
            itens += avaliar(g, res)
    geral = resumo(itens)
    por_pasta = {g["area"]: resumo([i for i in itens if i["pasta"] == g["area"]]) for g in gs}

    print(f"\nGabarito: {geral['especies']} aves confirmadas + {geral['sem_ave']} fotos sem ave, em {len(gs)} pastas.")
    print(f"  1ª sugestão certa:            {geral['acerto_1a']}%")
    print(f"  certa entre as 3 sugestões:   {geral['acerto_top3']}%")
    print(f"  1ª opção na tela certa:       {geral['acerto_1a_na_tela']}%  (usa a sugestão da sequência quando há)")
    print(f"  'sem ave' detectado sozinho:  {geral['sem_ave_detectado']}%")
    for a, r in por_pasta.items():
        print(f"    {a[:44]:44} {r['especies']:4} aves · 1ª {r['acerto_1a']}% · top3 {r['acerto_top3']}%")
    erros = [i for i in itens if i["certo"] != "SEM_AVE" and not i["acerto1"]]
    print(f"\nErros da 1ª sugestão ({len(erros)}):")
    for i in erros:
        dentro = " (estava entre as 3)" if i["acerto3"] else ""
        print(f"  {i['arquivo'][:36]:36} ave {i['ave']}: certo {nome(i['certo'])} · sugeriu "
              f"{nome(i['top1']) if i['top1'] else '—'}{dentro}")

    pasta = AQUI / "resultados"
    pasta.mkdir(exist_ok=True)
    anteriores = sorted(pasta.glob(f"*_acerto_{modo}.json"))
    if anteriores:
        ant = json.loads(anteriores[-1].read_text(encoding="utf-8"))
        a_it = {i["chave"]: i for i in ant["itens"]}
        melhorou = [i for i in itens if i["chave"] in a_it and i["acerto1"] and not a_it[i["chave"]]["acerto1"]]
        piorou = [i for i in itens if i["chave"] in a_it and not i["acerto1"] and a_it[i["chave"]]["acerto1"]]
        print(f"\nComparando com {anteriores[-1].name}: 1ª sugestão {ant['geral']['acerto_1a']}% → {geral['acerto_1a']}% · "
              f"melhorou em {len(melhorou)} · piorou em {len(piorou)}")
        for i in piorou:
            print(f"  PIOROU: {i['arquivo']} ave {i['ave']}: certo {nome(i['certo'])}, agora sugere {nome(i['top1'] or '—')}")
    arq = pasta / f"{datetime.now():%Y-%m-%d_%H%M%S}_acerto_{modo}.json"
    arq.write_text(json.dumps({"quando": datetime.now().isoformat(timespec="seconds"), "modo": modo, "geral": geral,
                               "por_pasta": por_pasta, "itens": itens}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nResultado guardado em {arq}")


if __name__ == "__main__":
    main()
