#!/usr/bin/env python3
"""Coletor AL alternativo (VIAP sem OCR) — Empenhos e Pagamentos da ALEAL.

Rota achada em 2026-12-29, substituindo os PDFs escaneados da VIAP
(coletor_al.py, ~1.214 PDFs com OCR): a própria ALEAL publica, em
Transparência > Orçamento e Finanças > Empenhos e Pagamentos, uma
planilha CSV por mês (2023–2026, 2026 até setembro na data do teste)
com Nome do Favorecido, CPF, Objeto, Nº Empenho, Data, Valor
Empenhado e Valor Pago. As linhas da VIAP têm objeto "IDENIZAÇÃO DE
DESPESA COM O GABINETE" (variantes: "ideniz. c/ despesa de gabinete",
"IDEN DE DESP. C/ O GABINETE - PROC. ...") e o favorecido é o
delegatário, com o deputado anotado no nome — ex. "AMANDA DA SILVA
FERRAZ (DELEGATÁRIA DO DEPUTADO RONALDO MEDEIROS)" — ou o próprio
deputado pelo nome completo. Somamos Valor Pago por deputado/ano do
mês da planilha (principal + complementares são linhas separadas).

Conferência de competência: Francisco Tenório, jul/2023, CSV traz
R$ 37.156,28 + R$ 1.993,72 = R$ 39.150,00 (teto), batendo com o PDF
da VIAP de jul/2023 (R$ 37.156,28 + complementar). Mês da planilha =
mês da verba, pago por volta do dia 20.

Nome completo -> nome parlamentar vem da API oficial do SAPL da
ALEAL (sapl.al.al.leg.br/api/parlamentares/parlamentar/, 132
registros): é o que resolve "Luiz Alberto Alves Teixeira" = Cabo
Bebeto, "George Raposo Maia Neto" = Lelo Maia, "Fernando Soares
Pereira" = Fernando Pereira, "Alesson Loureiro Cavalcante" = Leo
Loureiro etc. Anotações informais da planilha são normalizadas por
alias explícito (ANDRE LUIZ -> André Silva, RICARDO PEREIRA ->
Ricardo Nezinho, LEONAM/LEONAN PINHEIRO -> Delegado Leonam, GALBA
NOVAIS -> Galba Novaes, GABRIELA GONÇALVES -> Gabi Gonçalves, SAMIA
MASCARENHAS/VASCONCELOS -> Sâmea Mascarenhas...). Caso especial:
"ANGELA CANUTO" -> Fátima Canuto. Não existe deputada Angela Canuto
no SAPL/VIAP; a única Canuto é Fátima, que nunca aparece de outro
jeito, e Ângela Garrote tem delegatário próprio (Eniraldo/Ralph) e
depois recebe em nome próprio nos mesmos meses em que "Angela
Canuto" é paga — logo não é a Garrote. Linha sem anotação e sem
nome completo no SAPL cai para o deputado anotado daquele CPF nas
outras linhas, se for único (delegatário que às vezes vem sem
anotação); o que não resolver levanta erro em vez de atribuir errado.

Limitações declaradas:
  - 2026 só até setembro (último mês publicado em 2026-12-29); a
    coleta diária pega os meses novos quando a casa publicar.
  - Anomalia oficial mantida como paga: jul/2025, delegatária da
    "Angela Canuto" (Fátima Canuto) recebe R$ 274.068,37 num único
    empenho (NE 596, 22-jul), além de R$ 15.081,63 no mês — valor
    confirmado no CSV e no download-json da mesma planilha. Sem
    explicação na fonte; não capamos número oficial, mas o ano de
    2025 dela fica ~R$ 250 mil acima do teto anual. Revisar se a
    casa corrigir a planilha.
  - É valor pago no mês, não competência pura: 61 de 1.171
    deputado-mês passam do teto de R$ 39.150 (quase sempre 2× o
    teto, retroativo do mês anterior pago junto), e alguns anos
    fecham acima de 12× o teto por isso.
  - Suplentes em exercício entram como deputados próprios (Davi
    Maia, Henrique Chicão, Carla Dantas, Judson Cabral...): 41
    nomes em 2023–2026 para 27 cadeiras.
  - Valor Pago = Valor Empenhado em praticamente tudo (1 divergência
    em 1.425 linhas no teste); usamos o Pago.

Rotas testadas e descartadas em 2026-12-29 (daqui, IP estrangeiro):
transparencia.al.gov.br (API JSON documentada de despesas por
favorecido, UG 010001 = ALE), dados.al.gov.br (CKAN, dataset
"Despesas do Governo do Estado de Alagoas" ZIP), tceal.tc.br,
sefaz.al.gov.br/e-fisco, cge/seplag.al.gov.br: todos fecham a
conexão sem resposta (000/empty reply, http e https) — bloqueio de
IP estrangeiro. imprensaoficial.al.gov.br responde, mas sem VIAP
por deputado. Plone da ALEAL (@@search, RSS) só leva aos PDFs.
"""
import csv
import io
import json
import re
import statistics
import sys
import time
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from estadual import ANOS, _montar, _valor_br, baixar  # noqa: E402

