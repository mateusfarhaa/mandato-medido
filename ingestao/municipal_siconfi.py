#!/usr/bin/env python3
"""Custo da câmara municipal via SICONFI (Tesouro Nacional) — municipal v0.

Fonte oficial: API pública do SICONFI, DCA Anexo I-E (despesa por função).
Número principal = função 01 Legislativa, menos a subfunção 01.032 Controle
Externo SÓ nas capitais SP/RJ (únicas com tribunal de contas municipal).
Subfunção não é confiável no resto do país: 930 município-anos lançam a
câmara fora da 01.031 (Araraquara: R$ 21 mi em 01.122, R$ 11 mil em 01.031;
Manaus idem) e 118 lançam em 01.032 sem ter TCM (Canoinhas/SC: tudo em
01.032). 01.031, 01.032 e função 01 vão junto, crus, com alerta.

Município que não entregou a DCA aparece como "nao_entregou", nunca zero.
Valor negativo/absurdo ganha alerta e continua visível, não some em silêncio.

Cache retomável em /tmp/siconfi-cache/{cod_ibge}_{ano}.json (só o extraído).
Uso: python3 municipal_siconfi.py [--anos 2023 2024 2025] [--limite N]
"""
import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from comum import agora, baixar, gravar_atomico  # noqa: E402

BASE = "https://apidatalake.tesouro.gov.br/ords/siconfi/tt"
CACHE = Path(os.environ.get("SICONFI_CACHE", "/tmp/siconfi-cache"))
SAIDA = Path(__file__).parent / "dados" / "municipal_siconfi.json"
# Câmara pagando mais que isso por habitante/ano é quase certamente erro de
# lançamento na DCA (mediana nacional fica na casa das dezenas de reais).
TETO_PER_CAPITA = 1500.0


def _get_json(url):
    return json.loads(baixar(url, tentativas=4, timeout=60))


def municipios():
    """Entes municipais do SICONFI: cod_ibge, nome, uf, população (IBGE)."""
    dados = _get_json(f"{BASE}/entes")
    muns = [i for i in dados["items"] if i.get("esfera") == "M"]
    return sorted(muns, key=lambda m: m["cod_ibge"])


TCM = {3550308, 3304557}  # capitais SP/RJ: únicas com TCM


def extrair(itens, cod_ibge=None):
    """Função 01 e subfunção 01.031, Despesas Pagas. None se não entregou."""
    if not itens:
        return None
    achados = {}
    for i in itens:
        if i.get("coluna") != "Despesas Pagas":
            continue
        conta = i.get("conta", "")
        if conta.startswith("01.031"):
            achados["acao_legislativa"] = i["valor"]
        elif conta.startswith("01.032"):
            achados["controle_externo"] = i["valor"]
        elif conta.startswith("01 -") or conta.startswith("01-"):
            achados["funcao01"] = i["valor"]
    if not achados:
        return {"sem_funcao01": True}
    if "funcao01" in achados:
        achados.setdefault("controle_externo", 0.0)
        desconto = achados["controle_externo"] if cod_ibge in TCM else 0.0
        achados["camara"] = round(achados["funcao01"] - desconto, 2)
    return achados


def alertas_de(ano_dados, populacao):
    alertas = []
    acao = ano_dados.get("acao_legislativa")
    funcao = ano_dados.get("funcao01")
    camara = ano_dados.get("camara")
    if ano_dados.get("sem_funcao01"):
        alertas.append("dca_sem_funcao01")
    for nome, v in (("acao_legislativa", acao), ("funcao01", funcao)):
        if v is not None and v < 0:
            alertas.append(f"{nome}_negativo")
        if v == 0:
            alertas.append(f"{nome}_zero")
    if acao is not None and funcao is not None and acao > funcao * 1.001 + 1:
        alertas.append("acao_maior_que_funcao01")
    if acao is not None and funcao and acao < 0.5 * funcao:
        alertas.append("acao_muito_menor_que_funcao01")
    if ano_dados.get("controle_externo") and funcao and \
            ano_dados["controle_externo"] < 0.99 * funcao and \
            camara == funcao:
        alertas.append("controle_externo_sem_tcm")
    if camara and populacao and camara / populacao > TETO_PER_CAPITA:
        alertas.append("per_capita_absurdo")
    if camara is not None and populacao and 0 <= camara / populacao < 10:
        alertas.append("per_capita_baixo_absurdo")
    return alertas


