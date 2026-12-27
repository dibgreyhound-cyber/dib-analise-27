# -*- coding: utf-8 -*-
"""
dib_ui.py - visual do app (estilo "Esportivo cromado"): paleta clara/escura, cards, chips e barras.
Só monta HTML/CSS; os números vêm do dib_core. Troca de tema ao vivo (lê o tema ativo do Streamlit).

Paleta
  claro : fundo #F4F6F9 | card #FFFFFF | texto #14181F | secundário #5B6573 | borda #E3E8EF
  escuro: fundo #0E1116 | card #171B22 | texto #E8ECF2 | secundário #9AA5B5 | borda #2A313C
  destaque azul #2F6BFF | prata #AEB6C2 | positivo #16A34A | alerta #F59E0B | negativo #E5484D
"""
import html
import re

import streamlit as st
import streamlit.components.v1 as components

import dib_core as dib

# ------------------------------------------------------------------ CSS
_CSS = """<style>
:root{
  --dib-bg:#F4F6F9; --dib-card:#FFFFFF; --dib-tx:#14181F; --dib-mute:#5B6573; --dib-bd:#E3E8EF;
  --dib-track:#E8ECF2; --dib-head:#EDF1F6; --dib-sh:0 1px 2px rgba(16,24,40,.06),0 4px 14px rgba(16,24,40,.06);
  --dib-acc:#2F6BFF; --dib-acc2:#6EA0FF; --dib-silver:#AEB6C2;
  --dib-ok:#16A34A; --dib-warn:#F59E0B; --dib-bad:#E5484D;
}
:root[data-dib="dark"]{
  --dib-bg:#0E1116; --dib-card:#171B22; --dib-tx:#E8ECF2; --dib-mute:#9AA5B5; --dib-bd:#2A313C;
  --dib-track:#232A34; --dib-head:#1D232C; --dib-sh:0 1px 0 rgba(255,255,255,.03) inset,0 6px 18px rgba(0,0,0,.35);
}
@media (prefers-color-scheme: dark){
  :root:not([data-dib]){
    --dib-bg:#0E1116; --dib-card:#171B22; --dib-tx:#E8ECF2; --dib-mute:#9AA5B5; --dib-bd:#2A313C;
    --dib-track:#232A34; --dib-head:#1D232C; --dib-sh:0 6px 18px rgba(0,0,0,.35);
  }
}
.stApp{background:var(--dib-bg) !important}
.block-container{padding-top:3.9rem !important;padding-bottom:2rem !important}
/* blocos invisíveis (scripts de altura 0 e <style>) não ocupam espaço nem somam o espaçamento entre elementos: a análise sobe para o topo */
div[data-testid="stElementContainer"]:has(iframe[height="0"]),
div.element-container:has(iframe[height="0"]){position:absolute !important;height:1px !important;width:1px !important;margin:0 !important;padding:0 !important;overflow:hidden !important;opacity:0 !important;pointer-events:none !important}
div[data-testid="stElementContainer"]:has(> div[data-testid="stMarkdown"] style):not(:has(table)),
div.element-container:has(> div[data-testid="stMarkdown"] style):not(:has(table)){position:absolute !important;height:0 !important;width:0 !important;margin:0 !important;padding:0 !important;overflow:hidden !important}
div[data-testid="stTabs"] [role="tablist"]{margin-top:-4px}
img{max-width:100%}
div[data-testid="stVerticalBlock"]{gap:.7rem !important}
header[data-testid="stHeader"]{background:transparent !important}
div[data-testid="stExpander"]{background:transparent !important;border:1px solid var(--dib-bd) !important;border-radius:14px !important;overflow:hidden}
div[data-testid="stExpander"] summary{font-weight:600}
.dib-sec{display:flex;align-items:center;gap:10px;font-size:1.288rem;font-weight:800;letter-spacing:.2px;margin:18px 0 10px;color:var(--dib-tx)}
.dib-sec::before{content:"";width:5px;height:1.2em;border-radius:3px;background:linear-gradient(var(--dib-acc),var(--dib-acc2))}
.dib-sec small{font-weight:500;color:var(--dib-mute);font-size:0.896rem;margin-left:4px}
.dib-hero{margin:6px 0 4px}
.dib-hero .t{font-size:1.9rem;font-weight:800;line-height:1.15;color:var(--dib-tx)}
.dib-hero .t span{font-weight:500;font-size:1.176rem;color:var(--dib-mute);margin-left:6px}
.dib-chips{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0 4px}
.dib-chip{display:inline-flex;align-items:center;gap:5px;padding:4px 12px;border-radius:999px;font-size:0.963rem;font-weight:600;
  background:var(--dib-card);border:1px solid var(--dib-bd);color:var(--dib-tx);white-space:nowrap}
.dib-chip.acc{background:var(--dib-acc);border-color:var(--dib-acc);color:#fff}
.dib-chip.ok{color:var(--dib-ok);border-color:rgba(22,163,74,.45);background:rgba(22,163,74,.10)}
.dib-chip.warn{color:#B45309;border-color:rgba(245,158,11,.5);background:rgba(245,158,11,.12)}
.dib-chip.bad{color:var(--dib-bad);border-color:rgba(229,72,77,.45);background:rgba(229,72,77,.10)}
:root[data-dib="dark"] .dib-chip.warn{color:#FBBF24}
.dib-chip.mute{color:var(--dib-mute);font-weight:500}
.dib-card{background:var(--dib-card);border:1px solid var(--dib-bd);border-radius:14px;padding:14px 16px;box-shadow:var(--dib-sh);color:var(--dib-tx)}
.dib-strip{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.dib-strip .arr{color:var(--dib-silver);font-size:1.008rem}
.dib-strip-pp{margin-top:12px;padding-top:10px;border-top:1px dashed var(--dib-bd);font-size:1.03rem;color:var(--dib-mute);display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.dib-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px}
.dib-top{position:relative;overflow:hidden}
.dib-top .rk{position:absolute;right:12px;top:6px;font-size:2.6rem;font-weight:900;color:var(--dib-silver);opacity:.22;line-height:1}
.dib-ol,.dib-top{border-color:var(--dib-acc);box-shadow:0 0 0 1px var(--dib-acc) inset,var(--dib-sh)}   /* contorno azul: cartões em geral e galgos do 4º ao 6º */
.dib-top.p1{border-color:var(--dib-ok);box-shadow:0 0 0 1px var(--dib-ok) inset,var(--dib-sh)}      /* 1º: verde (cor do chip) */
.dib-top.p2{border-color:var(--dib-warn);box-shadow:0 0 0 1px var(--dib-warn) inset,var(--dib-sh)}  /* 2º: amarelo */
.dib-top.p3{border-color:var(--dib-bad);box-shadow:0 0 0 1px var(--dib-bad) inset,var(--dib-sh)}    /* 3º: vermelho */
.dib-name{font-size:1.21rem;font-weight:800;line-height:1.25;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.dib-brt{font-size:0.874rem;color:var(--dib-mute);margin:3px 0 0 0}
.dib-nums{display:grid;grid-template-columns:1.15fr .8fr 1fr 1fr .9fr;gap:6px;align-items:start;margin:12px 0 8px}
.dib-top .dib-num .v{font-size:1.322rem;font-weight:800}
.dib-num .v{font-size:1.75rem;font-weight:800;line-height:1;color:var(--dib-tx)}
.dib-num .v.acc{color:var(--dib-acc)}
.dib-top .dib-num .l{font-size:0.65rem;letter-spacing:.3px;line-height:1.15}
.dib-top .dib-chips{flex-wrap:nowrap;gap:4px;margin-top:8px}
.dib-top .dib-chip{font-size:0.66rem;padding:2px 7px;gap:3px;white-space:nowrap;flex:0 1 auto;min-width:0}
.dib-num .v sup{font-size:0.6em}
.dib-num .l{font-size:0.784rem;text-transform:uppercase;letter-spacing:.6px;color:var(--dib-mute);margin-top:4px}
.dib-bar{height:9px;border-radius:999px;background:var(--dib-track);overflow:hidden}
.dib-bar>i{display:block;height:100%;border-radius:999px;background:linear-gradient(90deg,var(--dib-acc),var(--dib-acc2))}
.dib-card .dib-chips{margin:10px 0 0}
.dib-sel .dib-chip,.dib-sec .dib-chip{font-size:.72rem;padding:2px 8px;white-space:nowrap}
.dib-tags,.dib-difs{display:flex;flex-wrap:wrap;gap:5px;margin-top:10px}
.dib-difs{margin-top:8px}
.dib-difl{flex-basis:100%;font-size:.66rem;letter-spacing:.3px;text-transform:uppercase;color:var(--dib-mute)}
.dib-avb-h{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px}
.dib-nm{font-size:0.806rem;font-weight:600;color:var(--dib-mute);margin-top:3px;line-height:1.15}
.dib-vs{display:flex;flex-direction:column;gap:6px}
.dib-vs .row{display:flex;align-items:center;gap:8px;font-weight:700;flex-wrap:wrap}
.dib-vs .row.d{font-weight:500;color:var(--dib-mute)}
.dib-pos{font-size:0.874rem;font-weight:800;color:var(--dib-acc);margin-right:6px}
.dib-prob{font-size:2rem;font-weight:900;color:var(--dib-ok);line-height:1}
.dib-mini{width:100%;border-collapse:collapse;margin-top:6px;font-size:17px;font-variant-numeric:tabular-nums;color:var(--dib-tx)}
.dib-det summary{cursor:pointer;margin-top:10px;font-size:.95rem;font-weight:600;color:var(--dib-acc);list-style:none}
.dib-det summary::-webkit-details-marker{display:none}
.dib-det summary::before{content:'▸ '}
.dib-det[open] summary::before{content:'▾ '}
.dib-mini td,.dib-mini th{padding:11px 4px;border:0 !important;border-top:1px solid var(--dib-bd) !important;text-align:center;background:transparent !important}
.dib-mini tr:first-child td{border-top:0 !important}
.dib-mini .df{font-size:.72em;font-weight:500;color:var(--dib-mute);margin-left:2px;opacity:.85}
.dib-mini td:first-child{text-align:left;color:var(--dib-mute)}
.dib-mini .w{color:var(--dib-ok);font-weight:800}
.dib-mini .l{color:var(--dib-bad)}
.dib-pred .row{display:flex;align-items:center;gap:10px;margin:7px 0}
.dib-pred .nm{flex:0 0 28%;min-width:0;font-size:0.952rem;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.dib-pred .bar{flex:1}
.dib-pred .pc{flex:0 0 44px;text-align:right;font-weight:800;font-size:1.008rem}
.dib-empty{color:var(--dib-mute);text-align:center;padding:18px}
</style>"""