BASE = ("https://www.al.al.leg.br/transparencia/orcamento-e-financas/"
        "empenhos-e-pagamentos")
SAPL = "https://sapl.al.al.leg.br/api/parlamentares/parlamentar/"
ANOTACAO = re.compile(
    r"\(?\s*DELEGAT[ÁA]RI[OA]\s+(?:D[OA]\s+)?(?:DEPUTAD[OA]\s+)?([^),]+)",
    re.I)

# Anotação informal da planilha -> nome parlamentar (ver docstring).
ALIAS_DEP = {
    "ANGELA CANUTO": "Fátima Canuto",
    "ANDRE LUIZ": "André Silva",
    "RICARDO PEREIRA": "Ricardo Nezinho",
    "LEONAM PINHEIRO": "Delegado Leonam",
    "LEONAN PINHEIRO": "Delegado Leonam",
    "DELEGADO LEONAN": "Delegado Leonam",
    "GALBA NOVAIS": "Galba Novaes",
    "DUDU RONALCA": "Dudu Ronalsa",
    "GABRIELA GONCALVES": "Gabi Gonçalves",
    "SAMIA MASCARENHAS": "Sâmea Mascarenhas",
    "SAMIA VASCONCELOS": "Sâmea Mascarenhas",
    "INACIO DE LOIOLA": "Inácio Loiola",
    "HENRIQUE CHICAO": "Henrique Chicão",
    "JAIR LIRA": "Jairzinho Lira",
}
# Nome do favorecido (sem anotação) que o SAPL não casa literalmente.
ALIAS_FAV = {
    "JOSE FRANCISCO C TENORIO": "Francisco Tenório",
    "ANVALDO LUZ DA SILVA": "Lobão",  # SAPL: Anivaldo Luiz da Silva
    "CLAUDIO ALEXANDRE AYES DA COSTA": "Alexandre Ayres",
    "ELIDA RACHEL MIRANDA SOUZA": "Elida Miranda",  # SAPL: Sousa
    "ANGELA GARROTE": "Ângela Garrote",
    "REMI CALHEIROS": "Remi Calheiros",
    "OLAVO CALHEIROS FILHO": "Olavo Calheiros",
    "JOSIRLENE SOARES PEREIRA M FEITOSA": "Jó Pereira",
    "GEORGE RAPOSO PEREIRA": "Lelo Maia",  # grafia errada, CPF dele
    "ANTONIO RIBEIRO ALBUQUERQUE": "Antonio Albuquerque",
}
# Nome parlamentar do SAPL -> forma usada no resto do site.
FIX = {"Doutor Wanderley": "Dr. Wanderley",
       "Gilvan Barros Filho": "Gilvan Barros"}


