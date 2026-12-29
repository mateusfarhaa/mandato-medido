#!/usr/bin/env python3
"""Coletores RN e TO (novos, ainda fora de estadual.py).

RN: CEAP na API oficial api-transparencia.al.rn.leg.br/verbas. Exige Bearer,
mas o token vem embutido no JS público do portal (qualquer visitante usa);
extraímos do bundle a cada coleta, sem hardcodar.
TO: POST ano/mes/parlamentar em al.to.leg.br/transparencia/verbaIndenizatoria
devolve link de PDF de texto (1 pág/deputado/mês); extraímos "Valor
Ressarcido" com biblioteca padrão (streams zlib + ToUnicode CMaps do PDF).
"""
import html
import json
import re
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor

from estadual import ANOS, _montar, _valor_br, baixar

UA_NAV = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def _get(url, headers=None, tentativas=3):
    erro = None
    for _ in range(tentativas):
        try:
            req = urllib.request.Request(url, headers={**UA_NAV, **(headers or {})})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception as e:
            erro = e
    raise erro


# ---------------- RN ----------------
def _token_rn():
    pagina = _get("https://transparencia.al.rn.leg.br/verbas").decode("utf-8", "replace")
    scripts = re.findall(r'(?:src|href)="([^"]+\.js)"', pagina)
    for s in scripts:
        if s.startswith("http"):
            continue
        url = "https://transparencia.al.rn.leg.br/" + s.lstrip("/")
        try:
            js = _get(url).decode("utf-8", "replace")
        except Exception:
            continue
        m = re.search(r'tokenBearer\s*:\s*["\']([^"\']+)', js)
        if m:
            return m.group(1)
    raise ValueError("RN: tokenBearer não achado no JS público do portal")


def coletar_rn():
    token = _token_rn()
    cab = {"Authorization": f"Bearer {token}"}
    api = "https://api-transparencia.al.rn.leg.br/verbas"
    somas = {}
    for ano in ANOS:
        meses = json.loads(_get(f"{api}/meses/{ano}", cab)).get("meses") or []
        for mes in meses:
            try:
                dados = json.loads(
                    _get(f"{api}/despesas/?mes_id={mes['mes_id']}", cab)).get("data") or []
            except Exception:
                continue
            for x in dados:
                nome = ((x.get("deputado") or {}).get("nome") or "").strip()
                if not nome:
                    continue
                somas.setdefault(nome, {})
                somas[nome][str(ano)] = somas[nome].get(str(ano), 0) + float(x.get("valor") or 0)
    return _montar("RN", "Assembleia Legislativa do Rio Grande do Norte",
                   "CEAP (reembolsos)",
                   "Transparência da ALRN (transparencia.al.rn.leg.br)",
                   somas, 20, 40, "https://www.al.rn.leg.br/")


# ---------------- TO ----------------
def _texto_pdf(dados):
    """Texto do PDF só com biblioteca padrão: streams (zlib ou crus),
    ToUnicode CMaps e blocos TJ com códigos de glifo."""
    streams = []
    for s in re.findall(rb"stream\r?\n(.*?)endstream", dados, re.S):
        streams.append(s)
        try:
            streams.append(zlib.decompress(s))
        except Exception:
            pass
    cmaps = []
    for t in streams:
        if b"beginbfchar" in t:
            m = {}
            for a, b in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", t):
                if len(b) >= 4:
                    m[int(a, 16)] = bytes.fromhex(b.decode()).decode("utf-16-be", "replace")
            cmaps.append(m)
    linhas = []
    for t in streams:
        if b"TJ" not in t:
            continue
        for bloco in re.findall(rb"\[(.*?)\]\s*TJ", t, re.S):
            codigos = [int(x, 16) for x in re.findall(rb"<([0-9A-Fa-f]{4})>", bloco)]
            if not codigos:
                continue
            # duas fontes, dois CMaps: fica a decodificação com menos '?'
            textos = ["".join(m.get(c, "?") for c in codigos) for m in cmaps] or [""]
            linhas.append(min(textos, key=lambda x: x.count("?")))
    return "\n".join(linhas)


