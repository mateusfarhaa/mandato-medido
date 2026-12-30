#!/usr/bin/env python3
"""AP — CEAP ALAP. Portal bloqueia IP estrangeiro; roda no PC do Mateus
(IP BR) via tarefa agendada diaria. POST ano/mes/gabinete -> TOTAL do mes.

Blindado 29/12: retry com backoff, progresso a cada 100 jobs, checkpoint
em dados/cache_ap.json (historico vem do cache; mes atual e anterior sao
sempre buscados de novo e nunca gravados) e trava de erros — erro de
rede/parse nao vira zero silencioso: se passar de max(20, int(0.05 * executados))  # 5%
executados), levanta ValueError e o estadual.py mantem o dado anterior.
Lista de gabinetes de um mes falhando/vazia tambem levanta (era um mes
inteiro sumindo em silencio). Apagar o cache forca revarrer o historico."""
import html as html_mod, json, math, os, re, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path
from estadual import ANOS, _montar, _valor_br

BASE = "https://www.al.ap.leg.br/transparencia/"
CACHE = Path(__file__).parent / "dados" / "cache_ap.json"
_BLOQUEIO = re.compile(r"forbidden|access denied|acesso negado|cloudflare|"
                       r"captcha|too many requests|service unavailable|"
                       r"bloquead[oa]", re.I)


def _decodificar(bruto):
    """Portal mistura utf-8 com latin-1: sem isso nasce 'SerrãO'."""
    try:
        texto = bruto.decode("utf-8")
    except UnicodeDecodeError:
        return bruto.decode("latin-1")
    if "Ã" in texto:  # dupla codificação
        try:
            return texto.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return texto
    return texto


def _post(url, dados):
    erro = None
    for i in range(3):
        try:
            req = urllib.request.Request(
                url, data=urllib.parse.urlencode(dados).encode(),
                headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return _decodificar(r.read())
        except Exception as e:
            erro = e
            if i < 2:
                time.sleep(2 ** (i + 1))  # backoff: 2s, 4s
    raise erro


def _hoje():
    return date.today()


def _corte_cache():
    """Mes mais recente que pode vir do cache: dois meses atras. Mes atual
    e anterior sao sempre buscados de novo (e nunca gravados), para a
    coleta diaria pegar o valor que ainda esta fechando."""
    hoje = _hoje()
    ano, mes = hoje.year, hoje.month - 2
    if mes <= 0:
        ano, mes = ano - 1, mes + 12
    return ano, mes


def _cache_carregar():
    corte = _corte_cache()
    try:
        bruto = json.loads(CACHE.read_text(encoding="utf-8"))
        jobs = bruto.get("jobs", {}) if isinstance(bruto, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as e:
        print(f"aviso: cache {CACHE} ilegivel ({e}); recomecando do zero",
              flush=True)
        return {}
    limpo = {}
    for chave, valor in jobs.items():
        try:
            ano, mes = int(chave[:4]), int(chave[5:7])
        except Exception:
            continue
        # Mes recente/futuro nunca fica no cache: se ficasse, viraria
        # "historico" parcial quando o mes envelhecesse.
        if (ano, mes) <= corte and isinstance(valor, list) and len(valor) == 2 \
                and (valor[0] is None or isinstance(valor[0], str)) \
                and isinstance(valor[1], (int, float)):
            limpo[chave] = valor
    return limpo


def _cache_salvar(cache):
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"versao": 1, "jobs": cache},
                                  ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, CACHE)  # atomico: nao corrompe se cair no meio
    except Exception as e:
        print(f"aviso: nao gravou cache {CACHE} ({e})", flush=True)


