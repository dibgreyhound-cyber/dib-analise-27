# -*- coding: utf-8 -*-
"""Relatório do dia: junta previsão (Overall, chance, AvBs) e resultado real e gera um texto em Markdown para enviar ao Claude.
Sem Streamlit: recebe 'entradas' (uma por corrida) e devolve o texto. Cada entrada:
  {"id","hora","pista","num","grade","dist","rank":[{trap,name,overall,pos,p_vit,perfil,pts:{crit:pontos}}],
   "avbs":[{vt,vn,dt,dn,n,tipo,chance}], "real":[{pos,trap,nome,sp,tempo,margem,coment}] | []}"""
import math
from collections import defaultdict


def _pct(a, b):
    return f"{100.0 * a / b:.0f}%" if b else "-"


def _res_avb(a, pos):
    """1 = acertou, 0 = errou, None = indefinido (nenhum dos dois no top 3 / mesma posição)."""
    pv, pd_ = pos.get(a["vt"]), pos.get(a["dt"])
    if pv is None and pd_ is None:
        return None
    return 1 if (pv is not None and (pd_ is None or pv < pd_)) else 0


def _spearman(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    def rk(v):
        o = sorted(range(n), key=lambda i: v[i]); r = [0.0] * n; i = 0
        while i < n:
            j = i
            while j + 1 < n and v[o[j + 1]] == v[o[i]]:
                j += 1
            for k in range(i, j + 1):
                r[o[k]] = (i + j) / 2.0
            i = j + 1
        return r
    a, b = rk(xs), rk(ys)
    ma, mb = sum(a) / n, sum(b) / n
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
    return None if den == 0 else num / den


def _sp_dec(sp):
    """Starting price (5/1, 11/4, Evs, 6/4F...) -> odds decimais; None se não der para ler."""
    import re
    t = str(sp or "").strip().lower().replace(" ", "")
    if not t:
        return None
    if t.startswith("ev"):
        return 2.0
    t = re.sub(r"[a-z]+$", "", t)
    m = re.fullmatch(r"(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)", t)
    if m and float(m.group(2)) > 0:
        return float(m.group(1)) / float(m.group(2)) + 1.0
    return float(t) if re.fullmatch(r"\d+(?:\.\d+)?", t) else None


def _secao_mercado(ok):
    """Modelo x mercado (SP): só corridas com resultado completo e SP de todos os galgos. Devolve linhas de texto."""
    L = []
    corr = []
    for e in ok:
        real = [r for r in e["real"] if r.get("trap")]
        od = {r["trap"]: _sp_dec(r.get("sp")) for r in real}
        if len(real) < 5 or any(v is None or v <= 1.0 for v in od.values()):
            continue
        venc = next((r for r in real if r["pos"] == 1), None)
        if not venc or not e.get("rank"):
            continue
        corr.append((e, od, venc["trap"]))
    L.append("## 1b. Modelo × mercado (SP, odds de partida)")
    if len(corr) < 5:
        L.append(f"Ainda poucas corridas com SP de todos os galgos ({len(corr)}); o SP passa a ser gravado em cada corrida nova.")
        L.append("")
        return L
    n = len(corr)
    fav_w = mod_w = conc = conc_w = disc = disc_mod_w = disc_fav_w = 0
    roi_m = roi_f = roi_d = 0.0
    ll_m, ll_k, br_m, br_k = [], [], [], []
    for e, od, vt in corr:
        soma = sum(1.0 / v for v in od.values())
        pm = {t: (1.0 / v) / soma for t, v in od.items()}
        fav = min(od, key=lambda t: od[t])
        top = min(e["rank"], key=lambda d: d["pos"])["trap"]
        fav_w += int(fav == vt); mod_w += int(top == vt)
        roi_f += (od[fav] - 1.0) if fav == vt else -1.0
        if top in od:
            roi_m += (od[top] - 1.0) if top == vt else -1.0
        if top == fav:
            conc += 1; conc_w += int(top == vt)
        else:
            disc += 1; disc_mod_w += int(top == vt); disc_fav_w += int(fav == vt)
            if top in od:
                roi_d += (od[top] - 1.0) if top == vt else -1.0
        dv = next((d for d in e["rank"] if d["trap"] == vt), None)
        if dv is not None:
            pw = max((dv.get("p_vit") or 0) / 100.0, 1e-3)
            ll_m.append(-math.log(pw)); ll_k.append(-math.log(max(pm.get(vt, 1e-3), 1e-3)))
    L.append(f"Corridas com SP completo: {n}")
    L.append(f"- Favorito do mercado venceu: **{fav_w}/{n} ({_pct(fav_w, n)})** · nosso 1º venceu: **{mod_w}/{n} ({_pct(mod_w, n)})**")
    L.append(f"- Concordamos com o favorito em {conc} corridas: venceu {conc_w} ({_pct(conc_w, conc)})")
    L.append(f"- Discordamos em {disc}: nosso 1º venceu {disc_mod_w} ({_pct(disc_mod_w, disc)}) · o favorito venceu {disc_fav_w} ({_pct(disc_fav_w, disc)})")
    L.append(f"- Lucro por 1 unidade apostada em cada corrida, ao SP: nosso 1º **{roi_m:+.1f}** ({100 * roi_m / n:+.0f}%) · favorito **{roi_f:+.1f}** ({100 * roi_f / n:+.0f}%)" + (f" · só nas discordâncias **{roi_d:+.1f}**" if disc else ""))
    if ll_m:
        L.append(f"- Log-loss no vencedor (menor = melhor): modelo {sum(ll_m) / len(ll_m):.3f} · mercado {sum(ll_k) / len(ll_k):.3f}")
    L.append("- (Amostra pequena engana: só dá para concluir com algumas centenas de corridas.)")
    L.append("")
    return L


def _secao_leitura(ok):
    """Leitura da corrida (largada, trilho, trânsito) × o que realmente aconteceu (bends e remarks da própria corrida)."""
    import re
    INT = {"crd", "bmp", "blk", "fcd", "fcdck", "imp", "crmp", "struck", "baulk", "dsp", "chl", "crdrnup"}
    L = ["## 6c. Leitura da corrida × realidade (largada, trilho, trânsito)"]
    corr, lider_ok, lider_top2, n_l = [], 0, 0, 0
    est_ok = est_n = 0
    cal_l = []
    risco = defaultdict(lambda: [0, 0])
    ritmo = defaultdict(lambda: [0, 0])
    for e in ok:
        lt = e.get("leitura")
        if not lt:
            continue
        real = {r["trap"]: r for r in e["real"] if r.get("trap")}
        b1 = {}
        for t, r in real.items():
            dg = [int(c) for c in str(r.get("bends") or "") if c.isdigit()]
            if dg:
                b1[t] = dg[0]
        if len(b1) >= 4:
            n_l += 1
            prev = lt["ordem"][0]
            real_lider = [t for t, v in b1.items() if v == 1]
            lider_ok += 1 if prev in real_lider else 0
            lider_top2 += 1 if (b1.get(prev) or 9) <= 2 else 0
            ts = [d["trap"] for d in e["rank"] if d["trap"] in b1 and d.get("leit")]
            if len(ts) >= 4:
                sp = _spearman([next(d["leit"]["saida_pos"] for d in e["rank"] if d["trap"] == t) for t in ts], [b1[t] for t in ts])
                if sp is not None:
                    corr.append(sp)
            for d in e["rank"]:
                if d.get("leit") and d["trap"] in b1 and d["leit"].get("p_lider") is not None:
                    cal_l.append((d["leit"]["p_lider"], 1 if b1[d["trap"]] == 1 else 0))
        for d in e["rank"]:
            l = d.get("leit")
            r = real.get(d["trap"])
            if not l or not r:
                continue
            ws = {w for w, _ in [(m.group(1), m.group(2)) for m in re.finditer(r"([a-z]+)(\d*)", str(r.get("coment") or "").lower())]}
            tag = next((k for k, v in (("vw", "aberto"), ("w", "aberto"), ("rls", "trilho"), ("mid", "meio")) if k in ws), None)
            tag = {"vw": "aberto", "w": "aberto", "rls": "trilho", "mid": "meio"}.get(tag) if tag else None
            if tag and l.get("estilo"):
                est_n += 1; est_ok += 1 if tag == l["estilo"] else 0
            risco[l["risco_txt"]][1] += 1
            risco[l["risco_txt"]][0] += 1 if (ws & INT) else 0
        ritmo[lt["ritmo"]][1] += 1
        ritmo[lt["ritmo"]][0] += sum(1 for t, r in real.items() if "qaw" in str(r.get("coment") or "").lower() or "ep" in str(r.get("coment") or "").lower().split(","))
    if not (n_l or est_n or risco or cal_l):
        L.append("Sem dados suficientes (precisa de corridas com resultado lido do Form, que traz as posições nas curvas e os remarks).")
        L.append("")
        return L
    if n_l:
        L.append(f"- Líder previsto da 1ª curva: estava em 1º na 1ª curva em {lider_ok} de {n_l} corridas ({_pct(lider_ok, n_l)}); em 1º ou 2º em {lider_top2} ({_pct(lider_top2, n_l)}). (Acaso para 6 galgos = 17%.)")
    if corr:
        L.append(f"- Correlação média entre a ordem de largada prevista e a posição real na 1ª curva: {sum(corr) / len(corr):+.2f} ({len(corr)} corridas; 0 = sem relação, 1 = perfeita).")
    if cal_l:
        L.append("- Chance prevista de LIDERAR a 1ª curva × realidade (galgo em 1º na 1ª curva):")
        for lo, hi in ((0, 10), (10, 20), (20, 35), (35, 101)):
            g_ = [x for x in cal_l if lo <= x[0] < hi]
            if g_:
                L.append(f"  - previsto {lo}–{min(hi, 100)}%: lideraram {sum(x[1] for x in g_)} de {len(g_)} ({_pct(sum(x[1] for x in g_), len(g_))})")
        brier = sum((x[0] / 100.0 - x[1]) ** 2 for x in cal_l) / len(cal_l)
        base = sum((1.0 / 6 - x[1]) ** 2 for x in cal_l) / len(cal_l)
        L.append(f"  - Brier {brier:.3f} (referência de sorteio puro, 1/6 para todos: {base:.3f}; menor é melhor)")
    if est_n:
        L.append(f"- Trilho previsto × trilho que o galgo correu (remark Rls/Mid/W da própria corrida): {est_ok} de {est_n} ({_pct(est_ok, est_n)}).")
    if risco:
        L.append("- Risco de trânsito previsto × trânsito real (galgos com Crd/Bmp/Blk/Fcd/Imp etc. no comentário da corrida):")
        for k in ("baixo", "médio", "alto"):
            if k in risco:
                a, b = risco[k]
                L.append(f"  - {k}: {a} de {b} ({_pct(a, b)})")
    L.append("")
    return L


def gerar(entradas, data_str, versao=""):
    L = []
    ok = [e for e in entradas if e.get("real")]
    sem = [e for e in entradas if not e.get("real")]
    L.append(f"# Relatório do dia {data_str} — modelo {versao}")
    L.append(f"Corridas analisadas: {len(entradas)} · com resultado: {len(ok)} · sem resultado: {len(sem)}")
    L.append("(O site só entrega o top 3 de cada corrida; posições 4–6 são desconhecidas. Análise feita só com corridas anteriores ao dia.)")
    L.append("")
    if not ok:
        L.append("Nenhuma corrida com resultado.")
        return "\n".join(L)

    # ---------- vencedor / top 3
    hit1 = hit3 = ov3 = 0
    pw_list, pos_venc, ll, br = [], defaultdict(int), [], []
    for e in ok:
        rk = e["rank"]
        real = {r["trap"]: r["pos"] for r in e["real"] if r.get("trap")}
        venc = next((r for r in e["real"] if r["pos"] == 1), None)
        if not venc or not rk:
            continue
        prev = sorted(rk, key=lambda d: d["pos"])
        pt3 = {d["trap"] for d in prev[:3]}
        rt3 = {t for t, p in real.items() if p <= 3}
        hit1 += int(prev[0]["trap"] == venc["trap"])
        ov3 += len(pt3 & rt3)
        hit3 += int(venc["trap"] in pt3)
        dv = next((d for d in rk if d["trap"] == venc["trap"]), None)
        if dv:
            pos_venc[dv["pos"]] += 1
            pw = (dv.get("p_vit") or 0) / 100.0
            pw_list.append(pw)
            ll.append(-math.log(max(pw, 1e-3)))
        for d in rk:
            y = 1.0 if d["trap"] == venc["trap"] else 0.0
            br.append(((d.get("p_vit") or 0) / 100.0 - y) ** 2)
    n = len(ok)
    L.append("## 1. Vencedor e top 3")
    L.append(f"- Nosso 1º colocado venceu: **{hit1}/{n} ({_pct(hit1, n)})**")
    L.append(f"- Vencedor real estava no nosso top 3: **{hit3}/{n} ({_pct(hit3, n)})**")
    L.append(f"- Média de galgos do nosso top 3 que ficaram no top 3 real: **{ov3 / n:.2f} de 3**")
    if pw_list:
        L.append(f"- Chance média que demos ao vencedor real: {100 * sum(pw_list) / len(pw_list):.1f}% (ao acaso seria ~{100 / 6:.0f}%) · log-loss {sum(ll) / len(ll):.3f} · Brier {sum(br) / len(br) * 6:.3f} (por corrida)")
    L.append("- Posição prevista do vencedor real: " + " · ".join(f"{k}º: {v}" for k, v in sorted(pos_venc.items())))
    L.append("")

    L.extend(_secao_mercado(ok))

    # ---------- calibração
    faixas = [(0, 10), (10, 15), (15, 20), (20, 30), (30, 101)]
    L.append("## 2. Calibração da chance de vitória (todos os galgos)")
    L.append("| Faixa de chance | Galgos | Chance média prevista | Venceram | Taxa real |")
    L.append("|---|---|---|---|---|")
    for a, b in faixas:
        xs = []
        for e in ok:
            venc = next((r for r in e["real"] if r["pos"] == 1), None)
            if not venc:
                continue
            for d in e["rank"]:
                p = d.get("p_vit")
                if p is not None and a <= p < b:
                    xs.append((p, d["trap"] == venc["trap"]))
        if xs:
            L.append(f"| {a}–{min(b, 100)}% | {len(xs)} | {sum(x[0] for x in xs) / len(xs):.1f}% | {sum(x[1] for x in xs)} | {_pct(sum(x[1] for x in xs), len(xs))} |")
    L.append("")

    # ---------- critérios
    L.append("## 3. Critérios: pontos do vencedor real × média do campo (quanto maior a diferença, mais o critério ajudou)")
    por, camp = defaultdict(list), defaultdict(list)
    por3, fora3 = defaultdict(list), defaultdict(list)
    for e in ok:
        venc = next((r for r in e["real"] if r["pos"] == 1), None)
        t3 = {r["trap"] for r in e["real"] if r["pos"] <= 3 and r.get("trap")}
        if not venc:
            continue
        for d in e["rank"]:
            for k, v in (d.get("pts") or {}).items():
                if v in (None, ""):
                    continue
                camp[k].append(float(v))
                if d["trap"] == venc["trap"]:
                    por[k].append(float(v))
                (por3 if d["trap"] in t3 else fora3)[k].append(float(v))
    L.append("| Critério | Vencedor | Campo | Diferença | Top 3 real | Fora do top 3 (previstos) |")
    L.append("|---|---|---|---|---|---|")
    av = lambda xs: sum(xs) / len(xs) if xs else None
    linhas = []
    for k in camp:
        a, c = av(por[k]), av(camp[k])
        t3_, f3_ = av(por3[k]), av(fora3[k])
        if a is None or c is None:
            continue
        linhas.append((a - c, f"| {k} | {a:.2f} | {c:.2f} | {a - c:+.2f} | {t3_:.2f} | {f3_:.2f} |" if t3_ is not None and f3_ is not None else f"| {k} | {a:.2f} | {c:.2f} | {a - c:+.2f} | - | - |"))
    for _, s in sorted(linhas, key=lambda x: -x[0]):
        L.append(s)
    L.append("(Diferença perto de 0 ou negativa = critério não separou o vencedor do campo hoje; precisa de muitas corridas para concluir algo.)")
    L.append("")

    # ---------- perfil
    L.append("## 4. Perfil do nosso 1º colocado")
    pf = defaultdict(lambda: [0, 0, 0])
    for e in ok:
        venc = next((r for r in e["real"] if r["pos"] == 1), None)
        t3 = {r["trap"] for r in e["real"] if r["pos"] <= 3 and r.get("trap")}
        if not venc or not e["rank"]:
            continue
        top = sorted(e["rank"], key=lambda d: d["pos"])[0]
        x = pf[top.get("perfil") or "?"]
        x[0] += 1
        x[1] += int(top["trap"] == venc["trap"])
        x[2] += int(top["trap"] in t3)
    L.append("| Perfil | Corridas | Venceu | Top 3 |")
    L.append("|---|---|---|---|")
    for k, (a, b, c) in pf.items():
        L.append(f"| {k} | {a} | {b} ({_pct(b, a)}) | {c} ({_pct(c, a)}) |")
    L.append("")

    # ---------- AvBs
    L.append("## 5. AvBs")
    tot = defaultdict(lambda: [0, 0, 0])
    por_n = defaultdict(lambda: [0, 0, 0])
    det = []
    for e in ok:
        pos = {r["trap"]: r["pos"] for r in e["real"] if r.get("trap")}
        for a in e["avbs"]:
            r = _res_avb(a, pos)
            chaves = [(a["tipo"], tot), ("Todos", tot), (f"{a['n']}", por_n)]
            if a["tipo"] in ("Principal", "Alternativo", "⭐ Forte", "Padrão") and (a.get("p_tempo") or 0) >= 60:
                chaves.append(("Pontos + Tempo concordam", tot))
            for key, dic in chaves:
                x = dic[key]
                if r is None: x[2] += 1
                else: x[0 if r else 1] += 1
            det.append((e, a, r, pos))
    L.append("| Tipo | Acertos | Erros | Indefinidos | Acerto |")
    L.append("|---|---|---|---|---|")
    for k in ("⭐ Forte", "Padrão", "Pontos + Tempo concordam", "Todos"):
        a, b, c = tot[k]
        L.append(f"| {k} | {a} | {b} | {c} | {_pct(a, a + b)} |")
    L.append("")
    L.append("Por nº de critérios cumpridos:")
    L.append("| Critérios | Acertos | Erros | Indefinidos |")
    L.append("|---|---|---|---|")
    for k in sorted(por_n, reverse=True):
        a, b, c = por_n[k]
        L.append(f"| {k} | {a} | {b} | {c} |")
    L.append("(Indefinido = os dois galgos ficaram fora do top 3, o site não informa quem ficou à frente.)")
    L.append("")
    if det:
        L.append("| Corrida | Tipo | Vencedor (V) | Desafiante (D) | Chance | Crit. | V real | D real | Resultado |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for e, a, r, pos in det:
            pv, pd_ = pos.get(a["vt"]), pos.get(a["dt"])
            L.append(f"| {e['hora']} {e['pista']} | {a['tipo']} | {a['vt']} {a['vn']} | {a['dt']} {a['dn']} | {a['chance']:.0f}% | {a['n']} | "
                     f"{str(pv) + 'º' if pv else 'fora top3'} | {str(pd_) + 'º' if pd_ else 'fora top3'} | "
                     f"{'✅ acertou' if r == 1 else '❌ errou' if r == 0 else '—'} |")
        L.append("")
    sem_avb = sum(1 for e in ok if not e["avbs"])
    L.append(f"Corridas com resultado e sem nenhum AvB aprovado: {sem_avb}/{n}")
    L.append("")

    # ---------- por pista / distância
    for tit, chave in (("pista", lambda e: e["pista"]), ("distância", lambda e: str(e.get("dist", "")))):
        g = defaultdict(lambda: [0, 0, 0])
        for e in ok:
            venc = next((r for r in e["real"] if r["pos"] == 1), None)
            if not venc or not e["rank"]:
                continue
            top = sorted(e["rank"], key=lambda d: d["pos"])[0]
            x = g[chave(e)]
            x[0] += 1
            x[1] += int(top["trap"] == venc["trap"])
            x[2] += int(venc["trap"] in {d["trap"] for d in sorted(e["rank"], key=lambda d: d["pos"])[:3]})
        L.append(f"## 6{'a' if tit == 'pista' else 'b'}. Por {tit}")
        L.append(f"| {tit.capitalize()} | Corridas | 1º previsto venceu | Vencedor no top 3 previsto |")
        L.append("|---|---|---|---|")
        for k, (a, b, c) in sorted(g.items()):
            L.append(f"| {k} | {a} | {b} ({_pct(b, a)}) | {c} ({_pct(c, a)}) |")
        L.append("")

    # ---------- corrida a corrida
    L += _secao_leitura(ok)
    L.append("## 7. Corrida a corrida")
    L.append("| Corrida | Classe/Dist | Previsto (trap nome pts chance) | Real (trap nome SP) | 1º ok | Vencedor no top 3 |")
    L.append("|---|---|---|---|---|---|")
    for e in ok:
        prev = sorted(e["rank"], key=lambda d: d["pos"])[:3]
        pt = " > ".join(f"{d['trap']} {d['name']} {d['overall']:.0f}p {d.get('p_vit') or 0:.0f}%" for d in prev)
        rt = " > ".join(f"{r['trap']} {r['nome']} {r.get('sp') or '-'}" for r in e["real"][:3])
        venc = next((r for r in e["real"] if r["pos"] == 1), None)
        h1 = bool(venc and prev and prev[0]["trap"] == venc["trap"])
        h3 = bool(venc and venc["trap"] in {d["trap"] for d in prev})
        L.append(f"| {e['hora']} {e['pista']} R{e.get('num', '')} | {e.get('grade', '')} {e.get('dist', '')}m | {pt} | {rt} | {'✅' if h1 else '❌'} | {'✅' if h3 else '❌'} |")
    L.append("")

    # ---------- erros do 1º previsto
    L.append("## 8. Quando o nosso 1º previsto não ficou no top 3 (comentário do site sobre o vencedor)")
    achou = False
    for e in ok:
        prev = sorted(e["rank"], key=lambda d: d["pos"])
        if not prev:
            continue
        t3 = {r["trap"] for r in e["real"] if r.get("trap") and r["pos"] <= 3}
        if prev[0]["trap"] not in t3:
            achou = True
            venc = next((r for r in e["real"] if r["pos"] == 1), {})
            L.append(f"- {e['hora']} {e['pista']}: previsto {prev[0]['trap']} {prev[0]['name']} ({prev[0]['overall']:.0f}p, perfil {prev[0].get('perfil')}) · venceu {venc.get('trap')} {venc.get('nome')} · \"{(venc.get('coment') or '')[:140]}\"")
    if not achou:
        L.append("- Nenhum caso.")
    L.append("")
    if sem:
        L.append("Sem resultado: " + ", ".join(f"{e['hora']} {e['pista']}" for e in sem))
    return "\n".join(L)
