# -*- coding: utf-8 -*-
"""Leitor do texto da aba Form do Greyhound Bet, colado pelo proprio usuario (copiado no navegador dele).

Transforma o texto no MESMO formato que o app usa para uma corrida (galgos com as ultimas corridas), entao a analise, os cards,
o Predictor e os AvBs saem exatamente como nas corridas da lista. Nao acessa nenhum site.

Formato esperado (a pagina inteira da aba Form, copiada do topo ate o fim):
    Sat 26 Dec 2026
    11:09 Romford
    Race status: Upcoming
    Race 1 / GradeA6 / Distance400m ...
    1                      <- numero do trap
    Zazzeras Iris          <- nome
    ... descricao ... Trainer: P Young
    Best recent: 24.30 on 21 Oct 26 (T4), sectional 3.83
    Recent form for Zazzeras Iris
    Date<TAB>Track<TAB>Dist<TAB>Trp<TAB>Split<TAB>Bends<TAB>Pos<TAB>By<TAB>1st/2nd<TAB>Remarks<TAB>WnTm<TAB>Gng<TAB>Wght<TAB>SP<TAB>Grade<TAB>CalTm
    14 Dec 26<TAB>Romfd<TAB>400m<TAB> ... (16 colunas)
"""
import re, html as _html, hashlib
from datetime import datetime

N_RUNS_MODELO = 5
_MES = {m: i + 1 for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}
_HEAD = ["Date", "Track", "Dist", "Trp", "Split", "Bends", "Pos", "By", "1st/2nd", "Remarks", "WnTm", "Gng", "Wght", "SP", "Grade", "CalTm"]
_RE_DATA_PAG = re.compile(r"^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w* (\d{1,2}) (\w{3})\w* (\d{4})$")
_RE_LINHA_RUN = re.compile(r"^\d{1,2} [A-Za-z]{3} \d{2,4}\t")


def _iso(d, m, y):
    mes = _MES.get(str(m)[:3].title())
    if not mes:
        return ""
    y = int(y)
    y = 2000 + y if y < 100 else y
    try:
        datetime(y, mes, int(d))
    except ValueError:
        return ""
    return f"{y:04d}-{mes:02d}-{int(d):02d}"


def _data_longa(txt):
    """'14 Dec 26' -> '14 Dec 2026' (o leitor de fichas do app espera o ano com 4 digitos)."""
    m = re.match(r"^\s*(\d{1,2})\s+([A-Za-z]{3})[a-z]*\s+(\d{2,4})\s*$", txt or "")
    if not m:
        return txt or ""
    y = int(m.group(3))
    return f"{int(m.group(1)):02d} {m.group(2).title()} {2000 + y if y < 100 else y}"


def _tabela_html(linhas):
    h = "<table><tr>" + "".join(f"<th>{c}</th>" for c in _HEAD) + "</tr>"
    for r in linhas:
        h += "<tr>" + "".join(f"<td>{_html.escape(c)}</td>" for c in r) + "</tr>"
    return h + "</table>"