# ------------------------------------------------------------------ tema ao vivo (claro/escuro)
_JS_TEMA = """<script>
(function(){
  var win,doc; try{win=window.parent;doc=win.document;}catch(e){return;}
  function lum(c){var m=(c||'').match(/[\\d.]+/g);if(!m||m.length<3)return null;return 0.299*m[0]+0.587*m[1]+0.114*m[2];}
  function tema(){
    try{
      var el=doc.querySelector('.stApp')||doc.body;
      var l=lum(win.getComputedStyle(el).color);   // cor do TEXTO do tema do Streamlit (claro no tema escuro)
      if(l===null)return;
      doc.documentElement.setAttribute('data-dib', l>140?'dark':'light');
    }catch(x){}
  }
  tema(); setInterval(tema,400);
})();
</script>"""


def aplicar_tema():
    """Chamar uma vez por execução, logo no começo do main()."""
    st.markdown(_CSS, unsafe_allow_html=True)
    components.html(_JS_TEMA, height=0)


# ------------------------------------------------------------------ blocos pequenos
def _e(x):
    return html.escape(str(x))


def chip(txt, tone=""):
    return f"<span class='dib-chip {tone}'>{txt}</span>"


def secao(titulo, sub=""):
    return f"<div class='dib-sec'>{titulo}{f'<small>{sub}</small>' if sub else ''}</div>"


