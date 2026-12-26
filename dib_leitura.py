# -*- coding: utf-8 -*-
"""
dib_leitura.py - LEITURA DA CORRIDA: prevê como a corrida vai acontecer (largada, trilho, ritmo, aperto na 1ª curva),
cruzando os 6 galgos. Vale para qualquer pista e qualquer classe (só usa histórico do próprio galgo).

Entradas: lista de galgos já analisados pelo dib_core (d["todas"] = corridas recentes com remarks, bends, trap, split).
Saída por galgo (d["leit"]): estilo (trilho/meio/aberto), saida (0-1), saida_pos (1 = sai na frente), risco (0-1), risco_txt.
Saída da corrida: ritmo, ordem provável na 1ª curva, conflitos e linhas de texto.

Todas as regras abaixo são HEURÍSTICAS (pesos em CFG_L). Esta fase só LÊ e REGISTRA: não altera Overall nem AvBs.
O relatório compara a leitura com a realidade (posição real na 1ª curva e remarks da corrida) para calibrar.
"""
import re

CFG_L = {
    "n_runs": 8,                      # corridas recentes usadas
    # Backtest (434 corridas de 90 galgos, previsão da 1ª curva só com as outras corridas do galgo; correlação com a posição real):
    # posição média na 1ª curva +0,40 · ganho de posição +0,30 · tags de saída +0,28. Por isso a posição média pesa mais.
    "w_split": 0.30, "w_pos1": 0.45, "w_tags": 0.25, "k_lider": 3.0,   # pesos da nota de saída; k_lider: força do softmax da chance de liderar
    "rapido_min": 0.60,               # nota de saída >= isto = galgo "rápido"
    "pref": {"trilho": 1.0, "meio": 3.0, "aberto": 5.5},
    "cruza_dif": 2.0,                 # diferença de preferência de trilho para haver cruzamento
    "cruza_peso_min": 0.35,           # os dois precisam chegar juntos à curva
    "fecha_dif_saida": 0.10, "fecha_dif_caixa": 2,
    "risco_hist": 0.60, "risco_conf": 0.35,
    "risco_medio": 0.25, "risco_alto": 0.50,
}
INTERF = {"crd", "bmp", "blk", "fcd", "fcdck", "imp", "crmp", "struck", "baulk", "dsp", "chl", "crdrnup"}
_ORDEM_ESTILO = (("vw", 2.0), ("w", 1.0), ("rls", -1.0), ("mid", 0.0))
NOME_ESTILO = {"trilho": "por dentro", "meio": "pelo meio", "aberto": "aberto"}


def _toks(rem):
    out = []
    for t in re.split(r"[-,;/\s&]+", str(rem or "").lower()):
        t = t.strip(".()[]'\"")
        m = re.match(r"([a-z]+)(\d*)", t)
        if m:
            out.append((m.group(1), m.group(2)))
    return out


def _digitos(b):
    return [int(c) for c in str(b or "") if c.isdigit()]


def perfil_galgo(d):
    """Perfil de largada, trilho e trânsito a partir das corridas recentes do galgo (qualquer pista/distância)."""
    runs = (d.get("todas") or d.get("runs") or [])[:CFG_L["n_runs"]]
    n = len(runs)
    est, ganhos, pos1 = [], [], []
    qaw = saw = ep = led = interf = 0.0
    for r in runs:
        tk = _toks(r.get("remarks"))
        ws = {w for w, _ in tk}
        for k, v in _ORDEM_ESTILO:
            if k in ws:
                est.append(v)
                break
        qaw += 1 if "qaw" in ws else 0
        saw += (1 if "saw" in ws else 0) + (2 if "vsaw" in ws else 0)
        ep += 1 if "ep" in ws else 0
        for w, num in tk:
            if (w == "ld" and num == "1") or w in ("snled", "ald"):
                led += 1
                break
            if w == "ld" and num == "":
                led += 0.5
                break
        interf += 1 if (ws & INTERF) else 0
        dg = _digitos(r.get("bends"))
        if dg and r.get("trap"):
            pos1.append(dg[0])
            ganhos.append(float(r["trap"]) - dg[0])
    ev = (sum(est) / len(est)) if est else None
    estilo = None
    if ev is not None:
        estilo = "trilho" if ev <= -0.5 else ("aberto" if ev >= 0.5 else "meio")
    return {"n": n, "n_estilo": len(est), "estilo_v": ev, "estilo": estilo,
            "qaw": qaw, "saw": saw, "ep": ep, "led": led,
            "interf": (interf / n) if n else 0.0,
            "ganho": (sum(ganhos) / len(ganhos)) if ganhos else None,
            "pos1": (sum(pos1) / len(pos1)) if pos1 else None}