def _valor_ressarcido_to(pdf):
    m = re.search(r"Valor Ressarcido\s+([\d.]+,\d{2})", _texto_pdf(pdf), re.I)
    if m:
        return _valor_br(m.group(1))
    # PDFs antigos: rótulos e valores em blocos separados; casa pela posição (y)
    streams = []
    for s in re.findall(rb"stream\r?\n(.*?)endstream", pdf, re.S):
        streams.append(s)
        try:
            streams.append(zlib.decompress(s))
        except Exception:
            pass
    cmaps = []
    for t in streams:
        if b"beginbfchar" in t:
            mapa = {}
            for a, b in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", t):
                if len(b) >= 4:
                    mapa[int(a, 16)] = bytes.fromhex(b.decode()).decode("utf-16-be", "replace")
            cmaps.append(mapa)
    rotulo_y, valores = None, []
    for t in streams:
        if b"TJ" not in t:
            continue
        for bloco in re.findall(rb"BT(.*?)ET", t, re.S):
            tm = re.search(rb"1 0 [-\d.]+ -1 ([\d.]+) ([\d.]+) Tm", bloco)
            tj = re.search(rb"\[(.*?)\]\s*TJ", bloco, re.S)
            if not tm or not tj:
                continue
            codigos = [int(x, 16) for x in re.findall(rb"<([0-9A-Fa-f]{4})>", tj.group(1))]
            textos = ["".join(m.get(k, "?") for k in codigos) for m in cmaps] or [""]
            txt = min(textos, key=lambda x: x.count("?")).strip()
            if txt.lower() == "valor ressarcido":
                rotulo_y = float(tm.group(2))
            elif re.fullmatch(r"[\d.]+,\d{2}", txt):
                valores.append((float(tm.group(2)), txt))
    if rotulo_y is None or not valores:
        return None
    y, txt = min(valores, key=lambda v: abs(v[0] - rotulo_y))
    return _valor_br(txt) if abs(y - rotulo_y) < 5 else None


def coletar_to():
    base = "https://www.al.to.leg.br/transparencia"
    pagina = _get(f"{base}/verbaIndenizatoria").decode("utf-8", "replace")
    # select de parlamentar: options depois do select de mês
    nomes = [html.unescape(v) for v in
             re.findall(r'<option[^>]*value="([^"]+)"[^>]*>\s*\1\s*</option>', pagina)]
    nomes = [n for n in nomes if not n.isdigit()]
    if not (20 <= len(nomes) <= 35):
        raise ValueError(f"TO: {len(nomes)} parlamentares no formulário, fora do esperado")

    def um(par, tentativa=0):
        nome, ano, mes = par
        corpo = urllib.parse.urlencode(
            {"ano": ano, "mes": mes, "parlamentar": nome}).encode()
        try:
            req = urllib.request.Request(f"{base}/verbaIndenizatoria",
                                         data=corpo, headers=UA_NAV)
            with urllib.request.urlopen(req, timeout=60) as r:
                resp = r.read().decode("utf-8", "replace")
            m = re.search(r"baixar\?arquivo=([^\"']+)", resp)
            if not m:
                return nome, ano, None
            pdf = _get(f"{base}/baixar?arquivo={m.group(1)}")
            return nome, ano, _valor_ressarcido_to(pdf)
        except Exception:
            if tentativa == 0:
                return um(par, 1)
            return nome, ano, None
    # segunda passada sequencial no que falhou (servidor limita paralelismo)

    tarefas = [(n, ano, mes) for n in nomes for ano in ANOS for mes in range(1, 13)]
    somas, achados = {}, 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        resultados = list(ex.map(um, tarefas))
    if True:
        for nome, ano, valor in resultados:
            if valor:
                achados += 1
                somas.setdefault(nome, {})
                somas[nome][str(ano)] = somas[nome].get(str(ano), 0) + valor
    if achados < len(tarefas) * 0.75:
        raise ValueError(f"TO: só {achados}/{len(tarefas)} PDFs lidos")
    return _montar("TO", "Assembleia Legislativa do Tocantins",
                   "CODAP — cota de atividade parlamentar (ressarcido)",
                   "Transparência da Aleto (al.to.leg.br)",
                   somas, 20, 35, "https://www.al.to.leg.br/")
