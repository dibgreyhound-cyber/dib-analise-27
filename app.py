# -*- coding: utf-8 -*-
"""
app.py - Lista de corridas / Filtro na barra lateral + analise e Form na pagina principal.
Usa o dib_core.py (v3) para calculo e tabelas.
Novidades desta versao:
  - Busca do resultado com track_id/r_time e varredura automatica de enderecos (o que funcionar fica salvo em endereco_resultado.json)
  - Resultado lido pelo site fecha sozinho os confrontos de AvB (sem digitar a ordem de chegada)
  - Botao "Fechar resultados pendentes" na barra lateral
  - Correcoes no texto exportado (Grades das corridas validas, Recup. sem dado, alerta de split)
"""
import re
import time
import threading
from concurrent.futures import ThreadPoolExecutor
import queue
import json
import urllib.parse
import os
import csv
from urllib.parse import quote
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
try:
    from curl_cffi import requests as curl_requests   # só usado nas consultas ao site (não é necessário para colar o Form)
except Exception:
    curl_requests = None
import streamlit as st
import streamlit.components.v1 as components

_HEADLESS = bool(os.environ.get("DIB_HEADLESS"))   # coletor.py (GitHub Actions) importa este arquivo sem a tela
if not _HEADLESS:
    st.set_page_config(page_title="DIB GREYHOUND", layout="wide", initial_sidebar_state="auto")

    # --- BLOCO PARA O GALGO CORRENDO NO STATUS DO STREAMLIT ---
    st.markdown(
        """
        <style>
        /* 1. Força a esconder qualquer ícone de esporte original */
        [data-testid="stStatusWidget"] svg {
            display: none !important;
        }

        /* 2. Adiciona o Galgo no lugar */
        [data-testid="stStatusWidget"] > div::before {
            content: "";
            display: inline-block;
            width: 32px;
            height: 32px;
            /* Silhueta de Galgo em SVG na cor cinza escuro (#31333F) */
            background-image: url('data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 104 42"><g fill="%2331333F" stroke="%2331333F" stroke-linecap="round" stroke-linejoin="round"><path stroke-width="0.4" d="M24 13 C32 9.6 44 8.8 54 8.6 C62 8.4 68 7.2 74 6 C78 5 81 4.2 84 3.8 C87 3.4 89 4 91 5 L99 9 C100.4 9.8 100.4 11 99 11.6 L94 12.4 C91 12.6 89.4 11.4 87 11.2 C83 11.6 80 13 78.4 15.6 C77.4 19.2 75 22.6 70 22.6 C65 22.6 60 20 55 18.4 C50 16.8 44 15.8 38 16 C32 16 27 16.6 24 14.8 Z"/><path stroke-width="0.3" d="M85.4 3.8 L86.4 0.6 L88.8 3.4 Z"/><path fill="none" stroke-width="2.6" d="M77 15.4 L88 18"/><path fill="none" stroke-width="1.6" d="M88 18 L98 18.6"/><path fill="none" stroke-width="2.4" d="M76 17 L85 21.6"/><path fill="none" stroke-width="1.6" d="M85 21.6 L94 22.4"/><path fill="none" stroke-width="5" d="M29 13.6 L19 19.4"/><path fill="none" stroke-width="2.4" d="M19 19.4 L10 24.6"/><path fill="none" stroke-width="1.7" d="M10 24.6 L4 26.4"/><path fill="none" stroke-width="3.8" d="M30 15.6 L23 24"/><path fill="none" stroke-width="2.2" d="M23 24 L15 30.4"/><path fill="none" stroke-width="1.7" d="M15 30.4 L8.4 32.6"/><path fill="none" stroke-width="1.2" d="M24 12.6 C18 14.2 12 15 5 13.4"/></g></svg>');
            background-size: contain;
            background-repeat: no-repeat;
            background-position: center;
            margin-right: 8px;
            vertical-align: middle;
        
            /* Animação do galgo correndo */
            animation: runDog 0.4s infinite alternate;
        }

        /* 3. Esconde os botões do canto inferior direito (Hosted with Streamlit / avatar do criador) */
        [class*="_viewerBadge_"], [class*="_profileContainer_"], [class*="viewerBadge"],
        [data-testid="appCreatorAvatar"], [data-testid="stAppViewerBadge"],
        a[href*="streamlit.io/cloud"], a[href*="share.streamlit.io/user"] {
            display: none !important;
            visibility: hidden !important;
        }

        @keyframes runDog {
            from { transform: translateX(-3px); }
            to { transform: translateX(3px); }
        }
        </style>
        """,
        unsafe_allow_html=True
    )
# --- FIM DO BLOCO DO GALGO ---

import dib_core as dib
import dib_ui
import dib_rel
import dib_colar

# True = app só para colar o Form: não consulta nenhum site (sem lista, sem coleta, sem replay).
SOMENTE_COLAR = True

BASE = "https://greyhoundbet.racingpost.com"

# [NOVO] Resultado: o site tem /results/blocks.sd e /card/blocks.sd. A pagina de resultado usa race_id + track_id + r_date + r_time.
CTRLS_RES = ("results", "result", "result-meeting", "card")
CONJ_PARAMS = (
    ("race_id", "track_id", "r_date", "r_time"),
    ("race_id", "track_id", "r_date"),
    ("race_id", "r_date"),
    ("track_id", "r_date", "r_time"),
)
BLOCOS_RES = (
    "results-dog-header%2Cresults-dog", "results-dog", "results-dog-header", "results-dog-details", "results-dog-list",
    "result-meeting-result%2Cresult-meeting-header", "race-details", "result-race", "result-dog",
    "result", "results", "meeting-result", "result-meeting-result", "race-result", "result-details", "result-list",
    "list", "header%2Clist", "header%2Cresult", "result-header%2Cresult",
    "result-pager%2Cresult-header%2Cresult-tabs%2Cresult-title%2Cresult",
    "card-pager%2Ccard-header%2Ccard-tabs%2Ccard-title%2Cresult",
)
RES_PADRAO_ARQ = "endereco_resultado.json"

# Blocos da própria ficha da corrida (card/blocks.sd com race_id): depois da corrida podem trazer posição/SP/tempo de todos os galgos.
_RMR = ["result-meeting-result", "result-meeting-header%2Cresult-meeting-result", "result-meeting-result%2Cresult-meeting-header",
        "header%2Cresult-meeting-result", "result-meeting-result%2Cheader", "result-meeting"]
CAND_CARD = (
    # página real do site: #result-meeting-result/race_id=..&track_id=..&r_date=..&r_time=..  (o endpoint que deu certo só aceita track_id+r_date+r_time)
    # config real do site (result-meeting-result): bloco "list", cacheBy race_id + track_id + r_date
    {"ctrl": "results", "params": ["race_id", "track_id", "r_date"], "blocks": "list"},
    {"ctrl": "results", "params": ["race_id", "track_id", "r_date"], "blocks": "meetingHeader%2Clist"},
    {"ctrl": "card", "params": ["race_id", "track_id", "r_date"], "blocks": "list"},
    {"ctrl": "results", "params": ["race_id", "track_id", "r_date", "r_time"], "blocks": "meetingHeader%2Cresults-meeting-pager%2Clist"},
    {"ctrl": "results", "params": ["race_id", "track_id", "r_date"], "blocks": "meetingHeader%2Cresults-meeting-pager%2Clist"},
    {"ctrl": "card", "params": ["race_id", "track_id", "r_date", "r_time"], "blocks": "list"},
    {"ctrl": "card", "params": ["race_id", "track_id", "r_date", "r_time"], "blocks": "meetingHeader%2Cresults-meeting-pager%2Clist"},
    {"ctrl": "results", "params": ["race_id", "track_id", "r_date", "r_time"], "blocks": "results-dog-header"},
    *({"ctrl": "results", "params": ["track_id", "r_date", "r_time"], "blocks": b} for b in _RMR),
    *({"ctrl": "results", "params": ["race_id", "track_id", "r_date", "r_time"], "blocks": b} for b in _RMR[:2]),
    {"ctrl": "card", "params": ["race_id", "r_date"], "blocks": "card"},
    {"ctrl": "card", "params": ["race_id", "r_date"], "blocks": "card%2Cform"},
    {"ctrl": "card", "params": ["race_id", "r_date"], "blocks": "card-header%2Ccard"},
    {"ctrl": "card", "params": ["race_id", "r_date"], "blocks": "form"},
)

KEYS = {
    "id": ["raceId", "race_id", "rid"],
    "tid": ["trackId", "track_id", "trackID"],
    "hora": ["raceDate", "offTime", "scheduledTime", "displayTime", "raceTime", "time", "startTime"],
    "pista": ["trackName", "track", "meetingName", "courseName", "venue"],
    "num": ["raceTitle", "raceNum", "raceNumber", "rNum", "number", "raceNo"],
    "grade": ["raceClass", "raceGrade", "grade", "class", "raceClassDesc"],
    "dist": ["distMetres", "distMeters", "distance", "dist", "raceDistance"],
    "clip": ["clipId", "clip_id", "videoId", "replayId"],
}
RES = {
    "nome": ["dogName", "dog_name", "name"],
    "pos": ["finishPos", "finPos", "outcomeDesc", "position", "pos", "fin", "outcome", "result",
            "finishPosition", "place", "placing", "finish", "resultPos"],
    "trap": ["trapNum", "trap", "dogTrap"],
    "sp": ["SP", "sp", "startingPrice", "fract", "price", "odds"],
    "tempo": ["calcRTimeS", "calcRTimes", "calTm", "finishTime", "winnersTimeS", "winTime", "time"],
    "margem": ["rpDistDesc", "distBtn", "by", "beatenDistance"],
    "coment": ["closeUpCmnt", "comment", "cmnt", "commentary", "description"],
    "split": ["sectionalTime", "sectionalTimeS", "split", "splitTime", "sectional"],
}


# ---------------------------------------------------------------- conexao com o site (CURL_CFFI LIMPO)
if not hasattr(dib, "HTTP_LOG"): dib.HTTP_LOG = []   # últimas respostas do site para a thread de fundo (diagnóstico do Acompanhamento)


class _Http:
    """Conexão com o site. Várias sessões em reserva (uma por pedido simultâneo): as fichas dos galgos e o pré-carregamento
    pedem em paralelo, e uma sessão do curl_cffi não deve atender duas threads ao mesmo tempo."""
    MAX_RESERVA = 6

    def __init__(self):
        self.pool = queue.LifoQueue()
        self.ultimo_status = None
        self.lock = threading.Lock()
        self.ult_pedido = 0.0
        self.pool.put(self._criar(aquecer=False))      # a 1ª sessão é aquecida no 1º pedido (como antes)
        self.pronto = False

    @staticmethod
    def _criar(aquecer=True):
        # O impersonate="chrome120" já cuida de todo o disfarce de TLS e User-Agent perfeitamente
        if curl_requests is None:      # app só de colar o Form: sessão simples, nunca usada para consultar o site
            import requests as _rq
            s = _rq.Session()
        else:
            s = curl_requests.Session(impersonate="chrome120")
        s.headers.update({"Accept": "application/json, text/plain, */*", "Accept-Language": "en-GB,en-US;q=0.9,en;q=0.8",
                          "Referer": BASE + "/", "Origin": BASE})
        if aquecer:
            try:
                s.get(BASE + "/", timeout=10)     # visita a home primeiro para pegar os cookies de sessão do WAF
            except Exception:
                pass
        return s

    def _emprestar(self):
        try:
            s = self.pool.get_nowait()
        except queue.Empty:
            return self._criar(aquecer=True)
        if not self.pronto:
            self.pronto = True
            try:
                s.get(BASE + "/", timeout=10)
                time.sleep(0.3)
            except Exception:
                pass
        return s

    def _devolver(self, s):
        if self.pool.qsize() < self.MAX_RESERVA:
            self.pool.put(s)

    def get(self, url, headers=None, timeout=15):
        # ritmo: no mínimo 0,15 s entre o INÍCIO de dois pedidos (antes 0,5 s; o pedido em si roda fora do lock, então as fichas dos galgos vão em paralelo)
        with self.lock:
            esp = 0.15 - (time.time() - self.ult_pedido)
            if esp > 0:
                time.sleep(esp)
            self.ult_pedido = time.time()
        r = self._get(url, headers=headers, timeout=timeout)
        self.ultimo_status = getattr(r, "status_code", None)
        return r

    def _get(self, url, headers=None, timeout=15):
        s = self._emprestar()
        try:
            try:
                r = s.get(url, headers=headers, timeout=timeout)
            except Exception as ex_:
                if threading.current_thread().name == "acompanhamento":
                    dib.HTTP_LOG.append((time.time(), re.sub(r"^https?://[^/]+", "", url)[:70], "erro: " + str(ex_)[:60]))
                    del dib.HTTP_LOG[:-25]
                return None

            if r.status_code in (580, 503):
                # sessão recusada pelo site: sessão nova (cookies e conexão novos) e tenta de novo; se ainda recusar, espera mais e tenta uma última vez
                for espera in (1.5, 7.0):
                    try:
                        time.sleep(espera)
                        s = self._criar(aquecer=True)
                        r = s.get(url, headers=headers, timeout=timeout)
                        if r.status_code not in (580, 503):
                            break
                    except Exception:
                        pass
            if r.status_code in (403, 406, 429):
                time.sleep(2)
                url_retry = url + ("&" if "?" in url else "?") + f"_={int(time.time()*1000)}"
                try:
                    r = s.get(url_retry, headers=headers, timeout=timeout)
                except Exception:
                    pass

            try:
                if threading.current_thread().name == "acompanhamento":
                    dib.HTTP_LOG.append((time.time(), re.sub(r"^https?://[^/]+", "", url)[:70], getattr(r, "status_code", "sem resposta")))
                    del dib.HTTP_LOG[:-25]
            except Exception:
                pass
            return r
        finally:
            self._devolver(s)


class _Roteador:
    """Duas conexões separadas com o site: uma para você (telas) e outra para a thread de fundo do acompanhamento.
    Assim uma não derruba a sessão da outra quando o Racing Post limita os pedidos (HTTP 580)."""
    def __init__(self):
        self.usuario = _Http()
        self.fundo = _Http()

    def get(self, url, headers=None, timeout=15):
        if threading.current_thread().name == "acompanhamento":
            return self.fundo.get(url, headers=headers, timeout=timeout)
        return self.usuario.get(url, headers=headers, timeout=timeout)


@st.cache_resource
def http():
    return _Roteador()


dib.requests = http()

# ---------------------------------------------------------------- numeros dos galgos
BADGE_STYLE = {
    1: "background:#d62828;color:#fff;",
    2: "background:#1d4ed8;color:#fff;",
    3: "background:#fff;color:#000;border:1px solid #000;",
    4: "background:#111;color:#fff;border:1px solid #444;",
    5: "background:#f97316;color:#fff;",
    6: "background:repeating-linear-gradient(90deg,#111 0 4px,#fff 4px 8px);color:#e11;"
       "text-shadow:0 0 2px #fff,0 0 2px #fff,0 0 2px #fff;",
}


def badge(t):
    try: t = int(t)
    except Exception: return ""
    return (f"<span style='display:inline-block;min-width:24px;height:24px;line-height:24px;text-align:center;"
            f"border-radius:4px;font-weight:700;font-size:16px;vertical-align:middle;{BADGE_STYLE.get(t, '')}'>{t}</span>")


class _St:
    def __getattr__(self, n): return getattr(st, n)
    def markdown(self, body, *a, **k):
        k.setdefault("unsafe_allow_html", True)
        return st.markdown(body, *a, **k)


dib.st = _St()
dib.TRAP_EMOJI = {t: badge(t) for t in range(1, 7)}
dib.trap_label = lambda d: badge(d["trap"])


# ---------------------------------------------------------------- botao copiar (JavaScript)
def botao_copiar(texto):
    texto_js = json.dumps(texto)

    html = f"""
    <html>
    <head>
    <style>
    .copy-btn {{
        background-color: #ff4b4b;
        color: white;
        border: none;
        padding: 12px 20px;
        border-radius: 8px;
        cursor: pointer;
        font-size: 16px;
        font-weight: bold;
        width: 100%;
        transition: 0.2s;
    }}
    .copy-btn:active {{ background-color: #cc0000; }}
    </style>
    </head>
    <body>
    <button class="copy-btn" id="copyBtn">📋 Copiar Análise para o Chat</button>
    <script>
    const textToCopy = {texto_js};
    document.getElementById("copyBtn").addEventListener("click", async () => {{
        try {{
            await navigator.clipboard.writeText(textToCopy);
            document.getElementById("copyBtn").innerText = "✅ Texto Copiado! Cole no Chat.";
            document.getElementById("copyBtn").style.backgroundColor = "#28a745";
            setTimeout(() => {{
                document.getElementById("copyBtn").innerText = "📋 Copiar Análise para o Chat";
                document.getElementById("copyBtn").style.backgroundColor = "#ff4b4b";
            }}, 4000);
        }} catch (err) {{
            document.getElementById("copyBtn").innerText = "❌ Erro (Copie manualmente abaixo)";
            document.getElementById("copyBtn").style.backgroundColor = "#ff9800";
        }}
    }});
    </script>
    </body>
    </html>
    """
    components.html(html, height=65)


# ---------------------------------------------------------------- leitura de JSON
def _get(d, k, tabela=KEYS):
    for key in tabela[k]:
        if key in d and d[key] not in (None, "", {}, []):
            return d[key]
    return None






