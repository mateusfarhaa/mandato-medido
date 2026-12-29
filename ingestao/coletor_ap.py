#!/usr/bin/env python3
"""AP — CEAP ALAP. Portal bloqueia IP estrangeiro; roda no PC do Mateus
(IP BR) via tarefa agendada diaria. POST ano/mes/gabinete -> TOTAL do mes."""
import re, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from estadual import ANOS, _montar, _valor_br
BASE = "https://www.al.ap.leg.br/transparencia/"
def _post(url, dados):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(dados).encode(),
                                 headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
def _gabinetes(ano, mes):
    html = _post(BASE + "gabinete_ceap_json.php",
                 {"ano_verbaB": str(ano), "mes_verbaB": f"{mes:02d}"})
    return [(i, re.sub(r"\s*-\s*[A-Z]+$", "", n).title())
            for i, n in re.findall(r'value="(\d+)"[^>]*>([^<]+)', html)]
def coletar_ap():
    somas = {}
    def um(par):
        ano, mes, gid, nome = par
        try:
            html = _post(BASE + "pagina.php?pg=ceap&acao=buscar",
                         {"ano_verbaB": str(ano), "mes_verbaB": f"{mes:02d}",
                          "idgabineteB": gid})
        except Exception:
            return nome, ano, 0.0
        m = re.search(r"TOTAL\s*</td>\s*<td[^>]*>\s*([\d.,]+)", html) or \
            re.search(r"TOTAL\s+([\d.]+,\d{2})", re.sub(r"<[^>]+>", " ", html))
        return nome, ano, _valor_br(m.group(1)) if m else 0.0
    jobs = []
    for ano in ANOS:
        for mes in range(1, 13):
            try:
                jobs += [(ano, mes, gid, nome) for gid, nome in _gabinetes(ano, mes)]
            except Exception:
                continue
    with ThreadPoolExecutor(max_workers=8) as ex:
        for nome, ano, valor in ex.map(um, jobs):
            if valor > 0:
                somas.setdefault(nome, {})
                somas[nome][str(ano)] = somas[nome].get(str(ano), 0) + valor
    return _montar("AP", "Assembleia Legislativa do Amapá",
                   "CEAP (cota parlamentar)",
                   "Transparência da ALAP (al.ap.leg.br) — CEAP por gabinete/mês",
                   somas, 20, 40,
                   "https://www.al.ap.leg.br/transparencia/pagina.php?pg=ceap")
