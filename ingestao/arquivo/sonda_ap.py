#!/usr/bin/env python3
"""Sonda AP: descobre formato da CEAP ALAP. Rodar no PC (IP BR): py sonda_ap.py"""
import re, urllib.parse, urllib.request
BASE="https://www.al.ap.leg.br/transparencia/"
def post(url,dados):
    req=urllib.request.Request(url,data=urllib.parse.urlencode(dados).encode(),
        headers={"User-Agent":"Mozilla/5.0"})
    return urllib.request.urlopen(req,timeout=60).read().decode("utf-8","replace")
meses=post(BASE+"mes_ceap_json.php",{"ano_verbaB":"2025"})
print("MESES:",meses[:500])
gabs=post(BASE+"gabinete_ceap_json.php",{"ano_verbaB":"2025","mes_verbaB":"06"})
print("GABINETES:",gabs[:1500])
m=re.search(r'value="([^"]+)"[^>]*>([^<]+)',gabs.replace('value=""','',1))
if m:
    html=post(BASE+"pagina.php?pg=ceap&acao=buscar",
        {"ano_verbaB":"2025","mes_verbaB":"06","idgabineteB":m.group(1)})
    open("ap_amostra.html","w",encoding="utf-8").write(html)
    texto=re.sub(r"<[^>]+>"," ",html);texto=re.sub(r"\s+"," ",texto)
    i=texto.find("CEAP")
    print("AMOSTRA",m.group(2),len(html),"bytes; salvo ap_amostra.html")
    print(texto[i:i+2000])
