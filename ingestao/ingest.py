#!/usr/bin/env python3
"""
Mandato Medido — ingestão de dados oficiais da Câmara dos Deputados.

Regra de ouro: só fonte oficial do governo brasileiro. Este script baixa
direto da API de Dados Abertos e dos arquivos oficiais da Câmara, guarda o
snapshot bruto de cada resposta (com URL de origem, data/hora da coleta e
SHA-256) e só então transforma em métricas. Nenhum agregador de terceiros.

Uso (fora de ambientes que bloqueiam o domínio da Câmara):
    python3 ingest.py --legislatura 57 --anos 2023 2024 2025 2026
    python3 ingest.py --legislatura 57 --anos 2026 --amostra 5   # teste rápido
    python3 ingest.py --so-cadastro                              # só deputados

Saída (pasta dados/ por padrão):
    dados/brutos/<coleta>/...        snapshots oficiais, intocados
    dados/brutos/<coleta>/manifesto.json
    dados/deputados.json             cadastro normalizado
    dados/metricas.json              CEAP e produção agregadas por deputado
    dados/coleta.json                resumo da coleta (fontes, datas, contagens)

Somente biblioteca padrão do Python 3.10+.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import http.client
import io
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

API = "https://dadosabertos.camara.leg.br/api/v2"
ARQUIVOS = "https://dadosabertos.camara.leg.br/arquivos"
SITE = "https://www.camara.leg.br"
USER_AGENT = "MandatoMedido/0.1 (observabilidade parlamentar; dados abertos oficiais)"

# Tipos que podem virar norma: entram no número principal de produção.
# MPV quem apresenta é o Presidente e PLV é conversão de MPV: fora do mérito.
TIPOS_MERITO = {"PL", "PLP", "PEC", "PDL", "PDC", "PRC"}

ANOS_LEGISLATURA_57 = [2023, 2024, 2025, 2026]


def gravar_atomico(caminho, dados, compacto=False):
    """JSON via temporário + replace: timeout no meio não trunca o dado."""
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_suffix(caminho.suffix + ".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False,
                              separators=(",", ":") if compacto else None,
                              indent=None if compacto else 2),
                   encoding="utf-8")
    os.replace(tmp, caminho)


def validar_coleta_federal(deputados, metricas, anos):
    """Travas da coleta completa: fonte que muda de formato ou retorno
    truncado não pode virar dado público com cara de sucesso.
    Devolve lista de problemas (vazia = pode publicar)."""
    problemas = []
    if list(anos) != ANOS_LEGISLATURA_57:
        problemas.append(
            f"anos {list(anos)} != legislatura completa {ANOS_LEGISLATURA_57} "
            "(total do mandato sairia parcial)")
    if not 600 <= len(deputados) <= 700:
        problemas.append(f"{len(deputados)} deputados, fora do esperado (600-700)")
    if metricas:
        ceap_total = sum(m.get("ceap_total_periodo") or 0 for m in metricas.values())
        com_ceap = sum(1 for m in metricas.values()
                       if (m.get("ceap_total_periodo") or 0) > 0)
        if ceap_total <= 0 or com_ceap < len(metricas) / 2:
            problemas.append(
                f"CEAP suspeita: total R$ {ceap_total:,.0f}, "
                f"só {com_ceap}/{len(metricas)} deputados com CEAP positiva")
        erros_pagina = sum(
            1 for m in metricas.values()
            if (m.get("pagina_oficial") or {}).get("status") == "erro_coleta_pagina_oficial")
        if erros_pagina > 0.20 * len(metricas):
            problemas.append(
                f"página oficial falhou para {erros_pagina}/{len(metricas)} "
                "deputados (acima de 20%) — layout da Câmara pode ter mudado")
        com_salario = sum(
            1 for m in metricas.values()
            if ((m.get("pagina_oficial") or {}).get("salario_mensal_bruto")))
        if com_salario < 0.50 * len(metricas):
            problemas.append(
                f"salário localizado para só {com_salario}/{len(metricas)} "
                "deputados — parser da página oficial pode ter quebrado")
    return problemas


# --------------------------------------------------------------------------
# Coleta com snapshot
# --------------------------------------------------------------------------

class Coletor:
    """Baixa URLs oficiais e grava cada resposta bruta com manifesto."""

    def __init__(self, pasta_brutos: Path, pausa: float = 0.15):
        self.pasta = pasta_brutos
        self.pasta.mkdir(parents=True, exist_ok=True)
        self.pausa = pausa
        self.manifesto: list[dict] = []

    def baixar(self, url: str, nome: str, tentativas: int = 8) -> bytes:
        destino = self.pasta / nome
        if destino.exists():  # retomada: não baixa de novo o que já tem
            dados = destino.read_bytes()
            self._registrar(url, nome, dados, reutilizado=True)
            return dados
        erro = None
        for tentativa in range(tentativas):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=90) as resp:
                    dados = resp.read()
                destino.parent.mkdir(parents=True, exist_ok=True)
                destino.write_bytes(dados)
                self._registrar(url, nome, dados)
                time.sleep(self.pausa)
                return dados
            except urllib.error.HTTPError as exc:
                if exc.code != 429 and exc.code < 500:
                    raise RuntimeError(
                        f"fonte oficial respondeu {exc.code} para {url}") from exc
                erro = exc
                espera = min(60, 5 * 2 ** tentativa)
                print(f"  tentativa {tentativa + 1}/{tentativas} falhou "
                      f"({exc}); nova em {espera}s: {url}", flush=True)
                time.sleep(espera)
            except (urllib.error.URLError, TimeoutError, ConnectionError,
                    http.client.HTTPException) as exc:  # rede/servidor
                erro = exc
                espera = min(60, 5 * 2 ** tentativa)
                print(f"  tentativa {tentativa + 1}/{tentativas} falhou "
                      f"({exc}); nova em {espera}s: {url}", flush=True)
                time.sleep(espera)
        raise RuntimeError(f"falha ao baixar fonte oficial {url}: {erro}")

    def _registrar(self, url: str, nome: str, dados: bytes, reutilizado: bool = False):
        self.manifesto.append({
            "url_oficial": url,
            "arquivo": nome,
            "bytes": len(dados),
            "sha256": hashlib.sha256(dados).hexdigest(),
            "coletado_em": datetime.now(timezone.utc).isoformat(),
            "reutilizado_do_snapshot": reutilizado,
        })

    def baixar_json_paginado(self, url: str, nome_base: str) -> list[dict]:
        """Segue os links 'next' da API e devolve todos os itens de 'dados'."""
        itens: list[dict] = []
        pagina = 1
        proxima: str | None = url
        vistas = set()
        while proxima:
            if proxima in vistas or pagina > 200:
                raise RuntimeError(f"paginação suspeita em {nome_base}: {proxima}")
            vistas.add(proxima)
            bruto = self.baixar(proxima, f"{nome_base}-p{pagina}.json")
            payload = json.loads(bruto.decode("utf-8"))
            if "dados" not in payload:
                raise RuntimeError(f"API sem campo 'dados' em {proxima}")
            itens.extend(payload.get("dados") or [])
            proxima = next(
                (l["href"] for l in payload.get("links", []) if l.get("rel") == "next"),
                None,
            )
            pagina += 1
        return itens

    def gravar_manifesto(self):
        (self.pasta / "manifesto.json").write_text(
            json.dumps(self.manifesto, ensure_ascii=False, indent=2), encoding="utf-8"
        )


# --------------------------------------------------------------------------
# Normalização (defensiva: a fonte oficial muda de coluna sem avisar)
# --------------------------------------------------------------------------

def _chave(texto) -> str:
    # Linhas oficiais com colunas a mais geram chave None no DictReader.
    sem_acento = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", sem_acento.lower())


def campo(registro: dict, *nomes: str, padrao=None):
    """Busca um campo por vários nomes possíveis, ignorando acento/caixa."""
    indice = {_chave(k): v for k, v in registro.items()}
    for nome in nomes:
        valor = indice.get(_chave(nome))
        if valor not in (None, ""):
            return valor
    return padrao


def numero(valor) -> float:
    if valor in (None, ""):
        return 0.0
    if isinstance(valor, (int, float)):
        return float(valor)
    texto = str(valor).strip().replace("R$", "").strip()
    if "," in texto:  # formato brasileiro 1.234,56
        texto = texto.replace(".", "").replace(",", ".")
    try:
        return float(texto)
    except ValueError:
        return 0.0


def ler_csv_oficial(bruto: bytes) -> list[dict]:
    texto = bruto.decode("utf-8-sig", errors="replace")
    # Os CSVs oficiais trazem \r solto dentro de campos sem aspas (ementas),
    # o que quebra o leitor padrão. Normaliza quebras antes de ler; o
    # snapshot bruto guardado continua sendo o arquivo oficial intocado.
    texto = texto.replace("\r\n", "\n").replace("\r", " ")
    # Delimitador decidido só pelo cabeçalho: nas ementas há vírgulas de
    # sobra e a amostra inteira já fez o leitor escolher errado (2024).
    cabecalho = texto.split("\n", 1)[0]
    delimitador = ";" if cabecalho.count(";") >= cabecalho.count(",") else ","
    csv.field_size_limit(10_000_000)
    linhas = csv.DictReader(io.StringIO(texto, newline=""),
                            delimiter=delimitador)
    return [{k: v for k, v in linha.items() if k is not None}
            for linha in linhas]


# --------------------------------------------------------------------------
# Fontes oficiais
# --------------------------------------------------------------------------

def coletar_deputados(coletor: Coletor, legislatura: int) -> list[dict]:
    url = (f"{API}/deputados?idLegislatura={legislatura}&itens=100"
           f"&ordem=ASC&ordenarPor=nome")
    brutos = coletor.baixar_json_paginado(url, "deputados")
    # Em exercício de verdade: lista atual da API (sem idLegislatura),
    # não a heurística "tem e-mail". Se vier fora do esperado, cai nela.
    em_exercicio = set()
    try:
        atuais = coletor.baixar_json_paginado(
            f"{API}/deputados?itens=100&ordem=ASC&ordenarPor=nome",
            "deputados-em-exercicio")
        ids_atuais = {campo(d, "id") for d in atuais}
        if 500 <= len(ids_atuais) <= 530:
            em_exercicio = ids_atuais
        else:
            print(f"  AVISO: lista de em exercício com {len(ids_atuais)} ids, "
                  "fora do esperado; usando e-mail como aproximação")
    except Exception as exc:
        print(f"  AVISO: lista de em exercício falhou ({exc}); "
              "usando e-mail como aproximação")
    por_id = {}
    for d in brutos:
        # A API repete o mesmo deputado (titular/suplente em períodos
        # distintos). Um registro por id, preferindo o que tem e-mail.
        dep_id = campo(d, "id")
        if dep_id in por_id and por_id[dep_id].get("email"):
            continue
        por_id[dep_id] = {
            "id": campo(d, "id"),
            "nome": campo(d, "nome"),
            "partido": campo(d, "siglaPartido"),
            "uf": campo(d, "siglaUf"),
            "legislatura": campo(d, "idLegislatura", padrao=legislatura),
            "foto_oficial": campo(d, "urlFoto"),
            "email": campo(d, "email"),
            "em_exercicio": (dep_id in em_exercicio) if em_exercicio
                            else bool(campo(d, "email")),
            "fonte_oficial": f"{SITE}/deputados/{dep_id}",
        }
    return list(por_id.values())


def valor_gasto(item: dict) -> float:
    """
    Custo real de uma despesa da CEAP: valorDocumento - valorGlosa.

    Não somamos o valorLiquido da API: em 2026 ela publica esse campo com
    o sinal trocado em boa parte das despesas (nota de R$ 589 sem glosa
    sai como -589), o que gera totais negativos. O sinal correto vem do
    documento — que só é negativo de verdade em compensação/estorno, e
    esse caso continua negativo aqui. O valorLiquido bruto fica no
    snapshot para auditoria e é somado à parte como diagnóstico.
    """
    documento = campo(item, "valorDocumento")
    if documento is None:
        return abs(numero(campo(item, "valorLiquido")))
    return numero(documento) - numero(campo(item, "valorGlosa"))


def coletar_ceap_lote(coletor: Coletor, ano: int) -> dict:
    """
    CEAP de todos os deputados num download só: arquivo anual oficial
    camara.leg.br/cotas/Ano-{ano}.csv.zip (atualizado diariamente).
    Linhas sem ideCadastro são de lideranças/órgãos e ficam fora.
    Custo = vlrDocumento - vlrGlosa, como na API.
    """
    url = f"{SITE}/cotas/Ano-{ano}.csv.zip"
    bruto = coletor.baixar(url, f"ceap/Ano-{ano}.csv.zip")
    with zipfile.ZipFile(io.BytesIO(bruto)) as z:
        nome_csv = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        conteudo = z.read(nome_csv)
    por_dep: dict[str, dict] = {}
    for item in ler_csv_oficial(conteudo):
        dep = campo(item, "ideCadastro")
        if not dep:
            continue
        registro = por_dep.setdefault(str(dep), {
            "ano": ano, "total": 0.0, "soma_valor_liquido_api_diagnostico": 0.0,
            "documentos": 0, "por_categoria": Counter(), "por_mes": Counter(),
            "fonte_oficial": url,
        })
        valor = numero(campo(item, "vlrDocumento")) - numero(campo(item, "vlrGlosa"))
        registro["total"] += valor
        registro["soma_valor_liquido_api_diagnostico"] += numero(campo(item, "vlrLiquido"))
        registro["documentos"] += 1
        registro["por_categoria"][str(campo(item, "txtDescricao", padrao="sem categoria"))] += valor
        registro["por_mes"][str(campo(item, "numMes", padrao="?"))] += valor
    for registro in por_dep.values():
        registro["total"] = round(registro["total"], 2)
        registro["soma_valor_liquido_api_diagnostico"] = round(
            registro["soma_valor_liquido_api_diagnostico"], 2)
        registro["por_categoria"] = {k: round(v, 2) for k, v in
                                     registro["por_categoria"].most_common()}
        registro["por_mes"] = {k: round(registro["por_mes"][k], 2)
                               for k in sorted(registro["por_mes"])}
    return por_dep


def coletar_producao(coletor: Coletor, ano: int) -> dict:
    """
    Proposições e autores do ano, dos arquivos oficiais em lote.
    Devolve contagens por deputado: mérito (autoria/coautoria) e demais tipos.
    """
    bruto_prop = coletor.baixar(
        f"{ARQUIVOS}/proposicoes/csv/proposicoes-{ano}.csv", f"proposicoes-{ano}.csv")
    bruto_aut = coletor.baixar(
        f"{ARQUIVOS}/proposicoesAutores/csv/proposicoesAutores-{ano}.csv",
        f"proposicoesAutores-{ano}.csv")

    proposicoes = {}
    for p in ler_csv_oficial(bruto_prop):
        pid = str(campo(p, "id", padrao=""))
        if pid:
            proposicoes[pid] = {
                "tipo": str(campo(p, "siglaTipo", padrao="")).upper(),
                "situacao": campo(p, "ultimoStatus_descricaoSituacao",
                                  "statusProposicao_descricaoSituacao",
                                  "descricaoSituacao", "situacao", padrao=""),
            }

    por_deputado: dict[str, dict] = defaultdict(lambda: {
        "merito_autoria": 0, "merito_coautoria": 0,
        "merito_por_situacao": Counter(),
        "merito_por_situacao_autoria": Counter(),
        "outras_por_tipo": Counter(),
    })
    vistos = set()
    for a in ler_csv_oficial(bruto_aut):
        pid = str(campo(a, "idProposicao", "id_proposicao", padrao=""))
        dep = campo(a, "idDeputadoAutor", "id_deputado", "idAutor")
        prop = proposicoes.get(pid)
        if not dep or not prop:
            continue
        proponente = str(campo(a, "proponente", padrao="")).lower() in ("1", "true", "sim")
        chave = (pid, str(dep), proponente)
        if chave in vistos:  # linha repetida no arquivo oficial não infla
            continue
        vistos.add(chave)
        registro = por_deputado[str(dep)]
        if prop["tipo"] in TIPOS_MERITO:
            registro["merito_autoria" if proponente else "merito_coautoria"] += 1
            if prop["situacao"]:
                registro["merito_por_situacao"][str(prop["situacao"])] += 1
                if proponente:
                    registro["merito_por_situacao_autoria"][str(prop["situacao"])] += 1
        else:
            registro["outras_por_tipo"][prop["tipo"] or "?"] += 1

    return {
        dep: {**r,
              "merito_por_situacao": dict(r["merito_por_situacao"]),
              "merito_por_situacao_autoria": dict(r["merito_por_situacao_autoria"]),
              "outras_por_tipo": dict(r["outras_por_tipo"])}
        for dep, r in por_deputado.items()
    }


def _texto_limpo(html: str) -> str:
    texto = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html,
                   flags=re.IGNORECASE | re.DOTALL)
    texto = re.sub(r"<[^>]+>", " ", texto)
    texto = texto.replace("&nbsp;", " ").replace("&rarr;", " ")
    return re.sub(r"\s+", " ", texto)


def _reais(texto: str):
    return numero(texto) if texto else None


def analisar_pagina_deputado(html: str) -> dict:
    """
    Extrai da página oficial do deputado (estrutura revelada pela sonda em
    2026-12-23): presença em plenário, salário bruto, imóvel funcional,
    auxílio-moradia, pessoal e verba de gabinete (total e mensal).
    Campo não encontrado sai None — nunca estimado.
    """
    texto = _texto_limpo(html)

    def buscar(padrao, grupo=1):
        m = re.search(padrao, texto, re.IGNORECASE)
        return m.group(grupo) if m else None

    presencas = buscar(r"Presen[çc]a em Plen[áa]rio.*?Presen[çc]as na C[âa]mara\s+(\d+)\s+dias")
    just = buscar(r"Presen[çc]a em Plen[áa]rio.*?Aus[êe]ncias justificadas\s+(\d+)\s+dias")
    nao_just = buscar(r"Presen[çc]a em Plen[áa]rio.*?Aus[êe]ncias n[ãa]o justificadas\s+(\d+)\s+dias")

    # Comissões: mesma estrutura do plenário, unidade em reuniões.
    com_pres = buscar(r"Presen[çc]a em Comiss[õo]es.*?Presen[çc]as[^0-9]{0,30}(\d+)\s+(?:dias|reuni[õo]es)")
    com_just = buscar(r"Presen[çc]a em Comiss[õo]es.*?Aus[êe]ncias justificadas\s+(\d+)\s+(?:dias|reuni[õo]es)")
    com_nao = buscar(r"Presen[çc]a em Comiss[õo]es.*?Aus[êe]ncias n[ãa]o justificadas\s+(\d+)\s+(?:dias|reuni[õo]es)")

    salario = buscar(r"Sal[áa]rio mensal bruto\s*\??\s*R\$\s*([\d.]+,\d{2})")
    imovel_desde = buscar(r"Im[óo]vel funcional\s*\??\s*Faz uso desde\s+(\d{2}/\d{2}/\d{4})")
    imovel_texto = buscar(r"Im[óo]vel funcional\s*\??\s*([^A]{0,60}?)(?=Aux[íi]lio-moradia)")
    auxilio_texto = buscar(r"Aux[íi]lio-moradia\s*\??\s*(.{0,60}?)(?=Viagens em miss[ãa]o|Passaporte|Informa[çc][õo]es de recursos)")
    auxilio_valor = None
    if auxilio_texto:
        m = re.search(r"R\$\s*([\d.]+,\d{2})", auxilio_texto)
        auxilio_valor = _reais(m.group(1)) if m else None
    pessoal = re.search(r"Pessoal de gabinete\s*\??\s*(\d+)\s+pessoas neste ano, sendo\s+(\d+)\s+ativas",
                        texto, re.IGNORECASE)

    verba = {}
    m = re.search(r"Verba de gabinete Total \(R\$\) Percentual Gasto\s+([\d.]+,\d{2})\s+([\d.]+)%\s+"
                  r"N[ãa]o utilizado\s+([\d.]+,\d{2})\s+([\d.]+)%", texto, re.IGNORECASE)
    if m:
        verba = {
            "gasto_total_ano": _reais(m.group(1)),
            "percentual_gasto": numero(m.group(2)),
            "nao_utilizado": _reais(m.group(3)),
            "percentual_nao_utilizado": numero(m.group(4)),
        }
        mensal = {}
        trecho = texto[m.end():m.end() + 1200]
        for mes, valor, pct in re.findall(
                r"\b(JAN|FEV|MAR|ABR|MAI|JUN|JUL|AGO|SET|OUT|NOV|DEZ)\s+([\d.]+,\d{2})\s+([\d.]+)%",
                trecho):
            mensal[mes] = {"total": _reais(valor), "percentual": numero(pct)}
        verba["gasto_mensal"] = mensal

    return {
        "presenca_plenario": {
            "status": "ok" if None not in (presencas, just, nao_just)
                      else "nao_localizado_na_pagina_oficial",
            "presencas_dias": int(presencas) if presencas else None,
            "faltas_justificadas_dias": int(just) if just else None,
            "faltas_nao_justificadas_dias": int(nao_just) if nao_just else None,
        },
        "presenca_comissoes": {
            "status": "ok" if None not in (com_pres, com_just, com_nao)
                      else "nao_localizado_na_pagina_oficial",
            "presencas_reunioes": int(com_pres) if com_pres else None,
            "faltas_justificadas_reunioes": int(com_just) if com_just else None,
            "faltas_nao_justificadas_reunioes": int(com_nao) if com_nao else None,
        },
        "salario_mensal_bruto": _reais(salario),
        "imovel_funcional": {
            "faz_uso": bool(imovel_desde),
            "desde": imovel_desde,
            "texto_oficial": (imovel_texto or "").strip() or None,
        },
        "auxilio_moradia": {
            # estrito: "não informado"/"em análise" viram None, não True
            "recebe": True if auxilio_valor else (
                False if auxilio_texto and re.search(
                    r"n[ãa]o recebe", auxilio_texto, re.I)
                else True if auxilio_texto and re.search(
                    r"\brecebe\b", auxilio_texto, re.I) else None),
            "valor_mensal": auxilio_valor,
            "texto_oficial": (auxilio_texto or "").strip() or None,
        },
        "pessoal_gabinete": {
            "pessoas_no_ano": int(pessoal.group(1)) if pessoal else None,
            "ativas_atualmente": int(pessoal.group(2)) if pessoal else None,
        },
        "verba_gabinete": verba or None,
        # Contadores da página oficial são totais históricos do deputado
        # (informações desde 2003), não do ano/legislatura. Nomear assim
        # para ninguém publicar como produção do período.
        "propostas_autoria_total_pagina_oficial": (
            int(buscar(r"Propostas legislativas de sua autoria\s*(\d+)"))
            if buscar(r"Propostas legislativas de sua autoria\s*(\d+)") else None),
        "relatadas_total_pagina_oficial": (
            int(buscar(r"relatadas Sobre Relatadas\s*\??\s*(\d+)"))
            if buscar(r"relatadas Sobre Relatadas\s*\??\s*(\d+)") else None),
        "atualizado_em": buscar(r"Informa[çc][õo]es de recursos atualizadas em\s+([\d/]+\s+[\d:]+)"),
    }


def coletar_pagina_oficial(coletor: Coletor, deputado_id) -> dict:
    """
    Página oficial do deputado: presença, salário, moradia e gabinete.
    O HTML bruto fica no snapshot para auditoria e correção do parser.
    Subpáginas oficiais de detalhe (remuneração, verba, pessoal, presença
    por ano) ficam registradas para a coleta histórica.
    """
    url = f"{SITE}/deputados/{deputado_id}"
    html = coletor.baixar(url, f"pagina-deputado/{deputado_id}.html").decode("utf-8", "replace")
    dados = analisar_pagina_deputado(html)
    dados["fonte_oficial"] = url
    dados["subpaginas_oficiais"] = {
        "remuneracao": f"{url}/remuneracao",
        "verba_gabinete": f"{url}/verba-gabinete",
        "pessoal_gabinete": f"{url}/pessoal-gabinete",
        "presenca_plenario": f"{url}/presenca-plenario",
    }
    return dados


# --------------------------------------------------------------------------
# Agregação de referência (média, mediana, percentil)
# --------------------------------------------------------------------------

def referencia(valores: list[float]) -> dict:
    ordenados = sorted(valores)
    n = len(ordenados)
    if not n:
        return {"n": 0}
    mediana = ordenados[n // 2] if n % 2 else (ordenados[n // 2 - 1] + ordenados[n // 2]) / 2
    return {
        "n": n,
        "media": round(sum(ordenados) / n, 2),
        "mediana": round(mediana, 2),
        "minimo": ordenados[0],
        "maximo": ordenados[-1],
    }


def percentil(valor: float, valores: list[float]) -> float:
    if not valores:
        return 0.0
    abaixo = sum(1 for v in valores if v < valor)
    iguais = sum(1 for v in valores if v == valor)
    return round(100 * (abaixo + iguais / 2) / len(valores), 1)


# --------------------------------------------------------------------------
# Programa principal
# --------------------------------------------------------------------------

def dados_site(deputados, metricas, fundo=None, fundo26=None):
    """Versão enxuta para o site: só os campos exibidos, sem indentação.
    Os JSONs completos continuam sendo a fonte auditável."""
    saida = []
    for dep in deputados:
        m = metricas.get(str(dep["id"])) or {}
        pag = m.get("pagina_oficial") or {}
        pres = pag.get("presenca_plenario") or {}
        com = pag.get("presenca_comissoes") or {}
        prod, situacoes, outras = {}, {}, {}
        for ano, v in (m.get("producao_por_ano") or {}).items():
            if not v:
                continue
            prod[ano] = [v.get("merito_autoria", 0), v.get("merito_coautoria", 0)]
            for sit, n in (v.get("merito_por_situacao") or {}).items():
                situacoes[sit] = situacoes.get(sit, 0) + n
            for tipo, n in (v.get("outras_por_tipo") or {}).items():
                outras[tipo] = outras.get(tipo, 0) + n
        aux = pag.get("auxilio_moradia") or {}
        imovel = pag.get("imovel_funcional") or {}
        # imóvel e auxílio são alternativas: com imóvel, auxílio fora do custo
        aux_valor = None if imovel.get("faz_uso") else aux.get("valor_mensal")
        verba_gab = pag.get("verba_gabinete") or {}
        fundo_dep = (fundo or {}).get(str(dep["id"]), {})
        fundo26_dep = (fundo26 or {}).get(str(dep["id"]), {})
        ceap2026 = next((c["total"] for c in m.get("ceap_por_ano", [])
                         if c.get("ano") == 2026), 0)
        saida.append({
            "id": dep["id"], "nome": dep["nome"], "partido": dep["partido"],
            "uf": dep["uf"], "foto": dep.get("foto_oficial"),
            "em_exercicio": dep.get("em_exercicio", bool(dep.get("email"))),
            "fonte": dep.get("fonte_oficial"),
            "fontes": {
                "pagina": pag.get("fonte_oficial"),
                "ceap": f"{SITE}/cotas/Ano-2026.csv.zip",
                "producao": f"{ARQUIVOS}/proposicoes/csv/proposicoes-2026.csv",
                "tse_2022": fundo_dep.get("fonte_oficial"),
                "tse_2026": fundo26_dep.get("fonte_oficial"),
            },
            "ceap_total": m.get("ceap_total_periodo"), "ceap_2026": ceap2026,
            "producao": prod, "situacoes": situacoes,
            "outras_producao": outras or None,
            "presenca": [pres.get("presencas_dias"),
                         pres.get("faltas_justificadas_dias"),
                         pres.get("faltas_nao_justificadas_dias")],
            "comissoes": [com.get("presencas_reunioes"),
                          com.get("faltas_justificadas_reunioes"),
                          com.get("faltas_nao_justificadas_reunioes")],
            "salario": pag.get("salario_mensal_bruto"),
            "verba_gabinete": verba_gab.get("gasto_total_ano"),
            "verba_gabinete_meses": len(verba_gab.get("gasto_mensal") or {}) or None,
            "imovel_funcional": pag.get("imovel_funcional"),
            "auxilio_moradia": aux.get("recebe"),
            "auxilio_moradia_valor": aux_valor,
            "pagina_fonte": pag.get("fonte_oficial"),
            # casado sem receita localizada não vira zero publicado
            "fundo_eleitoral": None if fundo_dep.get("sem_receita_localizada")
                               else fundo_dep.get("fundo_eleitoral"),
            "fundo_partidario": fundo_dep.get("fundo_partidario"),
            "total_campanha": None if fundo_dep.get("sem_receita_localizada")
                              else fundo_dep.get("total_campanha"),
            "fundo_eleitoral_2026": None if fundo26_dep.get("sem_receita_localizada")
                                    else fundo26_dep.get("fundo_eleitoral"),
            "fundo_partidario_2026": fundo26_dep.get("fundo_partidario"),
            "total_campanha_2026": None if fundo26_dep.get("sem_receita_localizada")
                                   else fundo26_dep.get("total_campanha"),
        })
    return saida


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legislatura", type=int, default=57)
    parser.add_argument("--anos", type=int, nargs="+", default=[2026])
    parser.add_argument("--amostra", type=int, default=0,
                        help="limita a N deputados (teste rápido)")
    parser.add_argument("--saida", default="dados")
    parser.add_argument("--so-cadastro", action="store_true")
    parser.add_argument("--sem-presenca", action="store_true",
                        help="pula a página oficial do deputado (presença, salário, moradia, gabinete)")
    args = parser.parse_args(argv)

    saida = Path(args.saida)
    parcial = bool(args.amostra or args.so_cadastro or args.sem_presenca)
    if parcial and saida.name != "parcial":
        # amostra/teste nunca grava por cima dos dados reais do site
        saida = saida / "parcial"
        print(f"modo parcial: escrevendo em {saida} (produção intacta)")
    if not parcial and list(args.anos) != ANOS_LEGISLATURA_57:
        print(f"TRAVA: coleta completa exige --anos {' '.join(map(str, ANOS_LEGISLATURA_57))}; "
              f"recebido {args.anos}. Nada gravado.", file=sys.stderr)
        return 2
    carimbo = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    coletor = Coletor(saida / "brutos" / carimbo)

    deputados = coletar_deputados(coletor, args.legislatura)
    print(f"deputados coletados da API oficial: {len(deputados)}")
    if args.amostra:
        deputados = deputados[: args.amostra]

    metricas: dict[str, dict] = {}
    if not args.so_cadastro:
        producao_por_ano = {ano: coletar_producao(coletor, ano) for ano in args.anos}
        ceap_por_ano = {ano: coletar_ceap_lote(coletor, ano) for ano in args.anos}
        for dep in deputados:
            dep_id = str(dep["id"])
            ceap = [ceap_por_ano[ano].get(dep_id) or {
                        "ano": ano, "total": 0.0, "documentos": 0,
                        "por_categoria": {}, "por_mes": {},
                        "fonte_oficial": f"{SITE}/cotas/Ano-{ano}.csv.zip"}
                    for ano in args.anos]
            producao = [producao_por_ano[ano].get(dep_id) for ano in args.anos]
            pagina = None
            if not args.sem_presenca:
                try:
                    pagina = coletar_pagina_oficial(coletor, dep["id"])
                except Exception as exc:  # um deputado não derruba a coleta
                    pagina = {"status": "erro_coleta_pagina_oficial",
                              "erro": f"{type(exc).__name__}: {exc}",
                              "fonte_oficial": f"{SITE}/deputados/{dep['id']}"}
                    print(f"  AVISO {dep['nome']}: página oficial falhou ({exc})",
                          flush=True)
            metricas[dep_id] = {
                "nome": dep["nome"], "partido": dep["partido"], "uf": dep["uf"],
                "ceap_por_ano": ceap,
                "ceap_total_periodo": round(sum(c["total"] for c in ceap), 2),
                "producao_por_ano": dict(zip(map(str, args.anos), producao)),
                "pagina_oficial": pagina,
            }
            total_fmt = (f"{metricas[dep_id]['ceap_total_periodo']:,.2f}"
                         .replace(",", "X").replace(".", ",").replace("X", "."))
            verba = ((pagina or {}).get("verba_gabinete") or {}).get("gasto_total_ano")
            verba_fmt = ("não localizada" if verba is None else
                         "R$ " + f"{verba:,.2f}".replace(",", "X")
                         .replace(".", ",").replace("X", "."))
            print(f"  {dep['nome']}: CEAP R$ {total_fmt} | gabinete {verba_fmt}", flush=True)

        totais = [m["ceap_total_periodo"] for m in metricas.values()]
        for m in metricas.values():
            m["ceap_percentil"] = percentil(m["ceap_total_periodo"], totais)

    if not parcial:
        problemas = validar_coleta_federal(deputados, metricas, args.anos)
        if problemas:
            for problema in problemas:
                print(f"TRAVA: {problema}", file=sys.stderr)
            print("coleta rejeitada pelas travas; dado anterior mantido",
                  file=sys.stderr)
            return 1
    gravar_atomico(saida / "deputados.json", deputados)
    if metricas:
        em_exercicio = {str(d["id"]) for d in deputados if d.get("em_exercicio")}
        gravar_atomico(saida / "metricas.json", {
            "legislatura": args.legislatura,
            "anos": args.anos,
            "referencia_ceap": referencia(
                [m["ceap_total_periodo"] for dep_id, m in metricas.items()
                 if dep_id in em_exercicio]),
            "deputados": metricas,
        })

    if metricas:
        fundo = {}
        arquivo_fundo = Path(args.saida) / "fundo_eleitoral.json"
        if arquivo_fundo.exists():
            fundo = json.loads(arquivo_fundo.read_text(encoding="utf-8"))
        fundo26 = {}
        arquivo_fundo26 = Path(args.saida) / "fundo_eleitoral_2026.json"
        if arquivo_fundo26.exists():
            fundo26 = json.loads(arquivo_fundo26.read_text(encoding="utf-8"))
        gravar_atomico(saida / "site.json",
                       dados_site(deputados, metricas, fundo, fundo26),
                       compacto=True)
    coletor.gravar_manifesto()
    gravar_atomico(saida / "coleta.json", {
        "coletado_em": datetime.now(timezone.utc).isoformat(),
        "legislatura": args.legislatura,
        "anos": args.anos,
        "deputados": len(deputados),
        "arquivos_oficiais_baixados": len(coletor.manifesto),
        "snapshot_bruto": str(coletor.pasta),
        "regra": "somente fontes oficiais do governo brasileiro",
    })
    print(f"coleta concluída: {len(coletor.manifesto)} arquivos oficiais em {coletor.pasta}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
