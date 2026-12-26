# -*- coding: utf-8 -*-
"""Leitor do site NOVO do Racing Post Greyhound Bet (Next.js, dezembro/2026).

O site antigo (blocks.sd) saiu do ar. No site novo os dados vêm no próprio HTML:
  - página do dia      /racecards/AAAA-MM-DD            -> links /racecards|results/AAAA-MM-DD/<pista>/<id>
  - cartão da corrida  /racecards/AAAA-MM-DD/<pista>/<id> -> bloco "runners" no payload do Next + texto "Race N Grade X Distance Ym"
  - ficha do galgo     /dogs/<dogId>/<slug>              -> tabela "Career form" (o histórico que o modelo usa)
  - resultado          /results/AAAA-MM-DD/<pista>/<id>  -> tabela "Finishing order"
  - replay             /api/replay/<id>                  -> {"type":"hls","url":".../index.m3u8"}

Tudo recebe uma função `get(url)` (a do app, com ritmo e nova tentativa) e devolve os mesmos formatos que o app já usava.
"""
from concurrent.futures import ThreadPoolExecutor
import re, json, time, html as _html
from datetime import datetime
from html.parser import HTMLParser

BASE = "https://greyhoundbet.racingpost.com"
_MES = {m: i + 1 for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}
_MES_N = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


# ---------------------------------------------------------------- utilidades de HTML
def texto(h):
    h = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", h or "")
    h = re.sub(r"(?s)<[^>]+>", " ", h)
    return re.sub(r"\s+", " ", _html.unescape(h)).strip()