def achar_resultados(obj, race_id=None):
    """Lê as linhas de resultado. Se race_id for dado e o JSON trouxer o encontro inteiro (várias corridas), guarda só as linhas
    cuja corrida (raceId na própria linha, num dict pai ou numa chave numérica do dict pai) é a pedida."""
    achados = {}
    rid_alvo = str(race_id) if race_id else None

    def walk(o, rid):
        if isinstance(o, dict):
            r_own = o.get("raceId", o.get("race_id"))
            if r_own not in (None, ""): rid = str(r_own)
            nome = _get(o, "nome", RES)
            m = re.search(r"\d+", str(_get(o, "pos", RES) or ""))
            if isinstance(nome, str) and m and 1 <= int(m.group()) <= 8:
                t = re.search(r"\d+", str(_get(o, "trap", RES) or ""))
                achados[(rid, nome)] = {
                    "pos": int(m.group()), "trap": int(t.group()) if t else None, "nome": nome, "rid": rid,
                    "sp": str(_get(o, "sp", RES) or ""), "tempo": str(_get(o, "tempo", RES) or ""),
                    "margem": str(_get(o, "margem", RES) or ""), "coment": str(_get(o, "coment", RES) or ""),
                    "split": dib.to_float(_get(o, "split", RES)),
                    "dog_id": str(o.get("dogId", "") or ""),
                }
                # winnersTimeS é o tempo do VENCEDOR (vem repetido em todos): só vale para o 1º
                wt = str(o.get("winnersTimeS", "") or "")
                if wt and achados[(rid, nome)]["tempo"] == wt and int(m.group()) != 1:
                    achados[(rid, nome)]["tempo"] = ""
            for k, v in o.items():
                walk(v, str(k) if re.fullmatch(r"\d{6,}", str(k)) else rid)
        elif isinstance(o, list):
            for v in o: walk(v, rid)

    walk(obj, None)
    linhas = list(achados.values())
    if rid_alvo and any(l["rid"] for l in linhas):
        linhas = [l for l in linhas if l["rid"] == rid_alvo]   # só a corrida pedida (sem misturar o encontro todo)
    return sorted(linhas, key=lambda x: x["pos"])


def _chaves(js):
    if not isinstance(js, dict): return f"({type(js).__name__} com {len(js) if hasattr(js, '__len__') else '?'} itens)"
    return ", ".join(f"{k}{'(erro)' if isinstance(v, dict) and 'errorCode' in v else ''}" for k, v in js.items())[:90]










def _gravar_padrao(p):
    try:
        with open(RES_PADRAO_ARQ, "w", encoding="utf-8") as f:
            json.dump(p, f)
    except Exception:
        pass


def _url_res(ctrl, params, blocos, race_id, data_str, track_id, r_time):
    vals = {"race_id": race_id, "track_id": track_id, "r_date": data_str, "r_time": r_time}
    if any(not vals.get(k) for k in params):
        return None
    q = "&".join(f"{k}={quote(str(vals[k]), safe='')}" for k in params)
    return f"{BASE}/{ctrl}/blocks.sd?{q}&blocks={blocos}"


def _testar_url(u):
    time.sleep(0.2)
    r = http().get(u, timeout=10)
    js, resposta = None, ""
    if r is not None and r.status_code == 200:
        try:
            js = r.json()
        except Exception:
            resposta = r.text[:90].replace("\n", " ")
    return (r.status_code if r is not None else "Erro"), js, resposta


def _linhas_da_corrida(js, race_id):
    """Lê as posições da corrida pedida; se o JSON trouxer o encontro inteiro, filtra pelo race_id."""
    linhas = achar_resultados(js, race_id)
    if len(linhas) >= 2:
        return linhas
    alvo = _corrida_no_json(js, race_id)
    return achar_resultados(alvo, race_id) if alvo is not None else []


def varredura_resultado(race_id, data_str, track_id, r_time, completo=False, extras=(), limite_s=170):
    """Testa combinações de endereço/bloco. Procura o endereço que devolve o campo COMPLETO da corrida (>= 4 galgos, de preferência
    com tempo/SP); se só achar o top 3 (lista do encontro), devolve esse como reserva.
    Retorna (testes, padrao, linhas). padrao = {'ctrl','params','blocks'}."""
    prio = ["list", "meetingHeader%2Clist", "result-meeting-result", "result-meeting-result%2Cresult-meeting-header", "result-meeting-header%2Cresult-meeting-result"]
    blocos = prio + [b for b in list(extras) + list(BLOCOS_RES) if b not in prio]
    if completo:
        # pagina real do site: #result-meeting-result/race_id&track_id&r_date&r_time -> testa primeiro esse conjunto completo
        combos = [(ctrl, ps) for ps in CONJ_PARAMS for ctrl in CTRLS_RES]
        combos.sort(key=lambda x: (x[1] != CONJ_PARAMS[1], x[0] != "results"))
    else:
        combos = [("results", CONJ_PARAMS[0]), ("results", CONJ_PARAMS[2])]
    testes, t0 = [], time.time()
    melhor = (None, [])  # (padrao, linhas) com mais linhas
    if completo:   # candidatos baseados na config real do site primeiro (inclui /card/ com bloco list)
        for pad in CAND_CARD[:8]:
            u = _url_res(pad["ctrl"], tuple(pad["params"]), pad["blocks"], race_id, data_str, track_id, r_time)
            if not u:
                continue
            status, js, resposta = _testar_url(u)
            linhas = _linhas_da_corrida(js, race_id) if js is not None else []
            testes.append({"Status": status, "Galgos": len(linhas), "Chaves": _chaves(js) if js is not None else "",
                           "Amostra": (str(js)[:600] if js not in (None, [], {}) else resposta), "Endereço": u.replace(BASE, "")})
            if len(linhas) > len(melhor[1]):
                melhor = (dict(pad), linhas)
            if len(linhas) >= 4 and any(l.get("tempo") or l.get("sp") for l in linhas):
                return testes, dict(pad), linhas
    for ctrl, ps in combos:
        for b in blocos:
            if time.time() - t0 > limite_s:
                return testes, melhor[0], melhor[1]
            u = _url_res(ctrl, ps, b, race_id, data_str, track_id, r_time)
            if not u:
                continue
            status, js, resposta = _testar_url(u)
            linhas = _linhas_da_corrida(js, race_id) if js is not None else []
            testes.append({"Status": status, "Galgos": len(linhas),
                           "Chaves": _chaves(js) if js is not None else "",
                           "Amostra": (str(js)[:140] if js not in (None, [], {}) else resposta),
                           "Endereço": u.replace(BASE, "")})
            if len(linhas) > len(melhor[1]):
                melhor = ({"ctrl": ctrl, "params": list(ps), "blocks": b}, linhas)
            completo_ok = len(linhas) >= 4 and any(l.get("tempo") or l.get("sp") for l in linhas)
            if completo_ok:
                return testes, {"ctrl": ctrl, "params": list(ps), "blocks": b}, linhas
    return testes, melhor[0], melhor[1]




def _form_fresco(race_id, data_str):
    """Form sem cache (o resultado só aparece nele depois da corrida; o cache de 5 min poderia devolver a versão antiga)."""
    try:
        r = http().get(f"{BASE}/card/blocks.sd?race_id={race_id}&r_date={data_str}&blocks=form", timeout=15)
        if r is not None and r.status_code == 200:
            return r.json().get("form", {}).get("dogs", [])
    except Exception:
        pass
    return []


















# ---------------------------------------------------------------- acompanhamento: análise + resultado, corrida a corrida
ACOMP_ARQ = "acompanhamento.json"
ACOMP_ESPERA = 10          # minutos depois da largada até o Racing Post liberar o resultado


