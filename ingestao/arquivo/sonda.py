#!/usr/bin/env python3
"""
Sonda das fontes oficiais de remuneração/moradia/gabinete.

A página oficial de gastos parlamentares e a página oficial de cada
deputado concentram subsídio, auxílio-moradia/imóvel funcional e verba
de gabinete, mas a estrutura HTML delas não é documentada. Este script
roda na máquina do Mateus (onde o domínio da Câmara responde), baixa as
páginas oficiais, guarda o HTML bruto e extrai trechos ao redor das
palavras-chave e os links relevantes, para desenharmos o parser certo
sem chute. Saída: sonda.txt (cole o conteúdo na conversa).
"""

import re
import urllib.request
from pathlib import Path

USER_AGENT = "MandatoMedido/0.1 (observabilidade parlamentar; dados abertos oficiais)"
PALAVRAS = [
    "remunera", "subsídio", "subsidio", "auxílio-moradia", "auxilio-moradia",
    "imóvel funcional", "imovel funcional", "verba de gabinete",
    "secretários parlamentares", "secretarios parlamentares",
    "presença", "presenca", "faltas", "contracheque", "gastos parlamentares",
]
LINKS_RELEVANTES = ("gasto", "remuner", "moradia", "gabinete", "transparencia",
                    "contracheque", "presenca", "verba")


def baixar(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read().decode("utf-8", "replace")


def analisar(nome: str, html: str, linhas: list[str]):
    linhas.append(f"\n===== {nome} ({len(html)} caracteres de HTML) =====")
    texto = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html,
                   flags=re.IGNORECASE | re.DOTALL)
    texto = re.sub(r"<[^>]+>", " ", texto)
    texto = re.sub(r"\s+", " ", texto)
    for palavra in PALAVRAS:
        achados = [m.start() for m in re.finditer(re.escape(palavra), texto,
                                                  re.IGNORECASE)]
        if not achados:
            continue
        linhas.append(f"\n-- '{palavra}': {len(achados)} ocorrência(s)")
        for pos in achados[:3]:
            trecho = texto[max(0, pos - 160):pos + 240].strip()
            linhas.append(f"   ...{trecho}...")
    links = sorted(set(re.findall(r'href="([^"]+)"', html)))
    relevantes = [l for l in links
                  if any(t in l.lower() for t in LINKS_RELEVANTES)]
    linhas.append(f"\n-- links relevantes ({len(relevantes)} de {len(links)}):")
    linhas.extend(f"   {l}" for l in relevantes[:60])


def main():
    linhas = ["SONDA MANDATO MEDIDO — fontes oficiais de remuneração/moradia/gabinete"]

    # 1) Página oficial de gastos parlamentares da Câmara.
    url = "https://www.camara.leg.br/transparencia/gastos-parlamentares"
    try:
        html = baixar(url)
        Path("sonda-gastos-parlamentares.html").write_text(html, encoding="utf-8")
        analisar(url, html, linhas)
    except Exception as exc:  # noqa: BLE001 - sonda reporta e segue
        linhas.append(f"\nFALHA ao baixar {url}: {exc}")

    # 2) Páginas oficiais de deputado já baixadas no snapshot da ingestão.
    snapshots = sorted(Path("dados/brutos").glob("*/presenca/*.html"))
    if snapshots:
        # Um deputado em exercício da amostra (o último baixado) basta.
        alvo = snapshots[-1]
        analisar(f"página oficial do deputado ({alvo})",
                 alvo.read_text(encoding="utf-8", errors="replace"), linhas)
    else:
        linhas.append("\nNenhum snapshot de página de deputado em dados/brutos.")

    Path("sonda.txt").write_text("\n".join(linhas), encoding="utf-8")
    print("sonda concluída: abra sonda.txt e cole o conteúdo na conversa.")
    print(f"({len(linhas)} linhas de relatório)")


if __name__ == "__main__":
    main()