def parse_form(texto):
    """Devolve (corridas, avisos). corrida = {date, time, track, num, grade, dist, dogs:[{trap, name, trainer, brt, runs_txt:[16 colunas]}]}."""
    L = (texto or "").replace("\r", "").split("\n")
    corridas, avisos = [], []
    data = ""
    R = dog = None
    trap_pend = None
    nlin_ign = 0
    for i, bruta in enumerate(L):
        t = bruta.strip()
        m = _RE_DATA_PAG.match(t)
        if m:
            data = _iso(m.group(1), m.group(2), m.group(3))
            continue
        m = re.match(r"^(\d{1,2}:\d{2}) (.+)$", t)
        if m and any(x.strip().startswith("Race status") for x in L[i + 1:i + 4]):
            R = {"date": data, "time": m.group(1).zfill(5), "track": m.group(2).strip(), "num": "", "grade": "", "dist": 0, "dogs": []}
            corridas.append(R)
            dog = None
            trap_pend = None
            continue
        if R is None:
            continue
        m = re.match(r"^Race\s+(\d+)$", t)
        if m and not R["dogs"]:
            R["num"] = m.group(1)
            continue
        m = re.match(r"^Distance\s*(\d{3,4})\s*m", t)
        if m and not R["dogs"]:
            R["dist"] = int(m.group(1))
            continue
        m = re.match(r"^Grade\s*([A-Za-z0-9]+)$", t)
        if m and not R["dogs"]:
            R["grade"] = m.group(1).upper()
            continue
        if re.fullmatch(r"[1-6]", t):
            trap_pend = int(t)
            dog = None
            continue
        if trap_pend and t and dog is None:       # linha logo depois do numero do trap = nome do galgo
            if re.match(r"^(Recent form for|Best recent|Card|Smart View|Form|Stats|Predictor|Print)\b", t):
                continue
            dog = {"trap": trap_pend, "name": t, "trainer": "", "brt": None, "brt_info": "", "runs_txt": []}
            R["dogs"].append(dog)
            trap_pend = None
            continue
        if dog is None:
            continue
        m = re.search(r"Trainer:\s*(.+)$", t)
        if m and not dog["trainer"]:
            dog["trainer"] = m.group(1).strip()
        m = re.match(r"^Best recent:\s*(\d+\.\d+)\s+on\s+(\d{1,2}\s+\w{3}\s+\d{2,4})", t)
        if m:
            dog["brt"] = float(m.group(1))
            dog["brt_info"] = m.group(2)
            continue
        m = re.match(r"^Recent form for (.+)$", t)
        if m:
            dog["name"] = m.group(1).strip()
            continue
        if _RE_LINHA_RUN.match(bruta.strip("\n")):
            c = [x.strip() for x in bruta.strip("\n").split("\t")]
            if len(c) < 16:
                nlin_ign += 1
                continue
            dog["runs_txt"].append(c[:16])
    corridas = [r for r in corridas if r["dist"] and r["dogs"]]
    if nlin_ign:
        avisos.append(f"{nlin_ign} linha(s) de corrida sem as 16 colunas foram ignoradas (a cópia perdeu as tabulações?).")
    for r in corridas:
        if not r["date"]:
            avisos.append(f"{r['time']} {r['track']}: não achei a data no topo da página; copie desde a primeira linha (ex.: 'Sat 26 Dec 2026').")
    return corridas, avisos


def _slug(txt):
    return re.sub(r"[^a-z0-9]+", "-", str(txt or "").lower()).strip("-")


def montar(R):
    """Corrida lida -> (c, (dogs, meta, meta_info)) no formato do app (igual ao que o leitor do site entrega)."""
    import dib_site as S
    rid = "m" + hashlib.md5(f"{R['date']}|{R['time']}|{R['track']}".encode()).hexdigest()[:8]
    out = []
    for d in R["dogs"]:
        runs = S.ler_ficha(_tabela_html([[(_data_longa(r[0]) if i == 0 else r[i]) for i in range(16)] for r in d["runs_txt"]]), float(R["dist"] or 0) or None)
        runs = sorted(runs, key=lambda x: x.get("date_str") or "", reverse=True)
        brt_txt = ""
        if d["brt"]:
            for x in runs:
                if x.get("caltm") and abs(x["caltm"] - d["brt"]) < 0.005:
                    brt_txt = f"BRT: {d['brt']:.2f} {x.get('grade', '')} ({S._fmt_brt_data(x['date_str'])})"
                    break
        out.append({"name": d["name"], "trap": d["trap"], "peso_atual": None, "runs": runs[:N_RUNS_MODELO],
                    "brt": d["brt"], "brt_txt": brt_txt, "odds_pre": "", "trainer": d["trainer"], "topspeed": None, "form_str": "",
                    "sv": {}, "idade_m": None, "carr_vit": None, "carr_corr": None, "rating_rp": None, "stars_rp": None, "reserva": False})
    existentes = {d["trap"] for d in out}
    for tp in range(1, 7):
        if tp not in existentes:
            out.append({"name": "vacant", "trap": tp, "peso_atual": None, "runs": []})
    out.sort(key=lambda x: x["trap"])
    meta_info = {"pista": R["track"], "hora": R["time"], "race": R["num"], "classe": R["grade"], "post_pick": "", "going": "NORMAL",
                 "dist": float(R["dist"] or 0)}
    c = {"id": rid, "hora": R["time"], "pista": R["track"], "num": R["num"], "grade": R["grade"], "dist": R["dist"], "clip": "", "tid": "",
         "slug": _slug(R["track"]), "feita": False, "data": R["date"], "manual": True}
    return c, (out, {"r_date": R["date"], "raw_first": {}}, meta_info)


def ler_texto(texto):
    """(lista de (c, dados), avisos) a partir do texto colado."""
    corridas, avisos = parse_form(texto)
    return [montar(r) for r in corridas], avisos
