import io
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ingest


class TestNormalizacao(unittest.TestCase):
    def test_numero_brasileiro(self):
        self.assertEqual(ingest.numero("1.234,56"), 1234.56)
        self.assertEqual(ingest.numero("R$ 4.253,00"), 4253.0)
        self.assertEqual(ingest.numero(10), 10.0)
        self.assertEqual(ingest.numero(""), 0.0)

    def test_campo_ignora_acento_e_caixa(self):
        registro = {"SiglaUF": "SP", "nome": "Fulana"}
        self.assertEqual(ingest.campo(registro, "siglaUf"), "SP")

    def test_csv_oficial_ponto_e_virgula(self):
        bruto = "id;siglaTipo\n1;PL\n2;REQ\n".encode("utf-8-sig")
        linhas = ingest.ler_csv_oficial(bruto)
        self.assertEqual([l["siglaTipo"] for l in linhas], ["PL", "REQ"])

    def test_csv_com_cr_solto_em_campo_sem_aspas(self):
        # CSV oficial de proposições traz \r dentro da ementa sem aspas.
        bruto = "id;ementa\r\n1;linha um\rlinha dois\r\n2;outra\r\n".encode()
        linhas = ingest.ler_csv_oficial(bruto)
        self.assertEqual([l["id"] for l in linhas], ["1", "2"])

    def test_csv_com_colunas_a_mais_nao_quebra_campo(self):
        bruto = "id;ementa\n1;texto;sobra;mais sobra\n".encode()
        linhas = ingest.ler_csv_oficial(bruto)
        self.assertEqual(ingest.campo(linhas[0], "id"), "1")

    def test_delimitador_pelo_cabecalho_nao_pelas_ementas(self):
        # proposicoes-2024: ementas com muitas vírgulas faziam o leitor
        # escolher vírgula e a produção do ano vinha vazia.
        bruto = ('"id";"siglaTipo";"ementa"\n'
                  '"1";"PL";"dispõe sobre a, b, c, d, e, f, g"\n').encode()
        linhas = ingest.ler_csv_oficial(bruto)
        self.assertEqual(ingest.campo(linhas[0], "id"), "1")
        self.assertEqual(ingest.campo(linhas[0], "siglaTipo"), "PL")

    def test_referencia_e_percentil(self):
        ref = ingest.referencia([10, 20, 30, 40])
        self.assertEqual(ref["media"], 25.0)
        self.assertEqual(ref["mediana"], 25.0)
        self.assertEqual(ingest.percentil(40, [10, 20, 30, 40]), 87.5)

    def test_valor_gasto_ignora_sinal_trocado_do_liquido(self):
        # API publica valorLiquido com sinal trocado; custo é documento-glosa.
        item = {"valorDocumento": 589.0, "valorGlosa": 0.0, "valorLiquido": -589.0}
        self.assertEqual(ingest.valor_gasto(item), 589.0)
        com_glosa = {"valorDocumento": 1000.0, "valorGlosa": 250.0,
                     "valorLiquido": -750.0}
        self.assertEqual(ingest.valor_gasto(com_glosa), 750.0)
        # Compensação/estorno de verdade continua negativa.
        estorno = {"valorDocumento": -300.0, "valorGlosa": 0.0,
                   "valorLiquido": 300.0}
        self.assertEqual(ingest.valor_gasto(estorno), -300.0)

    def test_pagina_oficial_deputado(self):
        # Trecho real da página oficial, capturado pela sonda em 2026-12-23.
        html = """<html><body>
        relatadas Sobre Relatadas ? 0 Votações nominais
        Presença em Plenário Sobre Presença em Plenário ? Presenças na Câmara
        95 dias Ausências justificadas 0 dias Ausências não justificadas 3 dias
        Presença em Comissões Sobre Presença em Comissões ? Presenças em Comissões
        85 reuniões Ausências justificadas 5 reuniões Ausências não justificadas 38 reuniões
        Pessoal de gabinete ? 26 pessoas neste ano, sendo 17 ativas atualmente
        Salário mensal bruto ? R$ 46.366,19
        Imóvel funcional ? Faz uso desde 20/08/2025
        Auxílio-moradia ? Não recebe o auxílio
        Viagens em missão oficial ? 0
        Informações de recursos atualizadas em 22/12/2026 06:00
        Verba de gabinete Total (R$) Percentual Gasto 1.050.138,62 94.76%
        Não utilizado 58.053,91 5.24% Gasto mensal Mês Total (R$) Percentual
        JAN 126.115,31 94.7% FEV 133.130,51 91.19%
        </body></html>"""
        d = ingest.analisar_pagina_deputado(html)
        self.assertEqual(d["presenca_plenario"]["presencas_dias"], 95)
        self.assertEqual(d["presenca_plenario"]["faltas_nao_justificadas_dias"], 3)
        self.assertEqual(d["presenca_comissoes"]["presencas_reunioes"], 85)
        self.assertEqual(d["presenca_comissoes"]["faltas_nao_justificadas_reunioes"], 38)
        self.assertEqual(d["salario_mensal_bruto"], 46366.19)
        self.assertTrue(d["imovel_funcional"]["faz_uso"])
        self.assertEqual(d["imovel_funcional"]["desde"], "20/08/2025")
        self.assertFalse(d["auxilio_moradia"]["recebe"])
        self.assertEqual(d["pessoal_gabinete"]["ativas_atualmente"], 17)
        self.assertEqual(d["verba_gabinete"]["gasto_total_ano"], 1050138.62)
        self.assertEqual(d["verba_gabinete"]["gasto_mensal"]["JAN"]["total"],
                         126115.31)

    def test_ceap_lote_arquivo_anual(self):
        csv_texto = (
            "ideCadastro;txtDescricao;numMes;vlrDocumento;vlrGlosa;vlrLiquido\n"
            "123;PASSAGENS;1;1000,00;250,00;750,00\n"
            "123;COMBUSTIVEL;2;500,00;0,00;500,00\n"
            ";LIDERANCA;1;999,00;0,00;999,00\n"
        )
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            z.writestr("Ano-2026.csv", csv_texto)

        class ColetorFalso:
            def baixar(self, url, nome):
                assert url.endswith("/cotas/Ano-2026.csv.zip")
                return buffer.getvalue()

        resultado = ingest.coletar_ceap_lote(ColetorFalso(), 2026)
        self.assertEqual(resultado["123"]["total"], 1250.0)
        self.assertEqual(resultado["123"]["documentos"], 2)
        self.assertNotIn("", resultado)

    def test_tipos_merito(self):
        self.assertIn("PL", ingest.TIPOS_MERITO)
        self.assertNotIn("REQ", ingest.TIPOS_MERITO)
        self.assertNotIn("IND", ingest.TIPOS_MERITO)