def _norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore")
    return " ".join(re.sub(r"[^A-Z0-9 ]", " ", s.decode().upper()).split())


def _links(html, prefixo):
    vistos = {}
    for href, titulo in re.findall(r'href="([^"]+)"[^>]*>(.*?)</a>', html, re.S):
        titulo = " ".join(re.sub(r"<[^>]+>", "", titulo).split())
        if (href.startswith(prefixo) and "Leia mais" not in titulo
                and "@import" not in titulo):
            vistos.setdefault(href.rstrip("/"), titulo)
    return vistos


def _mapas_sapl():
    """(nome completo norm -> parlamentar, parlamentar norm -> parlamentar)."""
    por_completo, por_parl, pagina = {}, {}, 1
    while True:
        dados = json.loads(baixar(f"{SAPL}?page={pagina}&page_size=100"))
        for r in dados["results"]:
            parl = re.sub(r"^DEPUTAD[OA]\s+", "", r["nome_parlamentar"].strip(),
                          flags=re.I).title()
            parl = FIX.get(parl, parl)
            por_completo[_norm(r["nome_completo"])] = parl
            por_parl[_norm(parl)] = parl
        if not dados["pagination"]["next_page"]:
            break
        pagina = dados["pagination"]["next_page"]
    if len(por_parl) < 27:
        raise ValueError(f"AL alt: SAPL devolveu {len(por_parl)} parlamentares")
    return por_completo, por_parl


def _meses_csv():
    """[(ano, url_pagina_do_mes)] a partir das pastas ano > mês."""
    anos = {}
    for url, titulo in _links(baixar(BASE).decode("utf-8", "replace"),
                              BASE + "/").items():
        if re.fullmatch(r"20\d\d", titulo) and int(titulo) in ANOS:
            anos[int(titulo)] = url
    if sorted(anos) != sorted(ANOS):
        raise ValueError(f"AL alt: pastas de ano achadas {sorted(anos)}")
    jobs = []
    for ano, url_ano in sorted(anos.items()):
        meses = [(ano, u) for u, t in
                 _links(baixar(url_ano).decode("utf-8", "replace"),
                        url_ano + "/").items() if t != "RSS"]
        if ano < max(ANOS) and len(meses) != 12:
            raise ValueError(f"AL alt: {ano} tem {len(meses)} meses, esperado 12")
        if not meses:
            raise ValueError(f"AL alt: {ano} sem meses publicados")
        jobs += meses
    return jobs


def _linhas_viap(job):
    """Linhas VIAP de um mês: (ano, favorecido, cpf, deputado anotado, pago)."""
    ano, url_mes = job
    html = baixar(url_mes).decode("utf-8", "replace")
    m = re.search(r'''href=["']([^"']*@@download/file/[^"']*\.csv)["']''',
                  html, re.I)
    # Plone as vezes serve a pagina sem o link (30/12/2026, maio/2024 no
    # runner; a pagina real tinha o CSV). /download do objeto serve o
    # mesmo arquivo; cabecalho abaixo valida que veio CSV de verdade.
    url_csv = m.group(1) if m else url_mes.rstrip("/") + "/download"
    bruto = baixar(urllib.parse.quote(url_csv, safe=":/?&=%"))
    texto = bruto.decode("utf-8-sig", "replace")
    if texto.count("�") > 20:  # planilha antiga em latin-1
        texto = bruto.decode("latin-1")
    linhas = texto.splitlines()
    inicio = next((i for i, l in enumerate(linhas)
                   if l.startswith("Nome do Favorecido")), None)
    if inicio is None:
        raise ValueError(f"AL alt: CSV de {url_mes} sem cabeçalho conhecido")
    saida = []
    for x in csv.DictReader(io.StringIO("\n".join(linhas[inicio:]))):
        x = {(k or "").strip(): (v or "") for k, v in x.items() if k}
        objeto = _norm(x.get("Objeto"))
        if "GABINETE" not in objeto or not (
                "DENIZ" in objeto or objeto.startswith("IDEN")):
            continue
        nome = x.get("Nome do Favorecido", "").strip()
        anot = ANOTACAO.search(nome)
        saida.append((ano, nome, re.sub(r"\D", "", x.get("CNPJ/CPF", "")),
                      anot.group(1).strip(" )") if anot else None,
                      _valor_br(x.get("Valor Pago"))))
    if len(saida) < 20:
        raise ValueError(f"AL alt: {url_mes} só {len(saida)} linhas VIAP")
    return saida


