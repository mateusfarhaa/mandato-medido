#!/usr/bin/env python3
"""Gasto por vereador de Fortaleza/CE — SDP (Serviço de Desempenho
Parlamentar) da Câmara Municipal, nota a nota, via API oficial.

Fonte: https://api.cmfor.ce.gov.br/transparencia/transparencia/sdp
  lista   GET /sdp?ano=&mes=&page=   (nomes do mês, paginado)
  detalhe GET /sdp/{ano}/{mes}/{nome} (itens: credor, especificação, valor)

Limites declarados no JSON:
- custo parcial: subsídio + SDP. A folha do gabinete não tem valor por
  vereador na API (só cargo/lotação), então não entra.
- a SDP é cota com saldo que acumula entre meses; o total do ano é a
  soma dos itens publicados (valor_total), não o teto.
- nomes variam de grafia entre anos na própria API (ex.: ADAIL JÚNIOR /
  ADAIL JR / ADAIL JUNIOR); a fusão usa normalização + tabela de apelidos
  provados, e suplente vem marcado no nome ("(SUPLENTE)").
- mês sem lista publicada = não publicado (nunca zero inventado).

Cache em /tmp (FORTALEZA_CACHE): mês fechado não volta à rede; o mês
corrente e o anterior sempre são rebuscados.
"""
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from comum import baixar, gravar_atomico, agora  # noqa: E402

BASE = "https://api.cmfor.ce.gov.br/transparencia/transparencia/sdp"
ANOS = [2023, 2024, 2025, 2026]
CACHE = Path(os.environ.get("FORTALEZA_CACHE", "/tmp/fortaleza-cache.json"))
SAIDA = Path(__file__).parent / "dados" / "municipal_gasto_fortaleza.json"

SUBSIDIO = {
    "valor_mensal": 26080.98,
    "desde": "2025-02-01",
    "referencia": "Resolução nº 1.682/2024 da Câmara Municipal de Fortaleza "
                  "(subsídio da legislatura 2025-2028)",
    "fonte": "https://sapl.fortaleza.ce.leg.br/media/sapl/public/"
             "documentoacessorio/2024/40379/res_1682.pdf",
    "nota": "valor vigente da legislatura atual; anos anteriores podem ter "
            "subsídio diferente — não somar subsídio a ano antigo sem conferir",
}
SDP_TETO = {
    "valor_mensal_faq": 30869.56,
    "referencia": "FAQ do Portal da Transparência da CMFor (Ato da Mesa "
                  "nº 001/2021); saldo acumula entre meses",
    "fonte": "https://portaltransparencia.cmfor.ce.gov.br/diversos/"
             "perguntas-frequentes",
}

# Apelidos provados na própria API (mesma pessoa, grafia muda entre anos).
# Chave e valor já normalizados (sem acento, caixa alta, sem "(SUPLENTE)").
APELIDOS = {
    "ADAIL JUNIOR": "ADAIL JR",
    "ADAIL JÚNIOR": "ADAIL JR",
    "AGAYLSON": "AGLAYLSON FIGUEIREDO",
    "AGLAYLSON": "AGLAYLSON FIGUEIREDO",
    "ADRIANA NOSSA CARA": "ADRIANA DO NOSSA CARA",
    "ADRIANA DO NOSSA CARA": "ADRIANA DO NOSSA CARA",
    "PROF.A ADRIANA ALMEIDA": "ADRIANA ALMEIDA",  # meses complementares em 2026
}


def normalizar_nome(nome):
    n = unicodedata.normalize("NFKD", nome or "")
    n = n.encode("ascii", "ignore").decode().upper()
    n = re.sub(r"\(\s*SUPLENTE\s*\)", "", n)
    n = re.sub(r"\s+", " ", n).strip()
    return APELIDOS.get(n, APELIDOS.get(nome.strip().upper(), n))


def eh_suplente(nome):
    return "SUPLENTE" in (nome or "").upper()