def _aco_ler():
    try:
        with open(ACOMP_ARQ, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _aco_gravar(dados):
    try:
        with open(ACOMP_ARQ, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, default=lambda o: float(o) if hasattr(o, "__float__") else str(o))
    except Exception:
        pass




def _aco_devida(c, data_str):
    """True se a corrida já passou da largada + ACOMP_ESPERA minutos (hora do Reino Unido)."""
    agora = agora_uk()
    hoje = agora.strftime("%Y-%m-%d")
    if data_str < hoje:
        return True
    if data_str > hoje:
        return False
    try:
        h, m = [int(x) for x in str(c.get("hora", "")).split(":")[:2]]
    except Exception:
        return False
    return h * 60 + m + ACOMP_ESPERA <= agora.hour * 60 + agora.minute


def _aco_analisar(c, data_str, cache=None):
    """Analisa a corrida só com corridas anteriores ao dia (sem enxergar o resultado) e devolve a entrada para guardar."""
    p = preparar(c["id"], data_str, c, "", "", "", so_antes=True, silencioso=True, cache=cache)
    if cache is not None:
        cache.clear()      # não acumula memória: a análise já foi feita
    if not p or not p["rank"]:
        return None
    rank = [{"trap": d["trap"], "name": d["name"], "overall": d.get("overall") or 0.0, "pos": d.get("pos") or 9,
             "p_vit": d.get("p_vit"), "perfil": d.get("perfil"), "pts": dict(d.get("pts") or {}), "leit": d.get("leit")}
            for d in p["rank"] if d.get("name") != "vacant"]
    avbs = []
    for it in (p["s1"] or []):
        V, D, n = it[0], it[1], it[2]
        meta = dib.AVB_META.get((V["name"], D["name"])) or ("AVB", n, False, 1, {})
        fl = meta[4] if len(meta) > 4 else {}
        avbs.append({"vt": V["trap"], "vn": V["name"], "dt": D["trap"], "dn": D["name"], "n": n,
                     "tipo": dib.avb_info(V, D)[1], "chance": dib.avb_info(V, D)[2], "p_tempo": dib.avb_info(V, D)[3]})
    return {"id": c["id"], "hora": c.get("hora", ""), "pista": c.get("pista", ""), "num": c.get("num", ""),
            "grade": c.get("grade", ""), "dist": int(p["dist"]), "rank": rank, "avbs": avbs, "real": [],
            "leitura": (p["ctx"].get("leitura") if p.get("ctx") else None)}


def _aco_resultado(c, data_str):
    # 1) Form dos galgos (1 requisição, traz os 6); 2) só se vier incompleto, os endereços de resultado (reserva)
    linhas_ = _resultado_do_form(c["id"], data_str, fresco=True)
    if len(linhas_) < 4:
        try:
            l2, _, _ = buscar_resultado(c["id"], data_str, c.get("tid", ""), c.get("hora", ""))
            if len(l2 or []) > len(linhas_):
                linhas_ = l2
        except Exception:
            pass
    real = [{"pos": l.get("pos"), "trap": l.get("trap"), "nome": l.get("nome"), "sp": l.get("sp"), "tempo": l.get("tempo"),
             "margem": l.get("margem"), "coment": l.get("coment"), "bends": l.get("bends", ""), "split": l.get("split")} for l in (linhas_ or []) if l.get("pos")]
    if real:
        _fechar_confrontos(data_str, linhas_)     # fecha também os confrontos no log de AvBs e do Overall
    return real


PRE_JANELA = (2, 30)      # minutos antes da largada em que o coletor guarda o cartão e a Smart View (odds, treinador, Smart View, idade...)


def _min_ate_largada(c, data_str):
    """Minutos até a largada (hora do Reino Unido, como em _aco_devida). None se não for hoje ou se a hora não for legível."""
    agora = agora_uk()
    if data_str != agora.strftime("%Y-%m-%d"):
        return None
    try:
        h, m = [int(x) for x in str(c.get("hora", "")).split(":")[:2]]
    except Exception:
        return None
    return h * 60 + m - (agora.hour * 60 + agora.minute)


def pre_passo(corridas, data_str, arq, max_n=2, pausa=4.0):
    """Coletor: antes de cada largada (PRE_JANELA) guarda em `arq` (pre_corrida.json) o que só existe ANTES da corrida: a odd, o treinador,
    o Topspeed, o form, a idade, o rating e a Smart View. Quando a corrida é analisada (depois da largada), o dib_core junta isso ao CSV.
    2 pedidos por corrida; no máximo `max_n` corridas por chamada. Devolve {"feitos", "msg", "freio"}; "freio" = o site recusou (580/429)."""
    try:
        with open(arq, encoding="utf-8") as f:
            store = json.load(f)
    except Exception:
        store = {}
    agora_ts = time.time()
    hoje = agora_uk().date()
    for k in list(store):                                   # guarda só os últimos 3 dias
        try:
            if (hoje - datetime.strptime(str(store[k].get("dia", "")), "%Y-%m-%d").date()).days > 3:
                del store[k]
        except Exception:
            del store[k]
    devidas = []
    for c in sorted(corridas, key=lambda x: (x.get("hora", ""), x.get("pista", ""))):
        mins = _min_ate_largada(c, data_str)
        if mins is None or not (PRE_JANELA[0] <= mins <= PRE_JANELA[1]) or c.get("feita"):
            continue
        e = store.get(str(c["id"])) or {}
        if e.get("dogs") or e.get("tent", 0) >= 3 or e.get("prox", 0) > agora_ts:
            continue
        devidas.append((mins, c))
    devidas.sort(key=lambda x: x[0])                        # quem larga primeiro vem primeiro
    feitos, msgs, freio = 0, [], False
    for mins, c in devidas[:max_n]:
        rot = f"{c.get('hora', '')} {c.get('pista', '')}"
        try:
            dogs = dib_site.pre_corrida_novo(c["id"], data_str, c["slug"], _gt_com(http()))
            store[str(c["id"])] = {"dia": data_str, "pista": c.get("pista", ""), "hora": c.get("hora", ""), "em": agora_uk().strftime("%Y-%m-%d %H:%M"),
                                   "dogs": dogs}
            feitos += 1
            n_sv = sum(1 for d in dogs.values() if d.get("sv"))
            n_od = sum(1 for d in dogs.values() if d.get("odds_pre"))
            msgs.append(f"pré-corrida {rot} (larga em {mins} min): {len(dogs)} galgos, {n_od} com odd, {n_sv} com Smart View")
        except Exception as ex:
            e = store.get(str(c["id"])) or {"dia": data_str}
            e["tent"] = e.get("tent", 0) + 1
            e["prox"] = agora_ts + 120
            store[str(c["id"])] = e
            txt = str(ex)
            msgs.append(f"pré-corrida {rot}: falhou ({txt[:80]})")
            if "580" in txt or "429" in txt:
                freio = True
                break
        if feitos < max_n:
            time.sleep(pausa)
    try:
        tmp = arq + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(store, f, ensure_ascii=False)
        os.replace(tmp, arq)
    except Exception as ex:
        msgs.append(f"pré-corrida: não consegui gravar ({type(ex).__name__})")
    return {"feitos": feitos, "msg": " | ".join(msgs), "freio": freio}


def acomp_backfill(dias_min=3, dias_max=12, max_n=1):
    """Completa as posições 4º-6º de corridas antigas. O resultado do site só traz o top 3; as posições dos outros galgos só
    chegam ao Form dos galgos uns 3 dias depois. Volta nessas corridas (1 pedido por corrida, no máx. 4 vezes, 1x por dia),
    troca o resultado pelo completo e fecha os AvBs que ficaram sem desfecho. Devolve {"msg"} ou None se não há nada a fazer."""
    dados = _aco_ler()
    agora = time.time()
    hoje = agora_uk().date()
    feitos = 0
    for data_str in sorted(dados.keys(), reverse=True):
        try:
            idade = (hoje - datetime.strptime(data_str, "%Y-%m-%d").date()).days
        except Exception:
            continue
        if idade < dias_min or idade > dias_max:
            continue
        for rid, e in (dados[data_str] or {}).items():
            if not isinstance(e, dict) or not e.get("real") or not e.get("rank"):
                continue
            if len(e["real"]) >= len(e["rank"]) or e.get("bf_tent", 0) >= 4 or e.get("bf_prox", 0) > agora:
                continue
            e["bf_tent"] = e.get("bf_tent", 0) + 1
            e["bf_prox"] = agora + 20 * 3600
            try:
                novo = _resultado_do_form(rid, data_str, fresco=True) or []
            except Exception:
                novo = []
            antes = len(e["real"])
            if len(novo) > antes:
                antigos = {l.get("trap"): l for l in e["real"]}
                completo = []
                for l in novo:
                    a_ = antigos.get(l.get("trap")) or {}
                    for k_ in ("coment", "bends", "sp", "tempo", "margem", "split"):
                        if not l.get(k_) and a_.get(k_): l[k_] = a_[k_]
                    completo.append({"pos": l.get("pos"), "trap": l.get("trap"), "nome": l.get("nome"), "sp": l.get("sp"), "tempo": l.get("tempo"),
                                     "margem": l.get("margem"), "coment": l.get("coment"), "bends": l.get("bends", ""), "split": l.get("split")})
                e["real"] = completo
                _fechar_confrontos(data_str, novo)
            _aco_gravar(dados)
            feitos += 1
            return {"msg": f"{data_str} {e.get('hora', '')} {e.get('pista', '')}: posições completadas ({antes} -> {len(e['real'])} de {len(e['rank'])})"
                           if len(e["real"]) > antes else
                           f"{data_str} {e.get('hora', '')} {e.get('pista', '')}: o site ainda não publicou as posições 4º-6º (tentativa {e['bf_tent']}/4)"}
    return None


def acomp_passo(corridas, data_str, cache=None):
    """Faz UM passo: analisa uma corrida que já passou da largada + 10 min, ou busca o resultado de uma já analisada.
    Devolve {"msg", "espera" (segundos até o próximo passo; None = tudo concluído)}."""
    dados = _aco_ler()
    est = dados.setdefault(data_str, {})
    agora = time.time()
    ordem = sorted(corridas, key=lambda c: (c.get("hora", ""), c.get("pista", "")))
    devidas = [c for c in ordem if _aco_devida(c, data_str)]
    pend = [c for c in devidas if not (est.get(c["id"]) or {}).get("real")]
    futuras = len(ordem) - len(devidas)
    prontas = [c for c in pend if (est.get(c["id"]) or {}).get("prox", 0) <= agora]
    prontas.sort(key=lambda c: (est.get(c["id"]) or {}).get("tent", 0))      # quem já falhou várias vezes vai para o fim da fila (não trava as outras)
    if not prontas:
        # Complemento: o site so publica remarks/bends da corrida horas depois. Volta (ate 4x, de 3 em 3 h) em corridas ja com resultado,
        # com 3 h ou mais desde a largada, para preencher comentario e curvas reais (leitura de transito/largada).
        for c in ordem:
            e = est.get(c["id"]) or {}
            if not e.get("real"):
                continue
            n_run = len(e.get("rank") or [])
            if any(l.get("coment") or l.get("bends") for l in e["real"]) and len(e["real"]) >= n_run:
                continue          # já tem remarks/curvas e todas as posições
            if e.get("comp_tent", 0) >= 4 or e.get("comp_prox", 0) > agora:
                continue
            try:
                h_, m_ = [int(x) for x in str(c.get("hora", "")).split(":")[:2]]
            except Exception:
                continue
            if data_str >= agora_uk().strftime("%Y-%m-%d") and (h_ * 60 + m_ + 180 > agora_uk().hour * 60 + agora_uk().minute):
                continue
            e["comp_tent"] = e.get("comp_tent", 0) + 1
            e["comp_prox"] = agora + 3 * 3600
            try:
                novo = _aco_resultado(c, data_str)
            except Exception:
                novo = []
            if len(novo or []) > len(e["real"]):          # o site publicou mais posições (4-6): troca, mantendo o que já tinha
                antigos = {l.get("trap"): l for l in e["real"]}
                for l in novo:
                    a_ = antigos.get(l.get("trap")) or {}
                    for k_ in ("coment", "bends", "sp", "tempo", "margem", "split"):
                        if not l.get(k_) and a_.get(k_): l[k_] = a_[k_]
                e["real"] = novo
            por_trap = {l.get("trap"): l for l in novo or []}
            for l in e["real"]:
                n_ = por_trap.get(l.get("trap")) or {}
                if n_.get("coment") and not l.get("coment"): l["coment"] = n_["coment"]
                if n_.get("bends") and not l.get("bends"): l["bends"] = n_["bends"]
            est[c["id"]] = e
            _aco_gravar(dados)
            ok_ = any(l.get("coment") or l.get("bends") for l in e["real"])
            return {"msg": f"{c.get('hora', '')} {c.get('pista', '')}: analisada (remarks " + ("completados" if ok_ else "ainda não publicados") + f"; {len(e['real'])} posições)", "espera": 30}
        if pend:
            return {"msg": f"{len(pend)} corrida(s) esperando o site liberar o resultado ou a nova tentativa.", "espera": 45}
        if futuras:
            return {"msg": f"Tudo em dia. {futuras} corrida(s) ainda vão acontecer; verifico de novo em 1 minuto.", "espera": 60}
        return {"msg": "✅ Todas as corridas do dia foram analisadas e têm resultado.", "espera": None}
    c = prontas[0]
    rot = f"{c.get('hora', '')} {c.get('pista', '')}"
    e = est.get(c["id"]) or {}
    if not e.get("rank"):
        try:
            novo = _aco_analisar(c, data_str, cache)
        except Exception:
            novo = None
        if not novo:
            est[c["id"]] = {"id": c["id"], "hora": c.get("hora", ""), "pista": c.get("pista", ""), "tent": e.get("tent", 0) + 1,
                            "prox": agora + min(14400, 600 * (e.get("tent", 0) + 1) ** 2), "falha": getattr(dib, "ULTIMO_ERRO_EXTRAIR", [""])[0] or "sem dados"}
            _aco_gravar(dados)
            return {"msg": f"Não consegui analisar {rot} ({est[c['id']]['falha']}). O site está limitando (580); espero mais tempo antes de tentar de novo.", "espera": 180, "falha": True}
        e = novo
    real = _aco_resultado(c, data_str)
    e["tent"] = e.get("tent", 0) + 1
    if real:
        e["real"] = real
        e.pop("prox", None)
    else:
        e["prox"] = agora + (300 if e["tent"] < 4 else (1800 if e["tent"] < 8 else 10800))      # resultado ainda não liberado: tenta de novo em 5 min
    est[c["id"]] = e
    _aco_gravar(dados)
    return {"msg": f"{rot}: analisada" + (" e com resultado." if real else "; resultado ainda não liberado (tento de novo em 5 min)."), "espera": 30}


# ---------------------------------------------------------------- thread de fundo: acompanha o dia sozinha, com ou sem tela aberta
def _worker_loop(estado):
    while True:
        espera = 30
        try:
            if estado.get("ligado", True) and time.time() - estado.get("uso", 0) < 60:
                estado["msg"] = "Em pausa enquanto você usa o app (volta sozinho 1 minuto depois do último toque)."
                espera = 15
            elif estado.get("ligado", True) and time.time() < estado.get("ate", 0):
                estado["msg"] = f"Freio ativo: o site recusou várias vezes seguidas; volto às {datetime.fromtimestamp(estado['ate']).strftime('%H:%M')} (hora do servidor)."
                espera = 60
            elif estado.get("ligado", True):
                hoje = agora_uk()
                data_str = hoje.strftime("%Y-%m-%d")
                # hoje primeiro; quando não há nada pronto hoje, recupera ontem e os dias pedidos em "Coletar este dia também"
                datas = [data_str, (hoje - timedelta(days=1)).strftime("%Y-%m-%d")] + sorted(estado.get("extras", []), reverse=True)
                datas = list(dict.fromkeys(datas))
                ps = estado.get("pistas") or []
                espera, r_hoje, fez = 120, None, False
                for d_ in datas:
                    lcs = estado.setdefault("lista_cache", {})
                    lc = lcs.get(d_) or {}
                    if lc.get("corridas") and time.time() - lc.get("ts", 0) < 1800:
                        corridas = lc["corridas"]          # a lista do dia não muda: busca no máximo a cada 30 min (menos pedidos ao site)
                    else:
                        corridas = buscar_lista(d_, "")[0] or []
                        if corridas:
                            lcs[d_] = {"corridas": corridas, "ts": time.time()}
                    corridas = [c for c in corridas if not ps or c["pista"] in ps]
                    if not corridas:
                        if d_ == data_str:
                            estado["msg"] = "Lista de corridas do dia indisponível; tento de novo em 2 minutos."
                        continue
                    r = acomp_passo(corridas, d_, estado["cache"])
                    if d_ == data_str:
                        r_hoje = r
                    if ": analisada" in r["msg"] or r.get("falha"):      # houve trabalho real neste dia: usa este passo
                        estado["msg"] = (f"[{d_}] " if d_ != data_str else "") + r["msg"]
                        estado.setdefault("log", []).append((time.time(), f"[{d_}] " + r["msg"]))
                        del estado["log"][:-20]
                        # ritmo adaptativo: cada recusa do site dobra a espera entre corridas (até 4 min); cada sucesso a reduz aos poucos (mínimo 30 s)
                        estado["ritmo"] = min(240.0, estado.get("ritmo", 40.0) * 2) if r.get("falha") else max(30.0, estado.get("ritmo", 40.0) * 0.92)
                        estado["falhas"] = estado.get("falhas", 0) + 1 if r.get("falha") else 0
                        if estado["falhas"] >= 4:           # o site está recusando: para por 10 min em vez de insistir
                            estado["ate"] = time.time() + 600
                            estado["falhas"] = 0
                        espera = r["espera"] or 120
                        if not r.get("falha"):
                            espera = max(30.0, estado["ritmo"])
                        fez = True
                        break
                if not fez:
                    if r_hoje:
                        estado["msg"] = r_hoje["msg"]
                        espera = r_hoje["espera"] or 120
                estado["ts"] = time.time()
                estado["data"] = data_str
        except Exception as ex:
            estado["msg"] = f"Erro no acompanhamento: {ex}"
            espera = 120
        time.sleep(espera)


@st.cache_resource
def worker_acomp():
    """Cria UMA vez por servidor a thread que analisa cada corrida 10 min depois da largada e guarda a análise + resultado.
    Roda enquanto o app estiver ativo (aberto em qualquer aba/aparelho); o Streamlit Cloud hiberna o app depois de muitas horas sem acesso."""
    estado = {"ligado": False, "pistas": [], "cache": {}, "msg": "Desligado (use ▶️ Retomar no Acompanhamento para ligar).", "ts": 0.0, "data": "", "uso": 0.0, "falhas": 0, "ate": 0.0}
    threading.Thread(target=_worker_loop, args=(estado,), daemon=True, name="acompanhamento").start()
    return estado








def _fechar_confrontos(data_str, linhas):
    """Usa a ordem de chegada lida do site para fechar, no log de AvBs, os confrontos dessa corrida."""
    if not linhas:
        return 0
    n = 0
    if hasattr(dib, "resolver_por_resultado"):
        try:
            n = int(dib.resolver_por_resultado(data_str, linhas) or 0)
        except Exception:
            n = 0
    if hasattr(dib, "resolver_overall_por_resultado"):  # posicao real e margem para calibrar o Overall
        try:
            dib.resolver_overall_por_resultado(data_str, linhas)
        except Exception:
            pass
    return n


# ---- taxa de acerto dos AvBs por pista (atualiza sozinha: lê o CSV que o coletor mantém na branch "dados") ----
AVB_RAW_URL = "https://raw.githubusercontent.com/dibgreyhound-cyber/dib-greyhound/dados/avb_previsoes.csv"
AVB_VERSAO_MIN = "novo-1g"      # só contam as versões com a regra atual do AvB (1g em diante)


@st.cache_data(ttl=3600, show_spinner=False)
def _taxas_avb_pista():
    """{pista: (acertos, pares)} dos AvBs APROVADOS já decididos. Baixa o CSV no máximo 1 vez por hora; se falhar, levanta erro (não guarda)."""
    import io
    import urllib.request
    req = urllib.request.Request(AVB_RAW_URL, headers={"User-Agent": "dib-app"})
    with urllib.request.urlopen(req, timeout=25) as r:
        txt = r.read().decode("utf-8", "replace")
    out = {}
    for row in csv.DictReader(io.StringIO(txt)):
        try:
            if str(row.get("aprovado", "")).strip() not in ("1", "1.0"):
                continue
            ac = str(row.get("acertou", "")).strip()
            if ac not in ("0", "1", "0.0", "1.0"):
                continue
            v = str(row.get("versao", "")).strip()
            if not v.startswith("novo") or v < AVB_VERSAO_MIN:
                continue
            k = dib_site.pista_completa(dib_site._sem_dup(row.get("pista", "")))
            if not k:
                continue
            a_, n_ = out.get(k, (0, 0))
            out[k] = (a_ + (1 if ac in ("1", "1.0") else 0), n_ + 1)
        except Exception:
            continue
    if not out:
        raise ValueError("CSV sem AvBs decididos")
    return out


def taxa_avb_pista(pista):
    """(acertos, pares) dos AvBs aprovados nesta pista, ou None se o CSV não pôde ser lido ou a pista não tem dados."""
    try:
        d = _taxas_avb_pista()
        return d.get(dib_site.pista_completa(dib_site._sem_dup(pista)))
    except Exception:
        return None


def reboot_app():
    """Reboot leve: esvazia os caches, recarrega os módulos do app (dib_core, dib_site, dib_ui, dib_rel) e recomeça a tela.
    Não reinicia o servidor do Streamlit Cloud, mas resolve a tela presa em versão antiga depois de subir arquivos novos."""
    import importlib
    try:
        st.cache_data.clear()
    except Exception:
        pass
    try:
        st.cache_resource.clear()
    except Exception:
        pass
    for m in (dib, dib_site, dib_ui, dib_rel, dib_colar):
        try:
            importlib.reload(m)
        except Exception:
            pass
    for k in list(st.session_state.keys()):
        try:
            del st.session_state[k]
        except Exception:
            pass
    st.rerun()


def hora_br(hhmm, h24=False):
    h, m = [int(x) for x in hhmm.split(":")]
    t = datetime(2000, 1, 1, h, m) - timedelta(hours=3)
    if h24:
        return f"{t.hour:02d}:{t.minute:02d}"
    return f"{t.hour % 12 or 12}:{t.minute:02d}"


def agora_uk():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Europe/London"))
    except Exception:
        return datetime.utcnow()


def escolher(c, data_str, modo):
    st.session_state["sel"] = dict(c, data=data_str, modo=modo)
    st.session_state["fechar"] = True
    st.session_state.pop("vista_res", None)
    st.session_state.pop("vista_ana", None)


def fechar_sidebar():
    """Recolhe o menu lateral no celular. O HTML leva um carimbo de tempo: sem ele o Streamlit reaproveita o iframe
    idêntico da vez anterior e o script não roda de novo (por isso só funcionava na primeira corrida)."""
    components.html(
        """<script>
        (function () {
          var win, d;
          try { win = window.parent; d = win.document; } catch (e) { return; }
          function fechar() {
            try {
              if (win.innerWidth >= 900) return true;
              var sb = d.querySelector('section[data-testid="stSidebar"]') || d.querySelector('[data-testid="stSidebar"]');
              if (!sb) return false;
              if (sb.getAttribute('aria-expanded') === 'false') return true;      // já recolhido
              var b = d.querySelector('[data-testid="stSidebarCollapseButton"] button')
                   || d.querySelector('[data-testid="stSidebarCollapseButton"]')
                   || sb.querySelector('button[data-testid="stBaseButton-headerNoPadding"]')
                   || sb.querySelector('button[kind="headerNoPadding"]');
              if (b) { b.click(); return false; }
            } catch (e) {}
            return false;
          }
          [0, 120, 350, 800, 1500].forEach(function (ms) { setTimeout(fechar, ms); });
        })();
        </script><!-- """ + str(time.time()) + " -->", height=0)








def tabela_html(headers, rows):
    st.markdown(dib.tbl(headers, rows), unsafe_allow_html=True)












def descobrir_replay(clip, race_id, data_str, track_id="", r_time="", blocos_video=()):
    url, testes = buscar_replay(clip, race_id, data_str, track_id, r_time)
    return testes, url


def _player_hls(url, altura=200):
    """Toca o vídeo HLS (.m3u8) com hls.js (com recuperação de erros); mostra uma linha de estado embaixo para diagnóstico."""
    html = f"""<style>html,body{{margin:0;padding:0;background:transparent}}</style>
<div style="position:relative"><video id="v" controls playsinline preload="auto" style="display:block;width:100%;max-height:{altura}px;background:#000;border-radius:8px"></video>
<p id="msg" style="display:none;position:absolute;left:6px;right:6px;bottom:44px;margin:0;padding:4px 6px;font:11px monospace;color:#fff;background:rgba(176,0,32,.85);border-radius:4px;word-break:break-all"></p></div>
<script src="https://cdn.jsdelivr.net/npm/hls.js@1.5.8/dist/hls.min.js"></script>
<script>
var url = {json.dumps(url)}; var v = document.getElementById('v'); var msg = document.getElementById('msg'); var _l = [];
function log(t) {{ _l.push(t); if (_l.length > 3) _l.shift(); if (/FATAL|erro|Este navegador/.test(t)) {{ msg.style.display = 'block'; msg.textContent = _l.join(' | '); }} }}
v.addEventListener('error', function() {{ log('video erro ' + (v.error ? v.error.code + ':' + (v.error.message || '') : '')); }});
v.addEventListener('stalled', function() {{ log('stalled ' + v.currentTime.toFixed(1)); }});
v.addEventListener('ended', function() {{ log('fim'); }});
if (window.Hls && Hls.isSupported()) {{
  var h = new Hls({{maxBufferLength: 120, maxMaxBufferLength: 180, maxBufferSize: 300*1000*1000, maxBufferHole: 1.0,
                   nudgeOffset: 0.2, nudgeMaxRetry: 10, backBufferLength: 90, enableWorker: false}});
  h.loadSource(url); h.attachMedia(v);
  h.on(Hls.Events.MANIFEST_PARSED, function(e, d) {{ log('hls.js: ' + d.levels.length + ' nivel(is)'); }});
  h.on(Hls.Events.LEVEL_LOADED, function(e, d) {{ log('segmentos ' + d.details.fragments.length + ', ' + d.details.totalduration.toFixed(1) + 's'); }});
  h.on(Hls.Events.ERROR, function(ev, d) {{
    log((d.fatal ? 'FATAL ' : '') + d.type + '/' + d.details + (d.response && d.response.code ? ' HTTP ' + d.response.code : ''));
    if (d.fatal) {{
      if (d.type === Hls.ErrorTypes.MEDIA_ERROR) {{ h.recoverMediaError(); }}
      else if (d.type === Hls.ErrorTypes.NETWORK_ERROR) {{ h.startLoad(); }}
    }}
  }});
}} else if (v.canPlayType('application/vnd.apple.mpegurl')) {{ v.src = url; log('player nativo'); }}
else {{ log('Este navegador não toca este vídeo aqui.'); }}
</script>"""
    components.html(html, height=altura + 4)


@st.cache_data(ttl=3600, show_spinner=False)
def _js_video_ctx():
    """Lê o JavaScript do site e devolve os trechos que falam do vídeo/replay (para descobrir de onde vem o endereço do vídeo)."""
    html = _baixar(BASE + "/")
    scripts = []
    for u in re.findall(r"""<script[^>]+src=["']([^"']+)["']""", html):
        u = "https:" + u if u.startswith("//") else (BASE + u if u.startswith("/") else (u if u.startswith("http") else BASE + "/" + u))
        if "racingpost" in u and u not in scripts:
            scripts.append(u)
    textos = {u: _baixar(u) for u in scripts[:8]}
    tudo = "\n".join(t for u, t in textos.items() if "MediaElement.js" not in t[:3000] and "jQuery" not in t[:3000])
    pads = [r"raceReplayFileName|raceReplayVideoUrl|raceReplayATR", r"result-video/|result-video\?|#result-video", r"videoFileName=|video_file_name|videoFile",
            r"archive-player|player-data|playerData", r"fastly|token=|etime|vod-sms", r"\bATR Replay|replayUrl|replay_url|replayLink"]
    return {"scripts": [u.replace(BASE, "") for u in scripts], "chars": len(tudo),
            "ctx": [(p, _contextos(tudo, p, 260, 6)) for p in pads]}


def mostrar_replay(c):
    """Botão "Watch Replay" (como no Racing Post) acima do resultado. O endereço do vídeo só é procurado quando o botão é tocado
    (poupa pedidos ao site); o vídeo toca dentro do app."""
    clip = str(c.get("clip") or "").strip()
    chave = f"rep_{c['id']}"
    st.markdown("<div style='height:16px'></div>", unsafe_allow_html=True)      # desce o botão: antes ele encostava na borda do card da Classificação
    if st.button("▶  Watch Replay", key="btn_" + chave, use_container_width=True):
        st.session_state[chave] = True
    if not st.session_state.get(chave):
        return
    with st.spinner("Carregando o replay..."):
        try:
            url_ok, testes = buscar_replay(clip, str(c["id"]), c["data"], c.get("tid", ""), c.get("hora", ""))
        except Exception:
            url_ok, testes = "", []
    if url_ok:
        if ".m3u8" in url_ok:
            _player_hls(url_ok)
        else:
            try:
                st.video(url_ok)
            except Exception:
                st.write("Não consegui incorporar o vídeo aqui.")
    else:
        st.warning("Não consegui carregar o replay desta corrida: o site não entregou o endereço do vídeo ao app. "
                   "Abra o diagnóstico abaixo, toque em copiar e cole no chat que eu ajusto a busca.")
        with st.expander("🔎 Diagnóstico do replay (copie e cole no chat)", expanded=True):
            linhas = [f"REPLAY clip={clip or '-'} race_id={c['id']} track_id={c.get('tid', '')} data={c['data']} hora={c.get('hora', '')}"]
            linhas += [f"{t['Status']} | {t['Endereço']} | {(t['Amostra'] or '(vazio)')[:3000] if ('campos de vídeo' in t['Endereço'] or 'player-data' in t['Endereço']) else (t['Amostra'] or '(vazio)')[:350]}" for t in (testes or [])[:30]]
            try:
                jv = _js_video_ctx()
                linhas.append(f"JS DO SITE: {len(jv['scripts'])} arquivos, {jv['chars']} caracteres: " + ", ".join(jv["scripts"]))
                for p_, ctxs in jv["ctx"]:
                    linhas.append(f"JS CONTEXTO [{p_}] ({len(ctxs)}):")
                    linhas += ctxs
            except Exception as e_:
                linhas.append(f"JS DO SITE: erro {type(e_).__name__}")
            botao_copiar("\n".join(linhas))


# ---------------------------------------------------------------- descobrir enderecos
_RE_SD = re.compile(r"""["']((?:/?[\w\-]+/)*[\w\-]*\.sd)(?:\?[^"']*)?["']""")
_RE_BLOCKS = re.compile(r"""blocks\s*[:=]\s*["']([\w,%\-]+)["']""")


def _baixar(url, tam=3_000_000):
    r = http().get(url, timeout=15)
    if r is not None and r.status_code == 200:
        return r.text[:tam]
    return ""


def _contextos(texto, padrao, n=70, limite=20):
    vistos, res = set(), []
    for m in re.finditer(padrao, texto, flags=re.I):
        ini, fim = max(0, m.start() - n), min(len(texto), m.end() + n)
        trecho = texto[ini:fim].replace("\n", " ")
        chave = trecho[n - 10:n + 20]
        if chave not in vistos:
            vistos.add(chave)
            res.append(trecho)
        if len(res) >= limite:
            break
    return res


def _extrair_blocos_ctrl(txt):
    """Procura nomes de blocos declarados no arquivo de controladores (ex.: 'results-dog-header', 'card-pager')."""
    achados = []

    def add(enc):
        if enc not in achados and len(enc) < 120:
            achados.append(enc)

    for m in re.finditer(r"blocks[^;\n]{0,200}", txt, flags=re.I):
        for s_ in re.findall(r"""['"]([a-z][\w\-]*(?:\s*,\s*[a-z][\w\-]*)*)['"]""", m.group(0), flags=re.I):
            s_ = re.sub(r"\s+", "", s_)
            if any(x in s_.lower() for x in ("result", "card", "header", "list", "dog", "race")):
                add(s_.replace(",", "%2C"))
    # nomes de blocos citados em qualquer lugar (ex.: 'results-dog-header', 'result-meeting-header')
    for nome in re.findall(r"""['"]((?:results?|race|video|clip|replay)[\w\-]{2,40})['"]""", txt, flags=re.I):
        add(nome)
    return achados[:40]


@st.cache_data(ttl=3600, show_spinner=False)
def varrer_site():
    html = _baixar(BASE + "/")
    scripts = []
    for u in re.findall(r"""<script[^>]+src=["']([^"']+)["']""", html):
        u = "https:" + u if u.startswith("//") else (BASE + u if u.startswith("/") else
                                                      (u if u.startswith("http") else BASE + "/" + u))
        if "racingpost" in u and u not in scripts:
            scripts.append(u)
    scripts = scripts[:8]
    textos = {u: _baixar(u) for u in scripts}
    tudo = "\n".join(textos.values())
    ctrl = "\n".join(t for u, t in textos.items() if "controllers" in u)
    return {
        "html": len(html), "scripts": [u.replace(BASE, "") for u in scripts], "chars": len(tudo),
        "caminhos": sorted({m.group(1) for m in _RE_SD.finditer(tudo)})[:120],
        "blocos": sorted({m.group(1) for m in _RE_BLOCKS.finditer(tudo)})[:120],
        "rotas": _contextos(ctrl, r"result-meeting|results-dog|results/blocks|card-meeting-result", 140, 20),
        "ctrl_blocks": _contextos(ctrl, r"blocks", 90, 40),
        "blocos_ctrl": _extrair_blocos_ctrl(ctrl),
        "result": _contextos(ctrl, r"result", 70, 15),
        "cfg_blocos": sorted({m.group(1) for m in re.finditer(r"""['"]([a-z]+(?:[-_][a-z0-9]+)+)['"]\s*:\s*\{""", tudo)})[:200],
        "res_ctx": _contextos(tudo, r"result-meeting-result|results-dog|resultMeeting|results-meeting|result-race|resultsDog", 320, 14),
        "cfg_res": [m.group(1) for m in re.finditer(r"""(?=(["'](?:results-dog|results-dog-header|results-meeting-pager)["']\s*:\s*\{.{0,1100}))""", tudo, flags=re.S)][:3],
        "req_ctx": _contextos(tudo, r"blocks\.sd|/blocks|\.sd['\"]|dataType|type\s*:\s*['\"](?:POST|GET)", 260, 14),
        "replay": _contextos("\n".join(t for t in textos.values() if "MediaElement.js" not in t[:3000] and "jQuery" not in t[:3000]),
                             r"clip_?id|clip-id|replay|video[_-]?url|\.mp4|m3u8|rtmp", 110, 25),
    }


def painel_descobrir(c, sufixo=""):
    race_id, data_str = c["id"], c["data"]
    track_id, r_time = c.get("tid", ""), c.get("hora", "")
    st.markdown("---")
    st.markdown("#### 🧪 Procurando o endereço do resultado")
    st.caption(f"Corrida {race_id} · {data_str} · track_id={track_id or '(não veio na lista)'} · r_time={r_time or '-'}")
    if not st.button("🔎 Procurar o endereço agora (leva ~1 minuto)", key=f"desc_{race_id}{sufixo}"):
        st.caption("Toque no botão para testar os endereços possíveis. O que funcionar fica salvo e o app passa a usar sozinho.")
        return
    with st.spinner("Lendo o código do site..."):
        v = varrer_site()
    with st.spinner("Testando endereços (até ~2 minutos)..."):
        testes, padrao, linhas = varredura_resultado(race_id, data_str, track_id, r_time, completo=True,
                                                     extras=tuple(v["blocos_ctrl"]))
    completo_ok = bool(padrao) and len(linhas) >= 4 and any(l.get("tempo") or l.get("sp") for l in linhas)
    if completo_ok:
        _gravar_padrao(padrao)
        buscar_resultado.clear()
        st.success("Achei o resultado completo! O endereço foi salvo e o app já vai usá-lo. Reabra o resultado desta corrida.")
        st.code(json.dumps(padrao))
    elif padrao:
        st.warning(f"Só achei o top {len(linhas)} (lista do encontro), sem SP/tempo/margem. Toque em copiar e cole o relatório no chat que eu ajusto.")
    else:
        st.warning("Ainda não achei. Toque em copiar e cole o relatório no chat que eu ajusto.")
    nao_vazios = [t for t in testes if t["Status"] == 200 and t["Amostra"]]
    linhas_rel = [f"Corrida {race_id} {data_str} track_id={track_id} r_time={r_time}",
                  f"Pagina inicial: {v['html']} caracteres | JavaScript: {len(v['scripts'])} arquivos",
                  "ENDERECOS .sd: " + ", ".join(v["caminhos"]),
                  "BLOCOS (extraidos do controllers): " + ", ".join(v["blocos_ctrl"]),
                  "SCRIPTS: " + ", ".join(v["scripts"]),
                  "BLOCOS CONFIGURADOS: " + ", ".join(v["cfg_blocos"]),
                  "COMO O SITE FAZ A REQUISICAO:", *v["req_ctx"],
                  "CONFIG DOS BLOCOS DE RESULTADO:", *[t.replace("\n", " ") for t in v["cfg_res"][:4]],
                  "CTRL BLOCKS:", *v["ctrl_blocks"], "CTRL ROTAS:", *v["rotas"], "CTRL RESULT:", *v["result"],
                  f"RESPOSTAS NAO VAZIAS ({len(nao_vazios)}):",
                  *[f"{t['Status']} | {t['Chaves']} | {t['Amostra']} | {t['Endereço']}" for t in nao_vazios[:15]],
                  f"TESTES ({len(testes)}):",
                  *[f"{t['Status']} | galgos={t['Galgos']} | {t['Chaves']} | {t['Endereço']}" for t in testes[:60]]]
    clip = str(c.get("clip") or "").strip()
    if clip:
        with st.spinner("Procurando o endereço do replay..."):
            t_rep, url_rep = descobrir_replay(clip, race_id, data_str, track_id, r_time,
                                              tuple(b for b in v["blocos_ctrl"] if re.match(r"(video|clip|replay)", b, flags=re.I)))
        if url_rep:
            st.session_state["replay_url_" + str(race_id)] = url_rep
            st.success(f"Achei um link de vídeo: {url_rep}")
        # testes ANTES do contexto do JS (que é longo), para o relatório não cortar o que importa
        linhas_rel.insert(1, "VERSAO replay-v3 (video-urls,content)")
        linhas_rel.insert(2, f"REPLAY clip={clip} url_achada={url_rep or '-'}")
        linhas_rel.insert(3, "REPLAY TESTES (todos):")
        ordem = sorted(t_rep[:24], key=lambda t: 0 if t["Amostra"] else 1)   # respostas com conteúdo primeiro (completas)
        for k_, t in enumerate(ordem):
            linhas_rel.insert(4 + k_, f"{t['Status']} | {t['Endereço']} | {t['Amostra'] if t['Amostra'] else '(vazio)'}")
        linhas_rel += ["REPLAY (contexto no JS):", *v["replay"][:8]]
    relatorio = "\n".join(linhas_rel)
    botao_copiar(relatorio)
    st.text_area("Relatório (se o botão não copiar, selecione e copie daqui):", relatorio, height=220)
    if testes:
        st.dataframe(pd.DataFrame(testes), use_container_width=True, hide_index=True)


# ---------------------------------------------------------------- grafico estilo "Predictor"
BAR_STYLE = {
    1: ("background:#c62828;", "invert"),
    2: ("background:#1d4ed8;", "invert"),
    3: ("background:#eeeeee;", "dark"),
    4: ("background:#151515;", "invert"),
    5: ("background:#f26b21;", "invert"),
    6: ("background:repeating-linear-gradient(180deg,#111 0 3px,#fff 3px 6px);", "stripe"),
}


def greyhound_svg(trap):
    cor = "#111" if trap == 3 else "#fff"
    if trap == 6:
        sh = "filter:drop-shadow(0 0 .6px #000) drop-shadow(0 0 .6px #000) drop-shadow(0 0 .6px #000);"
    elif trap == 3:
        sh = ""
    else:
        sh = "filter:drop-shadow(0 0 .7px rgba(0,0,0,.8));"
    return (
        f"<svg viewBox='0 0 104 42' width='28' height='11' xmlns='http://www.w3.org/2000/svg' "
        f"style='display:block;{sh}'>"
        f"<g fill='{cor}' stroke='{cor}' stroke-linecap='round' stroke-linejoin='round'>"
        "<path stroke-width='0.4' d='M24 13 C32 9.6 44 8.8 54 8.6 C62 8.4 68 7.2 74 6 C78 5 81 4.2 84 3.8 "
        "C87 3.4 89 4 91 5 L99 9 C100.4 9.8 100.4 11 99 11.6 L94 12.4 C91 12.6 89.4 11.4 87 11.2 "
        "C83 11.6 80 13 78.4 15.6 C77.4 19.2 75 22.6 70 22.6 C65 22.6 60 20 55 18.4 C50 16.8 44 15.8 38 16 "
        "C32 16 27 16.6 24 14.8 Z'/>"
        "<path stroke-width='0.3' d='M85.4 3.8 L86.4 0.6 L88.8 3.4 Z'/>"
        "<path fill='none' stroke-width='2.6' d='M77 15.4 L88 18'/>"
        "<path fill='none' stroke-width='1.6' d='M88 18 L98 18.6'/>"
        "<path fill='none' stroke-width='2.4' d='M76 17 L85 21.6'/>"
        "<path fill='none' stroke-width='1.6' d='M85 21.6 L94 22.4'/>"
        "<path fill='none' stroke-width='5' d='M29 13.6 L19 19.4'/>"
        "<path fill='none' stroke-width='2.4' d='M19 19.4 L10 24.6'/>"
        "<path fill='none' stroke-width='1.7' d='M10 24.6 L4 26.4'/>"
        "<path fill='none' stroke-width='3.8' d='M30 15.6 L23 24'/>"
        "<path fill='none' stroke-width='2.2' d='M23 24 L15 30.4'/>"
        "<path fill='none' stroke-width='1.7' d='M15 30.4 L8.4 32.6'/>"
        "<path fill='none' stroke-width='1.2' d='M24 12.6 C18 14.2 12 15 5 13.4'/>"
        "</g></svg>"
    )


def badge_p(t):
    return (badge(t).replace("min-width:24px;height:24px;line-height:24px", "min-width:16px;height:16px;line-height:16px")
            .replace("font-size:16px", "font-size:13px"))


def grafico_predictor(ds):
    """Barras = probabilidade de vitoria (simulacao sobre o tempo projetado), nao o Overall."""
    com = [d for d in ds if not d.get("nd") and d.get("p_vit") is not None]
    if not com:
        return ""
    mx = max(d["p_vit"] for d in com)
    _dist = [d["dist_prov"] for d in com if d.get("dist_prov") is not None]
    _dmin = min(_dist) if _dist else None
    linhas = []
    for d in sorted(ds, key=lambda x: x["trap"]):
        t = d["trap"]
        estilo, _ = BAR_STYLE.get(t, ("background:#888;", "invert"))
        pct = ""
        if d.get("nd") or d.get("p_vit") is None:
            fill = ""
        else:
            w = 100.0 if mx <= 0 else max(11.0, min(100.0, d["p_vit"] / mx * 100.0))   # novo-1t: barra proporcional à chance de vencer (o favorito fecha a barra)
            w = 100.0 - (100.0 - w) / 2.0      # escala pela metade: a distância de cada barra até a ponta fica 50% menor
            tip = f"{d['name']} · {d['p_vit']:.1f}% de vencer"
            if _dmin is not None and d.get("dist_prov") is not None:
                tip += f" · {d['dist_prov'] - _dmin:.1f} corpos atrás do provável vencedor"
            tip = tip.replace(".", ",")
            fill = (f"<div title=\"{tip}\" style='position:relative;width:{w:.1f}%;height:100%;"
                    f"border-radius:8px;box-shadow:inset 0 0 0 1px rgba(128,128,128,.35);{estilo}'>"
                    f"<span style='position:absolute;right:4px;top:50%;transform:translateY(-50%);"
                    f"line-height:0;'>{greyhound_svg(t)}</span></div>")
            pct = (f"<span style='color:var(--dib-tx,#14181F);font-size:14px;font-weight:800;min-width:36px;text-align:right'>"
                   f"{d['p_vit']:.0f}%</span>")
        linhas.append(f"<div style='display:flex;align-items:center;gap:6px;margin:4px 0'>{badge_p(t)}"
                      f"<div style='flex:1;height:15px;background:var(--dib-track,#E8ECF2);border-radius:8px;overflow:hidden'>"
                      f"{fill}</div>{pct}</div>")
    return ("<div style='background:var(--dib-card,#fff);border:1px solid var(--dib-acc,#2F6BFF);box-shadow:0 0 0 1px var(--dib-acc,#2F6BFF) inset,var(--dib-sh,none);"
            "border-radius:16px;padding:14px 12px 7px;margin:18px 0 6px;position:relative'>"
            "<div style='position:absolute;top:-1px;left:12px;background:var(--dib-acc,#2F6BFF);color:#fff;font-weight:700;"
            "font-size:13px;padding:3px 12px;border-radius:0 0 10px 10px'>Predictor · chance de vencer</div>"
            "<div style='height:6px'></div>" + "".join(linhas) + "</div>")










def _corrida_no_json(obj, race_id):
    achado = []

    def walk(o):
        if achado:
            return
        if isinstance(o, dict):
            if str(o.get("raceId", o.get("race_id", ""))) == str(race_id):
                achado.append(o)
                return
            for v in o.values(): walk(v)
        elif isinstance(o, list):
            for v in o: walk(v)

    walk(obj)
    return achado[0] if achado else None






def _fmt_pp(pp):
    n = re.findall(r"[1-6]", str(pp or ""))
    return "-".join(dict.fromkeys(n)) if n else ""


# ---------------------------------------------------------------- analise
def preparar(race_id, r_date, c, classe_in, dist_in, pp_in, so_antes=False, silencioso=False, cache=None):
    if cache is None:     # a thread de fundo (acompanhamento) usa um cache próprio, sem sessão do Streamlit
        cache = st.session_state.setdefault("cache_corridas", {})
    chave = f"{race_id}|{r_date}"
    if chave not in cache:
        res = _extrair_para_preparar(race_id, r_date, c, silencioso)
        if not res or not res[0]:
            return None
        cache[chave] = res
    dogs, meta, meta_info = cache[chave]
    if so_antes:
        dogs = [dict(d, runs=[r for r in d["runs"] if (r.get("date_str") or "") < r_date]) for d in dogs]
    classe = (classe_in or c.get("grade") or (meta_info or {}).get("classe") or "").strip().upper()
    dist = float(dist_in or c.get("dist") or (meta_info or {}).get("dist") or 0)
    if not dist:
        ds_all = [r["dist"] for d in dogs for r in d["runs"] if r["dist"]]
        dist = float(pd.Series(ds_all).mode().iloc[0]) if ds_all else 480.0
    pp = _fmt_pp(pp_in) or _fmt_pp((meta_info or {}).get("post_pick", ""))
    if not pp and not silencioso and time.time() > st.session_state.get("pp_pausa", 0):   # sem Post Pick no lote (8 pedidos extras por corrida)
        pp = _fmt_pp(buscar_post_pick(race_id, r_date, c)[0])
        if getattr(http().usuario, "ultimo_status", 200) in (580, 503, 429, 403):
            st.session_state["pp_pausa"] = time.time() + 180      # site limitando: não gasta pedidos com o Post Pick por 3 min
    ctx = {"dist": dist, "today": dib.parse_date(meta["r_date"]), "classe_n": dib.grade_num(classe),
           "post_pick": [int(x) for x in re.findall(r"\d", pp)],
           "vazias": [t for t in range(1, 7) if t not in {d["trap"] for d in dogs if d["name"] != "vacant"}],
           # [NOVO] identificacao da corrida para o log de AvBs (permite fechar o resultado depois)
           "race_id": race_id, "pista": c.get("pista", "") or (meta_info or {}).get("pista", ""),
           "hora": c.get("hora", "") or (meta_info or {}).get("hora", ""),
           "race": c.get("num", "") or (meta_info or {}).get("race", ""), "classe": classe}
    ds = [dib.analisar_galgo(d, ctx) for d in dogs]
    rank, _ = dib.finalizar(ds, ctx)
    ds.sort(key=lambda d: d["trap"])
    res = dib.montar_avbs(rank, ctx)
    s1 = res[0] if isinstance(res, tuple) else res
    return {"ds": ds, "rank": rank, "ctx": ctx, "s1": s1, "classe": classe, "dist": dist, "pp": pp}


def titulo_corrida(c, p=None, prefixo=""):
    t = f"{c['pista']} {c['hora']} (BR {hora_br(c['hora'], True)})" if c.get("hora") else ""
    extra = f" · {p['classe']} · {int(p['dist'])}m · Post Pick: {p['pp'] or '-'}" if p else \
        f" · {c.get('grade', '')} · {c.get('dist', '')}m"
    return f"### {prefixo}{t} · Race {c.get('num', '')}{extra}"


# ---------------------------------------------------------------- exportar texto
def _ov(x):
    """Overall formatado como no core (sem sinal quando a referencia e o galgo mais lento)."""
    f = getattr(dib, "_fmt_ov", None)
    return f(x) if callable(f) else f"{x:+.1f}"


def _pedir_resultado_agora(rid):
    st.session_state["_res_forcar"] = rid


_SPLIT_DIAG = {}








def resultado_corrida(c, n_esp=None):
    """Resultado da corrida FINALIZADA, ou [] se ainda não terminou/não saiu. Primeiro usa o que o acompanhamento já guardou
    (sem pedir nada ao site); senão busca no Form dos galgos e, se vier incompleto, nos endereços de resultado — só depois da
    largada + ACOMP_ESPERA minutos. Resultado com sucesso fica guardado na sessão; falha tenta de novo no máximo a cada 60 s
    (ou na hora, pelo botão). O motivo da falha fica em st.session_state['_res_cache'][...]['diag'] para aparecer na tela."""
    try:
        e = (_aco_ler().get(c["data"]) or {}).get(c["id"]) or {}
        if e.get("real"):
            return _preencher_split(e["real"], c)
    except Exception:
        pass
    try:
        if not _aco_devida(c, c["data"]):
            return []
    except Exception:
        return []
    chave = f"res_{c['data']}_{c['id']}"
    cache = st.session_state.setdefault("_res_cache", {})
    ent = cache.get(chave)
    completo = bool(ent and ent.get("real") and (not n_esp or len(ent["real"]) >= n_esp))
    if completo:
        return ent["real"]
    forcar = st.session_state.get("_res_forcar") == c["id"]
    if forcar:
        st.session_state.pop("_res_forcar", None)
    # sem nada: tenta de novo a cada 60 s; com resultado parcial (só o top 3): a cada 120 s, até o site publicar as posições 4-6
    if ent and not forcar and time.time() - ent.get("ts", 0) < (1800 if ent.get("real") else 60):
        return ent.get("real") or []
    linhas, diag = [], []
    try:
        linhas = _resultado_do_form(c["id"], c["data"], fresco=True) or []
        diag.append(f"Form dos galgos: {len(linhas)} com posição")
    except Exception as ex:
        diag.append(f"Form dos galgos: erro {type(ex).__name__}")
    if len(linhas) < 3:
        try:
            l2, tent, _ = buscar_resultado(c["id"], c["data"], c.get("tid", ""), c.get("hora", ""))
            diag.append(f"Endereços de resultado: {len(l2 or [])} linhas" + (f" (status {', '.join(str(t.get('Status')) for t in (tent or [])[:4])})" if tent else ""))
            if len(l2 or []) > len(linhas):
                linhas = l2
        except Exception as ex:
            diag.append(f"Endereços de resultado: erro {type(ex).__name__}")
    real = [{"pos": l.get("pos"), "trap": l.get("trap"), "nome": l.get("nome"), "sp": l.get("sp"), "tempo": l.get("tempo"),
             "margem": l.get("margem"), "coment": l.get("coment"), "bends": l.get("bends", ""), "split": l.get("split")} for l in (linhas or []) if l.get("pos")]
    if ent and ent.get("real") and len(ent["real"]) > len(real):
        real = ent["real"]          # nunca troca um resultado maior por um menor
    cache[chave] = {"real": real, "ts": time.time(), "diag": diag}
    return real


def texto_resultado(c, p, real):
    """Seção 'Resultado' do texto exportado (corrida finalizada): ordem real, SP, tempo, margem, comentário, curvas e previsto × real."""
    if not real:
        return []
    prev = {d["trap"]: d["pos"] for d in p["rank"]}
    ov = {d["trap"]: d["overall"] for d in p["rank"]}
    real = sorted(real, key=lambda x: x.get("pos") or 99)
    t = ["**🏁 Resultado da corrida (corrida finalizada; posições que o site já publicou)**",
         "| Real | Trp | Galgo | SP | Tempo | Margem | Split | Curvas | Comentário (remarks) | Previsto | Overall |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for l in real:
        t.append(f"| {l.get('pos')}º | {l.get('trap') or '-'} | {l.get('nome')} | {l.get('sp') or '-'} | {l.get('tempo') or '-'} | {l.get('margem') or '-'} | {l.get('split') or '-'} | "
                 f"{l.get('bends') or '-'} | {(dib_ui.traduzir_comentario(l.get('coment')) + ' (' + l.get('coment') + ')') if l.get('coment') else '-'} | {prev.get(l.get('trap'), '-')}º | {_ov(ov[l['trap']]) if l.get('trap') in ov else '-'} |")
    fav, venc = p["rank"][0], real[0]
    top3_real = {l.get("trap") for l in real[:3] if l.get("trap")}
    top3_prev = {d["trap"] for d in p["rank"][:3]}
    t.append("")
    t.append(f"- 1º previsto: T{fav['trap']} {fav['name']} → " + ("✅ venceu" if fav["trap"] == venc.get("trap") else f"❌ venceu T{venc.get('trap')} {venc.get('nome')}"))
    t.append(f"- Top 3: {len(top3_real & top3_prev)} de 3 galgos previstos ficaram entre os 3 primeiros.")
    if len(real) < len(p["rank"]):
        t.append(f"- Atenção: o site ainda só publicou {len(real)} posições de {len(p['rank'])} galgos; quem não aparece ficou fora do top {len(real)} (posição exata ainda não publicada). AvB com os dois galgos sem posição fica indefinido.")
    posr = {l.get("trap"): l.get("pos") for l in real if l.get("trap")}
    if p.get("s1"):
        t.append("- AvBs aprovados:")
        for (V, D, _n, _star) in p["s1"]:
            pv_, pd_ = posr.get(V["trap"]), posr.get(D["trap"])
            ok = ("✅ acertou" if pv_ < pd_ else "❌ errou") if (pv_ and pd_) else ("✅ acertou (D fora do top 3)" if pv_ else ("❌ errou (V fora do top 3)" if pd_ else "— indefinido (os dois fora do top 3)"))
            t.append(f"  - T{V['trap']} {V['name']} × T{D['trap']} {D['name']}: V {pv_ or 'fora'}{'º' if pv_ else ''}, D {pd_ or 'fora'}{'º' if pd_ else ''} → {ok}")
    else:
        t.append("- Nenhum AvB aprovado nesta corrida.")
    t.append("")
    return t


def gerar_texto_analise(c, p):
    txt = []
    txt.append(titulo_corrida(c, p).replace("### ", ""))
    txt.append("")
    txt.append("(Modelo novo-1s: Overall = soma de 4 critérios. Velocidade 0-100 = m/s das 5 últimas corridas na MESMA distância de hoje (sem HP, Trial entra), comparada linha a linha com cada adversário · Categoria 0-20 = média da escala (1=20…11=0) só das corridas da MESMA família de classe de hoje entre as últimas 5 (A com A, D com D…; as de outra família não entram na média) ± 2 pts pela última corrida vs hoje (+2 se vem de classe menor, -2 se vem de classe maior) · Média Split 30/25/20/15/10/5 pela posição · BRT 6/5/4/3/2/1 pela posição (BRT a mais de 3 s da Média Time é descartado). Dado faltando = 0 pontos. Tadj = média dos tempos das corridas oficiais depois de descontar interferência e largada lenta de cada uma (tempo provável correndo livre; nunca passa da Média Time). Chance = softmax do Overall (tau 50), sem ponte de largada. Corridas oficiais = mesma família de classe da corrida de hoje (A com A, D com D…); Confiança = 20 pts por corrida oficial na distância exata (máx. 100). AvB: obrigatórios = Overall do V maior, Média Time V pelo menos 0,10 s mais rápida, Tadj V pelo menos 0,10 s mais rápido, Confiança dos dois ≥ 40% e V sem passar de 15 dias sem correr; entre Categoria V ≥ D, Cons. Split/Time, Média Split (ou Recuperação), Recuperação e D não Trombador, no máximo 1 pode falhar; todos os pares aprovados aparecem, com o nº de critérios cumpridos (10/10 ou 9/10))")
    txt.append("")

    txt.append("**Planilha de Projeção**")
    txt.append("| Trp | Galgo | Overall (pts) | Chance Vit. | Cat | Perfil | Grades | Peso | Dias | Melhor Split | Melhor Time | Cons. Split | Cons. Time | Méd. Split | Méd. Time | Tadj | Recup. Média | Conf. |")
    txt.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")

    fx = lambda v, f="{:.2f}": f.format(v) if v is not None else "-"
    marca = lambda d: " ".join(x for x in (d["name"], "🚫" if d.get("bloqueado") else "", "🎯" if d.get("alvo") else "") if x)
    for d in sorted(p["ds"], key=lambda x: x["trap"]):
        if d["nd"]:
            if d["name"] == "vacant":
                txt.append(f"| {d['trap']} | vacant | " + " | ".join(["-"] * 16) + " |")
            else:
                txt.append(f"| {d['trap']} | {d['name']} 🚫 | {d['overall']:.0f} | - | " + " | ".join(["-"] * 15) + " |")
            continue
        f_pv = f"{d['p_vit']:.1f}%" if d.get("p_vit") is not None else "-"
        f_rec = f"{d['rec']:+.2f}%" if d.get("rec") is not None else "-"
        f_peso = f"{d['peso']:.1f}" if d.get("peso") else "-"
        txt.append(f"| {d['trap']} | {marca(d)} | {_ov(d['overall'])} | {f_pv} | {d['cat']:.1f} | {d['perfil']} | {dib.grades_txt(d)} | {f_peso} | {d['dias']} | "
                   f"{fx(d.get('split'))} | {fx(d.get('time'))} | {fx(d.get('cons_split'), '{:.2f}')} | {fx(d.get('cons_time'), '{:.2f}')} | {fx(d.get('msplit'))} | {fx(d.get('mtime'))} | {fx(d.get('tadj'))} | {f_rec} | {d['conf']:.0f}% |")

    txt.append("")
    txt.append("**Pontos por critério** (contribuição de cada critério no Overall 0-100 = peso × nota da magnitude dentro da corrida; Trânsito = desconto pelo trânsito previsto hoje; a trava de Recuperação já está aplicada em Largada/Splits)")
    heads = ["Trp", "Galgo"] + [c_[2] for c_ in dib.PONTOS_CRIT] + ["Total"]
    txt.append("| " + " | ".join(heads) + " |")
    txt.append("|" + "---|" * len(heads))
    for d in sorted(p["rank"], key=lambda x: x["pos"]):
        pts = d.get("pts") or {}
        txt.append(f"| {d['trap']} | {d['name']} | " + " | ".join((f"{pts[c_[0]] + 0.0:.1f}" if c_[0] in pts else "-") for c_ in dib.PONTOS_CRIT) + f" | {d['overall']:.0f} |")
    txt.append("")
    txt.append("(Melhor Split/Time = só corridas válidas na distância exata. Split suspeito (muito mais rápido que o campo ou que o próprio galgo) é ignorado = sem dado (pior nota do critério). Cons. Split = Média Split − Melhor Split e Cons. Time = Média Time − Melhor Time (menor = mais consistente). Média Time e Tadj usam corridas convertidas com fator medido; † ignoradas. "
               "* = convertida com fator medido. Sem recência: todas as corridas pesam igual. Desempate na classificação = menor Tadj. 🚫 = confiança < 40% ou sem dados.)")
    if any(d.get("split_pos") for d in p["ds"]):
        txt.append("(CORRIDA CURTA, sem split: Melhor Split = melhor posição na 1ª curva e Média Split = média das posições na 1ª curva, nas corridas válidas da mesma distância; menor = melhor.)")
    txt.append("")

    lt = p["ctx"].get("leitura")
    if lt:
        txt.append("**Leitura da corrida (largada)**")
        txt.append("| Largada | Trp | Galgo | Estilo | Nota de saída | Lidera 1ª curva | Trânsito | Chance de vitória |")
        txt.append("|---|---|---|---|---|---|---|---|")
        _en = {"trilho": "por dentro", "meio": "pelo meio", "aberto": "por fora"}
        _f1 = lambda v: f"{v:.0f}%" if v is not None else "-"
        for d in sorted([x for x in p["rank"] if x.get("leit")], key=lambda x: x["leit"]["saida_pos"]):
            l = d["leit"]
            txt.append(f"| {l['saida_pos']}º | {d['trap']} | {d['name']} | {_en.get(l.get('estilo'), 'sem marca')} | {l['saida']:.2f} | {l.get('p_lider', 0):.0f}% | {l['risco_txt']} | "
                       f"{_f1(d.get('p_vit'))} |")
        txt.append("(A leitura da largada é só informativa; a chance de vitória vem do Overall.)")
        txt.append("")

    classif = " > ".join(f"{d['pos']}º [T{d['trap']}] {d['overall']:.0f}pts" for d in p["rank"])
    txt.append(f"**Classificação:** {classif}")
    txt.append("")

    txt.append("**AVBs (obrigatórios + até 2 falhas entre Categoria e Cons. Time)**")
    if not p["s1"]:
        txt.append("Nenhum confronto cumpriu os critérios obrigatórios.")
    else:
        rot = {k: v for k, v in dib.AVB_CRIT}
        txt.append("| Tipo | Vencedor (Trap/Nome) | Perdedor (Trap/Nome) | Chance | Tempo concorda | Selos | Critérios | Cumpridos | Não cumpridos |")
        txt.append("|---|---|---|---|---|---|---|---|---|")
        for (V, D, n, _star) in p["s1"]:
            fl = (dib.AVB_META.get((V["name"], D["name"])) or (0, 0, 0, 0, {}))[4]
            ok_ = ", ".join(rot[k] for k, _ in dib.AVB_CRIT if fl.get(k)) or "-"
            no_ = ", ".join(rot[k] for k, _ in dib.AVB_CRIT if not fl.get(k)) or "-"
            _info = dib.avb_info(V, D)
            _selos = ", ".join(x for x in ("Cons. top 3" if fl.get("princ") else "", "sai à frente" if fl.get("c_larg") else "") if x) or "-"
            _tv, _td = (V.get("leit") or {}).get("risco_txt"), (D.get("leit") or {}).get("risco_txt")
            if _tv: _selos += f"; trânsito V {_tv} / D {_td or '-'}"
            _pt = f"{_info[3]:.0f}%" if _info[3] is not None else "-"
            txt.append(f"| {_info[1]} | {V['trap']} - {V['name']} | {D['trap']} - {D['name']} | {_info[2]:.0f}% | {_pt} | {_selos} | {n}/{dib.N_CRIT} | {ok_} | {no_} |")

    txt.append("")

    txt.append(dib.cenario_corrida(p["rank"], p["s1"], p["ctx"], plano=True))

    real = resultado_corrida(c)
    if real:
        txt.append("")
        txt += texto_resultado(c, p, real)
    else:
        txt.append("")
        txt.append("(Resultado: corrida ainda não finalizada ou resultado ainda não liberado pelo site; exporte de novo depois para incluir o resultado.)")

    return "\n".join(txt)


def badge_g(t):
    return (badge(t).replace("min-width:24px;height:24px;line-height:24px", "min-width:30px;height:30px;line-height:30px")
            .replace("font-size:16px", "font-size:17px"))


# ---------------------------------------------------------------- colunas travadas ao rolar para o lado
_JS_TRAVAR = """<script>
(function () {
  var win, doc;
  try { win = window.parent; doc = win.document; } catch (e) { return; }

  // As colunas travadas ficam no CSS (vale para TODAS as linhas, inclusive as de baixo);
  // o JavaScript so marca a tabela e mede a largura da 1a coluna.
  var NOT = ':not(.sep):not(.sep-avb)';
  var CSS =
    '.dib-table.sticky-1 td:nth-child(1)' + NOT + ',' +
    '.dib-table.sticky-2 td:nth-child(1)' + NOT + ',' +
    '.dib-table.sticky-1 th:nth-child(1),' +
    '.dib-table.sticky-2 th:nth-child(1)' +
    '{ position: sticky !important; left: 0 !important; z-index: 2 !important; }' +
    '.dib-table.sticky-2 td:nth-child(2)' + NOT + ',' +
    '.dib-table.sticky-2 th:nth-child(2)' +
    '{ position: sticky !important; left: var(--dib-left2, 0px) !important; z-index: 2 !important;' +
    '  box-shadow: 8px 0 10px -8px rgba(0,0,0,.3) !important; }' +
    '.dib-table.sticky-1 td:nth-child(1)' + NOT + ',' +
    '.dib-table.sticky-2 td:nth-child(1)' + NOT + ',' +
    '.dib-table.sticky-2 td:nth-child(2)' + NOT +
    '{ background-color: var(--dib-card, #fff) !important; }' +
    '.dib-table.sticky-1 td:nth-child(1)' + NOT + '{ box-shadow: 8px 0 10px -8px rgba(0,0,0,.3) !important; }' +
    '.dib-table.sticky-1 th:nth-child(1),' +
    '.dib-table.sticky-2 th:nth-child(1),' +
    '.dib-table.sticky-2 th:nth-child(2)' +
    '{ background-color: var(--dib-head, #f0f2f6) !important; z-index: 3 !important; }' +
    '.dib-table.sticky-1 th:nth-child(1){ box-shadow: 8px 0 10px -8px rgba(0,0,0,.3) !important; }';

  var styleId = 'dib-sticky-style-v2';
  var estilo = doc.getElementById(styleId);
  if (!estilo) {
    estilo = doc.createElement('style');
    estilo.id = styleId;
    doc.head.appendChild(estilo);
  }
  estilo.innerHTML = CSS;

  function aplicar() {
    Array.prototype.forEach.call(doc.querySelectorAll('table.dib-table'), function (t) {
      var tr0 = t.querySelector('tr');
      if (!tr0) return;
      var cab = Array.prototype.map.call(tr0.children, function (c) {
        return (c.innerText || '').trim().toLowerCase();
      });
      var n = 0;
      if (cab[0] === 'trap' && cab[1] === 'galgo') n = 2;
      else if (cab[0] === 'avb') n = 1;
      if (!n) return;
      if (n === 2 && tr0.children[0]) {
        var w = Math.floor(tr0.children[0].getBoundingClientRect().width) - 1;
        if (w > 0) t.style.setProperty('--dib-left2', w + 'px');
      }
      if (!t.classList.contains('sticky-' + n)) t.classList.add('sticky-' + n);
    });
  }
  [0, 250, 700, 1500, 3000].forEach(function (ms) { setTimeout(aplicar, ms); });
  setInterval(aplicar, 800);
})();
</script>"""


def fixar_colunas():
    components.html(_JS_TRAVAR + f"<!-- {time.time()} -->", height=0)


def _ja_correu(c, data_str):
    """True se a corrida já aconteceu. Nesse caso a análise só pode usar corridas ANTERIORES ao dia (senão o Form do galgo já
    traz a própria corrida e a análise 'enxerga' o resultado)."""
    hoje = agora_uk()
    if data_str < hoje.strftime("%Y-%m-%d"):
        return True
    return data_str == hoje.strftime("%Y-%m-%d") and str(c.get("hora", "99:99")) <= hoje.strftime("%H:%M")


def analisar(c, classe_in, dist_in, pp_in):
    p = preparar(c["id"], c["data"], c, classe_in, dist_in, pp_in, so_antes=_ja_correu(c, c["data"]))
    if not p:
        return
    st.markdown(dib_ui.cabecalho(c, p, badge_g, hora_br), unsafe_allow_html=True)
    _n_esp = len([d for d in p["ds"] if d.get("name") != "vacant"])
    _real = resultado_corrida(c, _n_esp)
    if _real:
        try:
            mostrar_replay(c)   # replay do Racing Post logo acima do resultado
        except Exception:
            pass
        st.markdown(dib_ui.bloco_resultado(p, _real, badge), unsafe_allow_html=True)   # corrida finalizada: resultado logo abaixo do Post Pick
        if not any(l.get("split") for l in _real):
            try:
                _fd = _form_fresco(c["id"], c["data"]) or []
                _lin = []
                for d_ in _fd[:2]:
                    fs = d_.get("forms", [])
                    _lin.append(f"{d_.get('dogName')}: {len(fs)} linhas; datas: " + ", ".join(str(dib.norm_run(f)['date_str']) for f in fs[:3]))
                _f0 = (_fd[0].get("forms") or [None])[0] if _fd else None
                st.caption(f"🧪 Split não encontrado. Form fresco: {len(_fd)} galgos. " + " | ".join(_lin))
                if _f0:
                    st.text_area("Linha mais recente do 1º galgo no Form:", json.dumps(_f0, ensure_ascii=False)[:1200], height=140)
                if _SPLIT_DIAG.get("tent"):
                    st.text_area("Tentativas na ficha do galgo:", "\n".join(_SPLIT_DIAG["tent"]), height=160)
            except Exception as _e:
                st.caption(f"🧪 Split não encontrado ({type(_e).__name__}).")
        if len(_real) < _n_esp:
            st.caption(f"O app só leu as {len(_real)} primeiras posições de {_n_esp} galgos. O site publica o resultado completo uns 10 a 15 minutos "
                       "depois da corrida, então o app está lendo o endereço errado (o da lista do encontro, que só tem o top 3). "
                       "Abra o diagnóstico abaixo, toque em procurar o endereço e copie o relatório para o chat.")
            with st.expander("🧪 Diagnóstico: procurar o endereço do resultado completo"):
                painel_descobrir(c, "_an")
            st.button("🔄 Buscar posições restantes", key=f"btn_res2_{c['id']}", on_click=_pedir_resultado_agora, args=(c["id"],))
    elif _aco_devida(c, c["data"]):
        _ent = (st.session_state.get("_res_cache") or {}).get(f"res_{c['data']}_{c['id']}") or {}
        st.caption("🏁 Corrida já terminou, mas o resultado ainda não veio do site. " + ("; ".join(_ent.get("diag", [])) or "")
                   + " · tento de novo sozinho a cada minuto que você mexer na tela.")
        st.button("🔄 Buscar resultado agora", key=f"btn_res_{c['id']}", on_click=_pedir_resultado_agora, args=(c["id"],))
    st.markdown(dib_ui.cards_top3(p["rank"], badge), unsafe_allow_html=True)
    st.markdown(dib_ui.cabecalho_curto(c, p, hora_br), unsafe_allow_html=True)
    st.markdown(dib_ui.cards_avb(p["s1"], badge, taxa_avb_pista(c.get("pista"))), unsafe_allow_html=True)
    st.markdown(grafico_predictor(p["ds"]), unsafe_allow_html=True)
    with st.expander("📊 Planilha de Projeção (completa)"):
        st.markdown(dib.tabela_projecao(p["ds"]), unsafe_allow_html=True)
    if not p["pp"]:
        st.caption("Post Pick não encontrado automaticamente. Você pode digitar em ⚙️ Ajustes (ex: 1-2-5).")
        with st.expander("🔎 Diagnóstico do Post Pick (copie e cole no chat)", expanded=True):
            diag = buscar_post_pick(c["id"], c["data"], c)[1]
            linhas = [f"corrida {c['id']} {c['data']}"]
            for d_ in diag:
                linhas.append(f"{d_['Status']} | {d_['Endereço']} | chaves: {d_['Chaves']}")
                linhas += [f"    {x}" for x in d_["Pistas"]]
            relatorio = "\n".join(linhas)
            botao_copiar(relatorio)
            st.text_area("Relatório:", relatorio, height=200)
            st.dataframe(pd.DataFrame([{k: v for k, v in d_.items() if k != "Pistas"} for d_ in diag]),
                         use_container_width=True, hide_index=True)
    with st.expander("⚔️ Planilha de AvB (completa)"):
        dib.tabela_avb(p["s1"], "AvBs — 6 critérios de número/tempo (todos cumpridos; largada não conta; Categoria V ≥ D eliminatória)")
    if hasattr(dib, "gerar_observacoes"):
        dib.gerar_observacoes(p["rank"], p["s1"], p["ctx"])
    st.markdown(dib_ui.leitura_galgos(p["ctx"].get("leitura"), p["rank"], badge), unsafe_allow_html=True)

    st.markdown("---")
    with st.expander("📋 Exportar Análise (Copiar e Colar para o Chat)"):
        texto_gerado = gerar_texto_analise(c, p)
        botao_copiar(texto_gerado)
        st.text_area("Se o botão acima não funcionar, copie o texto aqui:", texto_gerado, height=200)
    fixar_colunas()








# ---------------------------------------------------------------- tela
_CSS_SIDEBAR = """<style>
section[data-testid="stSidebar"]{width:21rem !important;min-width:21rem !important;max-width:21rem !important;}
section[data-testid="stSidebar"] .stButton > button{padding:.35rem .4rem;min-height:0;}
span[data-baseweb="tag"]{background-color:#2F6BFF !important;color:#fff !important;}
div[data-baseweb="slider"]{filter:hue-rotate(228deg) saturate(1.15);}
section[data-testid="stSidebar"] .stButton > button p{font-size:.95rem;line-height:1.25;}
/* seletor Corridas / Filtro: lado a lado, como botões compactos (sem a bolinha do rádio) */
section[data-testid="stSidebar"] div[role="radiogroup"]{flex-wrap:nowrap !important;gap:.3rem !important;}
section[data-testid="stSidebar"] div[role="radiogroup"] > label{margin:0 !important;padding:.3rem .4rem !important;border:1px solid rgba(128,128,128,.4);border-radius:999px;white-space:nowrap;}
section[data-testid="stSidebar"] div[role="radiogroup"] > label > div:first-child{display:none !important;}
section[data-testid="stSidebar"] div[role="radiogroup"] > label p{font-size:.8rem !important;white-space:nowrap;}
section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked){background:#2F6BFF;border-color:#2F6BFF;}
section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) p{color:#fff !important;}
</style>"""


# ---------------------------------------------------------------- filtro de galgos
_FIL_METRICAS = [("overall", "Overall"), ("split", "Melhor Split"), ("time", "Melhor Time"),
                 ("cons_split", "Cons. Split"), ("cons_time", "Cons. Time"),
                 ("msplit", "Média Split"), ("mtime", "Média Time"), ("tadj", "Tadj"),
                 ("rec", "Recup. média")]


def _ranks_corrida(ds):
    """Posicao (1 = melhor) de cada galgo em cada metrica, dentro da corrida."""
    out = {d["trap"]: {} for d in ds}
    for k, _ in _FIL_METRICAS:
        if k == "overall":
            for d in ds:
                if not d.get("nd") and d.get("pos"):
                    out[d["trap"]][k] = int(d["pos"])
            continue
        vals = [(d["trap"], d[k]) for d in ds if not d.get("nd") and d.get(k) is not None]
        vals.sort(key=lambda x: x[1], reverse=(k == "rec"))
        for r, (t, _) in enumerate(vals, 1):
            out[t][k] = r
    return out


_PP_OPCOES = ["1º do Post Pick", "2º do Post Pick", "3º do Post Pick", "Fora do Post Pick"]


def _passa_filtro(d, rk, f, pp=()):
    if d.get("nd"):
        return False
    sel_pp = f.get("pp")
    if sel_pp:
        if not pp:
            return False  # corrida sem Post Pick conhecido: não dá para afirmar
        if d["trap"] in pp:
            rot = f"{pp.index(d['trap']) + 1}º do Post Pick"
            if rot not in sel_pp:
                return False
        elif "Fora do Post Pick" not in sel_pp:
            return False
    for k, _ in _FIL_METRICAS:
        sel_ = f.get(k)
        if sel_ and rk.get(k) not in sel_:
            return False
    if f.get("perfil") and d.get("perfil") not in f["perfil"]:
        return False
    pmin, pmax = f.get("peso", (None, None))
    if pmin is not None and (d.get("peso") is None or d["peso"] < pmin):
        return False
    if pmax is not None and (d.get("peso") is None or d["peso"] > pmax):
        return False
    rmin, rmax = f.get("rec_faixa", (None, None))
    if rmin is not None or rmax is not None:
        if d.get("rec") is None:
            return False
        if rmin is not None and d["rec"] < rmin:
            return False
        if rmax is not None and d["rec"] > rmax:
            return False
    if (d.get("conf") or 0) < f.get("conf_min", 0):
        return False
    return True


def painel_filtro(lista, data_str, classe_in, dist_in, pp_in):
    st.markdown("### 🔎 Filtro de galgos")
    st.caption("Escolha as características (pode marcar mais de uma em cada). Os filtros se combinam (E). "
               "As posições são do galgo **dentro da própria corrida** (1º = melhor; em Recup. 1º = maior recuperação). "
               "Campo vazio = sem filtro.")
    pos = [1, 2, 3, 4, 5, 6]
    f = {}
    cols = st.columns(4)
    for i, (k, nome) in enumerate(_FIL_METRICAS):
        with cols[i % 4]:
            f[k] = st.multiselect(nome, pos, key=f"fil_{k}", format_func=lambda x: f"{x}º")
    rmin_, rmax_ = st.slider("Recup. média — margem (%)", -50, 50, (-50, 50), step=1, key="fil_rec_faixa",
                             help="Recuperação média em % (positivo = ganha posições na corrida). "
                                  "Nas pontas (-50 / 50) não há limite.")
    f["rec_faixa"] = (rmin_ if rmin_ > -50 else None, rmax_ if rmax_ < 50 else None)
    f["pp"] = st.multiselect("Post Pick", _PP_OPCOES, key="fil_pp",
                             help="Escolha 'Fora do Post Pick' para galgos que o mercado não colocou. "
                                  "Corridas sem Post Pick conhecido ficam de fora quando este filtro está ativo.")
    c1, c2, c3 = st.columns(3)
    with c1:
        f["perfil"] = st.multiselect("Perfil", ["Limpo", "Irregular", "Trombador"], key="fil_perfil")
    with c2:
        pmin, pmax = st.slider("Peso (kg)", 20.0, 40.0, (20.0, 40.0), step=0.5, key="fil_peso")
        f["peso"] = (pmin if pmin > 20.0 else None, pmax if pmax < 40.0 else None)
    with c3:
        f["conf_min"] = st.slider("Confiança mínima (%)", 0, 100, 0, step=5, key="fil_conf")

    cache = st.session_state.setdefault("fil_dados", {})
    chave = f"{data_str}|{len(lista)}|{lista[0]['id'] if lista else ''}|{classe_in}|{dist_in}|{pp_in}"
    dados = cache.get(chave)
    ja = len(dados) if dados else 0
    st.markdown("---")
    b1, b2 = st.columns([1, 3])
    with b1:
        carregar = st.button(f"⚙️ Analisar {len(lista)} corridas" if not dados else "🔄 Reanalisar", key="fil_carregar")
    with b2:
        if dados is None:
            st.caption("Primeiro analise as corridas do dia (respeita o filtro de Pistas da barra lateral). "
                       "Depois, mudar os filtros é instantâneo.")
        else:
            st.caption(f"{ja} corridas analisadas.")
    if carregar:
        dados = {}
        barra = st.progress(0.0, text="Analisando corridas...")
        for i, c in enumerate(lista):
            try:
                p = preparar(c["id"], data_str, c, classe_in, dist_in, pp_in, so_antes=_ja_correu(c, data_str))
            except Exception:
                p = None
            if p:
                dados[c["id"]] = (c, p, _ranks_corrida(p["ds"]))
            barra.progress((i + 1) / max(len(lista), 1), text=f"Analisando {i + 1}/{len(lista)}")
        barra.empty()
        cache.clear()
        cache[chave] = dados
        st.rerun()
    if not dados:
        return

    ativo = any(f.get(k) for k, _ in _FIL_METRICAS) or f["perfil"] or f["pp"] or f["peso"] != (None, None) or f["rec_faixa"] != (None, None) or f["conf_min"] > 0
    if not ativo:
        st.info("Defina pelo menos um filtro para ver as corridas.")
        return
    achadas, total = 0, 0
    blocos = []
    for c, p, rk in sorted(dados.values(), key=lambda x: (x[0]["hora"], x[0]["pista"])):
        pp_l = [int(x) for x in re.findall(r"[1-6]", str(p.get("pp") or ""))]
        bons = [d for d in sorted(p["ds"], key=lambda d: d["trap"]) if _passa_filtro(d, rk.get(d["trap"], {}), f, pp_l)]
        if not bons:
            continue
        achadas += 1
        total += len(bons)
        linhas = []
        for d in bons:
            r = rk[d["trap"]]
            linhas.append([dib.trap_label(d), dib.nome_marcado(d) + dib.brt_html(d),
                           f"{r.get('overall', '-')}º", dib.perfil_pilula(d["perfil"]),
                           (f"{pp_l.index(d['trap']) + 1}º" if d["trap"] in pp_l else ("fora" if pp_l else "-")), dib.peso_txt(d),
                           *[(f"{r[k]}º · {d[k]:.{2}f}" if r.get(k) and d.get(k) is not None else "-")
                             for k in ("split", "time", "cons_split", "cons_time", "msplit", "mtime", "tadj", "rec")],
                           f"{d['conf']:.0f}%"])
        tab = dib.tbl(["Trap", "Galgo", "Overall", "Perfil", "Post<br>Pick", "Peso", "Melhor<br>Split", "Melhor<br>Time",
                       "Cons.<br>Split", "Cons.<br>Time", "Média<br>Split", "Média<br>Time", "Tadj", "Recup.<br>Média", "Conf."],
                      linhas, sticky=2, w1=64, w2=125)
        blocos.append((c, p, tab))
    st.success(f"{total} galgos em {achadas} corridas (de {len(dados)} analisadas).")
    for c, p, tab in blocos:
        st.markdown(f"**{c['pista']} {c['hora']} (BR {hora_br(c['hora'], True)}) · Race {c.get('num', '')} · "
                    f"{p['classe']} · {int(p['dist'])}m**")
        st.markdown(tab, unsafe_allow_html=True)
    fixar_colunas()


# ====================================================================== SITE NOVO (dez/2026)
# O Racing Post refez o site (Next.js). Estas definições SUBSTITUEM as antigas (blocks.sd) e usam dib_site.py.
import dib_site
import copy as _copy


def _gt(u, t=20):
    return http().get(u, timeout=t)


def _gt_com(h):
    """get ligado a uma conexão já obtida (para threads: evita chamar o cache do Streamlit fora da thread principal)."""
    return lambda u, t=20: h.get(u, timeout=t)


@st.cache_resource
def _caches_site():
    # O Streamlit executa o app.py inteiro a cada toque: dicionários comuns eram recriados vazios e a lista do dia
    # (1 página de 1 MB + 1 por pista) era baixada de novo a cada clique. Aqui eles ficam guardados no servidor.
    return {"slugs": {}, "lista": {}, "meta": {}, "cartao": {}, "pref": set()}


_CX = _caches_site()
_SLUGS = _CX["slugs"]          # data -> {id da corrida: slug da pista}
_LISTA_C = _CX["lista"]        # data -> (hora, (corridas, tentativas, primeira))
_META_DIA = _CX["meta"]        # data -> {(slug, hora): (classe, distancia)}
_CARTAO_C = _CX["cartao"]      # "id|data" -> (hora, resultado do extrair)
_PREF_EM_CURSO = _CX["pref"]   # ids de corridas sendo pré-carregadas


def _achar_slug(race_id, data_str):
    if SOMENTE_COLAR or not str(race_id).isdigit():     # corrida colada (id "m...") ou app só de colar: nunca consulta o site
        return ""
    if str(race_id) not in _SLUGS.get(data_str, {}):
        try:
            buscar_lista(data_str, "")
        except Exception:
            pass
    return _SLUGS.get(data_str, {}).get(str(race_id), "")


def buscar_lista(data_str, url_custom=""):
    ent = _LISTA_C.get(data_str)
    if ent and time.time() - ent[0] < 180 and ent[1][0]:
        return _copy.deepcopy(ent[1])
    _g = _gt_com(http())
    corridas, tent, prim = dib_site.lista_dia(data_str, _g)
    if corridas:
        _SLUGS[data_str] = {c["id"]: c["slug"] for c in corridas}
        meta = _META_DIA.setdefault(data_str, {})
        faltam = [slug for slug in sorted({c["slug"] for c in corridas})
                  if not any((slug, c["hora"]) in meta for c in corridas if c["slug"] == slug)]
        if faltam:       # uma página por pista, todas ao mesmo tempo (antes: uma depois da outra)
            def _meta1(slug):
                try:
                    dib_site.completar_meta_pista(corridas, data_str, slug, _g)
                except Exception:
                    pass
            with ThreadPoolExecutor(max_workers=4) as _ex:
                list(_ex.map(_meta1, faltam, timeout=40))
            for c in corridas:
                if c["grade"]:
                    meta[(c["slug"], c["hora"])] = (c["grade"], c["dist"])
        for c in corridas:
            g = meta.get((c["slug"], c["hora"]))
            if g and not c["grade"]:
                c["grade"], c["dist"] = g
        _LISTA_C[data_str] = (time.time(), (corridas, tent, prim))
    return _copy.deepcopy((corridas, tent, prim))


def _extrair_cartao(race_id, r_date, slug=""):
    """Cartão + ficha de cada galgo (guardado 5 min). Levanta erro com o motivo se falhar."""
    chave = f"{race_id}|{r_date}"
    ent = _CARTAO_C.get(chave)
    if ent and time.time() - ent[0] < 300:
        return ent[1]
    slug = slug or _achar_slug(race_id, r_date)
    if not slug:
        raise RuntimeError("não achei a pista desta corrida na lista do dia")
    res = dib_site.extrair_novo(race_id, r_date, slug, _gt_com(http()))
    _CARTAO_C[chave] = (time.time(), res)
    return res


URL_AO_VIVO = "https://greyhounds.attheraces.com/video/live-video"


def mostrar_ao_vivo():
    """A transmissão ao vivo é do At The Races e só toca no site dele (a licença do player não vale dentro de outro app).
    O /api/live do Racing Post é só o fluxo de estados das corridas (Parading, Approaching...), sem vídeo."""
    st.markdown("### 📺 Ao vivo")
    st.caption("A transmissão é do At The Races e só toca no site deles: a licença do player não permite tocar dentro de outro app. "
               "Dica: no celular, use a tela dividida (app de um lado, vídeo do outro).")
    st.link_button("📺 Abrir a transmissão ao vivo", URL_AO_VIVO, use_container_width=True)
    try:
        js = _gt(f"{BASE}/api/next-race").json()
        st.caption(f"Próxima corrida: {js.get('trackName', '')} {js.get('offTime', '')} (Reino Unido) · BR {hora_br(js.get('offTime', ''), True)}")
    except Exception:
        pass


def prefetch_proximas(lista, sel, data_str, n=2):
    """Baixa em segundo plano o cartão e as fichas das próximas corridas da lista, para a troca de corrida ser instantânea."""
    try:
        if not sel or not lista:
            return
        ids = [c["id"] for c in lista]
        if sel.get("id") not in ids:
            return
        i = ids.index(sel["id"])
        alvo = [c for c in lista[i + 1:] if not c.get("feita") and c.get("slug")][:n]
        alvo = [c for c in alvo if f"{c['id']}|{data_str}" not in _CARTAO_C and c["id"] not in _PREF_EM_CURSO]
        if not alvo:
            return
        get = _gt_com(http())
        for c in alvo:
            _PREF_EM_CURSO.add(c["id"])

        def _rodar():
            for c in alvo:
                try:
                    _CARTAO_C[f"{c['id']}|{data_str}"] = (time.time(), dib_site.extrair_novo(c["id"], data_str, c["slug"], get))
                except Exception:
                    pass
                finally:
                    _PREF_EM_CURSO.discard(c["id"])
        threading.Thread(target=_rodar, daemon=True, name="prefetch").start()
    except Exception:
        pass


def _extrair_para_preparar(race_id, r_date, c, silencioso=False):
    try:
        return _extrair_cartao(race_id, r_date, (c or {}).get("slug", ""))
    except Exception as e:
        import traceback as _tb
        _loc = " < ".join(f"{f.filename.split('/')[-1]}:{f.lineno} {f.name}" for f in _tb.extract_tb(e.__traceback__)[-4:])
        dib.ULTIMO_ERRO_EXTRAIR[0] = f"{type(e).__name__}: {e} [{_loc}]"
        if not silencioso:
            st.error(f"Erro ao ler a corrida no site novo: {e}  [{_loc}]")
        return None


def _resultado_do_form(race_id, data_str, fresco=False):
    slug = _achar_slug(race_id, data_str)
    if not slug:
        return []
    try:
        return dib_site.resultado_novo(race_id, data_str, slug, _gt)[0]
    except Exception:
        return []


def buscar_resultado(race_id, data_str, track_id="", r_time=""):
    slug = _achar_slug(race_id, data_str)
    linhas, det = ([], "sem pista") if not slug else dib_site.resultado_novo(race_id, data_str, slug, _gt)
    tent = [{"Status": det, "Galgos": len(linhas), "Endereço": f"/results/{data_str}/{slug}/{race_id}"}]
    return linhas, tent, {"json": "", "clip": ""}


def _preencher_split(real, c):
    return real       # o resultado do site novo já traz o split (coluna Sect)


def buscar_post_pick(race_id, data_str, c=None):
    """Post Pick do site novo: vem da página da reunião (já usada pela lista), um pedido por pista a cada 5 min."""
    try:
        if c and c.get("slug"):
            pp = dib_site.post_pick_pista(data_str, c["slug"], _gt).get(c.get("hora") or "", "")
            return pp, [{"Status": 200, "Endereço": f"/racecards/{data_str}/{c['slug']}", "Chaves": "Post pick", "Pistas": [f"{c.get('hora')}: {pp or '(não achei)'}"]}]
    except Exception as e:
        return "", [{"Status": "-", "Endereço": "post pick", "Chaves": f"erro {type(e).__name__}: {e}", "Pistas": []}]
    return "", []




@st.cache_data(ttl=120, show_spinner=False)
def buscar_replay(clip, race_id, data_str, track_id="", r_time=""):
    url, det = dib_site.replay_novo(race_id, _gt)
    return url, [{"Status": "-", "Amostra": det, "Endereço": f"/api/replay/{race_id}"}]


def mostrar_form(c):
    st.markdown(titulo_corrida(c, None, "📄 Form · "))
    try:
        dogs = _extrair_cartao(c["id"], c["data"], c.get("slug", ""))[0]
    except Exception as e:
        st.warning(f"Não consegui carregar o Form desta corrida: {e}")
        return
    heads = ["Data", "Pista", "Dis", "Trp", "Split", "Bends", "Fin", "By", "Win/Sec", "Remarks", "WnTm", "Gng", "Wght", "SP", "Grade", "CalTm"]
    for dog in dogs:
        if dog["name"] == "vacant":
            continue
        st.markdown(f"{badge(dog['trap'])} **{dog['name']}**" + (f" · {dog['brt_txt']}" if dog.get("brt_txt") else ""), unsafe_allow_html=True)
        rows = []
        for n in dog["runs"][:5]:    # como no site: só as 5 últimas corridas
            rows.append([n.get("data_txt") or n["date_str"], n.get("track_txt") or n["track"], f"{int(n['dist'])}m" if n["dist"] else "", n["trap"] or "",
                         n["split"] or "", n["bends"], n.get("pos_txt", ""), n.get("by_txt", ""), n.get("winsec", ""), n["remarks"],
                         n["wntm"] or "", n["gng"], n["weight"] or "", n.get("sp", ""), n["grade"], n["caltm"] or ""])
        if rows:
            tabela_html(heads, rows)
        else:
            st.caption("Sem corridas anteriores.")


def _colar_semear():
    """Recoloca as corridas coladas no cache do cartão (o cache some quando o app é recarregado)."""
    for rid, dados in (st.session_state.get("colados_dados") or {}).items():
        c = (st.session_state.get("colados") or {}).get(rid)
        if c:
            _CARTAO_C[f"{rid}|{c['data']}"] = (time.time() + 10 ** 9, dados)


def _colar_adicionar():
    txt = st.session_state.get("colar_txt", "")
    st.session_state["colar_txt"] = ""      # esvazia o campo interno (o mesmo texto pode ser colado de novo)
    st.session_state["colar_erro"] = True
    col = st.session_state.setdefault("colados", {})
    dad = st.session_state.setdefault("colados_dados", {})
    try:
        lista, avisos = dib_colar.ler_texto(txt)
    except Exception as e:
        st.session_state["colar_msg"] = f"Não consegui ler o texto ({type(e).__name__}: {e})."
        return
    if not lista:
        st.session_state["colar_msg"] = ("Não encontrei a corrida. Copie a página inteira da aba Form, desde o topo "
                                         "(a linha com a data, como 'Sat 26 Dec 2026') até o último galgo.")
        return
    col.clear()          # a colagem nova substitui a análise anterior
    dad.clear()
    for c, dados in lista:
        col[c["id"]] = c
        dad[c["id"]] = dados
        st.session_state["colar_sel"] = c["id"]
    st.session_state["colar_erro"] = False
    st.session_state["colar_msg"] = (f"{len(lista)} corrida(s) adicionada(s): "
                                     + "; ".join(f"{c['hora']} {c['pista']} ({len([d for d in dd[0] if d['name'] != 'vacant'])} galgos)" for c, dd in lista)
                                     + ("  ·  " + " ".join(avisos) if avisos else ""))


def _colar_limpar():
    st.session_state["colados"] = {}
    st.session_state["colados_dados"] = {}
    st.session_state["colar_msg"] = "Lista esvaziada."


def analisar_colado(c, pp_in=""):
    """Mesma análise da aba Corridas, só com o que está colado (nenhum pedido ao site: sem resultado, replay nem Post Pick automático)."""
    p = preparar(c["id"], c["data"], c, "", 0, pp_in, so_antes=True, silencioso=True)
    if not p:
        st.warning("Não consegui analisar esta corrida.")
        return
    st.markdown(dib_ui.cabecalho(c, p, badge_g, hora_br), unsafe_allow_html=True)
    st.markdown(dib_ui.cards_top3(p["rank"], badge), unsafe_allow_html=True)
    st.markdown(dib_ui.cabecalho_curto(c, p, hora_br), unsafe_allow_html=True)
    st.markdown(dib_ui.cards_avb(p["s1"], badge, taxa_avb_pista(c.get("pista"))), unsafe_allow_html=True)
    st.markdown(grafico_predictor(p["ds"]), unsafe_allow_html=True)
    with st.expander("📊 Planilha de Projeção (completa)"):
        st.markdown(dib.tabela_projecao(p["ds"]), unsafe_allow_html=True)
    with st.expander("⚔️ Planilha de AvB (completa)"):
        dib.tabela_avb(p["s1"], "AvBs — 6 critérios de número/tempo (todos cumpridos; largada não conta; Categoria V ≥ D eliminatória)")
    if hasattr(dib, "gerar_observacoes"):
        dib.gerar_observacoes(p["rank"], p["s1"], p["ctx"])
    st.markdown(dib_ui.leitura_galgos(p["ctx"].get("leitura"), p["rank"], badge), unsafe_allow_html=True)
    st.markdown("---")
    with st.expander("📋 Exportar Análise (Copiar e Colar para o Chat)"):
        texto_gerado = gerar_texto_analise(c, p)
        botao_copiar(texto_gerado)
        st.text_area("Se o botão acima não funcionar, copie o texto aqui:", texto_gerado, height=200)
    fixar_colunas()


_CSS_COLAR = """<style>
div[data-testid="stElementContainer"]:has(textarea[aria-label="colar_oculto"]),
div.element-container:has(textarea[aria-label="colar_oculto"]){position:absolute!important;left:-9999px!important;width:1px!important;height:1px!important;overflow:hidden!important}
[data-testid="stSidebar"],[data-testid="stSidebarCollapsedControl"],[data-testid="collapsedControl"]{display:none!important}
.dib-logo-topo{width:100%;border-radius:14px;display:block;margin:0 0 10px 0}
</style>"""

_HTML_BOTAO_COLAR = """<style>
html,body{margin:0;padding:0;background:transparent}
#b{width:100%;height:28px;border:0;border-radius:9px;background:#16a34a;color:#fff;font:700 15px/1 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;letter-spacing:.3px;cursor:pointer;box-shadow:0 1px 3px rgba(0,0,0,.25)}
#b:active{background:#15803d}
#b:disabled{background:#4ade80;cursor:default}
#m{font:13px/1.3 system-ui,sans-serif;color:#b91c1c;margin-top:4px;text-align:center}
</style>
<button id="b">Analisar</button><div id="m"></div>
<script>
(function(){
  var b=document.getElementById('b'), m=document.getElementById('m');
  function ler(){
    return navigator.clipboard.readText().catch(function(){ return window.parent.navigator.clipboard.readText(); });
  }
  function alt(px){ try{ window.frameElement.style.height=px+'px'; }catch(e){} }
  function aviso(t){ m.textContent=t; alt(78); }
  function reset(){ b.disabled=false; b.textContent='Analisar'; }
  b.onclick=function(){
    m.textContent=''; alt(32);
    ler().then(function(t){
      if(!t || t.trim().length<80){ aviso('Não há um Form copiado. Copie a página da aba Form (da linha da data até o último galgo) e toque de novo.'); return; }
      var P=window.parent, d=P.document;
      var ta=d.querySelector('textarea[aria-label="colar_oculto"]');
      if(!ta){ aviso('Recarregue a página e tente de novo.'); return; }
      b.disabled=true; b.textContent='Analisando…';
      ta.focus();
      var set=Object.getOwnPropertyDescriptor(P.HTMLTextAreaElement.prototype,'value').set;
      set.call(ta,t);
      ta.dispatchEvent(new P.Event('input',{bubbles:true}));
      ta.dispatchEvent(new P.KeyboardEvent('keydown',{key:'Enter',code:'Enter',keyCode:13,which:13,ctrlKey:true,bubbles:true}));
      ta.blur();
      setTimeout(reset,2500);
    }).catch(function(){
      aviso('Não consegui ler o que você copiou. Quando o navegador perguntar, permita colar, e toque de novo.');
    });
  };
})();
</script>"""


def mostrar_colar():
    import dib_logo
    st.markdown(_CSS_COLAR, unsafe_allow_html=True)
    st.markdown(f"<img class='dib-logo-topo' src='data:image/jpeg;base64,{dib_logo.LOGO_B64}' alt='DIB Greyhound'>", unsafe_allow_html=True)
    # campo interno (fora da tela): o botão abaixo copia para ele o que está na área de transferência
    st.text_area("colar_oculto", key="colar_txt", label_visibility="collapsed", on_change=_colar_adicionar)
    components.html(_HTML_BOTAO_COLAR, height=32)
    msg = st.session_state.get("colar_msg", "")
    col = st.session_state.get("colados") or {}
    if msg and st.session_state.get("colar_erro"):
        st.warning(msg)
    if not col:
        st.caption("Copie o Form no Greyhound Bet (aba Form, da linha da data até o último galgo) e toque em Analisar.")
        return
    _colar_semear()
    rid = sorted(col, key=lambda i: (col[i]["data"], col[i]["hora"]))[-1]
    c = col[rid]
    with st.expander("⚙️ Post Pick (opcional)"):
        pp_in = st.text_input("Post Pick (ex.: 1-2-5)", key="colar_pp")
    _nomes = ["📋 Análise", "📄 Form"]
    _vista = st.radio("Vista", _nomes, horizontal=True, key="vista_colar", label_visibility="collapsed")
    if _vista == _nomes[1]:
        mostrar_form(c)
    else:
        analisar_colado(c, pp_in)


def autoteste_site_novo(data_str):
    """Roda o leitor novo ao vivo e mostra o que ele entendeu (e trechos do site quando não entende)."""
    L, t0 = [], time.time()
    corridas, tent, _ = dib_site.lista_dia(data_str, _gt)
    L.append(f"LISTA: {len(corridas)} corridas, {len({c['slug'] for c in corridas})} pistas | status {tent[0]['Status']}")
    for c in corridas[:3]:
        L.append("  " + str(c))
    if not corridas:
        return "\n".join(L)
    slug0 = corridas[0]["slug"]
    r = _gt(f"{BASE}/racecards/{data_str}/{slug0}")
    if r is not None:
        T = dib_site.texto(r.text)
        n = dib_site.completar_meta_pista(corridas, data_str, slug0, _gt)
        L.append(f"PAGINA DA PISTA /racecards/{data_str}/{slug0}: status {r.status_code}, {len(r.text)} bytes, classe/distância lidas: {n}")
        j = T.find("Grade")
        L.append("  TEXTO (trecho com 'Grade'): " + (T[max(0, j - 250):j + 450] if j >= 0 else T[900:1700]))
        L.append("  ex.: " + str([c for c in corridas if c["slug"] == slug0][:2]))
    cartao = next((c for c in corridas if not c["feita"]), None)
    feita = next((c for c in corridas if c["feita"]), None)
    if cartao:
        try:
            dogs, meta, mi = dib_site.extrair_novo(cartao["id"], data_str, cartao["slug"], _gt)
            L.append(f"CARTAO {cartao['pista']} {cartao['hora']} ({cartao['id']}): meta {mi}")
            for d in dogs:
                if d["name"] != "vacant":
                    ult = d["runs"][0] if d["runs"] else {}
                    L.append(f"  T{d['trap']} {d['name']} | {len(d['runs'])} corridas | BRT {d['brt']} {d['brt_txt']} | odds {d['odds_pre']} | última: "
                             f"{ {k: ult.get(k) for k in ('date_str', 'track', 'dist', 'grade', 'split', 'bends', 'fin', 'caltm', 'remarks')} }")
                    L.append(f"     treinador={d.get('trainer')!r} | topspeed={d.get('topspeed')} | form={d.get('form_str')!r} | smart view={d.get('sv')} | idade(m)={d.get('idade_m')} | vit/corridas={d.get('carr_vit')}/{d.get('carr_corr')} | rating={d.get('rating_rp')} | estrelas={d.get('stars_rp')}")
        except Exception as e:
            L.append(f"CARTAO {cartao['id']}: ERRO {type(e).__name__}: {e}")
    L.append("AVISOS DE DATA NA FICHA: " + str(dib_site.AVISOS[:6]))
    L.append("FICHA (última lida): cabeçalho=" + str(dib_site.FICHA_DIAG.get("head")) + " | linhas na tabela=" + str(dib_site.FICHA_DIAG.get("n_linhas"))
             + " | corridas lidas=" + str(dib_site.FICHA_DIAG.get("n_runs")))
    for _r in (dib_site.FICHA_DIAG.get("linhas") or [])[:3]:
        L.append(f"  linha ({len(_r)} células): {_r}")
    L.append("NOMES SEM dogName DIRETO: " + str(dib_site.NOME_DIAG))
    L.append("PISTAS SEM MAPA (abreviação não reconhecida): " + str(sorted(dib_site.PISTAS_SEM_MAPA)))
    L.append("FICHA sem distância na tabela (linhas): " + str(dib_site.FICHA_DIAG.get("sem_dist")) + " | distância inferida pelo tempo: " + str(dib_site.FICHA_DIAG.get("dist_inferida")))
    L.append("FICHA HTML da 1ª linha: " + str(dib_site.FICHA_DIAG.get("html_linha")))
    if cartao:
        for _suf in ("/form", "?tab=form", "/smart-view"):
            try:
                _rr = _gt(f"{BASE}/racecards/{data_str}/{cartao['slug']}/{cartao['id']}{_suf}")
                _tt = dib_site.texto(_rr.text) if _rr is not None else ""
                L.append(f"PROBE cartão{_suf}: status {_rr.status_code if _rr is not None else '-'} | {len(_tt)} car. | tem 'Best recent': {'Best recent' in _tt} | tem 'CALTM': {'CALTM' in _tt.upper()}")
            except Exception as e:
                L.append(f"PROBE cartão{_suf}: ERRO {type(e).__name__}")
        # novo: o que a Smart View, o cartão e a ficha trazem de Treinador, Idade, Sexo e Score (para gravar no CSV)
        try:
            _rr = _gt(f"{BASE}/racecards/{data_str}/{cartao['slug']}/{cartao['id']}/smart-view")
            if _rr is not None:
                _tt = dib_site.texto(_rr.text)
                L.append("SMART VIEW (texto, 2500 car.): " + _tt[:2500])
                L.append("SMART VIEW (HTML do 1º bloco com 'Score'): " + (_rr.text[max(0, _rr.text.find("Score") - 600):_rr.text.find("Score") + 900] if "Score" in _rr.text else "(não achei 'Score' no HTML)"))
        except Exception as e:
            L.append(f"SMART VIEW: ERRO {type(e).__name__}: {e}")
        try:
            _rc = _gt(f"{BASE}/racecards/{data_str}/{cartao['slug']}/{cartao['id']}")
            if _rc is not None:
                _tc = dib_site.texto(_rc.text)
                for _pal in ("Trainer", "Age", "Sire", "Dam", "Colour", "Sex"):
                    _j = _tc.find(_pal)
                    L.append(f"CARTÃO texto em torno de '{_pal}': " + (_tc[max(0, _j - 120):_j + 220] if _j >= 0 else "(não achei)"))
                try:
                    _rf = (meta or {}).get("raw_first") or {}
                    L.append("RUNNER (campos do 1º galgo no cartão): " + str({k: (str(v)[:60]) for k, v in _rf.items()}))
                except Exception: pass
                _m = re.search(r'href="(/dogs/\d+/[^"#?]+)"', _rc.text)
                if _m:
                    _rd = _gt(BASE + _m.group(1))
                    if _rd is not None:
                        _td = dib_site.texto(_rd.text); _k = _td.find("Career form")
                        L.append(f"FICHA {_m.group(1)} cabeçalho (antes de 'Career form'): " + _td[:max(300, min(_k if _k > 0 else 1500, 1500))])
        except Exception as e:
            L.append(f"CARTÃO/FICHA extra: ERRO {type(e).__name__}: {e}")
    if feita:
        try:
            lin, det = dib_site.resultado_novo(feita["id"], data_str, feita["slug"], _gt)
            L.append(f"RESULTADO {feita['pista']} {feita['hora']} ({feita['id']}): {len(lin)} linhas ({det})")
            for x in lin:
                L.append("  " + str(x))
            if not lin:
                rr = _gt(f"{BASE}/results/{data_str}/{feita['slug']}/{feita['id']}")
                T = dib_site.texto(rr.text) if rr is not None else ""
                j = T.find("Finishing order")
                L.append("  TEXTO: " + T[j:j + 1500])
                trs = re.findall(r"<tr\b.*?</tr>", rr.text or "", re.S)[:3] if rr is not None else []
                for tr in trs:
                    L.append("  <tr>: " + re.sub(r"\s+", " ", tr)[:700])
            L.append("REPLAY: " + str(dib_site.replay_novo(feita["id"], _gt))[:200])
        except Exception as e:
            L.append(f"RESULTADO: ERRO {type(e).__name__}: {e}")
    L.append(f"(duração {time.time() - t0:.0f}s)")
    return "\n".join(L)
# ====================================================================== FIM SITE NOVO


_JS_SEM_BADGE = """<script>
(function () {
  var win, d;
  try { win = window.parent; d = win.document; } catch (e) { return; }
  var css = '[class*="_viewerBadge_"],[class*="_profileContainer_"],[class*="viewerBadge"],[class*="profileContainer"],' +
            '[data-testid="appCreatorAvatar"],[data-testid="stAppViewerBadge"]{display:none!important;visibility:hidden!important;}';
  if (!d.getElementById("dib-sem-badge")) {
    var s = d.createElement("style"); s.id = "dib-sem-badge"; s.textContent = css; d.head.appendChild(s);
  }
  function esconde() {
    try {
      d.querySelectorAll('[class*="viewerBadge"],[class*="profileContainer"],[data-testid="appCreatorAvatar"]').forEach(function (e) {
        e.style.setProperty("display", "none", "important");
      });
    } catch (e) {}
  }
  esconde();
  var n = 0, t = win.setInterval(function () { esconde(); if (++n > 60) win.clearInterval(t); }, 1000);
})();
</script>"""


def injetar_sem_badge():
    """Esconde os botões do canto inferior direito do Streamlit Cloud (Hosted with Streamlit / Created by)."""
    components.html(_JS_SEM_BADGE, height=0)


def main():
    if not SOMENTE_COLAR:
        worker_acomp()      # inicia o acompanhamento em segundo plano (uma vez por servidor)
    dib_ui.aplicar_tema()
    st.markdown(_CSS_SIDEBAR, unsafe_allow_html=True)
    injetar_sem_badge()
    # a página principal começa direto na análise (o logo agora fica no topo do menu lateral; o espaço do topo já é pequeno em dib_ui)
    if SOMENTE_COLAR:      # app só de colar: sem menu lateral, logo e botão no topo da página
        mostrar_colar()
        return
    with st.sidebar:
        dib.mostrar_logo()  # logo no topo do menu lateral (fundo branco no tema claro, preto no escuro; assets/logo_*.jpg)
        st.markdown("<div style='height:22px'></div>", unsafe_allow_html=True)   # respiro: sem isso o logo cobre a primeira linha do menu
        if SOMENTE_COLAR:
            modo_txt = "📋 Colar"
        else:
            modo_txt = st.radio("Ver", ["🏁 Corridas", "🔎 Filtro", "📺 Ao vivo", "📋 Colar"], horizontal=True, label_visibility="collapsed")
        modo = "fil" if "Filtro" in modo_txt else ("live" if "Ao vivo" in modo_txt else ("col" if "Colar" in modo_txt else "ana"))
    if modo == "col":      # corridas coladas do Form: não carrega lista nem pede nada ao site
        if st.session_state.get("modo_ant") != "col":
            fechar_sidebar()
        st.session_state["modo_ant"] = "col"
        mostrar_colar()
        return
    if modo == "live":     # só a transmissão: não carrega lista nem análise
        if st.session_state.get("modo_ant") != "live":
            fechar_sidebar()   # no celular o menu cobre a tela: fecha para mostrar o vídeo
        st.session_state["modo_ant"] = "live"
        mostrar_ao_vivo()
        return
    with st.sidebar:
        data = st.date_input("Data", value=agora_uk().date())
        data_str = data.strftime("%Y-%m-%d")
        ocultar = st.checkbox("Ocultar corridas já realizadas", value=True) if modo == "ana" else False
        with st.expander("⚙️ Ajustes (opcional)"):
            classe_in = st.text_input("Classe (vazio = da lista)", value="")
            dist_in = st.number_input("Distância (m) - 0 = da lista", value=0, step=10)
            pp_in = st.text_input("Post Pick (ex: 1-2-3)", value="")
            url_custom = st.text_input("Endereço da lista (use {data})", value="")
        corridas, tentativas, primeira = buscar_lista(data_str, url_custom)
        memoria = st.session_state.setdefault("lista_ok", {})
        if corridas:
            memoria[data_str] = corridas
        elif data_str in memoria:
            corridas = memoria[data_str]
            st.caption("⚠️ Usando a última lista carregada (o site não respondeu agora).")
        if not corridas and any(t.get("Status") in (403, 406) for t in tentativas):
            st.error("O site recusou o acesso (bloqueio Anti-Bot). Costuma ser bloqueio temporário. "
                     "Espere alguns minutos, escolha o dia anterior ou toque em Tentar de novo.")
        if st.button("🔄 Recarregar lista"):
            _LISTA_C.clear()
            try:
                _taxas_avb_pista.clear()
            except Exception:
                pass
            st.rerun()
        sel = st.session_state.get("sel")
        if not corridas:
            if isinstance(primeira, dict) and primeira.get("bloqueio"):
                st.warning("O Racing Post está bloqueando o servidor do app com um teste de navegador (Client Challenge). "
                           "Não é erro do app e não dá para resolver mexendo nele. Tente de novo mais tarde; o coletor também pausa sozinho.")
            else:
                st.warning("Não consegui carregar a lista. Veja o diagnóstico abaixo.")
        if corridas:
            pistas = sorted({c["pista"] for c in corridas})
            filtro = st.multiselect("Pistas (vazio = todas)" if modo != "fil" else "Limitar a pistas (opcional)", pistas, key="pistas_sel")
            if modo == "fil":
                st.caption("👉 Os filtros de galgos ficam na tela principal. Feche este menu (setas «) para vê-los.")
            lista = [c for c in corridas if not filtro or c["pista"] in filtro]
            hoje = data == agora_uk().date()
            limite = agora_uk().strftime("%H:%M")
            if modo == "ana" and ocultar and hoje:
                lista = [c for c in lista if c["hora"] >= limite]
            st.caption(f"{len(lista)} corridas · horário da pista (Brasil = −3h)")
            for c in ([] if modo == "fil" else lista):
                ativo = bool(sel and sel.get("id") == c["id"] and sel.get("modo") == modo)
                rotulo = f"{'▶ ' if ativo else ''}{c['hora']} (BR {hora_br(c['hora'], True)}) · {c['pista']} R{c['num'] or '?'} · " \
                         f"{c['grade'] or '?'} · {c['dist'] or '?'}m"
                st.button(rotulo, key=f"{modo}_{c['id']}", use_container_width=True,
                          on_click=escolher, args=(c, data_str, modo))

        if st.button("♻️ Reboot do app", key="btn_reboot", use_container_width=True,
                     help="Limpa a memória e recarrega os arquivos do app (útil depois de subir uma versão nova)"):
            reboot_app()

        with st.expander("🔎 Diagnóstico da lista"):
            st.dataframe(pd.DataFrame(tentativas), use_container_width=True, hide_index=True)
            if not corridas and primeira is not None:
                st.caption("Resposta recebida:")
                st.json(primeira if len(str(primeira)) < 6000 else {"(cortado)": str(primeira)[:6000]})
        with st.expander("🔬 Site novo: testar o leitor"):
            st.caption("O Racing Post refez o site. Toque no botão, espere cerca de 1 minuto e copie o relatório para o chat.")
            if st.button("🔬 Testar agora", key="btn_site_novo"):
                with st.spinner("Testando o leitor do site novo..."):
                    st.session_state["rel_site_novo"] = autoteste_site_novo(data_str)
            if st.session_state.get("rel_site_novo"):
                st.code(st.session_state["rel_site_novo"], language=None)
        with st.expander("🔗 Usar link manual"):
            link = st.text_input("Link da corrida", placeholder="Cole o link aqui...")
            if st.button("Analisar link") and link:
                rid = re.search(r"race_id=(\d+)", link)
                rd = re.search(r"r_date=([\d-]+)", link)
                _mn = re.search(r"/(?:racecards|results)/(\d{4}-\d{2}-\d{2})/([a-z0-9-]+)/(\d+)", link)
                if _mn:
                    rid, rd = re.search(r"(\d+)$", _mn.group(3)), re.search(r"([\d-]+)", _mn.group(1))
                tid_m = re.search(r"track_id=(\d+)", link)
                rt_m = re.search(r"r_time=(\d{1,2}(?::|%3A)\d{2})", link)
                if rid and rd:
                    escolher({"id": rid.group(1), "hora": (rt_m.group(1).replace("%3A", ":") if rt_m else ""),
                              "pista": "", "num": "", "grade": "", "dist": 0,
                              "tid": (tid_m.group(1) if tid_m else ""), "slug": (_mn.group(2) if _mn else "")},
                             rd.group(1), "ana")
                    st.rerun()
                else:
                    st.error("Link inválido: precisa ter race_id e r_date.")

    worker_acomp()["uso"] = time.time()     # você está usando o app: a thread de fundo espera para não competir pelo site
    if modo != "fil":
        st.session_state["modo_ant"] = modo
    if modo == "fil":
        if st.session_state.get("modo_ant") != "fil":
            fechar_sidebar()  # no celular o menu cobre a tela: fecha para mostrar os filtros
        st.session_state["modo_ant"] = "fil"
        painel_filtro(lista if corridas else [], data_str, classe_in, dist_in, pp_in)
        return

    sel = st.session_state.get("sel")
    if sel:
        if st.session_state.pop("fechar", False):
            fechar_sidebar()   # recolhe o menu já, antes da análise carregar, para a tela abrir direto na corrida
        # só a vista escolhida é executada (com abas, a Análise e o Form rodavam juntos e o Form pedia o site de novo)
        _nomes = ["📋 Análise", "📄 Form"]
        _vista = st.radio("Vista", _nomes, horizontal=True, key="vista_ana", label_visibility="collapsed")
        if _vista == _nomes[1]:
            mostrar_form(sel)
        else:
            analisar(sel, classe_in, dist_in, pp_in)
        prefetch_proximas(lista if corridas else [], sel, data_str)    # as 2 próximas corridas já vão sendo baixadas


if not _HEADLESS:
    main()