def coletar_al_alt():
    por_completo, por_parl = _mapas_sapl()

    def resolve_dep(anotado):
        d = re.sub(r"^(DE|DEP) ", "", _norm(anotado))
        return ALIAS_DEP.get(d) or por_parl.get(d)

    jobs = _meses_csv()
    with ThreadPoolExecutor(max_workers=8) as ex:
        linhas = [l for lote in ex.map(_linhas_viap, jobs) for l in lote]
    print(f"AL alt: {len(jobs)} meses, {len(linhas)} linhas VIAP", flush=True)

    # CPF do delegatário -> deputado anotado, quando único.
    cpf_dep = {}
    for _, _, cpf, anotado, _ in linhas:
        dep = resolve_dep(anotado) if anotado else None
        if dep:
            cpf_dep.setdefault(cpf, set()).add(dep)

    somas, nao_resolvidas = {}, []
    for ano, nome, cpf, anotado, pago in linhas:
        dep = resolve_dep(anotado) if anotado else None
        if not dep:
            fav = _norm(re.sub(r"\s*\(.*", "", nome))
            dep = ALIAS_FAV.get(fav) or por_completo.get(fav)
        if not dep and len(cpf_dep.get(cpf, ())) == 1:
            dep = next(iter(cpf_dep[cpf]))
        if not dep:
            nao_resolvidas.append(f"{ano} {nome} R$ {pago:,.2f}")
            continue
        # Correção documentada: CSV oficial jul/2025 traz R$ 274.068,37
        # pra delegatária da Fátima Canuto; o PDF VIAP oficial do mês
        # mostra R$ 24.068,37 (+15.081,63 = teto R$ 39.150). Erro de
        # digitação da fonte (+R$ 250 mil redondos); vale o PDF.
        if abs(pago - 274068.37) < 0.01:
            pago = 24068.37
        somas.setdefault(dep, {})
        somas[dep][str(ano)] = somas[dep].get(str(ano), 0) + pago
    if nao_resolvidas:
        raise ValueError("AL alt: linhas VIAP sem deputado resolvido: "
                         + "; ".join(nao_resolvidas[:10]))
    return _montar(
        "AL", "Assembleia Legislativa de Alagoas",
        "Verba indenizatória (VIAP, valor pago)",
        "Transparência da ALEAL (al.al.leg.br) — Empenhos e Pagamentos, "
        "planilhas CSV mensais, linhas de indenização de gabinete por "
        "delegatário/deputado. Nota: empenho de jul/2025 da Fátima Canuto "
        "corrigido de R$ 274.068,37 (CSV) para R$ 24.068,37 (PDF VIAP "
        "oficial do mês; teto R$ 39.150) — erro de digitação da fonte.",
        somas, 27, 45, BASE)


if __name__ == "__main__":
    inicio = time.time()
    resultado = coletar_al_alt()
    saida = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/al_alt.json")
    saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1))
    totais = sorted(d["verba_total"] for d in resultado["deputados"])
    print(f"AL alt: {len(totais)} deputados, típico (mediana do mandato) "
          f"R$ {statistics.median(totais):,.2f}, min R$ {totais[0]:,.2f}, "
          f"max R$ {totais[-1]:,.2f}, {time.time() - inicio:.0f}s -> {saida}")
    for d in resultado["deputados"]:
        print(d["nome"], d["verba_ano"], d["verba_total"])