def _perfil_chip(d):
    p = d.get("perfil")
    return {"Limpo": chip("✅ Limpo", "ok"), "Irregular": chip("⚠️ Irregular", "warn"),
            "Trombador": chip("🔴 Trombador", "bad")}.get(p, chip(_e(p or "-"), "mute"))


def _fmt(x, nd=1, suf=""):
    return "-" if x is None else f"{x:.{nd}f}{suf}"


# ------------------------------------------------------------------ cabeçalho + classificação
def cabecalho(c, p, badge, hora_br):
    titulo = ""
    if c.get("hora"):
        titulo = (f"<div class='dib-hero'><div class='t'>{_e(c['pista'])} {_e(c['hora'])}"
                  f"<span>BR {hora_br(c['hora'], True)}</span></div></div>")
    num = str(c.get("num") or "").strip()
    chips = []
    if num: chips.append(chip(f"Race {_e(num)}"))
    chips.append(chip(_e(p["classe"]), "acc"))
    chips.append(chip(f"{int(p['dist'])} m"))
    seta = "<span class='arr'>›</span>"
    ordem = seta.join(badge(d["trap"]) for d in p["rank"])
    pp_nums = re.findall(r"[1-6]", p["pp"] or "")
    pp_html = (chip("não encontrado", "mute") if not pp_nums else seta.join(badge(n) for n in pp_nums))
    return (titulo + f"<div class='dib-chips'>{''.join(chips)}</div>"
            + secao("Classificação geral", "ordem prevista · 1º → 6º")
            + f"<div class='dib-card dib-ol'><div class='dib-strip'>{ordem}</div>"
              f"<div class='dib-strip-pp'><span>Post Pick do site</span>{pp_html}</div></div>")


