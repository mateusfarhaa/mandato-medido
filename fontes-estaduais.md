> **SUPERADO em 28/12/2026** — levantamento inicial; vale o `fontes-estaduais-2.md` e o código dos coletores. Mantido só como histórico.

# Fontes estaduais — levantamento 24/12/2026 (busca + curl, só fonte oficial)

## FÁCIL (API/CSV verificado)
- RJ: API JSON docigp.alerj.rj.gov.br/api/v1/congressmen + /budgets por deputado
- SC: CSV anual transparencia.alesc.sc.gov.br/gabinetes-parlamentares/csv/{ano}
- CE: CSV mensal transparencia.al.ce.gov.br/despesas/verba-desempenho-parlamentar/csv?mes=&ano=
- PE: API CSV parlamentares + JSON verbaindenizatoria.php?dep=&ano=&mes= (não documentado)
- DF: CKAN dados.cl.df.gov.br, CSV verbas indenizatórias por ano
- GO*: API JSON transparencia.al.go.leg.br (bloqueia daqui, testar no Actions)
- ES*: API www3.al.es.gov.br (bloqueia daqui, testar no Actions)

## MÉDIO (planilha/PDF/HTML raspável)
- BA: Excel al.ba.gov.br/transparencia/verbas-idenizatorias-excel?ano=
- RS: HTML transparencia.al.rs.gov.br (timeout daqui, testar no Actions)
- MS, PB (verba PDF), MA (portal transparência HTML), RO, TO, RR (ODT), AL

## DIFÍCIL (não publica verba por deputado utilizável)
- PR (captcha), PA (dashboard), RN (token), PI (agregado), MT (lote "DEPUTADOS"), AC (só lista), SE, AM, AP
- Declarar no site: "a assembleia não publica a verba por deputado"

## Fila proposta
1. SC, CE, RJ, PE, DF (fáceis verificados)
2. Sonda no Actions: GO, ES, RS (+SE/AM/AP se respondem)
3. BA, RO, TO, RR, MS, PB, MA, AL (raspagem)
4. Restante declarado sem dado

## Atualização 24/12 noite
Ligados: MG SP SC CE DF RJ BA RO MS (9). RR pendente teste AJAX.
Bloqueados por IP até no Actions: GO ES RS SE AM AP.
Sem verba utilizável: AC AL MA MT PA PB PE PI PR RN TO (PDF escaneado).
Site declara os 18 sem dado com motivo em ESTADOS_SEM_DADO (app.js).
