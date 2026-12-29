#!/usr/bin/env python3
"""Sonda 2: cabeçalhos dos CSVs oficiais de proposições/autores por ano.

Motivo: na primeira coleta completa, a produção de 2024 veio vazia para
todos os deputados, enquanto 2023/2025/2026 vieram preenchidas. Suspeita:
o arquivo de autores de 2024 usa outro nome de coluna para o id do deputado.
"""
import urllib.request

BASE = "https://dadosabertos.camara.leg.br/arquivos"
for ano in (2023, 2024, 2025, 2026):
    for tipo in ("proposicoes", "proposicoesAutores"):
        url = f"{BASE}/{tipo}/csv/{tipo}-{ano}.csv"
        print(f"\n== {url}")
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "MandatoMedido/0.1 (sonda)"})
            with urllib.request.urlopen(req, timeout=90) as resp:
                cabecalho = resp.readline().decode("utf-8-sig", "replace")
                primeira = resp.readline().decode("utf-8-sig", "replace")
            print("cabecalho:", cabecalho.strip()[:600])
            print("1a linha :", primeira.strip()[:300])
        except Exception as exc:
            print("ERRO:", exc)