def _rank01(vals, melhor_menor):
    """{id: nota 0..1} (1 = melhor) pela posição entre os que têm valor."""
    itens = [(k, v) for k, v in vals.items() if v is not None]
    if len(itens) < 2:
        return {k: 0.5 for k, _ in itens}
    ordem = sorted(itens, key=lambda x: x[1] if melhor_menor else -x[1])
    out = {}
    for i, (k, v) in enumerate(ordem):
        # empate = mesma nota
        pos = sum(1 for _, x in ordem if (x < v if melhor_menor else x > v))
        out[k] = 1.0 - pos / (len(itens) - 1.0)
    return out


def analisar_corrida(ok, ctx=None):
    """ok = galgos com dados (já finalizados). Grava d["leit"] em cada um e devolve a leitura da corrida (dict) ou None."""
    gs = [d for d in ok if not d.get("nd") and d.get("name") != "vacant"]
    if len(gs) < 3:
        return None
    C = CFG_L
    pf = {id(d): perfil_galgo(d) for d in gs}
    # --- nota de saída (0..1) ---
    n_sp = _rank01({id(d): d.get("msplit") for d in gs}, True)
    n_ga = _rank01({id(d): pf[id(d)]["pos1"] for d in gs}, True)   # posição média na 1ª curva (menor = melhor)
    saida = {}
    for d in gs:
        p = pf[id(d)]
        comps = []
        if id(d) in n_sp: comps.append((C["w_split"], n_sp[id(d)]))
        if id(d) in n_ga: comps.append((C["w_pos1"], n_ga[id(d)]))
        if p["n"]:
            x = max(-1.0, min(1.0, (p["qaw"] + p["ep"] + p["led"] - p["saw"]) / float(p["n"])))
            comps.append((C["w_tags"], (x + 1.0) / 2.0))
        saida[id(d)] = (sum(w * v for w, v in comps) / sum(w for w, _ in comps)) if comps else 0.5
    import math
    ex = {id(d): math.exp(C["k_lider"] * saida[id(d)]) for d in gs}
    tot_ex = sum(ex.values())
    ordem = sorted(gs, key=lambda d: (-saida[id(d)], d["trap"]))
    for i, d in enumerate(ordem, 1):
        d["_saida_pos"] = i
    # --- trilho preferido ---
    pref = {id(d): (C["pref"][pf[id(d)]["estilo"]] if pf[id(d)]["estilo"] else None) for d in gs}
    # --- conflitos na 1ª curva ---
    conf, risco_c = [], {id(d): 0.0 for d in gs}
    vant = {id(d): 0.0 for d in gs}
    for i in gs:
        for j in gs:
            if i is j or i["trap"] >= j["trap"] or pref[id(i)] is None or pref[id(j)] is None:
                continue
            si, sj = saida[id(i)], saida[id(j)]
            # A) cruzamento: o de dentro quer ir para fora e o de fora quer ir para dentro, chegando juntos
            peso = min(si, sj)
            if pref[id(i)] - pref[id(j)] >= C["cruza_dif"] and peso >= C["cruza_peso_min"]:
                conf.append(("cruza", i, j, peso))
                risco_c[id(i)] += peso; risco_c[id(j)] += peso
            # B) fechada: o de fora, rápido e de trilho, corta na frente do de dentro (mais lento)
            elif (pref[id(j)] <= C["pref"]["meio"] - 1.0 and pref[id(i)] <= C["pref"]["meio"] + 0.5
                  and j["trap"] - i["trap"] >= C["fecha_dif_caixa"] and sj - si >= C["fecha_dif_saida"]):
                conf.append(("fecha", i, j, sj))
                risco_c[id(i)] += sj
                vant[id(j)] += 0.5
    for d in gs:
        p = pf[id(d)]
        r = min(1.0, C["risco_hist"] * p["interf"] + C["risco_conf"] * min(1.0, risco_c[id(d)]))
        txt = "alto" if r >= C["risco_alto"] else ("médio" if r >= C["risco_medio"] else "baixo")
        d["leit"] = {"estilo": p["estilo"], "estilo_v": p["estilo_v"], "n_estilo": p["n_estilo"], "saida": round(saida[id(d)], 3),
                     "saida_pos": d["_saida_pos"], "risco": round(r, 3), "risco_txt": txt, "interf_hist": round(p["interf"], 3),
                     "p_lider": round(100.0 * ex[id(d)] / tot_ex, 1), "risco_hoje": round(min(1.0, risco_c[id(d)]), 3), "ganho": p["ganho"], "pos1": p["pos1"], "led": p["led"], "vantagem": round(vant[id(d)], 2)}
    rapidos = [d for d in ordem if saida[id(d)] >= C["rapido_min"]]
    ritmo = "forte" if len(rapidos) >= 3 else ("médio" if len(rapidos) == 2 else "lento")
    # --- texto ---
    nm = lambda d: f"{d['trap']} {d['name']}"
    L = []
    L.append("Largada provável (1ª curva): " + " → ".join(str(d["trap"]) for d in ordem))
    if len(ordem) >= 2 and saida[id(ordem[0])] - saida[id(ordem[1])] < 0.08:
        L.append(f"Disputa pela liderança entre {nm(ordem[0])} ({ordem[0]['leit']['p_lider']:.0f}%) e {nm(ordem[1])} ({ordem[1]['leit']['p_lider']:.0f}%).")
    else:
        L.append(f"Líder provável: {nm(ordem[0])} ({ordem[0]['leit']['p_lider']:.0f}% de chance de liderar a 1ª curva).")
    L.append(f"Ritmo: {ritmo}" + (f" ({len(rapidos)} galgos de saída rápida: " + ", ".join(str(d['trap']) for d in rapidos) + ")" if rapidos else " (nenhum galgo de saída claramente rápida)"))
    grupos = {}
    for d in sorted(gs, key=lambda x: x["trap"]):
        grupos.setdefault(d["leit"]["estilo"] or "sem marca", []).append(str(d["trap"]))
    partes = [f"{NOME_ESTILO.get(k, k)} {', '.join(v)}" for k, v in grupos.items()]
    L.append("Trilho preferido: " + " · ".join(partes))
    for tipo, i, j, peso in conf:
        if tipo == "cruza":
            L.append(f"⚠️ Cruzamento na 1ª curva: {nm(i)} (corre {NOME_ESTILO[pf[id(i)]['estilo']]}) e {nm(j)} (corre {NOME_ESTILO[pf[id(j)]['estilo']]}) tendem a se cruzar.")
        else:
            L.append(f"⚠️ {nm(j)} sai rápido e corre por dentro: tende a cortar na frente de {nm(i)}.")
    altos = [d for d in gs if d["leit"]["risco_txt"] == "alto"]
    if altos:
        L.append("Risco de trânsito alto: " + ", ".join(nm(d) for d in sorted(altos, key=lambda x: x["trap"])))
    return {"ritmo": ritmo, "ordem": [d["trap"] for d in ordem], "rapidos": [d["trap"] for d in rapidos],
            "conflitos": [(t, i["trap"], j["trap"], round(p, 2)) for t, i, j, p in conf], "texto": L}


def par(V, D):
    """Pares V x D: (V sai à frente de D?, há conflito entre eles?, risco V, risco D). None se faltar leitura."""
    a, b = V.get("leit"), D.get("leit")
    if not a or not b:
        return None
    return {"frente": int(a["saida_pos"] < b["saida_pos"]), "saida_V": a["saida"], "saida_D": b["saida"],
            "risco_V": a["risco"], "risco_D": b["risco"], "estilo_V": a["estilo"] or "", "estilo_D": b["estilo"] or ""}