# ------------------------------------------------------------------ comentário do site (remarks) em português
_COM_FRASES = {
    "quick away": "Largada rápida", "quickly away": "Largada rápida", "very quick away": "Largada muito rápida",
    "slow away": "Largada lenta", "slowly away": "Largada lenta", "very slow away": "Largada muito lenta",
    "evenly away": "Largada alinhada", "level away": "Largada alinhada", "missed break": "Perdeu a largada",
    "always led": "Liderou sempre", "led": "Liderou", "led near line": "Liderou até perto da chegada",
    "led run-in": "Liderou na reta final", "led to line": "Liderou até o fim", "led on line": "Liderou até a linha",
    "every chance": "Teve todas as chances", "clear run": "Corrida limpa", "always handy": "Sempre bem colocado",
    "handy": "Bem colocado", "finished well": "Terminou forte", "ran on": "Manteve o ritmo até o fim",
    "ran on well": "Manteve bem o ritmo", "stayed on": "Aguentou até o fim", "lacked early pace": "Faltou velocidade na saída",
    "lacked pace": "Faltou velocidade", "challenged half": "Desafiou na metade", "challenged": "Desafiou",
    "weakened": "Enfraqueceu", "faded": "Perdeu o fôlego", "tired": "Cansou", "no threat": "Sem ameaça",
    "never dangerous": "Nunca ofereceu perigo", "ran wide": "Correu aberto", "wide": "Correu aberto",
    "tracked leader": "Seguiu o líder", "chased leader": "Perseguiu o líder", "came again": "Reagiu",
    "fast finish": "Final rápido", "fin well": "Terminou forte", "mid-track": "Pelo meio da pista", "railed": "Correu por dentro",
    "disputed lead": "Disputou a liderança", "fell": "Caiu", "stumbled": "Tropeçou", "pulled up": "Parou de correr",
    "wide run-in": "Aberto na reta final", "crowded run-in": "Apertado na reta final", "bumped run-in": "Trombou na reta final",
    "slowly into stride": "Largada lenta", "challenged run up": "Desafiou na reta final", "challenged run-up": "Desafiou na reta final",
    "led run up": "Liderou na reta final", "ran on run up": "Reagiu na reta final", "finished well run up": "Terminou forte na reta final", "ran on late": "Reagiu no fim",
}
_COM_VERBO = {"bumped": "Trombou", "baulked": "Obstruído", "checked": "Contido", "hampered": "Atrapalhado", "crowded": "Apertado",
              "blocked": "Bloqueado", "impeded": "Impedido", "squeezed": "Espremido", "hit": "Bateu", "fought": "Brigou",
              "wide": "Correu aberto", "disputed": "Disputou", "led": "Liderou", "challenged": "Desafiou", "stumbled": "Tropeçou"}
_COM_ORD = {"first": "1ª curva", "second": "2ª curva", "third": "3ª curva", "fourth": "4ª curva", "1st": "1ª curva", "2nd": "2ª curva",
            "3rd": "3ª curva", "4th": "4ª curva"}


def traduzir_comentario(txt):
    """Traduz o comentário do site (ex.: 'quick away, always led') para português; o que não souber fica no original."""
    out = []
    for p in re.split(r"\s*,\s*", str(txt or "").strip()):
        if not p:
            continue
        k = p.lower().strip(" .")
        if k in _COM_FRASES:
            out.append(_COM_FRASES[k]); continue
        m = re.fullmatch(r"([a-z]+)\s+(?:after\s+|at\s+|on\s+|in\s+)?(first|second|third|fourth|1st|2nd|3rd|4th)(?:\s+bend)?", k)
        if m and m.group(1) in _COM_VERBO:
            out.append(f"{_COM_VERBO[m.group(1)]} na {_COM_ORD[m.group(2)]}"); continue
        tr = dib.traducao_remarks(p)
        out.append(" + ".join(tr) if tr else p)
    return " · ".join(out)


