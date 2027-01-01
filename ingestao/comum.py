#!/usr/bin/env python3
"""Helpers compartilhados pelos coletores do Mandato Medido.

Antes cada coletor reimplementava HTTP, valor brasileiro, slug e travas
com variações — e divergia. Aqui fica a versão única: normalização de
nome (identidade), fusão de duplicados, travas de cobertura/regressão,
escrita atômica e detecção de duplicidade aproximada.
"""
import json
import os
import re
import time
import unicodedata
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

UA = {"User-Agent": "MandatoMedido/1.0 (observabilidade publica)"}
UA_NAV = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
ANOS = [2023, 2024, 2025, 2026]


def baixar(url, tentativas=4, headers=None, timeout=60):
    """GET com retry só em erro transitório (rede/5xx); 4xx falha rápido."""
    erro = None
    for i in range(tentativas):
        try:
            req = urllib.request.Request(url, headers={**UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            erro = e
            if e.code < 500:
                raise
        except Exception as e:  # rede, timeout, reset
            erro = e
        if i < tentativas - 1:
            time.sleep(min(30, 2 ** (i + 1)))  # 2,4,8... janela ruim passa
    raise erro


def agora():
    return datetime.now(timezone.utc).isoformat()


def gravar_atomico(caminho, dados, compacto=True):
    """JSON via temporário + replace: timeout no meio não trunca o dado."""
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_suffix(caminho.suffix + ".tmp")
    tmp.write_text(json.dumps(
        dados, ensure_ascii=False,
        separators=(",", ":") if compacto else None,
        indent=None if compacto else 2), encoding="utf-8")
    os.replace(tmp, caminho)


def valor_br(texto):
    """'1.234,56' / 'R$ 1.234,56' / 1234.56 -> float; lixo -> 0.0."""
    if isinstance(texto, (int, float)):
        return float(texto)
    t = re.sub(r"[^\d,.\-]", "", str(texto or ""))
    if not t or t in {"-", ".", ","}:
        return 0.0
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return 0.0


def _sem_acento(texto):
    return unicodedata.normalize("NFKD", texto or "").encode(
        "ascii", "ignore").decode()


def slug(nome):
    s = _sem_acento(nome)
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def normalizar_nome(nome):
    """Chave de identidade: caixa/acento/pontuação/prefixo não fragmentam.

    'DEP. SERGIO AGUIAR.' e 'Sergio Aguiar' -> 'sergio aguiar';
    'Dep. Adolfo Brito 55' -> 'adolfo brito' (sufixo numérico da fonte).
    """
    s = _sem_acento(nome).lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"^(dep|deputado|deputada|ver|vereador|vereadora)\s+", "", s)
    s = re.sub(r"\s+\d+$", "", s)
    return s


def _nome_exibicao(nomes):
    """Nome mais completo, sem sufixo numérico nem prefixo DEP."""
    def nota(n):
        limpo = re.sub(r"\s+\d+$", "", n.strip())
        # prefere grafia mista a CAIXA ALTA da fonte
        return (len(normalizar_nome(n)), not limpo.isupper(), len(limpo))
    melhor = max(nomes, key=nota)
    melhor = re.sub(r"\s+\d+$", "", melhor.strip())
    melhor = re.sub(r"^(DEP\.?|DEPUTAD[OA])\s+", "", melhor, flags=re.I)
    return melhor.strip(" .")


def fundir_somas(somas):
    """{nome: {ano: valor}} fundindo grafias da mesma pessoa."""
    grupos = {}
    for nome, anos in somas.items():
        chave = normalizar_nome(nome)
        if not chave:
            continue
        grupo = grupos.setdefault(chave, {"nomes": [], "anos": {}})
        grupo["nomes"].append(nome)
        for ano, valor in (anos or {}).items():
            grupo["anos"][str(ano)] = grupo["anos"].get(str(ano), 0) + (valor or 0)
    # Nome contido no outro + anos que não se sobrepõem = mesma pessoa
    # com grafia curta num ano e completa no outro (DF: Fábio Félix).
    # Com anos sobrepostos não funde: pode ser duplicidade da fonte (PB).
    chaves = list(grupos)
    for a in chaves:
        if a not in grupos:
            continue
        for b in list(grupos):
            if a == b or b not in grupos:
                continue
            ta, tb = set(a.split()), set(b.split())
            if (ta < tb or tb < ta) and not (
                    set(grupos[a]["anos"]) & set(grupos[b]["anos"])):
                maior, menor = (a, b) if len(ta) > len(tb) else (b, a)
                grupos[maior]["nomes"] += grupos[menor]["nomes"]
                grupos[maior]["anos"].update(grupos[menor]["anos"])
                del grupos[menor]
                if a == menor:
                    break
    return {_nome_exibicao(g["nomes"]): g["anos"] for g in grupos.values()}


def fundir_deputados(deputados):
    """Funde registros da mesma pessoa numa lista de deputados."""
    grupos = {}
    for d in deputados:
        chave = normalizar_nome(d.get("nome"))
        if not chave:
            continue
        if chave not in grupos:
            grupos[chave] = {**d, "verba_ano": dict(d.get("verba_ano") or {}),
                             "_nomes": [d.get("nome") or ""]}
            continue
        grupo = grupos[chave]
        grupo["_nomes"].append(d.get("nome") or "")
        for ano, valor in (d.get("verba_ano") or {}).items():
            grupo["verba_ano"][str(ano)] = round(
                grupo["verba_ano"].get(str(ano), 0) + (valor or 0), 2)
        if not grupo.get("partido") and d.get("partido"):
            grupo["partido"] = d["partido"]
    # idem: nome contido + anos disjuntos funde no nome mais completo
    chaves = list(grupos)
    for a in chaves:
        if a not in grupos:
            continue
        for b in list(grupos):
            if a == b or b not in grupos:
                continue
            ta, tb = set(a.split()), set(b.split())
            if (ta < tb or tb < ta) and not (
                    set(grupos[a]["verba_ano"]) & set(grupos[b]["verba_ano"])):
                maior, menor = (a, b) if len(ta) > len(tb) else (b, a)
                grupos[maior]["_nomes"] += grupos[menor]["_nomes"]
                grupos[maior]["verba_ano"].update(grupos[menor]["verba_ano"])
                if not grupos[maior].get("partido"):
                    grupos[maior]["partido"] = grupos[menor].get("partido")
                del grupos[menor]
                if a == menor:
                    break
    saida = []
    for grupo in grupos.values():
        grupo["nome"] = _nome_exibicao(grupo.pop("_nomes"))
        grupo["verba_ano"] = {a: round(v, 2) for a, v in
                               sorted(grupo["verba_ano"].items())}
        grupo["verba_total"] = round(sum(grupo["verba_ano"].values()), 2)
        # id oficial numérico fica; id derivado do nome é regenerado
        if not str(grupo.get("id", "")).isdigit():
            grupo["id"] = slug(grupo["nome"])
        if grupo["verba_total"] > 0:
            saida.append(grupo)
    return sorted(saida, key=lambda d: d["nome"])


def duplicados_aproximados(deputados):
    """Pares suspeitos (um nome contido no outro) para aviso, sem fundir:
    pode ser a mesma pessoa partida ou parente/homônimo."""
    chaves = [(normalizar_nome(d.get("nome")), d.get("nome")) for d in deputados]
    avisos = []
    for i, (a, nome_a) in enumerate(chaves):
        tokens_a = set(a.split())
        if len(tokens_a) < 2:
            continue
        for b, nome_b in chaves[i + 1:]:
            tokens_b = set(b.split())
            if tokens_a < tokens_b or tokens_b < tokens_a:
                avisos.append(f"possível duplicado: {nome_a!r} x {nome_b!r}")
    return avisos


def conferir_cobertura(uf, ok, total, limite=0.95):
    """Falha de mês não pode virar subcontagem publicada como total."""
    if total and ok / total < limite:
        raise ValueError(
            f"{uf}: cobertura {ok}/{total} ({ok/total:.0%}) abaixo de "
            f"{limite:.0%} — coleta rejeitada, mantém o dado anterior")


def total_uf(entrada):
    return sum(d.get("verba_total") or 0
               for d in (entrada or {}).get("deputados") or [])


# Baseline trocada por correção de régua (não é queda de gasto):
# RJ 31/12/2026 — anterior somava sum_credit (saldo acumulado),
# novo soma as categorias do Ato 641/2019. RJ removido em 01/01/2027,
# após a primeira coleta aceita (~R$ 73,9 mi); a trava volta a valer
# contra a baseline nova.
REBASELINE = set()


def trava_regressao(uf, novo, antigo, limite=0.90):
    """Total novo muito menor que o anterior é fonte quebrada/soma parcial."""
    total_novo, total_antigo = total_uf(novo), total_uf(antigo)
    if uf in REBASELINE:
        print(f"{uf}: rebaseline aceita R$ {total_novo:,.0f} "
              f"(anterior R$ {total_antigo:,.0f} era régua errada)")
        return total_novo
    if total_antigo > 0 and total_novo < limite * total_antigo:
        raise ValueError(
            f"{uf}: total novo R$ {total_novo:,.0f} abaixo de {limite:.0%} "
            f"do anterior R$ {total_antigo:,.0f} — coleta rejeitada")
    return total_novo


def cobertura_anos(entrada):
    cobertura = {}
    for d in entrada.get("deputados") or []:
        for ano in (d.get("verba_ano") or {}):
            cobertura[ano] = cobertura.get(ano, 0) + 1
    return dict(sorted(cobertura.items()))


def montar(uf, casa, rotulo, fonte, somas, minimo, maximo, link):
    """Monta a entrada da UF a partir de {nome: {ano: valor}}, fundindo
    grafias da mesma pessoa e validando contagem depois de filtrar zeros."""
    somas = fundir_somas(somas)
    if not (minimo <= len(somas) <= maximo):
        raise ValueError(f"{uf}: {len(somas)} deputados, fora do esperado")
    deputados = []
    for nome, anos in sorted(somas.items()):
        total = round(sum(anos.values()), 2)
        if total <= 0:
            continue
        deputados.append({"id": slug(nome), "nome": nome, "partido": None,
                          "verba_ano": {a: round(v, 2)
                                        for a, v in sorted(anos.items())},
                          "verba_total": total, "fonte": link})
    if len(deputados) < minimo:
        raise ValueError(
            f"{uf}: só {len(deputados)} deputados com verba positiva, "
            f"abaixo do mínimo {minimo}")
    return {"uf": uf, "casa": casa, "rotulo_verba": rotulo,
            "fonte": fonte, "deputados": deputados}