def buscar_json(url):
    return json.loads(baixar(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}))


def listar_mes(ano, mes):
    """Nomes publicados no mês; [] = mês não publicado."""
    nomes, pagina = [], 1
    while True:
        d = buscar_json(f"{BASE}?ano={ano}&mes={mes}&page={pagina}")
        nomes += [item["nome"] for item in d.get("data") or []]
        pag = d.get("pagination") or {}
        if pagina >= (pag.get("pageCount") or 1):
            return nomes
        pagina += 1


def detalhe_mes(ano, mes, nome):
    url = f"{BASE}/{ano}/{mes}/{urllib.parse.quote(nome)}"
    d = buscar_json(url)
    itens = d.get("data") or []
    total = round(sum(float(i.get("valor_total") or 0) for i in itens), 2)
    categorias = {}
    for i in itens:
        cat = (i.get("especificacao") or "sem especificação").strip()
        categorias[cat] = round(categorias.get(cat, 0)
                                + float(i.get("valor_total") or 0), 2)
    return {"total": total, "itens": len(itens), "categorias": categorias}


def main():
    inicio = time.time()
    hoje = datetime.now(timezone.utc)
    cache = {}
    if CACHE.exists():
        try:
            cache = json.loads(CACHE.read_text(encoding="utf-8"))
        except Exception:
            cache = {}

    # 1) descoberta: nomes de cada mês (nunca lista hardcoded)
    meses = {}          # (ano, mes) -> [nomes]
    nao_publicados = []
    for ano in ANOS:
        for mes in range(1, 13):
            if (ano, mes) > (hoje.year, hoje.month):
                continue
            chave = f"lista-{ano}-{mes}"
            fechado = (ano, mes) < (hoje.year, hoje.month - 1) \
                if hoje.month > 1 else ano < hoje.year
            if fechado and chave in cache:
                nomes = cache[chave]
            else:
                nomes = listar_mes(ano, mes)
                cache[chave] = nomes
            if nomes:
                # trava: câmara tem 43 cadeiras; lista muito fora disso é erro
                if not 30 <= len(nomes) <= 70:
                    raise SystemExit(
                        f"FALHOU: {ano}-{mes:02d} com {len(nomes)} nomes "
                        f"(esperado 30-70) — não grava")
                meses[(ano, mes)] = nomes
            else:
                nao_publicados.append(f"{ano}-{mes:02d}")
        print(f"Fortaleza {ano}: meses publicados "
              f"{sum(1 for a, _ in meses if a == ano)}/12", flush=True)

    # 2) detalhe por pessoa/mês, com cache de mês fechado
    jobs = [(ano, mes, nome)
            for (ano, mes), nomes in sorted(meses.items()) for nome in nomes]
    pendentes = []
    for ano, mes, nome in jobs:
        chave = f"{ano}-{mes}-{nome}"
        fechado = (ano, mes) < (hoje.year, hoje.month - 1) \
            if hoje.month > 1 else ano < hoje.year
        if not (fechado and chave in cache):
            pendentes.append((ano, mes, nome))
    print(f"Fortaleza: {len(jobs)} pessoa-meses "
          f"({len(jobs) - len(pendentes)} do cache, "
          f"{len(pendentes)} na rede)", flush=True)

    erros = []

    def executar(job):
        ano, mes, nome = job
        try:
            return job, detalhe_mes(ano, mes, nome), None
        except Exception as e:  # rede/parse: conta e amostra, não zera
            return job, None, f"{type(e).__name__}: {e}"

    feitos = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        for (ano, mes, nome), resultado, erro in pool.map(executar, pendentes):
            feitos += 1
            if erro:
                erros.append((ano, mes, nome, erro))
                if len(erros) <= 5:
                    print(f"Fortaleza erro amostra: {(ano, mes, nome)}: {erro}",
                          flush=True)
            else:
                if resultado["total"] < 0:
                    erros.append((ano, mes, nome, "total negativo"))
                else:
                    cache[f"{ano}-{mes}-{nome}"] = resultado
            if feitos % 200 == 0:
                print(f"Fortaleza: {feitos}/{len(pendentes)} detalhes "
                      f"({len(erros)} erros, {time.time() - inicio:.0f}s)",
                      flush=True)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

    # trava: erro acima de 5% dos jobs executados = fonte quebrada
    if pendentes and len(erros) > max(5, 0.05 * len(pendentes)):
        raise SystemExit(f"FALHOU: {len(erros)} erros em {len(pendentes)} "
                         f"detalhes — mantém o dado anterior")

    # 3) monta por pessoa (identidade normalizada + apelidos provados)
    pessoas = {}
    for ano, mes, nome in jobs:
        resultado = cache.get(f"{ano}-{mes}-{nome}")
        if resultado is None:
            continue
        chave = normalizar_nome(nome)
        p = pessoas.setdefault(chave, {
            "nome": nome, "nomes_na_fonte": set(), "suplente_em": [],
            "anos": {}})
        p["nomes_na_fonte"].add(nome)
        # nome de exibição: o mais recente e sem marca de suplente
        if not eh_suplente(nome):
            p["nome"] = nome
        if eh_suplente(nome):
            p["suplente_em"].append(f"{ano}-{mes:02d}")
        a = p["anos"].setdefault(str(ano), {"total": 0.0, "meses": {}})
        a["meses"][str(mes)] = resultado["total"]
        a["total"] = round(a["total"] + resultado["total"], 2)

    vereadores = []
    for chave, p in sorted(pessoas.items()):
        vereadores.append({
            "id": re.sub(r"[^a-z0-9]+", "-",
                         unicodedata.normalize("NFKD", chave)
                         .encode("ascii", "ignore").decode().lower()).strip("-"),
            "nome": p["nome"],
            "nomes_na_fonte": sorted(p["nomes_na_fonte"]),
            "suplente_em": sorted(p["suplente_em"]),
            "sdp_anos": p["anos"],
        })
    vereadores.sort(key=lambda v: -sum(a["total"]
                                       for a in v["sdp_anos"].values()))

    cobertura = {str(ano): {
        "meses_publicados": sum(1 for a, _ in meses if a == ano),
        "pessoas": len({normalizar_nome(n)
                        for (a, _), nomes in meses.items() if a == ano
                        for n in nomes}),
        "total_sdp": round(sum(v["sdp_anos"].get(str(ano), {}).get("total", 0)
                               for v in vereadores), 2),
    } for ano in ANOS}

    dados = {
        "cidade": "Fortaleza", "uf": "CE", "cod_ibge": "2304400",
        "coletado_em": agora(),
        "fonte": BASE,
        "metrica": "SDP (Serviço de Desempenho Parlamentar): soma dos itens "
                   "publicados por vereador/mês (valor_total). Cota com "
                   "saldo que acumula entre meses.",
        "limite": "custo parcial: subsídio + SDP. Folha do gabinete sem "
                  "valor por vereador na API oficial — não entra. "
                  "Suplentes aparecem com os meses em que exerceram.",
        "subsidio": SUBSIDIO,
        "sdp_teto": SDP_TETO,
        "cobertura": cobertura,
        "meses_nao_publicados": nao_publicados,
        "erros": [list(e) for e in erros],
        "vereadores": vereadores,
    }
    gravar_atomico(SAIDA, dados)
    print(f"Fortaleza: {len(vereadores)} pessoas, "
          f"{SAIDA.stat().st_size / 1024:.0f} KB, "
          f"{len(erros)} erros, {time.time() - inicio:.0f}s")
    for ano in ANOS:
        c = cobertura[str(ano)]
        print(f"  {ano}: {c['meses_publicados']} meses, {c['pessoas']} "
              f"pessoas, SDP total R$ {c['total_sdp']:,.2f}")


if __name__ == "__main__":
    main()