def bloco_resultado(p, real, badge):
    """Resultado da corrida finalizada (top 3 do site), logo abaixo do Post Pick, comparado com a previsão."""
    if not real:
        return ""
    prev = {d["trap"]: d["pos"] for d in p["rank"]}
    pbtrap = {d["trap"]: d for d in p["rank"]}
    linhas = []
    for l in sorted(real, key=lambda x: x.get("pos") or 99):
        t = l.get("trap")
        det = " · ".join(x for x in (f"SP {_e(l.get('sp'))}" if l.get("sp") else "", f"{_e(l.get('tempo'))}s" if l.get("tempo") else "",
                                     _e(l.get("margem")) if l.get("margem") else "") if x)
        pv = prev.get(t)
        cor = "var(--dib-ok)" if pv and ((pv <= 3) == ((l.get("pos") or 9) <= 3)) else "var(--dib-bad)"
        linhas.append(
            f"<div style='display:flex;align-items:center;gap:10px;padding:6px 0;border-bottom:1px solid var(--dib-bd)'>"
            f"<b style='min-width:26px'>{_medalha(l.get('pos') or 0)}</b>{badge(t) if t else ''}"
            f"<div style='flex:1'><b>{_e(l.get('nome'))}</b>"
            f"<div style='font-size:.82rem;color:var(--dib-mute)'>{det}</div>"
            + (f"<div style='font-size:.8rem;font-style:italic;color:var(--dib-mute)'>"
               f"{('(' + _e(l.get('split')) + ') ') if l.get('split') else ''}{_e(traduzir_comentario(l.get('coment')))}</div>" if (l.get("coment") or l.get("split")) else "")
            + "</div>"
            f"<span style='font-size:.85rem;color:{cor};white-space:nowrap'>previsto {pv if pv else '-'}º</span></div>")
    venc = sorted(real, key=lambda x: x.get("pos") or 99)[0]
    fav = p["rank"][0]
    acertou = fav["trap"] == venc.get("trap")
    top3_real = {l.get("trap") for l in real if (l.get("pos") or 9) <= 3}
    top3_prev = {d["trap"] for d in p["rank"][:3]}
    resumo = [
        f"<span class='dib-chip'>{'✅' if acertou else '❌'} 1º previsto: {_e(fav['name'])}</span>",
        f"<span class='dib-chip'>Top 3: {len(top3_real & top3_prev)} de 3</span>",
    ]
    avbs = []
    posr = {l.get("trap"): l.get("pos") for l in real if l.get("trap")}
    for (V, D, prob, star) in (p.get("s1") or []):
        pv_, pd_ = posr.get(V["trap"]), posr.get(D["trap"])
        if pv_ and pd_: ok = "✅" if pv_ < pd_ else "❌"
        elif pv_: ok = "✅"
        elif pd_: ok = "❌"
        else: ok = "—"
        avbs.append(f"<div style='font-size:.9rem;padding:3px 0'>{ok} {badge(V['trap'])} {_e(V['name'])} ({pv_ or 'fora'}{'º' if pv_ else ''}) × "
                    f"{badge(D['trap'])} {_e(D['name'])} ({pd_ or 'fora'}{'º' if pd_ else ''})</div>")
    avb_html = ("<div style='margin-top:8px'><b style='font-size:.85rem'>AvBs</b>" + "".join(avbs) + "</div>") if avbs else ""
    return (secao("Resultado", "corrida finalizada")
            + f"<div class='dib-card dib-ol'>{''.join(linhas)}<div class='dib-chips' style='margin-top:10px'>{''.join(resumo)}</div>{avb_html}</div>")


def cabecalho_curto(c, p, hora_br):
    """Mesmo cabeçalho do topo (pista, horário, BR e chips), sem a classificação geral."""
    return cabecalho(c, p, lambda t: "", hora_br).split("<div class='dib-sec'>")[0]


# ------------------------------------------------------------------ Top 3
def _medalha(i):
    return dib.MEDALS.get(i) or "<span class='dib-pos'>" + str(i) + "º</span>"