if __name__ == "__main__":
    unittest.main()


class TestTravasFederais(unittest.TestCase):
    def _metricas(self, n=649, ceap=1000.0, erros=0, com_salario=None):
        metricas = {}
        for i in range(n):
            pagina = {"salario_mensal_bruto": 40000}
            if i < erros:
                pagina = {"status": "erro_coleta_pagina_oficial"}
            elif com_salario is not None and i >= com_salario:
                pagina = {}
            metricas[str(i)] = {"ceap_total_periodo": ceap,
                                "pagina_oficial": pagina}
        return metricas

    def test_coleta_completa_valida_passa(self):
        deps = [{"id": i} for i in range(649)]
        self.assertEqual(ingest.validar_coleta_federal(
            deps, self._metricas(), [2023, 2024, 2025, 2026]), [])

    def test_ano_parcial_e_rejeitado(self):
        deps = [{"id": i} for i in range(649)]
        problemas = ingest.validar_coleta_federal(
            deps, self._metricas(), [2026])
        self.assertTrue(any("anos" in p for p in problemas))

    def test_retorno_truncado_e_ceap_zerada_rejeitam(self):
        problemas = ingest.validar_coleta_federal(
            [{"id": 1}], self._metricas(n=1, ceap=0), [2023, 2024, 2025, 2026])
        self.assertGreaterEqual(len(problemas), 2)

    def test_pagina_oficial_quebrada_rejeita(self):
        deps = [{"id": i} for i in range(649)]
        problemas = ingest.validar_coleta_federal(
            deps, self._metricas(erros=300), [2023, 2024, 2025, 2026])
        self.assertTrue(any("página oficial" in p for p in problemas))


class TestProducaoEDadosSite(unittest.TestCase):
    def test_producao_dedupe_e_sem_mpv(self):
        class ColetorFalso:
            def baixar(self, url, nome):
                if "proposicoesAutores" in url:
                    return (b"idProposicao;idDeputadoAutor;proponente\n"
                            b"1;10;1\n1;10;1\n2;10;0\n3;10;1\n")
                return (b"id;siglaTipo;ultimoStatus_descricaoSituacao\n"
                        b"1;PL;Tramitando\n2;PL;Arquivada\n3;MPV;Tramitando\n")
        resultado = ingest.coletar_producao(ColetorFalso(), 2026)
        dep = resultado["10"]
        self.assertEqual(dep["merito_autoria"], 1)      # duplicada fora, MPV fora
        self.assertEqual(dep["merito_coautoria"], 1)
        self.assertEqual(dep["outras_por_tipo"], {"MPV": 1})
        self.assertEqual(dep["merito_por_situacao_autoria"], {"Tramitando": 1})

    def test_auxilio_estrito_e_sem_dupla_contagem(self):
        html = ("<p>Imóvel funcional ? Faz uso desde 01/01/2025 "
                "Auxílio-moradia ? Recebe R$ 4.253,00 Viagens em missão</p>")
        dados = ingest.analisar_pagina_deputado(html)
        self.assertTrue(dados["auxilio_moradia"]["recebe"])
        html2 = "<p>Auxílio-moradia ? Não informado Viagens em missão</p>"
        self.assertIsNone(
            ingest.analisar_pagina_deputado(html2)["auxilio_moradia"]["recebe"])
        # dados_site: com imóvel, valor do auxílio fora do custo
        dep = {"id": 1, "nome": "X", "partido": "PT", "uf": "SP",
               "em_exercicio": True}
        metricas = {"1": {"ceap_total_periodo": 0, "ceap_por_ano": [],
                          "producao_por_ano": {},
                          "pagina_oficial": {**dados, "fonte_oficial": "u"}}}
        site = ingest.dados_site([dep], metricas)[0]
        self.assertIsNone(site["auxilio_moradia_valor"])
        metricas["1"]["pagina_oficial"]["imovel_funcional"] = {"faz_uso": False}
        site = ingest.dados_site([dep], metricas)[0]
        self.assertEqual(site["auxilio_moradia_valor"], 4253.0)

    def test_fundo_sem_receita_nao_vira_zero(self):
        dep = {"id": 1, "nome": "X", "partido": "PT", "uf": "SP"}
        fundo = {"1": {"fundo_eleitoral": 0, "total_campanha": 0,
                       "sem_receita_localizada": True}}
        site = ingest.dados_site([dep], {"1": {}}, fundo=fundo)[0]
        self.assertIsNone(site["fundo_eleitoral"])
        self.assertIsNone(site["total_campanha"])