def _rodar(uf, jobs, chave, um):
    """Executa jobs (ano, mes, ...) com cache, progresso e trava de erros.
    um(job) -> (nome, ano, valor, erro); erro None = resolvido (zero
    legitimo incluido), texto = falha de rede/parse (nao entra no cache).
    Levanta ValueError se erros passam do limite de 5%."""
    cache = _cache_carregar()
    corte = _corte_cache()
    somas, com_valor, do_cache = {}, 0, 0
    pendentes = []
    for job in jobs:
        guardado = cache.get(chave(job)) if (job[0], job[1]) <= corte else None
        if guardado is None:
            pendentes.append(job)
        else:
            do_cache += 1
            nome, valor = guardado
            if nome and valor > 0:
                com_valor += 1
                somas.setdefault(nome, {})
                somas[nome][str(job[0])] = somas[nome].get(str(job[0]), 0) + valor
    # limite sobre o total de jobs, nao sobre os pendentes: com cache
    # cheio o resto encolhe e a trava falha por 1 pagina (RS 30/12/2026)
    limite = max(20, math.ceil(0.05 * len(jobs)))
    print(f"{uf}: {len(jobs)} jobs ({do_cache} do cache, "
          f"{len(pendentes)} na rede; falha se erros > {limite})", flush=True)
    inicio, feitos, erros = time.monotonic(), do_cache, 0
    amostra_erros = []
    ex = ThreadPoolExecutor(max_workers=8)
    try:
        futuros = {ex.submit(um, job): job for job in pendentes}
        for fut in as_completed(futuros):
            job = futuros[fut]
            try:
                nome, ano, valor, erro = fut.result()
            except Exception as e:  # um() ja trata; cinto e suspensorio
                nome, ano, valor, erro = None, job[0], 0.0, \
                    f"{type(e).__name__}: {e}"
            feitos += 1
            if erro:
                erros += 1
                if len(amostra_erros) < 5:
                    amostra_erros.append(f"{job}: {erro}")
            else:
                if (job[0], job[1]) <= corte:
                    cache[chave(job)] = [nome, valor]
                if nome and valor > 0:
                    com_valor += 1
                    somas.setdefault(nome, {})
                    somas[nome][str(ano)] = somas[nome].get(str(ano), 0) + valor
            if feitos % 100 == 0:
                _cache_salvar(cache)  # checkpoint junto com o progresso
                print(f"{uf}: {feitos}/{len(jobs)} jobs "
                      f"({feitos - erros} ok, {erros} erros, "
                      f"{time.monotonic() - inicio:.0f}s)", flush=True)
            if erros > limite:
                break  # ja falhou; nao gastar horas no resto
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
        _cache_salvar(cache)
    for a in amostra_erros:
        print(f"{uf} erro amostra: {a}", flush=True)
    print(f"{uf}: {com_valor}/{len(jobs)} paginas com valor "
          f"({do_cache} do cache, {erros} erros, "
          f"{time.monotonic() - inicio:.0f}s)", flush=True)
    if erros > limite:
        raise ValueError(f"{uf}: {erros} erros em {len(pendentes)} jobs "
                         f"executados (limite {limite}) — mantem o dado "
                         f"anterior; cache guardou os resolvidos p/ retomar")
    return somas


def _gabinetes(ano, mes):
    html = _post(BASE + "gabinete_ceap_json.php",
                 {"ano_verbaB": str(ano), "mes_verbaB": f"{mes:02d}"})
    return [(i, re.sub(r"\s*-\s*[A-ZÀ-Ú]+$", "", n).title())
            for i, n in re.findall(r'value="(\d+)"[^>]*>([^<]+)', html)]


def _erro_parse(pagina, achou_total):
    """None = pagina reconhecivel (zero legitimo incluido); texto = erro.
    Sem TOTAL e sem aviso de "sem dados", a pagina nao e a esperada:
    erro, nao zero."""
    texto = html_mod.unescape(re.sub(r"<[^>]+>", " ", pagina or ""))
    texto = re.sub(r"\s+", " ", texto)
    if len(texto.strip()) < 20 or _BLOQUEIO.search(texto[:2000]):
        return "parse: pagina vazia ou bloqueio"
    if not achou_total and not re.search(
            r"nenhum|sem despesas|sem registros|sem dados|n[aã]o h[aá]",
            texto, re.I):
        return "parse: sem TOTAL"
    return None


def coletar_ap():
    hoje = _hoje()
    jobs = []
    for ano in ANOS:
        for mes in range(1, 13):
            if (ano, mes) > (hoje.year, hoje.month):
                continue  # mes futuro nao tem dado; nem consulta
            try:
                gabinetes = _gabinetes(ano, mes)
            except Exception as e:
                raise ValueError(f"AP: lista de gabinetes {ano}-{mes:02d} "
                                 f"falhou ({e}) — mantem o dado anterior")
            if not gabinetes:
                raise ValueError(f"AP: lista de gabinetes {ano}-{mes:02d} "
                                 f"vazia — mantem o dado anterior")
            jobs += [(ano, mes, gid, nome) for gid, nome in gabinetes]

    def um(par):
        ano, mes, gid, nome = par
        try:
            html = _post(BASE + "pagina.php?pg=ceap&acao=buscar",
                         {"ano_verbaB": str(ano), "mes_verbaB": f"{mes:02d}",
                          "idgabineteB": gid})
        except Exception as e:
            return nome, ano, 0.0, f"rede: {e}"
        m = re.search(r"TOTAL\s*</td>\s*<td[^>]*>\s*([\d.,]+)", html) or \
            re.search(r"TOTAL\s+([\d.]+,\d{2})", re.sub(r"<[^>]+>", " ", html))
        erro = _erro_parse(html, bool(m))
        return nome, ano, _valor_br(m.group(1)) if m and not erro else 0.0, erro

    somas = _rodar("AP", jobs, lambda j: f"{j[0]}-{j[1]:02d}-{j[2]}", um)
    return _montar("AP", "Assembleia Legislativa do Amapá",
                   "CEAP (cota parlamentar)",
                   "Transparência da ALAP (al.ap.leg.br) — CEAP por gabinete/mês",
                   somas, 20, 40,
                   "https://www.al.ap.leg.br/transparencia/pagina.php?pg=ceap")