def cards_top3(rank, badge, n=None):
    mx = max([d.get("p_vit") or 0.0 for d in rank] + [1.0])
    cards = []
    def _vr(d, k):    # valor com a posição na corrida sobrescrita (¹ = menor … ⁶ = maior), como na Planilha de Projeção
        v = d.get(k)
        r = ((d.get("rk") or {}).get(k) or (None,))[0]
        return _fmt(v, 2) + (_SUP.get(r, "") if (v is not None and r) else "")
    for i, d in enumerate(rank[:n] if n else rank, 1):
        pv = d.get("p_vit")
        w = 0 if pv is None else max(4.0, min(100.0, pv / mx * 100.0))
        brt = d.get("brt_txt") or (f"BRT: {d['brt_raw']:.2f}" if d.get("brt_raw") else "")
        chips = [_perfil_chip(d), chip(f"Conf. {d.get('conf', 0):.0f}%", "mute"), chip(f"Cat {_fmt(d.get('cat'))}", "mute")]
        if d.get("rec") is not None:
            chips.append(chip(f"Recup. {d['rec']:+.0f}%", "ok" if d["rec"] >= 0 else "bad"))
        _rk_ms = ((d.get("rk") or {}).get("msplit") or (None,))[0]          # posição da Média Split na corrida (1 = menor; mesmo critério da planilha)
        if _rk_ms and _rk_ms <= 3 and d.get("name") != "vacant":
            chips.append(chip(f"Top {_rk_ms} Split", "ok"))
        cards.append(
            f"<div class='dib-card dib-top p{i}'><div class='rk'>{i}º</div>"
            f"<div class='dib-name'>{_medalha(i)}{badge(d['trap'])}<span>{dib.nome_marcado(d)}</span></div>"
            f"<div class='dib-brt'>{_e(brt) if brt else '&nbsp;'}</div>"
            f"<div class='dib-nums'><div class='dib-num'><div class='v acc'>{_fmt(pv, 0, '%')}</div><div class='l'>chance de vencer</div></div>"
            f"<div class='dib-num'><div class='v'>{dib._fmt_ov(d['overall'])}</div><div class='l'>Overall (pts)</div></div>"
            f"<div class='dib-num'><div class='v'>{_vr(d, 'msplit')}</div><div class='l'>Média Split</div></div>"
            f"<div class='dib-num'><div class='v'>{_vr(d, 'mtime')}</div><div class='l'>Média Time</div></div>"
            f"<div class='dib-num'><div class='v'>{_vr(d, 'tadj')}</div><div class='l'>Tadj</div></div></div>"
            f"<div class='dib-bar'><i style='width:{w:.0f}%'></i></div>"
            f"<div class='dib-chips'>{''.join(chips)}</div></div>")
    return secao("GALGOS", f"{len(rank)} na corrida · ordem de classificação") + f"<div class='dib-grid'>{''.join(cards)}</div>"


# ------------------------------------------------------------------ Leitura da corrida
def leitura_corrida(lt, rank, badge):
    """Como a corrida deve acontecer (largada, trilho, ritmo, aperto na 1ª curva) + estilo/saída/risco de cada galgo."""
    if not lt:
        return ""
    linhas = "".join(f"<div style='margin:4px 0'>{_e(t)}</div>" for t in lt["texto"])
    nomes = {"trilho": "por dentro", "meio": "meio", "aberto": "aberto"}
    cor = {"baixo": "ok", "médio": "warn", "alto": "bad"}
    chips = []
    for d in sorted([x for x in rank if x.get("leit")], key=lambda x: x["leit"]["saida_pos"]):
        l = d["leit"]
        chips.append(f"<div class='row' style='display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:6px 0'>"
                     f"<span class='dib-pos'>{l['saida_pos']}º</span>{badge(d['trap'])}<span style='font-weight:600'>{_e(d['name'])}</span>"
                     f"{chip('corre ' + nomes.get(l['estilo'], 'sem marca'), 'mute')}"
                     f"{chip('lidera ' + format(l.get('p_lider', 0), '.0f') + '%', 'mute')}"
                     f"{chip('trânsito ' + l['risco_txt'], cor.get(l['risco_txt'], 'mute'))}</div>")
    return (secao("Leitura da corrida", "largada · trilho · ritmo") + f"<div class='dib-card dib-ol'>{linhas}"
            f"<details class='dib-det'><summary>Por galgo (ordem provável de largada)</summary>{''.join(chips)}</details></div>")


# ------------------------------------------------------------------ AvB
_SUP = {1: "¹", 2: "²", 3: "³", 4: "⁴", 5: "⁵", 6: "⁶"}


def _cel(d, key, outro, menor_melhor=True, nd=2, suf="", mostrar_dif=False):
    """Valor como no 'Comparar números' original (melhor do par em verde, pior em vermelho, sem fundo),
    com a POSIÇÃO NA CORRIDA sobrescrita (¹ = melhor), como na Planilha de Projeção."""
    v, o = d.get(key), outro.get(key)
    if v is None: return "-"
    rk = (d.get("rk") or {}).get(key)
    txt = f"{v:.{nd}f}{suf}" + (_SUP.get(rk[0], "") if rk else "")
    cls = ""
    if o is not None and round(v, 4) != round(o, 4):
        melhor = (v < o) if menor_melhor else (v > o)
        cls = "w" if melhor else "l"
    h = f"<span class='{cls}'>{txt}</span>"
    if mostrar_dif and o is not None:
        h += f" <small class='df'>({v - o:+.{nd}f}{suf})</small>"
    return h