def buscar_ano(cod_ibge, ano, populacao):
    """Um município/ano, com cache. Retorna dict do ano ou 'nao_entregou'."""
    arq = CACHE / f"{cod_ibge}_{ano}_v3.json"
    if arq.exists():
        return json.loads(arq.read_text(encoding="utf-8")), True
    url = (f"{BASE}/dca?an_exercicio={ano}&id_ente={cod_ibge}"
           "&no_anexo=DCA-Anexo%20I-E")
    itens, offset = [], 0
    while True:
        pagina = _get_json(url + (f"&offset={offset}" if offset else ""))
        itens += pagina["items"]
        if not pagina.get("hasMore"):
            break
        offset += len(pagina["items"])
    extraido = extrair(itens, cod_ibge)
    resultado = "nao_entregou" if extraido is None else extraido
    if isinstance(resultado, dict):
        al = alertas_de(resultado, populacao)
        if al:
            resultado["alertas"] = al
    CACHE.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps(resultado), encoding="utf-8")
    return resultado, False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--anos", nargs="+", type=int, default=[2023, 2024, 2025])
    ap.add_argument("--limite", type=int, default=0, help="só N municípios (teste)")
    ap.add_argument("--paralelo", type=int, default=8)
    args = ap.parse_args()

    muns = municipios()
    if args.limite:
        muns = muns[:args.limite]
    jobs = [(m, ano) for m in muns for ano in args.anos]
    print(f"SICONFI: {len(muns)} municípios x {len(args.anos)} anos = "
          f"{len(jobs)} jobs", flush=True)

    resultados = {m["cod_ibge"]: {} for m in muns}
    feitos = erros = do_cache = 0
    amostras_erro = []
    inicio = time.time()
    with ThreadPoolExecutor(max_workers=args.paralelo) as ex:
        futuros = {ex.submit(buscar_ano, m["cod_ibge"], ano, m.get("populacao")):
                   (m, ano) for m, ano in jobs}
        for fut in as_completed(futuros):
            m, ano = futuros[fut]
            feitos += 1
            try:
                resultado, veio_cache = fut.result()
                resultados[m["cod_ibge"]][str(ano)] = resultado
                do_cache += veio_cache
            except Exception as e:  # rede/5xx após retries: declarado, não zero
                erros += 1
                resultados[m["cod_ibge"]][str(ano)] = "erro_coleta"
                if len(amostras_erro) < 5:
                    amostras_erro.append(f"{m['ente']}/{m['uf']} {ano}: {e}")
            if feitos % 500 == 0 or feitos == len(jobs):
                print(f"SICONFI: {feitos}/{len(jobs)} jobs "
                      f"({do_cache} do cache, {erros} erros, "
                      f"{time.time()-inicio:.0f}s)", flush=True)
    for amostra in amostras_erro:
        print(f"SICONFI erro amostra: {amostra}", flush=True)

    cobertura = {}
    for ano in args.anos:
        vals = [resultados[m["cod_ibge"]].get(str(ano)) for m in muns]
        cobertura[str(ano)] = {
            "com_valor": sum(1 for v in vals
                             if isinstance(v, dict) and "camara" in v),
            "sem_funcao01": sum(1 for v in vals
                                if isinstance(v, dict) and v.get("sem_funcao01")),
            "nao_entregou": sum(1 for v in vals if v == "nao_entregou"),
            "erro_coleta": sum(1 for v in vals if v == "erro_coleta"),
            "total": len(muns)}

    saida = {
        "fonte": "SICONFI/Tesouro Nacional — DCA Anexo I-E, Despesas Pagas",
        "metrica": "camara = função 01, menos 01.032 só nas capitais SP/RJ (TCM); "
                   "acao_legislativa = 01.031 crua; funcao01 = função 01 crua",
        "coletado_em": agora(),
        "cobertura": cobertura,
        "municipios": {
            str(m["cod_ibge"]): {
                "nome": m["ente"], "uf": m["uf"],
                "populacao": m.get("populacao"),
                "populacao_ano": m.get("exercicio"),
                "anos": resultados[m["cod_ibge"]],
            } for m in muns
        },
    }
    gravar_atomico(SAIDA, saida)
    print(f"gravado {SAIDA} ({SAIDA.stat().st_size/1e6:.2f} MB)", flush=True)
    for ano in args.anos:
        c = cobertura[str(ano)]
        print(f"  {ano}: {c['com_valor']}/{c['total']} com valor, "
              f"{c['sem_funcao01']} sem função 01, "
              f"{c['nao_entregou']} não entregaram", flush=True)
    return 1 if erros else 0


if __name__ == "__main__":
    sys.exit(main())
