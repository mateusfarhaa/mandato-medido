#!/usr/bin/env python3
"""MA — CEAP ALEMA. Portal bloqueia IP estrangeiro; roda no PC do Mateus
(IP BR). GET lista-sintetico por parlamentar/mes -> valor ressarcido."""
import html as html_mod, re, urllib.request
from concurrent.futures import ThreadPoolExecutor
from estadual import ANOS, _montar, _valor_br
BASE = "https://sistemas.al.ma.leg.br/transparencia/lista-sintetico.html"
def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
def coletar_ma():
    def um(par):
        ano, mes, pid = par
        try:
            pagina = _get(f"{BASE}?competencia={ano}-{mes:02d}-01&parlamentar={pid}")
        except Exception:
            return None, ano, 0.0
        texto = html_mod.unescape(re.sub(r"<[^>]+>", " ", pagina))
        texto = re.sub(r"\s+", " ", texto)
        nome = re.search(r"CEAP\s*-\s*(.+?)(?:\s{2,}|Compet|Mês|Ano|$)", texto)
        valor = re.search(r"valor ressarcido[^R]*R\$\s*([\d.,]+)", texto, re.I)
        if not nome or not valor:
            return None, ano, 0.0
        return nome.group(1).strip().title(), ano, _valor_br(valor.group(1))
    jobs = [(ano, mes, pid) for ano in ANOS for mes in range(1, 13)
            for pid in range(33, 106)]
    somas = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for nome, ano, valor in ex.map(um, jobs):
            if nome and valor > 0:
                somas.setdefault(nome, {})
                somas[nome][str(ano)] = somas[nome].get(str(ano), 0) + valor
    return _montar("MA", "Assembleia Legislativa do Maranhão",
                   "CEAP (valor ressarcido)",
                   "Transparência da ALEMA (sistemas.al.ma.leg.br) — CEAP por deputado/mês",
                   somas, 35, 80, BASE)