def _marcas(d):
    """Só os símbolos do galgo (⚠️ 🎯 🚫 📏), sem o nome."""
    return "".join(s for s, k in (("⚠️", d.get("alerta_trial")), ("🎯", d.get("alvo")), ("🚫", d.get("bloqueado")), ("📏", d.get("conv_ok") is False)) if k)


def _pos(d):
    return f"<span class='dib-pos'>{d['pos']}º</span>" if d.get('pos') else ''


def _chip_taxa_avb(t):
    """Chip com a taxa de acerto dos AvBs aprovados da pista: t = (acertos, pares) ou None."""
    if not t or t[1] <= 0:
        return ""
    pct = 100.0 * t[0] / t[1]
    if t[1] < 15:
        return chip(f"Taxa: {pct:.0f}% ({t[1]}) · poucos dados", "mute")
    return chip(f"Taxa: {pct:.0f}% ({t[1]})", "ok" if pct >= 70 else ("warn" if pct >= 60 else "bad"))


def cards_avb(lista, badge, taxa=None):
    if not lista:
        return (f"<div class='dib-sec'>AvBs {_chip_taxa_avb(taxa)}</div>" + "<div class='dib-card dib-empty'>Nenhum confronto aprovado nos critérios do AvB nesta corrida.<br>"
                "<small>Abra “Diagnóstico dos AvBs” mais abaixo para ver o motivo.</small></div>")
    cards = []
    for it in lista:
        V, D, prob = it[0], it[1], it[2]
        meta_dict, crit = dib.AVB_META, dib.AVB_CRIT
        meta = meta_dict.get((V["name"], D["name"])) or ("AVB", 0, False, 1)
        nivel, tipo_nome, prob, p_t = dib.avb_info(V, D)   # prob: pontos (Principal/Alternativo) ou tempo projetado (🔥/⏱)
        fl = meta[4] if len(meta) > 4 else {}
        falhou = [nome for k, nome in crit if not fl.get(k)]
        txt_falha = ("✅ Todos os critérios cumpridos" if not falhou else "Não cumpriu: " + ", ".join(falhou))
        _pf = lambda d: _perfil_chip(d)
        linhas = [f"<tr><td>Perfil</td><td>{_pf(V)}</td><td>{_pf(D)}</td></tr>"]
        _cor_t = {"baixo": "ok", "médio": "warn", "alto": "bad"}
        _tr = lambda d: (chip("trânsito " + d["leit"]["risco_txt"], _cor_t.get(d["leit"]["risco_txt"], "mute")) if d.get("leit") else "-")
        linhas.append(f"<tr><td>Trânsito</td><td>{_tr(V)}</td><td>{_tr(D)}</td></tr>")
        for rot, k, nd, suf in (("Overall", "overall", 0, ""), ("Categoria", "cat", 1, ""), ("Melhor Split", "split", 2, ""), ("Melhor Time", "time", 2, ""),
                                ("Cons. Split", "cons_split", 2, ""), ("Cons. Time", "cons_time", 2, ""),
                                ("Média Split", "msplit", 2, ""), ("Média Time", "mtime", 2, ""), ("Tadj", "tadj", 2, ""),
                                ("Recup.", "rec", 0, "%")):
            if k in ("overall", "corpos"):
                a_, b_ = V.get(k), D.get(k)
                if a_ is None or b_ is None:
                    hv = hd = "-"
                else:
                    fm = "{:.0f}" if k == "overall" else "{:.1f}"
                    hv = f"<span class='{'w' if a_ > b_ else 'l' if a_ < b_ else ''}'>{fm.format(a_)}</span> <small class='df'>({a_ - b_:+.{0 if k == 'overall' else 1}f})</small>"
                    hd = f"<span class='{'w' if b_ > a_ else 'l' if b_ < a_ else ''}'>{fm.format(b_)}</span>"
            else:
                mm = (k not in ("rec", "cat"))
                hv, hd = _cel(V, k, D, mm, nd, suf, True), _cel(D, k, V, mm, nd, suf)
            linhas.append(f"<tr><td>{rot}</td><td>{hv}</td><td>{hd}</td></tr>")
        # Selos: o MESMO conjunto em todos os cards (Padrão/Forte, à frente, ⏱ %); verde quando vale, cinza quando não
        _selo = "<span class='dib-chip acc'>⭐ Forte</span>" if nivel == 1 else ""
        if fl.get("princ"):
            _selo += "<span class='dib-chip ok'>Cons. top 3</span>"
        _ctv, _rcv = V.get("cons_time"), V.get("rec")   # valores do VENCEDOR, antes do "à frente"
        _rkv = ((V.get("rk") or {}).get("msplit") or (None,))[0]
        if _rkv and _rkv <= 3:
            _selo += f"<span class='dib-chip ok'>Top {_rkv} Split</span>"
        _selo += f"<span class='dib-chip'>Cons. Time {_fmt(_ctv, 2)}</span><span class='dib-chip'>Recup. {('-' if _rcv is None else f'{_rcv:+.0f}%')}</span>"
        _selo += ("<span class='dib-chip ok'>à frente</span>" if fl.get("c_larg") else "<span class='dib-chip mute'>à frente ✗</span>")
        if p_t is not None:
            _tp = "ok" if p_t >= 60 else ("warn" if p_t >= 50 else "bad")
            _selo += f"<span class='dib-chip {_tp}'>⏱ {p_t:.0f}%</span>"
        else:
            _selo += "<span class='dib-chip mute'>⏱ -</span>"
        _selo = f"<div class='dib-tags'>{_selo}</div>"
        # Diferenças dos critérios: sinal SEMPRE a favor do vencedor (positivo = V melhor = verde; negativo = V pior = vermelho)
        def _dif(rot, k, nd, maior_melhor, suf=""):
            a_, b_ = V.get(k), D.get(k)
            rot = (rot + " ") if rot else ""   # rótulo vazio = só o número (chip de Corpos)
            if a_ is None or b_ is None:
                return f"<span class='dib-chip mute'>{rot}-</span>"
            x = (a_ - b_) if maior_melhor else (b_ - a_)
            if abs(x) < 0.5 * 10 ** (-nd):
                return f"<span class='dib-chip mute'>{rot}{0:.{nd}f}{suf}</span>"
            return f"<span class='dib-chip {'ok' if x > 0 else 'bad'}'>{rot}{x:+.{nd}f}{suf}</span>"
        _difs = "".join((_dif("Overall", "overall", 0, True), _dif("Melhor Time", "time", 2, False), _dif("Média Time", "mtime", 2, False),
                         _dif("Tadj", "tadj", 2, False), _dif("", "dist_prov", 1, False),
                         "<div style='flex-basis:100%;height:0;margin-top:-5px'></div>",
                         _dif("Categoria", "cat", 1, True), _dif("Cons. Time", "cons_time", 2, False),
                         _dif("Média Split", "msplit", 2, False), _dif("Recup.", "rec", 0, True, "%")))   # linha 1: Overall, Melhor Time, Média Time, Tadj e corpos (distância provável do D menos a do V; positivo = V na frente)
        _selo += f"<div class='dib-difs'><div class='dib-difl'>Vantagem do vencedor (positivo = V melhor)</div>{_difs}</div>"
        _minh = 34
        cards.append(
            f"<div class='dib-card dib-ol'>"
            f"<div style='display:flex;justify-content:space-between;align-items:center;gap:10px'>"
            f"<div class='dib-vs'><div class='row'>{badge(V['trap'])}<span>{_e(V['name'])} {_pos(V)}{_marcas(V)}</span></div>"
            f"<div class='row d'>vence {badge(D['trap'])}<span>{_e(D['name'])} {_pos(D)}{_marcas(D)}</span></div></div>"
            f"<div style='text-align:right'><div class='dib-prob'>{prob:.0f}%</div>"
            f"<div class='dib-num'><div class='l'>probabilidade</div></div></div></div>"
            f"<div class='dib-bar' style='margin-top:10px'><i style='width:{max(4.0, min(100.0, prob)):.0f}%;"
            f"background:linear-gradient(90deg,var(--dib-ok),#5BD68A)'></i></div>"
            f"<div class='dib-sel'>{_selo}<details class='dib-det'><summary>Comparar números</summary><table class='dib-mini'><tr><td></td><td>{badge(V['trap'])}<div class='dib-nm'>{_e(V['name'])}</div></td><td>{badge(D['trap'])}<div class='dib-nm'>{_e(D['name'])}</div></td></tr>{''.join(linhas)}</table></details></div></div>")
    return f"<div class='dib-sec'>AvBs {_chip_taxa_avb(taxa)}</div>" + f"<div class='dib-grid'>{''.join(cards)}</div>"


# ------------------------------------------------------------------ Predictor


def leitura_galgos(lt, rank, badge):
    """Detalhe por galgo da leitura (ordem provável de largada, trilho, chance de liderar, trânsito). A narrativa fica no Cenário da Corrida."""
    if not lt:
        return ""
    html = leitura_corrida({"texto": []}, rank, badge)
    return html.replace(secao("Leitura da corrida", "largada · trilho · ritmo"), secao("Largada por galgo", "ordem provável · trilho · trânsito"))