def payload(h):
    """Junta os pedaços self.__next_f.push([1,"..."]) do Next.js num texto só."""
    partes = []
    for m in re.finditer(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', h or "", re.S):
        try:
            partes.append(json.loads('"' + m.group(1) + '"'))
        except Exception:
            pass
    return "".join(partes)


def array_apos(p, chave, inicio=0):
    """Lê o array JSON que vem depois de "chave":[ no payload (com contagem de colchetes, respeitando textos)."""
    i = p.find('"%s":[' % chave, inicio)
    if i < 0:
        return None
    j = p.index("[", i)
    d, k, em_txt, esc = 0, j, False, False
    while k < len(p):
        c = p[k]
        if em_txt:
            if esc: esc = False
            elif c == "\\": esc = True
            elif c == '"': em_txt = False
        else:
            if c == '"': em_txt = True
            elif c == "[": d += 1
            elif c == "]":
                d -= 1
                if d == 0:
                    break
        k += 1
    try:
        return json.loads(p[j:k + 1])
    except Exception:
        return None


def todos_arrays(p, chave):
    """Todos os arrays "chave":[...] do payload (o site pode repetir a lista de galgos em formatos diferentes)."""
    out, i = [], 0
    while True:
        i = p.find('"%s":[' % chave, i)
        if i < 0:
            break
        a = array_apos(p, chave, i)
        if isinstance(a, list):
            out.append(a)
        i += 1
    return out


N_RUNS_MODELO = 5   # o site antigo entregava só as 5 últimas corridas de cada galgo; todo o modelo foi validado assim. A ficha nova traz a carreira inteira: o app corta nas 5 últimas.

NOME_DIAG = []     # de onde veio o nome de cada galgo quando não veio direto em dogName


def _nome_galgo(rn, p):
    """dogName -> outras chaves -> mesmo dogId em outro trecho do payload -> slug em maiúsculas/minúsculas."""
    n = rn.get("dogName") or rn.get("name")
    if isinstance(rn.get("dog"), dict):
        n = n or rn["dog"].get("name") or rn["dog"].get("dogName")
    if n:
        return str(n), "direto"
    did = str(rn.get("dogId") or "")
    if did:
        m = re.search(r'"dogId":"?%s"?[^{}]{0,400}?"(?:dogName|name)":"([^"]+)"' % re.escape(did), p) or \
            re.search(r'"(?:dogName|name)":"([^"]+)"[^{}]{0,400}?"dogId":"?%s"?' % re.escape(did), p)
        if m:
            return m.group(1), "payload"
    sl = str(rn.get("dogSlug") or "")
    if sl:
        return " ".join(w.capitalize() for w in sl.split("-")), "slug"
    return "Desconhecido", "nenhum"


class _Tabelas(HTMLParser):
    """Extrai todas as <table> como listas de linhas de texto (cabeçalho = linha com <th>)."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tabelas, self._t, self._lin, self._cel, self._eh = [], None, None, None, False

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._t = {"head": [], "rows": []}
        elif tag == "tr" and self._t is not None:
            self._lin = {"th": [], "td": []}
        elif tag in ("td", "th") and self._lin is not None:
            self._cel, self._eh = [], (tag == "th")
        elif tag in ("br", "p", "div") and self._cel is not None:
            self._cel.append(" ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cel is not None and self._lin is not None:
            t = re.sub(r"\s+", " ", "".join(self._cel)).strip()
            self._lin["th" if self._eh else "td"].append(t)
            self._cel = None
        elif tag == "tr" and self._lin is not None and self._t is not None:
            if self._lin["th"] and not self._lin["td"]:
                self._t["head"] = self._lin["th"]
            elif self._lin["td"]:
                self._t["rows"].append(self._lin["td"] if not self._lin["th"] else self._lin["th"] + self._lin["td"])
            self._lin = None
        elif tag == "table" and self._t is not None:
            self.tabelas.append(self._t)
            self._t = None

    def handle_data(self, data):
        if self._cel is not None:
            self._cel.append(data)


def tabelas(h):
    p = _Tabelas()
    try:
        p.feed(h or "")
    except Exception:
        pass
    return p.tabelas


def _f(x):
    try:
        s = re.sub(r"[^\d.\-+]", "", str(x).strip().replace(",", "."))
        return float(s) if s not in ("", "+", "-", ".") else None
    except Exception:
        return None


def _int(x):
    m = re.search(r"\d+", str(x or ""))
    return int(m.group()) if m else None


def _hhmm(v):
    m = re.search(r"(\d{1,2}):(\d{2})", str(v or ""))
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def _lengths(x):
    if x in (None, ""):
        return None
    s = str(x).strip().lower()
    words = {"shd": 0.1, "hd": 0.2, "nk": 0.3, "dist": 30.0, "dis": 30.0}
    if s in words:
        return words[s]
    s = s.replace("¼", ".25").replace("½", ".5").replace("¾", ".75")
    try:
        return float(s)
    except Exception:
        return None


AVISOS = []    # textos de data estranhos vistos na ficha (aparecem no teste do menu)


def _data_iso(s):
    """'10 Dec 2026' -> '2026-12-10' (valida o dia; se o texto vier com um número grudado, como '35 Dec 2026', usa o último dígito)."""
    txt = str(s or "")
    m0 = re.search(r"(\d{2})/(\d{2})(\d{1,2})\s+([A-Za-z]{3})[a-z]*\s+(\d{4})", txt)   # '08/12' + '8 Dec 2026'
    if m0:
        mes0 = _MES.get(m0.group(4).title())
        if mes0 and int(m0.group(2)) == mes0:
            try:
                datetime(int(m0.group(5)), mes0, int(m0.group(1)))
                return f"{int(m0.group(5)):04d}-{mes0:02d}-{int(m0.group(1)):02d}"
            except ValueError:
                pass
    for m in re.finditer(r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*\s+(\d{4})", txt):
        mes = _MES.get(m.group(2).title())
        if not mes:
            continue
        dia, ano = int(m.group(1)), int(m.group(3))
        if dia > 31 or dia < 1:
            AVISOS.append(txt[:60])
            dia = dia % 10
        try:
            datetime(ano, mes, dia)
        except ValueError:
            AVISOS.append(txt[:60])
            continue
        return f"{ano:04d}-{mes:02d}-{dia:02d}"
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", txt)
    if m:
        try:
            datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            return m.group(0)
        except ValueError:
            pass
    return ""


# ---------------------------------------------------------------- lista do dia
def _achar_corridas(h, data_str):
    """Procura corridas numa página: links <a> (formato antigo) e, se não achar, qualquer endereço /racecards|results/DATA/pista/ID
    no texto bruto (inclusive dentro de JSON, com barras escapadas), pegando a hora mais próxima."""
    achados = {}
    dt = re.escape(data_str)
    for m in re.finditer(r"<a\b([^>]*)>(.*?)</a>", h, re.S):
        attrs, inner = m.group(1), m.group(2)
        mh = re.search(r"href=[\"']/?(racecards|results)/%s/([a-z0-9-]+)/(\d+)" % dt, attrs)
        if not mh:
            continue
        kind, slug, rid = mh.group(1), mh.group(2), mh.group(3)
        al = re.search(r'aria-label="([^"]*)"', attrs)
        hora = _hhmm(al.group(1)) if al else None
        if not hora:
            hora = _hhmm(re.sub(r"<[^>]+>", " ", inner))
        if not hora:
            continue
        e = achados.setdefault(rid, {"id": rid, "hora": hora, "slug": slug, "feita": kind == "results"})
        if kind == "results":
            e["feita"] = True
    if achados:
        return achados
    bruto = h.replace("\\/", "/").replace("\\u002F", "/")
    for m in re.finditer(r"(racecards|results)/%s/([a-z0-9-]+)/(\d{5,9})" % dt, bruto):
        kind, slug, rid = m.group(1), m.group(2), m.group(3)
        if rid in achados:
            achados[rid]["feita"] = achados[rid]["feita"] or kind == "results"
            continue
        ini = max(0, m.start() - 260)
        trecho = bruto[ini:m.end() + 260]
        hh = re.findall(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)", trecho)
        if not hh:
            continue
        # a hora mais perto do endereço
        melhor = None
        for mm in re.finditer(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)", trecho):
            dist = abs(mm.start() - (m.start() - ini))
            if melhor is None or dist < melhor[0]:
                melhor = (dist, f"{int(mm.group(1)):02d}:{mm.group(2)}")
        achados[rid] = {"id": rid, "hora": melhor[1], "slug": slug, "feita": kind == "results"}
    return achados


def _diag_pagina(h, data_str, url):
    """O que a página devolveu, para o diagnóstico quando não acha nenhuma corrida."""
    tit = re.search(r"(?is)<title[^>]*>(.*?)</title>", h or "")
    txt = texto(h)
    bruto = (h or "").replace("\\/", "/")
    return {"endereco": url.replace(BASE, ""), "tamanho": len(h or ""),
            "titulo": _html.unescape(tit.group(1)).strip()[:120] if tit else "",
            "links_racecards_da_data": len(re.findall(r"racecards/%s/" % re.escape(data_str), bruto)),
            "links_racecards_qualquer_data": len(re.findall(r"racecards/\d{4}-\d{2}-\d{2}/", bruto)),
            "links_results_da_data": len(re.findall(r"results/%s/" % re.escape(data_str), bruto)),
            "datas_nos_links": sorted(set(re.findall(r"racecards/(\d{4}-\d{2}-\d{2})/", bruto)))[:6],
            "parece_bloqueio": bool(re.search(r"(?i)just a moment|cf-chl|captcha|access denied|enable javascript|attention required", h or "")),
            "texto_inicio": txt[:500]}


def lista_dia(data_str, get):
    """Retorna (corridas, tentativas, primeira) no mesmo formato do buscar_lista antigo.
    corrida = {id, hora, pista, num, grade, dist, clip, tid, slug, feita}. grade/dist vêm depois (completar_meta)."""
    url = f"{BASE}/racecards/{data_str}"
    r = get(url)
    status = r.status_code if r is not None else "Erro"
    tent = [{"Status": status, "Achados": 0, "Chaves": "", "Resposta": "", "Endereço": url.replace(BASE, "")}]
    if r is None or r.status_code != 200:
        return [], tent, None
    h = r.text or ""
    if len(h) < 8000 and re.search(r"(?i)client challenge|just a moment|enable javascript to proceed", h):
        tent[0]["Resposta"] = "bloqueio do site (Client Challenge)"      # o site devolve um teste de navegador em vez da lista
        return [], tent, {"bloqueio": "challenge", "corridas": 0, "pistas": 0}
    nomes = {}
    for m in re.finditer(r'href="/racecards/%s/([a-z0-9-]+)"[^>]*>\s*([^<]{2,40}?)\s*</a>' % re.escape(data_str), h):
        nomes.setdefault(m.group(1), _html.unescape(m.group(2)).strip())
    achados = _achar_corridas(h, data_str)
    diag = None
    if not achados:        # outras páginas que costumam listar as corridas do dia
        diag = [_diag_pagina(h, data_str, url)]
        for extra in (f"{BASE}/results/{data_str}", f"{BASE}/racecards"):
            try:
                r2 = get(extra)
            except Exception:
                r2 = None
            if r2 is None or r2.status_code != 200:
                diag.append({"endereco": extra.replace(BASE, ""), "status": (r2.status_code if r2 is not None else "Erro")})
                continue
            h2 = r2.text or ""
            for m in re.finditer(r'href="/(?:racecards|results)/%s/([a-z0-9-]+)"[^>]*>\s*([^<]{2,40}?)\s*</a>' % re.escape(data_str), h2):
                nomes.setdefault(m.group(1), _html.unescape(m.group(2)).strip())
            a2 = _achar_corridas(h2, data_str)
            diag.append(_diag_pagina(h2, data_str, extra) | {"achados": len(a2)})
            for k, v in a2.items():
                achados.setdefault(k, v)
    por_pista = {}
    for e in achados.values():
        por_pista.setdefault(e["slug"], []).append(e)
    corridas = []
    for slug, lst in por_pista.items():
        lst.sort(key=lambda x: x["hora"])
        for i, e in enumerate(lst, 1):
            corridas.append({"id": e["id"], "hora": e["hora"], "pista": nomes.get(slug) or slug.replace("-", " ").title(),
                             "num": str(i), "grade": "", "dist": 0, "clip": "", "tid": "", "slug": slug, "feita": e["feita"]})
    corridas.sort(key=lambda c: (c["hora"], c["pista"]))
    for _c in corridas:
        PISTAS_CONHECIDAS.add(str(_c["pista"]).upper())     # ensina nomes completos de pistas novas
    tent[0]["Achados"] = len(corridas)
    if not corridas and diag:
        return corridas, tent, {"corridas": 0, "pistas": 0, "diagnostico": diag}
    return corridas, tent, {"corridas": len(corridas), "pistas": len(por_pista)}


_RE_META = re.compile(r"Race\s+(\d+)\s+Grade\s+([A-Za-z0-9]+)\s+Distance\s+(\d{3,4})\s*m", re.I)


def meta_do_texto(t):
    m = _RE_META.search(t or "")
    if not m:
        return None
    return {"num": m.group(1), "grade": m.group(2).upper(), "dist": int(m.group(3))}


_CACHE_REUNIAO = {}     # (data, pista) -> (hora, texto da página da reunião): meta e Post Pick usam o MESMO pedido


def texto_reuniao(data_str, slug, get, ttl=300):
    ch = (data_str, slug)
    c = _CACHE_REUNIAO.get(ch)
    if c and time.time() - c[0] < ttl:
        return c[1]
    r = get(f"{BASE}/racecards/{data_str}/{slug}")
    if r is None or r.status_code != 200:
        return None
    t = texto(r.text)
    _CACHE_REUNIAO[ch] = (time.time(), t)
    return t


def completar_meta_pista(corridas, data_str, slug, get):
    """Tenta ler classe e distância de todas as corridas de uma pista numa só página (a da reunião)."""
    t = texto_reuniao(data_str, slug, get)
    if t is None:
        return 0
    n = 0
    por_hora = {c["hora"]: c for c in corridas if c.get("slug") == slug}
    for m in re.finditer(r"(\d{1,2}:\d{2})\b(.{0,160}?)Grade\s+([A-Za-z0-9]+)(.{0,80}?)(\d{3,4})\s*m\b", t):
        c = por_hora.get(_hhmm(m.group(1)))
        if c and not c["grade"]:
            c["grade"], c["dist"] = m.group(3).upper(), int(m.group(5))
            n += 1
    return n


# ---------------------------------------------------------------- Post Pick (página da reunião: "Post pick traps 6, 5, 1")
_CACHE_PP = {}


def post_pick_pista(data_str, slug, get, ttl=300):
    """{'11:01': '6-5-1', ...} com o Post Pick de cada corrida da pista, lido da página da reunião."""
    ch = (data_str, slug)
    c = _CACHE_PP.get(ch)
    if c and time.time() - c[0] < ttl:
        return c[1]
    t = texto_reuniao(data_str, slug, get, ttl)
    out = {}
    if t is not None:
        marcas = list(re.finditer(r"(\d{1,2}:\d{2})\s+Race\s+\d+", t))
        for i, m in enumerate(marcas):
            seg = t[m.end(): marcas[i + 1].start() if i + 1 < len(marcas) else len(t)]
            p = re.search(r"Post pick:?\s*traps\s+([1-6])\s*,\s*([1-6])\s*,\s*([1-6])", seg, re.I)
            if p:
                out[_hhmm(m.group(1))] = "-".join(p.groups())
        if out:
            _CACHE_PP[ch] = (time.time(), out)
    return out


# ---------------------------------------------------------------- ficha do galgo (histórico)
_CACHE_FICHA = {}


def _fmt_brt_data(iso):
    try:
        return f"{int(iso[8:10])}{_MES_N[int(iso[5:7]) - 1]}{iso[2:4]}"
    except Exception:
        return ""


FICHA_DIAG = {}    # amostra do que a ficha trouxe (aparece no teste do menu)

# Nomes completos das pistas, como o histórico/calibração (site antigo) os gravou. A ficha nova usa abreviações ("Sheff", "Newc", "Notts (T)").
PISTAS_CONHECIDAS = {
    "CENTRAL PARK", "CLONMEL", "CORK", "DERRY", "DONCASTER", "DRUMBO PARK", "DUNDALK", "DUNSTALL PARK", "ENNISCORTHY", "GALWAY",
    "HARLOW", "HOVE", "KILKENNY", "KINSLEY", "LIFFORD", "LIMERICK", "MONMORE", "MULLINGAR", "NEWBRIDGE", "NEWCASTLE", "NOTTINGHAM",
    "ROMFORD", "SHEFFIELD", "SHELBOURNE PARK", "STAR PELAW", "SUNDERLAND", "THURLES", "TOWCESTER", "TRALEE", "VALLEY", "WATERFORD",
    "YARMOUTH", "YOUGHAL", "PERRY BARR", "SWINDON", "PETERBOROUGH", "POOLE", "CRAYFORD", "HENLOW", "PELAW GRANGE", "BELLE VUE",
    "OXFORD", "HALL GREEN", "MILDENHALL", "SUFFOLK DOWNS", "BRIGHTON", "CURRAGH", "HAROLDS CROSS", "LONGFORD", "ROSCOMMON", "KINSALE",
    "TIPPERARY", "BRIDGEND", "OWLERTON", "PORTLAOISE", "ARDFERT", "BRIGHTON & HOVE"}
_ALIAS_PISTA = {"NOTTS": "NOTTINGHAM", "SLAND": "SUNDERLAND", "WFORD": "WATERFORD", "CENPK": "CENTRAL PARK", "CPARK": "CENTRAL PARK",
                "SPELAW": "STAR PELAW", "SHELPK": "SHELBOURNE PARK", "DUNPK": "DUNSTALL PARK", "DRUMBO": "DRUMBO PARK", "SHELB": "SHELBOURNE PARK",
                "DUNST": "DUNSTALL PARK", "PBORO": "PETERBOROUGH", "PERB": "PERRY BARR", "OWLERTON": "SHEFFIELD", "BELLEV": "BELLE VUE"}
PISTAS_SEM_MAPA = set()


def _sem_dup(txt):
    """O site escreve a pista duas vezes no HTML (abreviação curta para celular + a normal): 'SheSheff' -> 'Sheff', 'NotNotts (T)' -> 'Notts (T)'."""
    t = str(txt or "").strip()
    m = re.match(r"^([A-Za-z]{3})(\1[A-Za-z]*)(.*)$", t, flags=re.I)
    return (m.group(2) + m.group(3)).strip() if m else t


def pista_completa(txt):
    """'Sheff' -> 'SHEFFIELD'; 'Notts (T)' -> 'NOTTINGHAM' (o '(T)' de trial sai: a classe T já marca isso). Sem correspondência única: devolve o texto em maiúsculas."""
    raw = re.sub(r"\s*\(T\)\s*$", "", str(txt or "").strip(), flags=re.I)
    k = re.sub(r"[^A-Za-z]", "", raw).upper()
    if not k:
        return ""
    if k in _ALIAS_PISTA:
        return _ALIAS_PISTA[k]
    conhecidas = {re.sub(r"[^A-Z]", "", p): p for p in PISTAS_CONHECIDAS}
    if k in conhecidas:
        return conhecidas[k]
    pref = [p for kk, p in conhecidas.items() if kk.startswith(k)]
    if len(pref) == 1:
        return pref[0]
    sub = []
    for kk, p in conhecidas.items():
        if kk[0] != k[0]:
            continue
        i = 0
        for ch in kk:
            if i < len(k) and ch == k[i]:
                i += 1
        if i == len(k):
            sub.append(p)
    if len(sub) == 1:
        return sub[0]
    PISTAS_SEM_MAPA.add(raw)
    return raw.upper()


def ler_ficha(h, dist_ref=None):
    """Tabela 'Career form' -> lista de corridas já no formato do norm_run do app.
    Colunas do site: Date Track Dist Trp Split Bends Pos By 1st/2nd Remarks WnTm Gng Wght SP Grade CalTm.
    Se a linha tiver número de células diferente do cabeçalho (células extras/mescladas), lê as 8 primeiras da esquerda e as 7 últimas da direita."""
    runs = []
    FICHA_DIAG.clear()
    for tb in tabelas(h):
        head = [x.strip() for x in tb["head"]]
        hl = [x.lower() for x in head]
        if "caltm" not in hl or "remarks" not in hl:
            continue
        FICHA_DIAG["head"] = head
        try:
            _i = h.lower().find("caltm")
            _t0 = h.rfind("<table", 0, _i)
            _tr = re.findall(r"<tr\b.*?</tr>", h[_t0:_t0 + 60000], re.S | re.I)
            _lin = next((x for x in _tr if "<td" in x.lower()), "")
            FICHA_DIAG["html_linha"] = re.sub(r"\s+", " ", _lin)[:2200]
        except Exception:
            pass
        FICHA_DIAG["linhas"] = [r for r in tb["rows"][:3]]
        FICHA_DIAG["n_linhas"] = len(tb["rows"])
        ix = {n: hl.index(n) for n in hl}
        for row in tb["rows"]:
            if len(row) < 15:
                continue
            # posicional: o cabeçalho do site usa abreviações (Dis, Trp, Fin, Grd...) que não casam com os nomes; a ordem das colunas é fixa
            d = {"date": row[0], "track": _sem_dup(row[1]), "dist": row[2], "trp": row[3], "split": row[4], "bends": row[5], "pos": row[6],
                 "by": row[7], "winsec": " ".join(row[8:-7]), "remarks": row[-7], "wntm": row[-6], "gng": row[-5],
                 "wght": row[-4], "sp": row[-3], "grade": row[-2], "caltm": row[-1]}
            iso = _data_iso(d["date"])
            if not iso:
                continue
            if _f(d["dist"]) is None:
                FICHA_DIAG["sem_dist"] = FICHA_DIAG.get("sem_dist", 0) + 1
                for _c in row[1:]:
                    _m = re.fullmatch(r"(\d{3,4})\s*m?", _c.strip())
                    if _m and 250 <= int(_m.group(1)) <= 1000:
                        d["dist"] = _m.group(1)
                        break
                # ainda vazia: só se o tempo calculado for compatível com a distância de HOJE (14,8 a 17,8 m/s) assume essa distância
                _ct = _f(d["caltm"])
                if _f(d["dist"]) is None and dist_ref and _ct and 14.8 <= dist_ref / _ct <= 17.8:
                    d["dist"] = str(int(dist_ref))
                    FICHA_DIAG["dist_inferida"] = FICHA_DIAG.get("dist_inferida", 0) + 1
            runs.append({
                "date": datetime(int(iso[:4]), int(iso[5:7]), int(iso[8:10])), "date_str": iso, "track": pista_completa(d["track"]), "track_txt": d["track"],
                "dist": _f(d["dist"]), "grade": d["grade"].strip().upper(), "trap": _int(d["trp"]),
                "split": _f(d["split"]), "bends": re.sub(r"\D", "", d["bends"]),
                "fin": _int(d["pos"]), "by": _lengths(d["by"]), "wntm": _f(d["wntm"]),
                "gng": d["gng"], "weight": _f(d["wght"]), "remarks": d["remarks"],
                "caltm": _f(d["caltm"]), "sp": d["sp"],
                "pos_txt": d["pos"], "by_txt": d["by"], "winsec": d["winsec"], "data_txt": d["date"],
            })
        break
    FICHA_DIAG["n_runs"] = len(runs)
    return runs


def ficha_do_galgo(dog_id, slug, get, ttl=900, dist_ref=None):
    chave = f"{dog_id}:{int(dist_ref or 0)}"
    c = _CACHE_FICHA.get(chave)
    if c and time.time() - c[0] < ttl:
        return c[1]
    r = get(f"{BASE}/dogs/{dog_id}/{slug or 'dog'}")
    if r is None or r.status_code != 200:
        r = get(f"{BASE}/dogs/{dog_id}")
    runs = ler_ficha(r.text, dist_ref) if (r is not None and r.status_code == 200) else []
    if runs:
        _CACHE_FICHA[chave] = (time.time(), runs)
    return runs


# ---------------------------------------------------------------- Smart View (Racing Post): score e 8 barras por galgo
_SV_CATS = {"ability": "hab", "course": "curso", "distance": "dist", "early pace": "pace", "form": "form", "profit": "profit", "trainer": "trainer", "trap": "trap"}
_RE_SV_SCORE = re.compile(r'aria-label="Smart View Score:\s*(\d+)\s*,\s*([^"]*)"')
_RE_SV_NOME = re.compile(r"(?<![\d.])([1-6])\s+([A-Z][^<>]{1,60}?)\s+T:\s")


def _idade_meses(t):
    """'3y 7m' -> 43 (meses); None se não der para ler."""
    m = re.match(r"\s*(?:(\d+)\s*y)?\s*(?:(\d+)\s*m)?\s*$", str(t or ""))
    if not m or not (m.group(1) or m.group(2)):
        return None
    return int(m.group(1) or 0) * 12 + int(m.group(2) or 0)


def smart_view_parse(h):
    """{trap: {"score": int, "rotulo": str, "hab":0-8, "curso":.., "dist":.., "pace":.., "form":.., "profit":.., "trainer":.., "trap":..}}.
    Lê cada bloco entre dois 'Smart View Score' (a página repete cada galgo duas vezes: celular e computador; vale o primeiro)."""
    out, ini = {}, 0
    for m in _RE_SV_SCORE.finditer(h or ""):
        seg = h[ini:m.start()]; ini = m.end()
        txt = re.sub(r"<[^>]+>", " ", seg)
        nomes = _RE_SV_NOME.findall(re.sub(r"\s+", " ", txt))
        if not nomes:
            continue
        trap = int(nomes[-1][0])
        if trap in out:
            continue
        d = {"score": int(m.group(1)), "rotulo": m.group(2).strip(), "nome": nomes[-1][1].strip()}
        for li in re.findall(r"<li\b[^>]*>(.*?)</li>", seg, re.S):
            rot = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", li)).strip().lower()
            k = _SV_CATS.get(rot)
            if k and k not in d and li.count("h-2 flex-1") >= 4:   # só as linhas com barra (o menu "Form" do topo da página não tem barra)
                d[k] = len(re.findall(r'style="[^"]*--sv-', li))
        out[trap] = d
    return out


def smart_view_novo(race_id, r_date, slug, get):
    try:
        r = get(f"{BASE}/racecards/{r_date}/{slug}/{race_id}/smart-view")
        if r is None or r.status_code != 200:
            return {}
        return smart_view_parse(r.text or "")
    except Exception:
        return {}


# ---------------------------------------------------------------- cartão (extrair_dados_racingpost do site novo)
def extrair_novo(race_id, r_date, slug, get, silencioso=False):
    """Mesmo retorno de dib.extrair_dados_racingpost: (dogs, {"r_date","raw_first"}, meta_info) ou (None, None, None)."""
    r = get(f"{BASE}/racecards/{r_date}/{slug}/{race_id}")
    if r is None or r.status_code != 200:
        raise RuntimeError(f"cartão da corrida: status {r.status_code if r is not None else 'sem resposta'}")
    h = r.text or ""
    p = payload(h)
    cand = [a for a in todos_arrays(p, "runners") if a and isinstance(a[0], dict)]
    if not cand:
        raise RuntimeError("cartão sem lista de galgos (runners)")
    # a lista mais completa (mais galgos com nome e melhor tempo) é a que vale
    runners = max(cand, key=lambda a: (sum(1 for x in a if isinstance(x, dict) and x.get("dogName")),
                                       sum(1 for x in a if isinstance(x, dict) and x.get("bestTime")), len(a)))
    NOME_DIAG.clear()
    t = texto(h)
    meta = meta_do_texto(t) or {}
    out = []
    _dref = float(meta.get("dist") or 0) or None
    _validos = [rn for rn in runners if isinstance(rn, dict) and not rn.get("vacant") and rn.get("dogId")]
    _fichas, _sv = {}, {}
    if _validos:       # as fichas dos galgos são pedidas ao mesmo tempo (antes: uma depois da outra)
        with ThreadPoolExecutor(max_workers=min(7, len(_validos) + 1)) as _ex:
            _sv_fut = _ex.submit(smart_view_novo, race_id, r_date, slug, get)   # Smart View no mesmo lote (não soma tempo)
            _fut = {rn.get("dogId"): _ex.submit(ficha_do_galgo, rn.get("dogId"), rn.get("dogSlug"), get, 900, _dref) for rn in _validos}
            for _id, _f_ in _fut.items():
                try: _fichas[_id] = _f_.result(timeout=60)
                except Exception: _fichas[_id] = []
            try: _sv = _sv_fut.result(timeout=60)
            except Exception: _sv = {}
    for rn in runners:
        if not isinstance(rn, dict):
            continue
        trap = _int(rn.get("trap")) or 0
        if rn.get("vacant") or not rn.get("dogId"):
            continue
        runs_todas = _fichas.get(rn.get("dogId"), [])
        runs_todas = sorted(runs_todas, key=lambda x: x.get("date_str") or "", reverse=True)
        runs = runs_todas[:N_RUNS_MODELO]
        brt = _f(rn.get("bestTime"))
        brt_txt = ""
        if brt:
            for x in runs_todas:       # o BRT pode ser mais antigo que as 5 últimas corridas
                if x.get("caltm") and abs(x["caltm"] - brt) < 0.005:
                    brt_txt = f"BRT: {brt:.2f} {x.get('grade', '')} ({_fmt_brt_data(x['date_str'])})"
                    break
        _nome, _orig = _nome_galgo(rn, p)
        if _orig != "direto":
            NOME_DIAG.append(f"T{trap}: {_nome} ({_orig})")
        out.append({"name": _nome, "trap": trap, "peso_atual": None, "runs": runs,
                    "brt": brt, "brt_txt": brt_txt, "odds_pre": str(rn.get("forecast") or ""),
                    "trainer": str(rn.get("trainer") or rn.get("trainerName") or ""), "topspeed": _f(rn.get("topspeed") if rn.get("topspeed") is not None else rn.get("topSpeed")),
                    "form_str": str(rn.get("form") or rn.get("formFigs") or ""), "sv": _sv.get(trap) or {},
                    "idade_m": _idade_meses(rn.get("age")), "carr_vit": _int(rn.get("wins")), "carr_corr": _int(rn.get("runs")),
                    "rating_rp": _f(rn.get("rating")), "stars_rp": _int(rn.get("stars")),
                    "reserva": bool(rn.get("reserve") or rn.get("spare"))})
    if not out:
        raise RuntimeError("cartão sem galgos (todas as pistas vagas)")
    existentes = {d["trap"] for d in out}
    for tp in range(1, 7):
        if tp not in existentes:
            out.append({"name": "vacant", "trap": tp, "peso_atual": None, "runs": []})
    out.sort(key=lambda x: x["trap"])
    pista = ""
    m = re.search(r'"trackName":"([^"]+)"', p)
    if m:
        pista = m.group(1)
    hora = ""
    m = re.search(r'"startsAt":"[^"]*?(\d{2}:\d{2})', p) or re.search(r'"off":"(\d{1,2}:\d{2})"', p)
    meta_info = {"pista": pista, "hora": _hhmm(hora) or "", "race": meta.get("num", ""), "classe": meta.get("grade", ""),
                 "post_pick": "", "going": "NORMAL", "dist": float(meta.get("dist") or 0)}
    return out, {"r_date": r_date, "raw_first": runners[0]}, meta_info


# ---------------------------------------------------------------- pré-corrida (coletor): só cartão + Smart View, sem as fichas dos galgos
def pre_corrida_novo(race_id, r_date, slug, get):
    """2 pedidos (cartão e Smart View). Devolve {trap: {odds_pre, treinador, topspeed, form_str, idade_m, carr_vit, carr_corr, rating_rp, stars_rp, sv}}.
    Levanta erro com o motivo se o cartão não vier (o chamador trata o 580)."""
    r = get(f"{BASE}/racecards/{r_date}/{slug}/{race_id}")
    if r is None or r.status_code != 200:
        raise RuntimeError(f"cartão: status {r.status_code if r is not None else 'sem resposta'}")
    p = payload(r.text or "")
    cand = [a for a in todos_arrays(p, "runners") if a and isinstance(a[0], dict)]
    if not cand:
        raise RuntimeError("cartão sem lista de galgos (runners)")
    runners = max(cand, key=lambda a: (sum(1 for x in a if isinstance(x, dict) and x.get("dogName")),
                                       sum(1 for x in a if isinstance(x, dict) and x.get("bestTime")), len(a)))
    sv = smart_view_novo(race_id, r_date, slug, get)
    out = {}
    for rn in runners:
        if not isinstance(rn, dict) or rn.get("vacant") or not rn.get("dogId"):
            continue
        trap = _int(rn.get("trap")) or 0
        if not trap:
            continue
        out[str(trap)] = {"nome": str(rn.get("dogName") or ""), "odds_pre": str(rn.get("forecast") or ""),
                          "treinador": str(rn.get("trainer") or rn.get("trainerName") or ""),
                          "topspeed": _f(rn.get("topspeed") if rn.get("topspeed") is not None else rn.get("topSpeed")),
                          "form_str": str(rn.get("form") or rn.get("formFigs") or ""), "idade_m": _idade_meses(rn.get("age")),
                          "carr_vit": _int(rn.get("wins")), "carr_corr": _int(rn.get("runs")),
                          "rating_rp": _f(rn.get("rating")), "stars_rp": _int(rn.get("stars")), "sv": sv.get(trap) or {}}
    if not out:
        raise RuntimeError("cartão sem galgos")
    return out


# ---------------------------------------------------------------- resultado
_RE_LINHA = re.compile(
    r"^(\d{1,2})(?:st|nd|rd|th)\s+([1-6])\s+(.+?)\s+((?:\d+/\d+|\d+\.\d+|evens?|evs)[A-Za-z]{0,2})\s+(?:(\S+)\s+)?(\d{2}\.\d{2})\s+(\d\.\d{2})\s*(.*)$",
    re.I)
_RE_LINHA_MIN = re.compile(r"^(\d{1,2})(?:st|nd|rd|th)\s+([1-6])\s+(.+?)\s+((?:\d+/\d+|\d+\.\d+|evens?|evs)[A-Za-z]{0,2})\b(.*)$", re.I)


def ler_resultado(h):
    """Texto da página de resultado -> [{pos, trap, nome, sp, tempo, margem, coment, bends, split}]."""
    t = texto(h)
    i = t.find("Finishing order")
    seg = t[i:] if i >= 0 else t
    pedacos = re.split(r"(?=\b\d{1,2}(?:st|nd|rd|th)\s+[1-6]\s+[A-Za-z])", seg)
    linhas, vistos = [], set()
    for ped in pedacos:
        ped = ped.strip()
        m = _RE_LINHA.match(ped)
        if m:
            pos, trap, nome, sp, dist, calc, sect, resto = m.groups()
            rem = ""
            mr = re.search(r"Sect\s+\d\.\d{2}\s+(.*)$", resto)
            if mr:
                rem = re.split(r"\s(?:Tricast|Forecast|Trifecta|Smart View|Race comments)\b", mr.group(1))[0].strip()[:170]
            lin = {"pos": int(pos), "trap": int(trap), "nome": nome.strip(), "sp": sp.upper() if sp[-1:].islower() else sp,
                   "tempo": float(calc), "margem": (dist or "").strip(), "coment": rem, "bends": "", "split": float(sect)}
        else:
            m2 = _RE_LINHA_MIN.match(ped)
            if not m2:
                continue
            pos, trap, nome, sp, resto = m2.groups()
            lin = {"pos": int(pos), "trap": int(trap), "nome": nome.strip(), "sp": sp, "tempo": None, "margem": "",
                   "coment": "", "bends": "", "split": None}
        if lin["trap"] in vistos:
            continue
        vistos.add(lin["trap"])
        linhas.append(lin)
    linhas.sort(key=lambda x: x["pos"])
    return linhas


def resultado_novo(race_id, r_date, slug, get):
    r = get(f"{BASE}/results/{r_date}/{slug}/{race_id}")
    if r is None or r.status_code != 200:
        return [], f"status {r.status_code if r is not None else 'sem resposta'}"
    return ler_resultado(r.text), "ok"


# ---------------------------------------------------------------- replay
def replay_novo(race_id, get):
    """Retorna (url_do_video, detalhe). O site novo devolve direto o .m3u8 com token."""
    r = get(f"{BASE}/api/replay/{race_id}")
    if r is None:
        return "", "sem resposta"
    try:
        js = r.json()
    except Exception:
        return "", f"status {r.status_code}"
    return (js.get("url") or "", f"status {r.status_code} {str(js)[:120] if not js.get('url') else ''}")
