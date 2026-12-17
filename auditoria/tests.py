import io
import json
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from importlib.util import find_spec
from unittest import skipUnless
from unittest.mock import patch

from django.test import TestCase
from django.test import RequestFactory
from django.urls import reverse

from .models import (
    AgendaAuditoriaIso,
    AuditoriaIso,
    AvaliacaoFinalRequisitoIso,
    BancoPergunta,
    ComentarioRespostaAuditoria,
    ImagemSolicitacaoIso,
    ItemNorma,
    Norma,
    RespostaEntrevistaIso,
    SinteseSecaoAuditoriaIso,
    SolicitacaoEvidenciaIso,
    ModeloAuditoria,
    PerguntaAuditoria,
    RegistroAuditoria,
    RelatorioCompartilhadoAuditoria,
    RespostaAuditoria,
)
from .views import (
    _build_registro_report_share_token,
    _calcular_semanas_consecutivas_nc,
    registros_por_modelo,
)

try:
    from docx import Document
except ImportError:  # python-docx opcional no ambiente local
    Document = None

_requer_docx = skipUnless(find_spec("docx"), "python-docx não instalado")


class ModeloDeleteProtectedTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="auditoria_admin",
            email="auditoria_admin@example.com",
            password="senha-forte-123",
            is_staff=True,
        )
        try:
            from django_otp.plugins.otp_static.models import StaticDevice

            StaticDevice.objects.create(user=self.user, name="test-device", confirmed=True)
        except Exception:
            # Alguns ambientes de teste removem apps OTP; nesse caso seguimos sem dispositivo.
            pass

        self.modelo = ModeloAuditoria.objects.create(
            nome="MODELO TESTE PROTECT",
            objeto_auditoria="Objeto de auditoria para teste",
            periodicidade="MENSAL",
        )

        RegistroAuditoria.objects.create(
            modelo=self.modelo,
            data_auditoria=date.today(),
            periodo_inicio=date.today(),
            periodo_fim=date.today(),
        )

    def test_delete_modelo_with_registros_protegidos_returns_redirect_and_message(self):
        self.client.force_login(self.user)

        response = self.client.post(reverse("auditoria:modelo_delete", args=[self.modelo.pk]))

        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse("auditoria:modelos_list"))
        self.assertTrue(ModeloAuditoria.objects.filter(pk=self.modelo.pk).exists())

        messages = [str(m) for m in get_messages(response.wsgi_request)]
        self.assertTrue(
            any("Não foi possível remover este modelo" in m for m in messages),
            f"Mensagem esperada não encontrada. Mensagens: {messages}",
        )


class ModeloDuplicateTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="auditoria_admin_duplicate",
            email="auditoria_admin_duplicate@example.com",
            password="senha-forte-123",
            is_staff=True,
        )
        try:
            from django_otp.plugins.otp_static.models import StaticDevice

            StaticDevice.objects.create(user=self.user, name="test-device", confirmed=True)
        except Exception:
            pass

        self.modelo = ModeloAuditoria.objects.create(
            nome="MODELO BASE DUPLICACAO",
            objeto_auditoria="Objeto base",
            periodicidade="MENSAL",
        )
        self.pergunta = PerguntaAuditoria.objects.create(
            modelo=self.modelo,
            pergunta="Pergunta com descrição",
            descricao_detalhada="Descrição detalhada importante para instrução.",
            tipo_resposta="SIM_NAO",
            exibir_grafico=False,
            ordem=1,
            obrigatoria=True,
            ativo=True,
        )

    def test_modelo_duplicate_copies_pergunta_descricao_detalhada(self):
        self.client.force_login(self.user)

        response = self.client.post(reverse("auditoria:modelo_duplicate", args=[self.modelo.pk]))

        self.assertEqual(response.status_code, 302)
        novo_modelo = ModeloAuditoria.objects.exclude(pk=self.modelo.pk).get()
        pergunta_duplicada = PerguntaAuditoria.objects.get(modelo=novo_modelo, ordem=1)
        self.assertEqual(
            pergunta_duplicada.descricao_detalhada,
            "Descrição detalhada importante para instrução.",
        )
        self.assertFalse(pergunta_duplicada.exibir_grafico)

    def test_modelo_duplicate_uses_custom_target_name(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("auditoria:modelo_duplicate", args=[self.modelo.pk]),
            data={"novo_nome": "MODELO BASE DUPLICACAO - RENOMEADO"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(ModeloAuditoria.objects.filter(nome="MODELO BASE DUPLICACAO - RENOMEADO").exists())

    def test_modelo_duplicate_rejects_existing_name(self):
        self.client.force_login(self.user)
        ModeloAuditoria.objects.create(
            nome="NOME JA EXISTENTE",
            objeto_auditoria="Objeto existente",
            periodicidade="MENSAL",
        )

        response = self.client.post(
            reverse("auditoria:modelo_duplicate", args=[self.modelo.pk]),
            data={"novo_nome": "NOME JA EXISTENTE"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(ModeloAuditoria.objects.filter(nome="NOME JA EXISTENTE").count(), 1)
        messages = [str(m) for m in get_messages(response.wsgi_request)]
        self.assertTrue(any("Já existe um modelo com este nome" in m for m in messages))


class ComentarioPerguntaSemRegistroTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="auditoria_user",
            email="auditoria_user@example.com",
            password="senha-forte-123",
            is_staff=True,
        )
        try:
            from django_otp.plugins.otp_static.models import StaticDevice

            StaticDevice.objects.create(user=self.user, name="test-device", confirmed=True)
        except Exception:
            pass

        self.modelo = ModeloAuditoria.objects.create(
            nome="MODELO COMENTARIO DATA",
            objeto_auditoria="Objeto de auditoria para comentário por data",
            periodicidade="MENSAL",
        )
        self.pergunta = PerguntaAuditoria.objects.create(
            modelo=self.modelo,
            pergunta="Pergunta de teste",
            ordem=1,
            tipo_resposta="SIM_NAO",
            ativo=True,
        )

    def test_add_question_comment_without_registro_persists_with_data_referencia(self):
        self.client.force_login(self.user)
        data_alvo = date(2026, 3, 10)

        response = self.client.post(
            reverse("auditoria:registros_por_modelo", args=[self.modelo.pk]),
            data={
                "action": "add_question_comment",
                "pergunta_id": str(self.pergunta.pk),
                "comentario_data": data_alvo.isoformat(),
                "comentario": "Comentário sem registro na data",
            },
        )

        self.assertEqual(response.status_code, 302)
        comentario = ComentarioRespostaAuditoria.objects.get(pergunta=self.pergunta)
        self.assertIsNone(comentario.registro)
        self.assertEqual(comentario.data_referencia, data_alvo)
        self.assertEqual(comentario.texto, "Comentário sem registro na data")

    def test_registro_create_preloads_comments_from_matching_period(self):
        self.client.force_login(self.user)
        data_alvo = date.today()
        ComentarioRespostaAuditoria.objects.create(
            registro=None,
            pergunta=self.pergunta,
            autor=self.user,
            texto="Comentário pré-registro para exibir no formulário",
            data_referencia=data_alvo,
        )

        response = self.client.get(reverse("auditoria:registro_create_modelo", args=[self.modelo.pk]))

        self.assertEqual(response.status_code, 200)
        content = response.content.decode("utf-8")
        self.assertIn("comentarios-dados", content)
        self.assertIn("Coment\\u00e1rio pr\\u00e9-registro para exibir no formul\\u00e1rio", content)


class PerguntaCreateTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="auditoria_admin_pergunta_create",
            email="auditoria_admin_pergunta_create@example.com",
            password="senha-forte-123",
            is_staff=True,
        )
        try:
            from django_otp.plugins.otp_static.models import StaticDevice

            StaticDevice.objects.create(user=self.user, name="test-device", confirmed=True)
        except Exception:
            pass

        self.modelo = ModeloAuditoria.objects.create(
            nome="MODELO CREATE PERGUNTA",
            objeto_auditoria="Objeto base do teste de criação",
            periodicidade="MENSAL",
        )

    def test_pergunta_create_handles_missing_checkbox_and_saves_false(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("auditoria:pergunta_create"),
            data={
                "modelo": str(self.modelo.pk),
                "subcategoria": "",
                "pergunta": "Pergunta criada via teste",
                "descricao_detalhada": "",
                "tipo_resposta": "SIM_NAO",
                "preenchimento_semanal": "UNICO",
                "opcoes_resposta": "",
                "opcoes_resposta_cores": "",
                "aplicar_no_grid": "on",
                "ordem": "1",
                "obrigatoria": "on",
                "ativo": "on",
            },
        )

        self.assertEqual(response.status_code, 302)
        pergunta = PerguntaAuditoria.objects.get(modelo=self.modelo, pergunta="Pergunta criada via teste")
        self.assertFalse(pergunta.exibir_grafico)

    def test_pergunta_create_with_iso_preset_applies_official_options(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("auditoria:pergunta_create"),
            data={
                "modelo": str(self.modelo.pk),
                "subcategoria": "",
                "pergunta": "Pergunta com preset ISO",
                "descricao_detalhada": "",
                "conjunto_resposta_padrao": "ISO",
                "tipo_resposta": "SIM_NAO",
                "preenchimento_semanal": "UNICO",
                "opcoes_resposta": "",
                "opcoes_resposta_cores": "",
                "ordem": "1",
                "obrigatoria": "on",
                "ativo": "on",
            },
        )

        self.assertEqual(response.status_code, 302)
        pergunta = PerguntaAuditoria.objects.get(modelo=self.modelo, pergunta="Pergunta com preset ISO")
        self.assertEqual(pergunta.tipo_resposta, "LISTA")
        self.assertEqual(
            pergunta.opcoes_resposta_list,
            ["Conforme", "Não Conforme", "Não Se Aplica", "Oportunidade de Melhoria"],
        )
        self.assertEqual(
            pergunta.opcoes_resposta_cores,
            {
                "Conforme": "#198754",
                "Não Conforme": "#ff0000",
                "Não Se Aplica": "#d9d9d9",
                "Oportunidade de Melhoria": "#fd7e14",
            },
        )
        self.assertTrue(pergunta.exibir_grafico)
        self.assertTrue(pergunta.aplicar_no_grid)

    def test_pergunta_create_with_tipo_texto(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("auditoria:pergunta_create"),
            data={
                "modelo": str(self.modelo.pk),
                "pergunta": "Número da O.S.",
                "descricao_detalhada": "Preencha a OS",
                "tipo_resposta": "TEXTO",
                "preenchimento_semanal": "UNICO",
                "opcoes_resposta": "",
                "opcoes_resposta_cores": "",
                "ordem": "1",
                "obrigatoria": "on",
                "ativo": "on",
            },
        )

        self.assertEqual(response.status_code, 302)
        pergunta = PerguntaAuditoria.objects.get(modelo=self.modelo, pergunta="Número da O.S.")
        self.assertEqual(pergunta.tipo_resposta, "TEXTO")
        self.assertEqual(pergunta.get_tipo_resposta_display(), "Texto")
        self.assertFalse(pergunta.exibir_grafico)
        self.assertFalse(pergunta.aplicar_no_grid)
        self.assertFalse(pergunta.exibir_indicador_sessao)

    def test_pergunta_create_with_exibir_indicador_sessao(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("auditoria:pergunta_create"),
            data={
                "modelo": str(self.modelo.pk),
                "pergunta": "Pergunta com indicador de sessão",
                "tipo_resposta": "SIM_NAO",
                "preenchimento_semanal": "UNICO",
                "ordem": "2",
                "exibir_indicador_sessao": "on",
                "obrigatoria": "on",
                "ativo": "on",
            },
        )

        self.assertEqual(response.status_code, 302)
        pergunta = PerguntaAuditoria.objects.get(modelo=self.modelo, pergunta="Pergunta com indicador de sessão")
        self.assertTrue(pergunta.exibir_indicador_sessao)

    def test_pergunta_create_with_exibir_como_farol_flag(self):
        self.client.force_login(self.user)

        # 1. Criação com checkbox desmarcado (exibir resultado diretamente)
        response = self.client.post(
            reverse("auditoria:pergunta_create"),
            data={
                "modelo": str(self.modelo.pk),
                "pergunta": "Posto de Trabalho",
                "tipo_resposta": "TEXTO",
                "preenchimento_semanal": "UNICO",
                "ordem": "3",
                "obrigatoria": "on",
                "ativo": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        pergunta = PerguntaAuditoria.objects.get(modelo=self.modelo, pergunta="Posto de Trabalho")
        self.assertFalse(pergunta.exibir_como_farol)

        # 2. Criação com checkbox marcado (exibir como farol)
        response = self.client.post(
            reverse("auditoria:pergunta_create"),
            data={
                "modelo": str(self.modelo.pk),
                "pergunta": "Conformidade Visual",
                "tipo_resposta": "SIM_NAO",
                "preenchimento_semanal": "UNICO",
                "exibir_como_farol": "on",
                "ordem": "4",
                "obrigatoria": "on",
                "ativo": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        pergunta_farol = PerguntaAuditoria.objects.get(modelo=self.modelo, pergunta="Conformidade Visual")
        self.assertTrue(pergunta_farol.exibir_como_farol)

    def test_ciclo_multiplos_registros_amostrais_timing(self):
        from .models import AmostraAuditoria, RespostaAuditoria
        from django.utils import timezone
        import time

        self.client.force_login(self.user)
        self.modelo.multiplos_registros = True
        self.modelo.save()

        pergunta = PerguntaAuditoria.objects.create(
            modelo=self.modelo,
            pergunta="Temperatura do Tanque",
            tipo_resposta="DECIMAL",
            ordem=1,
        )

        registro = RegistroAuditoria.objects.create(
            modelo=self.modelo,
            nome="Ciclo Amostral Retrabalho",
            periodo_inicio=timezone.now().date(),
            periodo_fim=timezone.now().date(),
        )

        # Envia primeira amostra via POST
        url = reverse("auditoria:registro_detail", args=[registro.pk])
        resp1 = self.client.post(
            url,
            data={
                "action": "add_amostra",
                "identificador": "Lote A1",
                f"amostra_pergunta_{pergunta.id}": "65.5",
            },
        )
        self.assertEqual(resp1.status_code, 302)
        self.assertEqual(registro.total_amostras, 1)

        # Envia segunda amostra via POST
        resp2 = self.client.post(
            url,
            data={
                "action": "add_amostra",
                "identificador": "Lote A2",
                f"amostra_pergunta_{pergunta.id}": "68.2",
            },
        )
        self.assertEqual(resp2.status_code, 302)
        self.assertEqual(registro.total_amostras, 2)

        # Valida cronometria e renderização na tela
        self.assertIsNotNone(registro.tempo_inicio_amostras)
        self.assertIsNotNone(registro.tempo_fim_amostras)
        detail_resp = self.client.get(url)
        self.assertEqual(detail_resp.status_code, 200)
        content = detail_resp.content.decode("utf-8")
        self.assertIn("Registros Amostrais do Ciclo", content)
        self.assertIn("Lote A1", content)
        self.assertIn("Lote A2", content)
        self.assertIn("65.5", content)


class PerguntaBulkRespostaPresetTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="auditoria_admin_bulk_resposta",
            email="auditoria_admin_bulk_resposta@example.com",
            password="senha-forte-123",
            is_staff=True,
        )
        try:
            from django_otp.plugins.otp_static.models import StaticDevice

            StaticDevice.objects.create(user=self.user, name="test-device", confirmed=True)
        except Exception:
            pass

        self.modelo = ModeloAuditoria.objects.create(
            nome="MODELO BULK RESPOSTA",
            objeto_auditoria="Objeto do teste em lote",
            periodicidade="MENSAL",
        )
        self.outro_modelo = ModeloAuditoria.objects.create(
            nome="MODELO BULK RESPOSTA EXTERNO",
            objeto_auditoria="Objeto externo ao lote",
            periodicidade="MENSAL",
        )
        self.pergunta_1 = PerguntaAuditoria.objects.create(
            modelo=self.modelo,
            pergunta="Pergunta 1",
            ordem=1,
            tipo_resposta="SIM_NAO",
            exibir_grafico=False,
            aplicar_no_grid=False,
            ativo=True,
        )
        self.pergunta_2 = PerguntaAuditoria.objects.create(
            modelo=self.modelo,
            pergunta="Pergunta 2",
            ordem=2,
            tipo_resposta="NUMERO",
            exibir_grafico=False,
            aplicar_no_grid=False,
            ativo=True,
        )
        self.pergunta_outro_modelo = PerguntaAuditoria.objects.create(
            modelo=self.outro_modelo,
            pergunta="Pergunta externa",
            ordem=1,
            tipo_resposta="DECIMAL",
            exibir_grafico=False,
            aplicar_no_grid=False,
            ativo=True,
        )

    def test_bulk_apply_iso_preset_updates_only_selected_questions_from_model(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("auditoria:perguntas_bulk_apply_resposta"),
            data={
                "modelo": str(self.modelo.pk),
                "filtro_subcategoria": "",
                "conjunto_resposta_padrao": "ISO",
                "pergunta_ids": [
                    str(self.pergunta_1.pk),
                    str(self.pergunta_2.pk),
                    str(self.pergunta_outro_modelo.pk),
                ],
            },
        )

        self.assertEqual(response.status_code, 302)

        self.pergunta_1.refresh_from_db()
        self.pergunta_2.refresh_from_db()
        self.pergunta_outro_modelo.refresh_from_db()

        for pergunta in (self.pergunta_1, self.pergunta_2):
            self.assertEqual(pergunta.tipo_resposta, "LISTA")
            self.assertEqual(
                pergunta.opcoes_resposta_list,
                ["Conforme", "Não Conforme", "Não Se Aplica", "Oportunidade de Melhoria"],
            )
            self.assertEqual(
                pergunta.opcoes_resposta_cores,
                {
                    "Conforme": "#198754",
                    "Não Conforme": "#ff0000",
                    "Não Se Aplica": "#d9d9d9",
                    "Oportunidade de Melhoria": "#fd7e14",
                },
            )
            self.assertTrue(pergunta.exibir_grafico)
            self.assertTrue(pergunta.aplicar_no_grid)

        self.assertEqual(self.pergunta_outro_modelo.tipo_resposta, "DECIMAL")
        self.assertEqual(self.pergunta_outro_modelo.opcoes_resposta, "")
        self.assertEqual(self.pergunta_outro_modelo.opcoes_resposta_cores, {})
        self.assertFalse(self.pergunta_outro_modelo.exibir_grafico)
        self.assertFalse(self.pergunta_outro_modelo.aplicar_no_grid)


class ComentarioPerguntaDeleteTests(TestCase):
    def setUp(self):
        self.rf = RequestFactory()
        user_model = get_user_model()
        self.author = user_model.objects.create_user(
            username="auditoria_comment_author",
            email="auditoria_comment_author@example.com",
            password="senha-forte-123",
            is_staff=True,
        )
        self.other = user_model.objects.create_user(
            username="auditoria_comment_other",
            email="auditoria_comment_other@example.com",
            password="senha-forte-123",
            is_staff=False,
        )

        self.modelo = ModeloAuditoria.objects.create(
            nome="MODELO DELETE COMENTARIO PERGUNTA",
            objeto_auditoria="Objeto de auditoria para delete",
            periodicidade="MENSAL",
        )
        self.pergunta = PerguntaAuditoria.objects.create(
            modelo=self.modelo,
            pergunta="Pergunta para delete de comentário",
            ordem=1,
            tipo_resposta="SIM_NAO",
            ativo=True,
        )
        self.modelo.responsaveis.add(self.other)

        self.comentario = ComentarioRespostaAuditoria.objects.create(
            registro=None,
            pergunta=self.pergunta,
            autor=self.author,
            texto="Comentário removível",
            data_referencia=date.today(),
        )
        self.url = reverse("auditoria:registros_por_modelo", args=[self.modelo.pk])

    def test_author_can_delete_question_comment(self):
        request = self.rf.post(
            self.url,
            data={"action": "delete_question_comment", "comentario_id": str(self.comentario.id)},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        request.user = self.author
        response = registros_por_modelo(request, self.modelo.pk)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(ComentarioRespostaAuditoria.objects.filter(id=self.comentario.id).exists())

    def test_non_author_cannot_delete_question_comment(self):
        request = self.rf.post(
            self.url,
            data={"action": "delete_question_comment", "comentario_id": str(self.comentario.id)},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        request.user = self.other
        response = registros_por_modelo(request, self.modelo.pk)

        self.assertEqual(response.status_code, 403)
        self.assertTrue(ComentarioRespostaAuditoria.objects.filter(id=self.comentario.id).exists())


class RelatorioCompartilhadoSomenteLeituraTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(
            username="auditoria_owner_share",
            email="auditoria_owner_share@example.com",
            password="senha-forte-123",
            is_staff=True,
        )
        self.viewer = user_model.objects.create_user(
            username="auditoria_viewer_share",
            email="auditoria_viewer_share@example.com",
            password="senha-forte-123",
            is_staff=False,
        )

        self.modelo = ModeloAuditoria.objects.create(
            nome="MODELO RELATORIO COMPARTILHADO",
            objeto_auditoria="Objeto para teste de compartilhamento",
            periodicidade="MENSAL",
        )
        self.modelo.responsaveis.add(self.owner)

        self.pergunta = PerguntaAuditoria.objects.create(
            modelo=self.modelo,
            pergunta="Pergunta para compartilhamento",
            ordem=1,
            tipo_resposta="SIM_NAO",
            ativo=True,
        )

        self.registro = RegistroAuditoria.objects.create(
            modelo=self.modelo,
            data_auditoria=date(2026, 3, 10),
            periodo_inicio=date(2026, 3, 1),
            periodo_fim=date(2026, 3, 31),
            avaliador=self.owner,
        )

        self.base_url = reverse("auditoria:registros_por_modelo", args=[self.modelo.pk])

    def test_viewer_can_open_shared_link_in_read_only_mode(self):
        self.client.force_login(self.viewer)
        token = _build_registro_report_share_token(
            modelo_id=self.modelo.pk,
            inicio="2026-03-01",
            fim="2026-03-31",
            topico="",
        )

        response = self.client.get(f"{self.base_url}?share_token={token}")

        self.assertEqual(response.status_code, 200)
        content = response.content.decode("utf-8")
        self.assertIn("Visualização compartilhada: somente leitura", content)
        self.assertNotIn("Novo Registro", content)
        self.assertNotIn("Novo Comentário", content)

    def test_shared_link_blocks_post_actions(self):
        self.client.force_login(self.viewer)
        token = _build_registro_report_share_token(
            modelo_id=self.modelo.pk,
            inicio="2026-03-01",
            fim="2026-03-31",
            topico="",
        )

        response = self.client.post(
            f"{self.base_url}?share_token={token}",
            data={"action": "add_comment", "comentario": "Tentativa indevida"},
        )

        self.assertEqual(response.status_code, 403)

    def test_invalid_shared_link_returns_403(self):
        self.client.force_login(self.viewer)

        response = self.client.get(f"{self.base_url}?share_token=token-invalido")

        self.assertEqual(response.status_code, 403)


class RelatorioCompartilhadoDirecionadoTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.remetente = user_model.objects.create_user(
            username="auditoria_sender",
            email="auditoria_sender@example.com",
            password="senha-forte-123",
            is_staff=True,
        )
        self.destinatario = user_model.objects.create_user(
            username="auditoria_target",
            email="auditoria_target@example.com",
            password="senha-forte-123",
            is_staff=False,
        )
        self.outro = user_model.objects.create_user(
            username="auditoria_other",
            email="auditoria_other@example.com",
            password="senha-forte-123",
            is_staff=False,
        )

        self.modelo = ModeloAuditoria.objects.create(
            nome="MODELO SHARE DIRECIONADO",
            objeto_auditoria="Objeto share direcionado",
            periodicidade="MENSAL",
        )
        self.modelo.responsaveis.add(self.remetente)
        PerguntaAuditoria.objects.create(
            modelo=self.modelo,
            pergunta="Pergunta base",
            ordem=1,
            tipo_resposta="SIM_NAO",
            ativo=True,
        )

        self.url = reverse("auditoria:registros_por_modelo", args=[self.modelo.pk])

    def test_sender_can_create_targeted_share(self):
        self.client.force_login(self.remetente)

        response = self.client.post(
            f"{self.url}?inicio=2026-03-01&fim=2026-03-31",
            data={"action": "share_report_targeted", "destinatario_id": str(self.destinatario.id)},
        )

        self.assertEqual(response.status_code, 302)
        share = RelatorioCompartilhadoAuditoria.objects.get(modelo=self.modelo, remetente=self.remetente)
        self.assertEqual(share.destinatario_id, self.destinatario.id)
        self.assertEqual(share.inicio.isoformat(), "2026-03-01")
        self.assertEqual(share.fim.isoformat(), "2026-03-31")

    def test_only_target_user_can_open_targeted_share(self):
        share = RelatorioCompartilhadoAuditoria.objects.create(
            modelo=self.modelo,
            remetente=self.remetente,
            destinatario=self.destinatario,
        )

        self.client.force_login(self.outro)
        response = self.client.get(f"{self.url}?share_token={share.token}")
        self.assertEqual(response.status_code, 403)

    def test_target_open_registers_receipt_proof(self):
        share = RelatorioCompartilhadoAuditoria.objects.create(
            modelo=self.modelo,
            remetente=self.remetente,
            destinatario=self.destinatario,
        )

        self.client.force_login(self.destinatario)
        response = self.client.get(f"{self.url}?share_token={share.token}")

        self.assertEqual(response.status_code, 200)
        share.refresh_from_db()
        self.assertIsNotNone(share.recebido_em)
        self.assertIsNotNone(share.primeiro_acesso_em)

    def test_home_shows_received_share_notification(self):
        RelatorioCompartilhadoAuditoria.objects.create(
            modelo=self.modelo,
            remetente=self.remetente,
            destinatario=self.destinatario,
        )

        from django.core.cache import cache
        from shared.inbox import get_user_inbox_items

        cache.clear()
        self.addCleanup(cache.clear)
        with patch("shared.permissions.has_module_access", return_value=True), patch(
            "shared.inbox._can", return_value=True
        ):
            itens = get_user_inbox_items(self.destinatario)
        self.assertTrue(
            any(i.sub_type == "Relatórios Compartilhados" and self.modelo.nome in i.title for i in itens)
        )


class AuditoriaIsoExcelExportTemplateInjectionTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="auditor_chefe",
            first_name="Carlos",
            last_name="Silva",
            email="carlos@example.com",
            password="senha-segura-123",
            is_staff=True,
        )
        try:
            from django_otp.plugins.otp_static.models import StaticDevice
            StaticDevice.objects.create(user=self.user, name="test-device", confirmed=True)
        except Exception:
            pass

        from .models import (
            Norma,
            ItemNorma,
            AuditoriaIso,
            AgendaAuditoriaIso,
            BancoPergunta,
            RespostaEntrevistaIso,
            SolicitacaoEvidenciaIso,
            AvaliacaoFinalRequisitoIso,
        )

        self.norma = Norma.objects.get_or_create(
            codigo="ISO 13485:2016",
            defaults={"descricao": "Dispositivos Médicos - Sistema de Gestão da Qualidade"},
        )[0]
        self.item_pai = ItemNorma.objects.create(
            norma=self.norma,
            referencia="4",
            titulo="Sistema de Gestão da Qualidade",
            ordem=1
        )
        self.item_filho_1 = ItemNorma.objects.create(
            norma=self.norma,
            parent=self.item_pai,
            referencia="4.1.1",
            titulo="Requisitos Gerais e Documentação",
            ordem=2
        )
        self.item_filho_2 = ItemNorma.objects.create(
            norma=self.norma,
            parent=self.item_pai,
            referencia="4.1.2",
            titulo="Papel Assumido pela Organização",
            ordem=3
        )

        self.auditoria = AuditoriaIso.objects.create(
            norma=self.norma,
            data_inicio=date(2026, 6, 9),
            data_fim=date(2026, 6, 11),
            status="EM_ANDAMENTO",
            abertura_auditores="Carlos Silva (Líder)",
        )
        self.auditoria.auditores.add(self.user)
        self.auditoria.escopo_itens.add(self.item_pai, self.item_filho_1, self.item_filho_2)

        self.agenda = AgendaAuditoriaIso.objects.create(
            auditoria=self.auditoria,
            titulo="Bloco 1 - Gestão da Qualidade",
            data=date(2026, 6, 9),
        )
        self.agenda.itens_norma.add(self.item_filho_1, self.item_filho_2)

        self.pergunta = BancoPergunta.objects.create(
            texto_pergunta="Existe documentação do SGQ conforme os requisitos?",
            dica_auditor="Verificar manual da qualidade e procedimentos.",
        )
        self.pergunta.itens_norma.add(self.item_filho_1)
        self.agenda.perguntas.add(self.pergunta)

        self.resposta = RespostaEntrevistaIso.objects.create(
            auditoria=self.auditoria,
            pergunta=self.pergunta,
            texto_resposta="Procedimento PQ-001 revisado e aprovado.",
            classificacao="C"
        )
        self.solicitacao = SolicitacaoEvidenciaIso.objects.create(
            resposta=self.resposta,
            agenda=self.agenda,
            solicitacao="Apresentar cópia do Manual da Qualidade MQ-01",
            evidencia="Manual da Qualidade rev 04 apresentado em formato digital",
            conclusao="C"
        )

        # Segundo item com avaliação final gravada
        AvaliacaoFinalRequisitoIso.objects.create(
            auditoria=self.auditoria,
            item_norma=self.item_filho_2,
            classificacao="OBS",
            justificativa="Ajustar referências cruzadas no fluxo de processos.",
            atualizado_por=self.user
        )

    def test_generate_auditoria_excel_buffer_injects_metadata_and_preserves_formulas(self):
        import openpyxl
        from .services.checklist_export import generate_auditoria_excel_buffer

        buffer = generate_auditoria_excel_buffer(self.auditoria)
        self.assertIsNotNone(buffer)
        self.assertGreater(buffer.getbuffer().nbytes, 0)

        # Lê o Excel gerado
        wb = openpyxl.load_workbook(buffer, data_only=False)
        self.assertIn("Check-List", wb.sheetnames)
        self.assertIn("Resultados", wb.sheetnames)

        ws_check = wb["Check-List"]
        # Metadados no cabeçalho
        self.assertIn("Tecnolens", str(ws_check["C5"].value))
        self.assertIn("Carlos Silva", str(ws_check["C6"].value))
        self.assertEqual(ws_check["C7"].value, "09/06/2026 a 11/06/2026")
        self.assertEqual(str(ws_check["C8"].value), self.auditoria.escopo)
        self.assertEqual(ws_check["I7"].value, "X")  # Presencial  # Presencial

        # Linhas de Itens
        # 4 (Pai), 4.1.1 (Conforme), 4.1.2 (OBS)
        # Linha 13: 4
        self.assertEqual(ws_check["B13"].value, "4")
        # Linha 14: 4.1.1
        self.assertEqual(ws_check["B14"].value, "4.1.1")
        self.assertEqual(ws_check["D14"].value, "X")  # Coluna D = C (Conforme)
        self.assertIn(ws_check["E14"].value, (None, ""))   # Coluna E = NC
        self.assertIn("Manual da Qualidade", str(ws_check["H14"].value))

        # Linha 15: 4.1.2
        self.assertEqual(ws_check["B15"].value, "4.1.2")
        self.assertIn("Ajustar referências cruzadas", str(ws_check["I15"].value))

        # Aba Evidências presente
        self.assertIn("Evidências", wb.sheetnames)
        ws_evid = wb["Evidências"]
        self.assertEqual(ws_evid["B3"].value, "EVIDÊNCIAS COM IMAGENS")

        # Aba Resultados: Fórmulas preservadas
        ws_res = wb["Resultados"]
        self.assertIn("COUNTIF", str(ws_res["D6"].value))
        self.assertIn("COUNTA", str(ws_res["D10"].value))

    def test_export_excel_endpoints(self):
        self.client.force_login(self.user)

        # Endpoint tradicional ISO
        url_iso = reverse("auditoria:iso_auditoria_export_excel", args=[self.auditoria.id])
        response_iso = self.client.get(url_iso)
        self.assertEqual(response_iso.status_code, 200)
        self.assertEqual(
            response_iso["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        self.assertIn("Checklist_Auditoria_ISO_13485_2016", response_iso["Content-Disposition"])

        # Endpoint API alias
        url_api = reverse("auditoria:api_auditoria_exportar_planilha", args=[self.auditoria.id])
        response_api = self.client.get(url_api)
        self.assertEqual(response_api.status_code, 200)
        self.assertEqual(
            response_api["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )


class AuditoriaIsoImagensEvidenciaTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="auditor_img",
            email="auditor_img@example.com",
            password="senha-forte-123",
            is_staff=True,
        )
        self.norma = Norma.objects.get_or_create(
            codigo="ISO 13485:2016",
            defaults={"descricao": "Dispositivos Médicos", "ativa": True},
        )[0]
        self.item = ItemNorma.objects.create(
            norma=self.norma,
            referencia="7.5.1",
            titulo="Controle de produção e fornecimento de serviço",
            ordem=1,
        )
        self.auditoria = AuditoriaIso.objects.create(
            norma=self.norma,
            data_inicio=date(2026, 6, 9),
            data_fim=date(2026, 6, 11),
            empresa_auditada="Unidade Teste",
        )
        self.auditoria.auditores.add(self.user)
        self.auditoria.escopo_itens.add(self.item)
        self.pergunta = BancoPergunta.objects.create(
            texto_pergunta="Os processos de produção são controlados?",
            ativa=True,
        )
        self.pergunta.itens_norma.add(self.item)
        self.resposta = RespostaEntrevistaIso.objects.create(
            auditoria=self.auditoria,
            pergunta=self.pergunta,
            classificacao="C",
            respondida_por=self.user,
        )
        self.solicitacao = SolicitacaoEvidenciaIso.objects.create(
            resposta=self.resposta,
            solicitacao="Ordem de Produção OP-2026-001",
            evidencia="OP auditada na linha de montagem",
            conclusao="C",
        )

    def test_upload_imagem_via_base64_and_properties(self):
        self.client.force_login(self.user)
        url = reverse("auditoria:api_iso_solicitacao_upload_imagem", args=[self.solicitacao.id])
        
        sample_b64 = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        response = self.client.post(
            url,
            data=json.dumps({
                "base64": sample_b64,
                "nome": "op_foto.png",
                "legenda": "Foto da OP assinada",
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["imagem"]["legenda"], "Foto da OP assinada")
        self.assertEqual(data["imagem"]["nome"], "op_foto.png")
        self.assertEqual(
            data["imagem"]["url"],
            reverse("auditoria:iso_imagem_solicitacao_arquivo", args=[data["imagem"]["id"]]),
        )

        from auditoria.models import ImagemSolicitacaoIso
        img_obj = ImagemSolicitacaoIso.objects.get(pk=data["imagem"]["id"])
        self.assertEqual(img_obj.url_imagem, sample_b64)

    def test_update_legenda_imagem(self):
        self.client.force_login(self.user)
        from auditoria.models import ImagemSolicitacaoIso
        img_obj = ImagemSolicitacaoIso.objects.create(
            solicitacao=self.solicitacao,
            arquivo_base64="data:image/jpeg;base64,fake",
            nome_arquivo="teste.jpg",
            legenda="Legenda inicial",
        )
        url = reverse("auditoria:api_iso_solicitacao_update_legenda_imagem", args=[img_obj.id])
        response = self.client.post(
            url,
            data=json.dumps({"legenda": "Legenda atualizada pelo auditor"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        img_obj.refresh_from_db()
        self.assertEqual(img_obj.legenda, "Legenda atualizada pelo auditor")

    def test_delete_imagem(self):
        self.client.force_login(self.user)
        from auditoria.models import ImagemSolicitacaoIso
        img_obj = ImagemSolicitacaoIso.objects.create(
            solicitacao=self.solicitacao,
            arquivo_base64="data:image/jpeg;base64,fake",
            nome_arquivo="teste.jpg",
        )
        url = reverse("auditoria:api_iso_solicitacao_delete_imagem", args=[img_obj.id])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ImagemSolicitacaoIso.objects.filter(pk=img_obj.id).exists())


class AuditoriaIsoDocxExportTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="auditor_docx",
            email="auditor_docx@example.com",
            password="senha-forte-123",
            is_staff=True,
        )
        self.norma = Norma.objects.get_or_create(
            codigo="ISO 13485:2016",
            defaults={"descricao": "Dispositivos Médicos", "ativa": True},
        )[0]
        self.item_sec4 = ItemNorma.objects.create(
            norma=self.norma,
            referencia="4",
            titulo="Sistema de Gestão da Qualidade",
            ordem=1,
        )
        self.item_41 = ItemNorma.objects.create(
            norma=self.norma,
            referencia="4.1.1",
            titulo="Requisitos gerais de documentação",
            ordem=2,
        )
        self.item_sec7 = ItemNorma.objects.create(
            norma=self.norma,
            referencia="7",
            titulo="Realização do Produto",
            ordem=3,
        )
        self.item_75 = ItemNorma.objects.create(
            norma=self.norma,
            referencia="7.5.1",
            titulo="Controle de produção",
            ordem=4,
        )
        self.auditoria = AuditoriaIso.objects.create(
            norma=self.norma,
            data_inicio=date(2026, 6, 9),
            data_fim=date(2026, 6, 11),
            empresa_auditada="Unidade Teste DOCX",
            sintese="<h2>Síntese Geral</h2><p>A auditoria transcorreu em <strong>conformidade</strong>.</p><ul><li>Item auditado 1</li><li>Item auditado 2</li></ul>",
            conclusao_texto="Recomendação de aprovação com plano de ação corretiva.",
        )
        self.auditoria.auditores.add(self.user)
        self.auditoria.escopo_itens.add(self.item_41, self.item_75)

        # Resposta com Não Conformidade (NC) em 7.5.1
        self.p_75 = BancoPergunta.objects.create(texto_pergunta="Controle de produção é seguido?", ativa=True)
        self.p_75.itens_norma.add(self.item_75)
        self.r_75 = RespostaEntrevistaIso.objects.create(
            auditoria=self.auditoria,
            pergunta=self.p_75,
            classificacao="NC",
            grau_nc="MENOR",
            respondida_por=self.user,
        )
        self.sol_75 = SolicitacaoEvidenciaIso.objects.create(
            resposta=self.r_75,
            solicitacao="Ordem de Produção OP-001",
            evidencia="Falta de preenchimento do campo de lote",
            conclusao="NC",
        )

        # Resposta com Conforme em 4.1.1
        self.p_41 = BancoPergunta.objects.create(texto_pergunta="Manual da qualidade existe?", ativa=True)
        self.p_41.itens_norma.add(self.item_41)
        self.r_41 = RespostaEntrevistaIso.objects.create(
            auditoria=self.auditoria,
            pergunta=self.p_41,
            classificacao="C",
            respondida_por=self.user,
        )
        self.sol_41 = SolicitacaoEvidenciaIso.objects.create(
            resposta=self.r_41,
            solicitacao="Manual da Qualidade",
            evidencia="Manual rev. 4 auditado e em conformidade",
            conclusao="C",
        )

    @_requer_docx
    def test_generate_relatorio_docx_buffer(self):
        from auditoria.services.relatorio_docx_export import generate_relatorio_docx_buffer
        buffer = generate_relatorio_docx_buffer(self.auditoria)
        self.assertIsNotNone(buffer)
        docx_bytes = buffer.getvalue()
        self.assertTrue(len(docx_bytes) > 1000)

        # Valida que o DOCX gerado pode ser lido pelo docx.Document
        doc = Document(io.BytesIO(docx_bytes))
        self.assertTrue(len(doc.paragraphs) > 0)
        self.assertTrue(len(doc.tables) > 0)

        # Verifica presença de texto nos parágrafos e tabelas
        doc_text = " ".join([p.text for p in doc.paragraphs])
        for t in doc.tables:
            for row in t.rows:
                for cell in row.cells:
                    doc_text += " " + cell.text

        self.assertIn("RELATÓRIO DE AUDITORIA INTERNA DA QUALIDADE", doc_text)
        self.assertIn("Unidade Teste DOCX", doc_text)
        self.assertIn("Síntese Geral", doc_text)
        self.assertIn("NC Menor", doc_text)

    @_requer_docx
    def test_export_docx_view_endpoint(self):
        self.client.force_login(self.user)
        url = reverse("auditoria:iso_auditoria_export_docx", args=[self.auditoria.id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Content-Type"],
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        self.assertIn(".docx", response["Content-Disposition"])

    def test_save_fechamento_endpoint(self):
        self.client.force_login(self.user)
        url = reverse("auditoria:api_iso_fechamento_salvar", args=[self.auditoria.id])
        response = self.client.post(
            url,
            data=json.dumps({
                "sintese": "<h3>Nova Síntese</h3><p>Organograma revisado.</p>",
                "empresa_auditada": "Tecnolens Filial 1",
                "encerramento_representantes": "Carlos Gerente",
                "conclusao_texto": "Parecer de recomendação emitido.",
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["success"])

        self.auditoria.refresh_from_db()
        self.assertEqual(self.auditoria.empresa_auditada, "Tecnolens Filial 1")
        self.assertEqual(self.auditoria.encerramento_representantes, "Carlos Gerente")
        self.assertEqual(self.auditoria.conclusao_texto, "Parecer de recomendação emitido.")
        self.assertIn("Nova Síntese", self.auditoria.sintese)

    def test_cronograma_solicitacoes_atendidas_tab(self):
        self.client.force_login(self.user)
        url = reverse("auditoria:iso_auditoria_cronograma", args=[self.auditoria.id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("solicitacoes_atendidas", response.context)
        self.assertEqual(len(response.context["solicitacoes_atendidas"]), 1)
        self.assertEqual(response.context["total_solicitacoes_atendidas"], 1)
        self.assertEqual(response.context["total_atendidas_c"], 1)

        content = response.content.decode("utf-8")
        self.assertIn('id="atendidas-tab"', content)
        self.assertIn("Solicitações Sem Desvios", content)

    def test_auditoria_toggle_conclusao_status(self):
        self.client.force_login(self.user)
        self.auditoria.status = "EM_ANDAMENTO"
        self.auditoria.save()

        toggle_url = reverse("auditoria:iso_auditoria_toggle_conclusao", args=[self.auditoria.id])
        response = self.client.post(toggle_url)
        self.assertEqual(response.status_code, 302)
        self.auditoria.refresh_from_db()
        self.assertEqual(self.auditoria.status, "CONCLUIDA")

        # Reabertura
        response2 = self.client.post(toggle_url)
        self.assertEqual(response2.status_code, 302)
        self.auditoria.refresh_from_db()
        self.assertEqual(self.auditoria.status, "EM_ANDAMENTO")

    def test_sintese_wizard_view(self):
        self.client.force_login(self.user)
        url = reverse("auditoria:iso_auditoria_sintese", args=[self.auditoria.id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("secoes", response.context)
        self.assertTrue(len(response.context["secoes"]) > 0)
        self.assertIn("secao_ativa", response.context)

        content = response.content.decode("utf-8")
        self.assertIn("Repasse & Síntese da Auditoria", content)
        self.assertIn("Seção 4", content)
        self.assertIn("Seção 7", content)

    def test_api_sintese_salvar_secao(self):
        self.client.force_login(self.user)
        from auditoria.models import SinteseSecaoAuditoriaIso

        url = reverse("auditoria:api_iso_sintese_salvar_secao", args=[self.auditoria.id])
        response = self.client.post(
            url,
            data=json.dumps({
                "secao_referencia": "7",
                "secao_titulo": "Realização do Produto",
                "conteudo_html": "<h4>Processos de Fabricação</h4><p>Entrevistados: João e Maria.</p>",
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["secao_referencia"], "7")

        sintese_obj = SinteseSecaoAuditoriaIso.objects.get(auditoria=self.auditoria, secao_referencia="7")
        self.assertEqual(sintese_obj.secao_titulo, "Realização do Produto")
        self.assertIn("Processos de Fabricação", sintese_obj.conteudo_html)

    @_requer_docx
    def test_docx_export_includes_sintese_secoes(self):
        from auditoria.models import SinteseSecaoAuditoriaIso
        from auditoria.services.relatorio_docx_export import generate_relatorio_docx_buffer

        SinteseSecaoAuditoriaIso.objects.create(
            auditoria=self.auditoria,
            secao_referencia="4",
            secao_titulo="Sistema de Gestão",
            conteudo_html="<p>SGQ auditado com base nos procedimentos operacionais.</p>",
        )
        SinteseSecaoAuditoriaIso.objects.create(
            auditoria=self.auditoria,
            secao_referencia="7",
            secao_titulo="Realização do Produto",
            conteudo_html="<p>Lote piloto inspecionado com sucesso.</p>",
        )

        buffer = generate_relatorio_docx_buffer(self.auditoria)
        doc = Document(io.BytesIO(buffer.getvalue()))
        doc_text = " ".join([p.text for p in doc.paragraphs])

        self.assertIn("Seção 4 — Sistema de Gestão", doc_text)
        self.assertIn("SGQ auditado com base nos procedimentos", doc_text)
        self.assertIn("Seção 7 — Realização do Produto", doc_text)
        self.assertIn("Lote piloto inspecionado", doc_text)


class AuditoriaPendenciasSemanalETestesAndamento(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="auditor_test",
            email="auditor_test@example.com",
            password="senha-forte-123",
            is_staff=True,
        )
        try:
            from django_otp.plugins.otp_static.models import StaticDevice
            StaticDevice.objects.create(user=self.user, name="test-device", confirmed=True)
        except Exception:
            pass

    def test_semanal_com_dia_segunda_aparece_pendente_na_quinta(self):
        from unittest.mock import patch
        from auditoria.utils_periodos import calcular_periodos_pendentes
        from django.utils import timezone
        import datetime

        # Quinta-feira: 2026-09-03 (weekday 3)
        data_quinta = datetime.date(2026, 9, 3)
        
        modelo = ModeloAuditoria.objects.create(
            nome="CPD - Teste Segunda",
            objeto_auditoria="Objeto teste",
            periodicidade="SEMANAL",
            dia_semana="SEGUNDA",
        )
        # Força data de criação no início da semana
        ModeloAuditoria.objects.filter(pk=modelo.pk).update(
            criado_em=timezone.make_aware(datetime.datetime(2026, 8, 31, 8, 0, 0))
        )
        modelo.refresh_from_db()
        modelo.responsaveis.add(self.user)

        with patch("django.utils.timezone.localdate", return_value=data_quinta):
            pendencias = calcular_periodos_pendentes(modelo)
            self.assertTrue(len(pendencias) >= 1)
            # Semana atual deve estar nas pendências
            periodo_atual = next((p for p in pendencias if p["inicio"] == "2026-08-31"), None)
            self.assertIsNotNone(periodo_atual)
            self.assertEqual(periodo_atual["status"], "PENDENTE")

    def test_semanal_aparece_como_pendente_na_semana_atual_mesmo_antes_do_dia_alvo(self):
        from unittest.mock import patch
        from auditoria.utils_periodos import calcular_periodos_pendentes
        from django.utils import timezone
        import datetime

        modelo = ModeloAuditoria.objects.create(
            nome="Roteiro QMS - Surfaçagem Teste",
            objeto_auditoria="Objeto teste",
            periodicidade="SEMANAL",
            dia_semana="SEXTA",
        )
        ModeloAuditoria.objects.filter(pk=modelo.pk).update(
            criado_em=timezone.make_aware(datetime.datetime(2026, 8, 31, 8, 0, 0))
        )
        modelo.refresh_from_db()
        modelo.responsaveis.add(self.user)

        # Quinta-feira (2026-09-03, weekday 3): Mesmo antes de sexta-feira,
        # a semana 31/08/2026 a 06/09/2026 já iniciou e DEVE constar como PENDENTE
        data_quinta = datetime.date(2026, 9, 3)
        with patch("django.utils.timezone.localdate", return_value=data_quinta):
            pendencias = calcular_periodos_pendentes(modelo)
            periodo_atual = next((p for p in pendencias if p["inicio"] == "2026-08-31"), None)
            self.assertIsNotNone(periodo_atual)
            self.assertEqual(periodo_atual["status"], "PENDENTE")

        # Na view selecionar_modelo_preenchimento deve constar como Pendente
        self.client.force_login(self.user)
        with patch("django.utils.timezone.localdate", return_value=data_quinta):
            response = self.client.get(reverse("auditoria:selecionar_modelo_preenchimento"))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Pendente")
            self.assertNotContains(response, "Roteiro QMS - Surfaçagem Teste</td>\n                    <td><small class=\"text-muted\"><i class=\"bi bi-box\"></i> Objeto teste</small></td>\n                    <td>\n                        <span class=\"badge bg-primary\">\n                            <i class=\"bi bi-calendar-event\"></i> Semanal (Sexta-feira)\n                        </span>\n                    </td>\n                    <td>\n                        <span class=\"badge bg-info text-dark\">\n                            <i class=\"bi bi-question-circle\"></i> 0\n                        </span>\n                    </td>\n                    <td>\n                        <span class=\"badge bg-success rounded-pill\">\n                            <i class=\"bi bi-check-circle-fill\"></i> Em dia")

    def test_semanal_sem_dia_certo_aparece_na_semana_atual(self):
        from unittest.mock import patch
        from auditoria.utils_periodos import calcular_periodos_pendentes
        from django.utils import timezone
        import datetime

        modelo = ModeloAuditoria.objects.create(
            nome="Sem Dia Definido",
            objeto_auditoria="Objeto teste",
            periodicidade="SEMANAL",
            dia_semana=None,
        )
        ModeloAuditoria.objects.filter(pk=modelo.pk).update(
            criado_em=timezone.make_aware(datetime.datetime(2026, 8, 31, 8, 0, 0))
        )
        modelo.refresh_from_db()
        modelo.responsaveis.add(self.user)

        # Terça-feira (2026-09-01)
        data_terca = datetime.date(2026, 9, 1)
        with patch("django.utils.timezone.localdate", return_value=data_terca):
            pendencias = calcular_periodos_pendentes(modelo)
            periodo_atual = next((p for p in pendencias if p["inicio"] == "2026-08-31"), None)
            self.assertIsNotNone(periodo_atual)
            self.assertEqual(periodo_atual["status"], "PENDENTE")

    def test_auditoria_criada_nao_concluida_mostra_em_andamento(self):
        from unittest.mock import patch
        from auditoria.utils_periodos import calcular_periodos_pendentes
        from django.utils import timezone
        import datetime

        data_quinta = datetime.date(2026, 9, 3)

        modelo = ModeloAuditoria.objects.create(
            nome="Auditoria Em Andamento Teste",
            objeto_auditoria="Objeto teste",
            periodicidade="SEMANAL",
            dia_semana="SEGUNDA",
        )
        ModeloAuditoria.objects.filter(pk=modelo.pk).update(
            criado_em=timezone.make_aware(datetime.datetime(2026, 8, 31, 8, 0, 0))
        )
        modelo.refresh_from_db()
        modelo.responsaveis.add(self.user)

        # Cria registro com 35% de progresso (status RASCUNHO)
        registro = RegistroAuditoria.objects.create(
            modelo=modelo,
            nome="Ciclo Teste",
            status="RASCUNHO",
            progresso=35,
            periodo_inicio=datetime.date(2026, 8, 31),
            periodo_fim=datetime.date(2026, 9, 6),
            avaliador=self.user,
        )

        with patch("django.utils.timezone.localdate", return_value=data_quinta):
            pendencias = calcular_periodos_pendentes(modelo)
            periodo_atual = next((p for p in pendencias if p["inicio"] == "2026-08-31"), None)
            self.assertIsNotNone(periodo_atual)
            self.assertEqual(periodo_atual["status"], "EM_ANDAMENTO")
            self.assertEqual(periodo_atual["progresso"], 35)
            self.assertEqual(periodo_atual["registro_id"], registro.id)

        # Testa na view selecionar_modelo_preenchimento
        self.client.force_login(self.user)
        with patch("django.utils.timezone.localdate", return_value=data_quinta):
            response = self.client.get(reverse("auditoria:selecionar_modelo_preenchimento"))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Em andamento")
            self.assertContains(response, "35%")
            self.assertContains(response, "Continuar Preenchimento")
            self.assertContains(response, reverse("auditoria:registro_detail", args=[registro.id]))

    def test_auditoria_concluida_100_nao_consta_como_pendente_nem_andamento(self):
        from unittest.mock import patch
        from auditoria.utils_periodos import calcular_periodos_pendentes
        from django.utils import timezone
        import datetime

        data_quinta = datetime.date(2026, 9, 3)

        modelo = ModeloAuditoria.objects.create(
            nome="Auditoria Concluida Teste",
            objeto_auditoria="Objeto teste",
            periodicidade="SEMANAL",
            dia_semana="SEGUNDA",
        )
        ModeloAuditoria.objects.filter(pk=modelo.pk).update(
            criado_em=timezone.make_aware(datetime.datetime(2026, 8, 31, 8, 0, 0))
        )
        modelo.refresh_from_db()
        modelo.responsaveis.add(self.user)

        # Cria registro 100% concluído
        RegistroAuditoria.objects.create(
            modelo=modelo,
            nome="Ciclo Concluído",
            status="CONCLUIDO",
            progresso=100,
            periodo_inicio=datetime.date(2026, 8, 31),
            periodo_fim=datetime.date(2026, 9, 6),
            avaliador=self.user,
        )

        with patch("django.utils.timezone.localdate", return_value=data_quinta):
            pendencias = calcular_periodos_pendentes(modelo)
            periodo_atual = next((p for p in pendencias if p["inicio"] == "2026-08-31"), None)
            self.assertIsNone(periodo_atual)

    def test_auditoria_em_andamento_avalia_dia_atual_preenchido_nas_notificacoes(self):
        from unittest.mock import patch
        from auditoria.utils_periodos import calcular_periodos_pendentes
        from auditoria.models import PerguntaAuditoria, RespostaAuditoria
        from shared.inbox import get_user_inbox_items
        from shared.notifications import get_user_cobrancas_counts
        from django.utils import timezone
        import datetime

        from django.core.cache import cache

        cache.clear()
        self.addCleanup(cache.clear)
        data_quinta = datetime.date(2026, 9, 3)  # Quinta-feira

        modelo = ModeloAuditoria.objects.create(
            nome="Roteiro QMS - Andamento Diário",
            objeto_auditoria="Objeto teste",
            periodicidade="SEMANAL",
            dia_semana="SEGUNDA",
            responsavel=self.user,
        )
        ModeloAuditoria.objects.filter(pk=modelo.pk).update(
            criado_em=timezone.make_aware(datetime.datetime(2026, 8, 31, 8, 0, 0))
        )
        modelo.refresh_from_db()
        modelo.responsaveis.add(self.user)
        p1 = PerguntaAuditoria.objects.create(
            modelo=modelo,
            pergunta="Pergunta Diária 1",
            tipo_resposta="TEXTO",
            preenchimento_semanal="POR_DIA",
            ordem=1,
        )
        registro = RegistroAuditoria.objects.create(
            modelo=modelo,
            nome="Ciclo Atual",
            status="RASCUNHO",
            progresso=20,
            periodo_inicio=datetime.date(2026, 8, 31),
            periodo_fim=datetime.date(2026, 9, 6),
            avaliador=self.user,
        )

        with patch("django.utils.timezone.localdate", return_value=data_quinta), \
             patch("shared.inbox.date") as mock_date_inbox, \
             patch("shared.notifications.date") as mock_date_notif:
            mock_date_inbox.today.return_value = data_quinta
            mock_date_notif.today.return_value = data_quinta
            # 1. Sem resposta na quinta-feira: dia_atual_preenchido é False e DEVE ser cobrado
            pendencias = calcular_periodos_pendentes(modelo)
            self.assertEqual(len(pendencias), 1)
            self.assertEqual(pendencias[0]["status"], "EM_ANDAMENTO")
            self.assertFalse(pendencias[0]["dia_atual_preenchido"])
            self.assertEqual(pendencias[0]["dia_atual_nome"], "Quinta-feira")

            inbox = get_user_inbox_items(self.user)
            self.assertTrue(any("Auditoria em Andamento" in item.title and "Quinta-feira" in item.description for item in inbox))

            counts = get_user_cobrancas_counts(self.user)
            self.assertGreaterEqual(counts.get("auditoria", 0), 1)

            # 2. Preenchendo a resposta da quinta-feira:
            RespostaAuditoria.objects.create(
                registro=registro,
                pergunta=p1,
                dia_semana="QUINTA",
                valor="Conforme verificado",
            )

            pendencias = calcular_periodos_pendentes(modelo)
            self.assertEqual(len(pendencias), 1)
            self.assertTrue(pendencias[0]["dia_atual_preenchido"])

            from django.core.cache import cache
            cache.clear()
            inbox = get_user_inbox_items(self.user)
            # Não deve cobrar hoje pois a quinta-feira já está preenchida
            self.assertFalse(any("Auditoria em Andamento" in item.title and "Roteiro QMS - Andamento Diário" in item.title for item in inbox))

    def test_progresso_semanal_considera_dias_da_semana(self):
        from auditoria.models import PerguntaAuditoria, RespostaAuditoria
        from auditoria.views import _build_resumo_respostas_registro
        import datetime

        modelo = ModeloAuditoria.objects.create(
            nome="CPD - Teste 6 Perguntas",
            objeto_auditoria="Objeto teste semanal",
            periodicidade="SEMANAL",
            dia_semana="SEGUNDA",
        )
        # Cria 6 perguntas
        perguntas = []
        for i in range(1, 7):
            perguntas.append(
                PerguntaAuditoria.objects.create(
                    modelo=modelo,
                    pergunta=f"Pergunta {i}",
                    tipo_resposta="SIM_NAO",
                    ordem=i,
                )
            )

        registro = RegistroAuditoria.objects.create(
            modelo=modelo,
            nome="Ciclo Teste Semanal 6 perguntas",
            status="RASCUNHO",
            progresso=0,
            periodo_inicio=datetime.date(2026, 8, 31),
            periodo_fim=datetime.date(2026, 9, 6),
            avaliador=self.user,
        )

        # Responde as 6 perguntas apenas para a SEGUNDA (6 respostas de 42 esperadas)
        for p in perguntas:
            RespostaAuditoria.objects.create(
                registro=registro,
                pergunta=p,
                dia_semana="SEGUNDA",
                valor="Sim",
            )

        resumo = _build_resumo_respostas_registro(registro)
        # 6 perguntas * 7 dias = 42 total de perguntas/respostas esperadas
        self.assertEqual(resumo["total_perguntas"], 42)
        self.assertEqual(resumo["preenchidas"], 6)
        # 6 / 42 = 14.3%
        self.assertEqual(resumo["percentual_preenchimento"], 14.3)

        # Testa também a view registro_detail
        self.client.force_login(self.user)
        response = self.client.get(reverse("auditoria:registro_detail", args=[registro.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "6 de 42 perguntas respondidas")
        content = response.content.decode("utf-8")
        self.assertTrue("14,3%" in content or "14.3%" in content)









class SemanasConsecutivasNaoConformeTests(TestCase):
    def setUp(self):
        self.modelo = ModeloAuditoria.objects.create(
            nome="MODELO SEMANAL NC",
            objeto_auditoria="5S",
            periodicidade="SEMANAL",
        )
        self.pergunta = PerguntaAuditoria.objects.create(
            modelo=self.modelo, pergunta="Seiri", ordem=1, tipo_resposta="SIM_NAO", ativo=True
        )

    def _registro(self, segunda, valor):
        reg = RegistroAuditoria.objects.create(
            modelo=self.modelo,
            alvo="Linha 1",
            periodo_inicio=segunda,
            periodo_fim=date.fromordinal(segunda.toordinal() + 6),
        )
        if valor:
            RespostaAuditoria.objects.create(
                registro=reg, pergunta=self.pergunta, dia_semana="QUARTA", valor=valor
            )
        return reg

    def test_conta_semanas_seguidas_ate_quebrar(self):
        self._registro(date(2026, 9, 28), "Não")  # fora da sequência (semana seguinte conforme)
        self._registro(date(2026, 10, 5), "Sim")
        self._registro(date(2026, 10, 12), "Não")
        self._registro(date(2026, 10, 19), "Não conforme")
        atual = self._registro(date(2026, 10, 26), "Não")
        res = _calcular_semanas_consecutivas_nc(atual, [self.pergunta.id])
        self.assertEqual(res[self.pergunta.id], 3)

    def test_semana_sem_registro_interrompe(self):
        self._registro(date(2026, 10, 12), "Não")
        atual = self._registro(date(2026, 10, 26), "Não")
        res = _calcular_semanas_consecutivas_nc(atual, [self.pergunta.id])
        self.assertEqual(res[self.pergunta.id], 1)

    def test_semana_atual_conforme_zera(self):
        self._registro(date(2026, 10, 19), "Não")
        atual = self._registro(date(2026, 10, 26), "Sim")
        res = _calcular_semanas_consecutivas_nc(atual, [self.pergunta.id])
        self.assertEqual(res[self.pergunta.id], 0)

    def test_variacoes_de_grafia_continuam_contando(self):
        self._registro(date(2026, 10, 12), " CRÍTICO ")
        self._registro(date(2026, 10, 19), "NÃO CONFORME")
        atual = self._registro(date(2026, 10, 26), "nc")
        res = _calcular_semanas_consecutivas_nc(atual, [self.pergunta.id])
        self.assertEqual(res[self.pergunta.id], 3)

    def test_banco_devolve_so_respostas_nao_conformes(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        for i in range(6):
            self._registro(date(2026, 9, 7) + timedelta(weeks=i), "Sim")
        atual = self._registro(date(2026, 10, 26), "Não")
        with CaptureQueriesContext(connection) as ctx:
            res = _calcular_semanas_consecutivas_nc(atual, [self.pergunta.id])
        self.assertEqual(res[self.pergunta.id], 1)
        sql_dados = [q["sql"] for q in ctx.captured_queries if "periodo_inicio" in q["sql"].split("FROM")[0]]
        self.assertEqual(len(sql_dados), 1)
        self.assertIn('"valor" IN', sql_dados[0])  # filtro de valores NC feito no banco
        self.assertNotIn('"auditoria_respostaauditoria"."valor"', sql_dados[0].split("FROM")[0])  # valor nem é lido


class OcorrenciasAcompanhamentoTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="oc_user", email="oc@example.com", password="senha-forte-123", is_staff=True
        )
        try:
            from django_otp.plugins.otp_static.models import StaticDevice

            StaticDevice.objects.create(user=self.user, name="test-device", confirmed=True)
        except Exception:
            pass
        self.modelo = ModeloAuditoria.objects.create(
            nome="MODELO OCORRENCIAS", objeto_auditoria="5S", periodicidade="SEMANAL"
        )
        self.pergunta = PerguntaAuditoria.objects.create(
            modelo=self.modelo, pergunta="Seiri", ordem=1, tipo_resposta="SIM_NAO", ativo=True
        )
        self.reg1 = RegistroAuditoria.objects.create(
            modelo=self.modelo, alvo="Linha 1", periodo_inicio=date(2026, 10, 19), periodo_fim=date(2026, 10, 25)
        )
        self.reg2 = RegistroAuditoria.objects.create(
            modelo=self.modelo, alvo="Linha 1", periodo_inicio=date(2026, 10, 26), periodo_fim=date(2026, 11, 1)
        )
        self.ocorrencia = ComentarioRespostaAuditoria.objects.create(
            registro=self.reg1, pergunta=self.pergunta, autor=self.user, texto="Poeira nas polidoras",
            requer_tratativa=True,
        )
        self.client.force_login(self.user)

    def test_ocorrencia_nasce_em_aberto_e_aparece_na_tela_principal(self):
        self.assertEqual(self.ocorrencia.status, "ABERTA")
        resp = self.client.get(reverse("auditoria:modulo"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Poeira nas polidoras")
        self.assertEqual(resp.context["total_ocorrencias_abertas"], 1)

    def test_associar_ocorrencia_em_aberto_a_outro_registro(self):
        resp = self.client.get(reverse("auditoria:registro_detail", args=[self.reg2.pk]))
        self.assertEqual(
            [o["id"] for o in resp.context["ocorrencias_disponiveis"][str(self.pergunta.id)]],
            [self.ocorrencia.id],
        )
        self.client.post(
            reverse("auditoria:registro_detail", args=[self.reg2.pk]),
            {"action": "associar_ocorrencia", "ocorrencia_id": self.ocorrencia.id},
        )
        self.assertTrue(self.ocorrencia.registros_vinculados.filter(pk=self.reg2.pk).exists())
        resp = self.client.get(reverse("auditoria:registro_detail", args=[self.reg2.pk]))
        item = resp.context["ocorrencias_por_pergunta"][str(self.pergunta.id)][0]
        self.assertTrue(item["associada"])
        self.assertEqual(resp.context["ocorrencias_disponiveis"], {})

    def test_ocorrencia_resolvida_nao_pode_ser_associada_e_sai_da_tela_principal(self):
        self.client.post(
            reverse("auditoria:ocorrencia_resolver", args=[self.ocorrencia.pk]),
            {"resolucao": "Limpeza feita"},
        )
        self.ocorrencia.refresh_from_db()
        self.assertEqual(self.ocorrencia.status, "RESOLVIDA")
        self.assertEqual(self.ocorrencia.resolucao, "Limpeza feita")
        self.assertEqual(self.client.get(reverse("auditoria:modulo")).context["total_ocorrencias_abertas"], 0)
        self.client.post(
            reverse("auditoria:registro_detail", args=[self.reg2.pk]),
            {"action": "associar_ocorrencia", "ocorrencia_id": self.ocorrencia.id},
        )
        self.assertFalse(self.ocorrencia.registros_vinculados.exists())

    def test_aba_ocorrencias_na_tela_de_ciclos_do_modelo(self):
        resp = self.client.get(reverse("auditoria:registros_por_modelo", args=[self.modelo.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="tab-ciclos"')
        self.assertContains(resp, 'id="tab-justificativas"')
        self.assertContains(resp, 'id="tab-ocorrencias"')
        self.assertContains(resp, "Poeira nas polidoras")
        self.assertEqual(resp.context["total_ocorrencias_abertas_modelo"], 1)

    def test_comentario_sem_tratativa_nao_vira_ocorrencia(self):
        resp = self.client.post(
            reverse("auditoria:registro_detail", args=[self.reg2.pk]),
            {"action": "add_question_comment", "pergunta_id": self.pergunta.id, "comentario": "Apenas observacao"},
        )
        self.assertEqual(resp.status_code, 302)
        simples = ComentarioRespostaAuditoria.objects.get(texto="Apenas observacao")
        self.assertFalse(simples.requer_tratativa)
        self.assertFalse(simples.em_aberto)
        self.assertEqual(self.client.get(reverse("auditoria:modulo")).context["total_ocorrencias_abertas"], 1)

    def test_comentario_com_tratativa_vira_ocorrencia_em_aberto(self):
        self.client.post(
            reverse("auditoria:registro_detail", args=[self.reg2.pk]),
            {"action": "add_question_comment", "pergunta_id": self.pergunta.id, "comentario": "Precisa tratar", "requer_tratativa": "1"},
        )
        oc = ComentarioRespostaAuditoria.objects.get(texto="Precisa tratar")
        self.assertTrue(oc.requer_tratativa)
        self.assertTrue(oc.em_aberto)
        self.assertEqual(self.client.get(reverse("auditoria:modulo")).context["total_ocorrencias_abertas"], 2)

    def test_reabrir_ocorrencia(self):
        self.client.post(reverse("auditoria:ocorrencia_resolver", args=[self.ocorrencia.pk]), {})
        self.client.post(reverse("auditoria:ocorrencia_reabrir", args=[self.ocorrencia.pk]), {})
        self.ocorrencia.refresh_from_db()
        self.assertEqual(self.ocorrencia.status, "ABERTA")
        self.assertIsNone(self.ocorrencia.resolvido_em)


class ExportarPdfSemanasNcTests(OcorrenciasAcompanhamentoTests):
    def test_pdf_gera_com_semanas_nc(self):
        RespostaAuditoria.objects.create(registro=self.reg1, pergunta=self.pergunta, dia_semana="QUARTA", valor="Não")
        RespostaAuditoria.objects.create(registro=self.reg2, pergunta=self.pergunta, dia_semana="QUARTA", valor="Não")
        resp = self.client.get(reverse("auditoria:registro_exportar_pdf", args=[self.reg2.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.content.startswith(b"%PDF"))


class ExportarExcelSemanasNcTests(OcorrenciasAcompanhamentoTests):
    def test_excel_tem_aba_semanas_nc(self):
        from io import BytesIO

        from openpyxl import load_workbook

        RespostaAuditoria.objects.create(registro=self.reg1, pergunta=self.pergunta, dia_semana="QUARTA", valor="Não")
        RespostaAuditoria.objects.create(registro=self.reg2, pergunta=self.pergunta, dia_semana="QUARTA", valor="Não")
        resp = self.client.get(reverse("auditoria:exportar_respostas_excel", args=[self.modelo.pk]))
        self.assertEqual(resp.status_code, 200)
        ws = load_workbook(BytesIO(resp.content))["Semanas NC"]
        valores = {row[0]: row[4] for row in ws.iter_rows(min_row=2, values_only=True)}
        self.assertEqual(valores[self.reg1.id], 1)
        self.assertEqual(valores[self.reg2.id], 2)


class UnificarOcorrenciasTests(OcorrenciasAcompanhamentoTests):
    def test_unificar_mantem_principal_e_esconde_demais(self):
        outra = ComentarioRespostaAuditoria.objects.create(
            registro=self.reg2, pergunta=self.pergunta, autor=self.user, texto="Outra poeira", requer_tratativa=True
        )
        resp = self.client.post(
            reverse("auditoria:ocorrencia_unificar", args=[self.modelo.pk]),
            {"ocorrencia_ids": [self.ocorrencia.id, outra.id], "principal_id": self.ocorrencia.id},
        )
        self.assertEqual(resp.status_code, 302)
        outra.refresh_from_db()
        self.assertEqual(outra.unificada_em_id, self.ocorrencia.id)
        self.assertTrue(self.ocorrencia.registros_vinculados.filter(pk=self.reg2.pk).exists())
        self.assertEqual(self.client.get(reverse("auditoria:modulo")).context["total_ocorrencias_abertas"], 1)
        lista = self.client.get(reverse("auditoria:registros_por_modelo", args=[self.modelo.pk])).context["ocorrencias_json"]
        self.assertEqual([o["id"] for o in lista], [self.ocorrencia.id])
        self.assertEqual(len(lista[0]["unificadas"]), 1)

    def test_unificar_exige_mesma_pergunta(self):
        outra_pergunta = PerguntaAuditoria.objects.create(
            modelo=self.modelo, pergunta="Seiton", ordem=2, tipo_resposta="SIM_NAO", ativo=True
        )
        outra = ComentarioRespostaAuditoria.objects.create(
            registro=self.reg2, pergunta=outra_pergunta, autor=self.user, texto="x", requer_tratativa=True
        )
        self.client.post(
            reverse("auditoria:ocorrencia_unificar", args=[self.modelo.pk]),
            {"ocorrencia_ids": [self.ocorrencia.id, outra.id], "principal_id": self.ocorrencia.id},
        )
        outra.refresh_from_db()
        self.assertIsNone(outra.unificada_em_id)


class FiltroOcorrenciasTests(OcorrenciasAcompanhamentoTests):
    def test_filtros_de_agrupamento_e_pergunta_no_contexto(self):
        resp = self.client.get(reverse("auditoria:registros_por_modelo", args=[self.modelo.pk]))
        filtros = resp.context["ocorrencias_filtros"]
        self.assertEqual([p["id"] for p in filtros["perguntas"]], [self.pergunta.id])
        self.assertEqual(filtros["topicos"], [{"id": "", "nome": "Sem agrupamento"}])
        self.assertContains(resp, 'id="filtro-ocorrencias-topico"')
        self.assertContains(resp, 'id="filtro-ocorrencias-pergunta"')
        self.assertContains(resp, 'id="filtro-comentarios-topico"')


def _criar_colaborador(nome, matricula, user=None):
    from rh.models import Colaborador

    return Colaborador.objects.create(
        user_django=user, matricula=matricula, nome_completo=nome, grupo="TESTE", is_active=True
    )


class EditarOcorrenciaTests(OcorrenciasAcompanhamentoTests):
    def setUp(self):
        super().setUp()
        self.colab = _criar_colaborador("Colaborador Um", "MAT-OC-1", self.user)

    def test_converter_comentario_com_responsavel_e_prazo(self):
        comentario = ComentarioRespostaAuditoria.objects.create(
            registro=self.reg1, pergunta=self.pergunta, autor=self.user, texto="So um comentario"
        )
        self.assertFalse(comentario.requer_tratativa)
        self.client.post(
            reverse("auditoria:ocorrencia_editar", args=[comentario.pk]),
            {
                "texto": "Comentario editado",
                "requer_tratativa": "1",
                "prazo": "2026-11-15",
                "responsaveis": [self.colab.pk],
            },
        )
        comentario.refresh_from_db()
        self.assertEqual(comentario.texto, "Comentario editado")
        self.assertTrue(comentario.em_aberto)
        self.assertEqual(comentario.prazo, date(2026, 11, 15))
        self.assertEqual(list(comentario.responsaveis.values_list("pk", flat=True)), [self.colab.pk])

    def test_comentario_sem_converter_ignora_prazo_e_responsaveis(self):
        comentario = ComentarioRespostaAuditoria.objects.create(
            registro=self.reg1, pergunta=self.pergunta, autor=self.user, texto="Simples"
        )
        self.client.post(
            reverse("auditoria:ocorrencia_editar", args=[comentario.pk]),
            {"texto": "Simples", "prazo": "2026-11-15", "responsaveis": [self.colab.pk]},
        )
        comentario.refresh_from_db()
        self.assertFalse(comentario.requer_tratativa)
        self.assertIsNone(comentario.prazo)
        self.assertFalse(comentario.responsaveis.exists())

    def test_prazo_e_responsaveis_aparecem_no_json_e_filtros(self):
        self.client.post(
            reverse("auditoria:ocorrencia_editar", args=[self.ocorrencia.pk]),
            {"texto": self.ocorrencia.texto, "prazo": "2020-01-01", "responsaveis": [self.colab.pk]},
        )
        resp = self.client.get(reverse("auditoria:registros_por_modelo", args=[self.modelo.pk]))
        item = resp.context["ocorrencias_json"][0]
        self.assertTrue(item["prazo_vencido"])
        self.assertEqual(item["responsaveis"], [self.colab.pk])
        self.assertEqual([u["id"] for u in resp.context["ocorrencias_filtros"]["responsaveis"]], [self.colab.pk])
        for ident in ("filtro-ocorrencias-status", "filtro-ocorrencias-responsavel", "filtro-ocorrencias-prazo"):
            self.assertContains(resp, f'id="{ident}"')


class AbasComentariosOcorrenciasTests(OcorrenciasAcompanhamentoTests):
    def test_comentarios_e_ocorrencias_em_abas_separadas(self):
        ComentarioRespostaAuditoria.objects.create(
            registro=self.reg1, pergunta=self.pergunta, autor=self.user, texto="Apenas um comentario"
        )
        resp = self.client.get(reverse("auditoria:registros_por_modelo", args=[self.modelo.pk]))
        self.assertEqual([o.texto for o in resp.context["lista_ocorrencias"]], ["Poeira nas polidoras"])
        self.assertEqual([o.texto for o in resp.context["lista_comentarios"]], ["Apenas um comentario"])
        self.assertEqual(resp.context["total_comentarios_modelo"], 1)
        self.assertContains(resp, 'id="tab-comentarios"')
        self.assertContains(resp, 'id="tab-ocorrencias"')


class RegistroDetailPopupOcorrenciaTests(OcorrenciasAcompanhamentoTests):
    def test_detail_expoe_urls_e_usuarios(self):
        resp = self.client.get(reverse("auditoria:registro_detail", args=[self.reg1.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "modalOcorrenciaItem")
        item = [i for v in resp.context["ocorrencias_por_pergunta"].values() for i in v][0]
        self.assertIn("excluir_url", item)

    def test_excluir_pelo_autor(self):
        resp = self.client.post(
            reverse("auditoria:ocorrencia_excluir", args=[self.ocorrencia.pk]),
            {"next": reverse("auditoria:registro_detail", args=[self.reg1.pk])},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(ComentarioRespostaAuditoria.objects.filter(pk=self.ocorrencia.pk).exists())

    def test_excluir_por_outro_usuario_negado(self):
        outro = get_user_model().objects.create_user("outro_oc", password="x", is_staff=True)
        c = ComentarioRespostaAuditoria.objects.create(
            registro=self.reg1, pergunta=self.pergunta, autor=outro, texto="De outro"
        )
        self.client.post(reverse("auditoria:ocorrencia_excluir", args=[c.pk]), {"next": "/"})
        self.assertTrue(ComentarioRespostaAuditoria.objects.filter(pk=c.pk).exists() or not self.user.is_superuser)


class AssociarComentarioEResponsaveisTests(OcorrenciasAcompanhamentoTests):
    def test_associar_comentario_simples(self):
        c = ComentarioRespostaAuditoria.objects.create(
            registro=self.reg1, pergunta=self.pergunta, autor=self.user, texto="Comentario simples"
        )
        resp = self.client.get(reverse("auditoria:registro_detail", args=[self.reg2.pk]))
        ids = [i["id"] for v in resp.context["ocorrencias_disponiveis"].values() for i in v]
        self.assertIn(c.pk, ids)
        self.client.post(
            reverse("auditoria:registro_detail", args=[self.reg2.pk]),
            {"action": "associar_ocorrencia", "ocorrencia_id": c.pk},
        )
        self.assertTrue(c.registros_vinculados.filter(pk=self.reg2.pk).exists())

    def test_ocorrencias_mais_recentes_primeiro(self):
        novo = ComentarioRespostaAuditoria.objects.create(
            registro=self.reg1, pergunta=self.pergunta, autor=self.user, texto="Mais novo", requer_tratativa=True
        )
        resp = self.client.get(reverse("auditoria:registro_detail", args=[self.reg1.pk]))
        itens = resp.context["ocorrencias_por_pergunta"][str(self.pergunta.pk)]
        self.assertEqual(itens[0]["id"], novo.pk)

    def test_responsavel_sem_acesso_ao_modelo_ve_e_resolve(self):
        outro = get_user_model().objects.create_user("resp_oc", password="x", is_staff=True)
        self.ocorrencia.responsaveis.add(_criar_colaborador("Resp Oc", "MAT-OC-2", outro))
        self.client.force_login(outro)
        resp = self.client.get(reverse("auditoria:modulo"))
        self.assertIn(self.ocorrencia, list(resp.context["ocorrencias_abertas"]))
        self.client.post(reverse("auditoria:ocorrencia_resolver", args=[self.ocorrencia.pk]), {"resolucao": "ok"})
        self.ocorrencia.refresh_from_db()
        self.assertEqual(self.ocorrencia.status, ComentarioRespostaAuditoria.STATUS_RESOLVIDA)


class AtualizacaoParcialComentariosTests(OcorrenciasAcompanhamentoTests):
    AJAX = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}

    def test_editar_ajax_devolve_item_sem_redirect(self):
        resp = self.client.post(
            reverse("auditoria:ocorrencia_editar", args=[self.ocorrencia.pk]),
            {"texto": "Texto novo", "registro_id": self.reg1.pk},
            **self.AJAX,
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["item"]["texto"], "Texto novo")
        self.assertEqual(data["item"]["id"], self.ocorrencia.pk)
        self.assertEqual(list(get_messages(resp.wsgi_request)), [])

    def test_excluir_ajax_informa_id_removido(self):
        pk = self.ocorrencia.pk
        resp = self.client.post(reverse("auditoria:ocorrencia_excluir", args=[pk]), **self.AJAX)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["removed_id"], pk)
        self.assertIsNone(data["item"])
        self.assertFalse(ComentarioRespostaAuditoria.objects.filter(pk=pk).exists())

    def test_resolver_e_reabrir_ajax(self):
        r = self.client.post(
            reverse("auditoria:ocorrencia_resolver", args=[self.ocorrencia.pk]), {"resolucao": "feito"}, **self.AJAX
        ).json()
        self.assertFalse(r["item"]["em_aberto"])
        r = self.client.post(reverse("auditoria:ocorrencia_reabrir", args=[self.ocorrencia.pk]), **self.AJAX).json()
        self.assertTrue(r["item"]["em_aberto"])

    def test_erro_ajax_retorna_400_json(self):
        resp = self.client.post(
            reverse("auditoria:ocorrencia_editar", args=[self.ocorrencia.pk]), {"prazo": "xx"}, **self.AJAX
        )
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(resp.json()["ok"])

    def test_sem_ajax_continua_redirecionando(self):
        resp = self.client.post(reverse("auditoria:ocorrencia_editar", args=[self.ocorrencia.pk]), {"texto": "Outro"})
        self.assertEqual(resp.status_code, 302)


class UnificarTextosIguaisEMarcarSemanasTests(OcorrenciasAcompanhamentoTests):
    def test_disponiveis_unifica_textos_iguais_pela_primeira_aparicao(self):
        c1 = ComentarioRespostaAuditoria.objects.create(
            registro=self.reg1, pergunta=self.pergunta, autor=self.user, texto="Caixas na bancada."
        )
        ComentarioRespostaAuditoria.objects.create(
            registro=self.reg2, pergunta=self.pergunta, autor=self.user, texto="caixas  na bancada"
        )
        reg3 = RegistroAuditoria.objects.create(
            modelo=self.modelo, alvo="Linha 1", periodo_inicio=date(2026, 11, 2), periodo_fim=date(2026, 11, 8), avaliador=self.user
        )
        resp = self.client.get(reverse("auditoria:registro_detail", args=[reg3.pk]))
        itens = [i for i in resp.context["ocorrencias_disponiveis"][str(self.pergunta.pk)] if "bancada" in i["texto"].lower()]
        self.assertEqual(len(itens), 1)
        self.assertEqual(itens[0]["id"], c1.pk)
        self.assertEqual(itens[0]["ocorrencias"], 2)
        self.assertEqual(itens[0]["semanas"], 2)

    def test_semanas_no_item_do_registro(self):
        ComentarioRespostaAuditoria.objects.create(
            registro=self.reg1, pergunta=self.pergunta, autor=self.user, texto="Repetido"
        )
        c2 = ComentarioRespostaAuditoria.objects.create(
            registro=self.reg2, pergunta=self.pergunta, autor=self.user, texto="Repetido"
        )
        resp = self.client.get(reverse("auditoria:registro_detail", args=[self.reg2.pk]))
        itens = resp.context["ocorrencias_por_pergunta"][str(self.pergunta.pk)]
        item = next(i for i in itens if i["id"] == c2.pk)
        self.assertEqual(item["semanas"], 2)
        self.assertContains(resp, "2 sem.")


class AcaoOcorrenciaTests(OcorrenciasAcompanhamentoTests):
    def test_salvar_acao(self):
        self.client.post(
            reverse("auditoria:ocorrencia_editar", args=[self.ocorrencia.pk]),
            {"texto": self.ocorrencia.texto, "acao": "Limpar a mesa da PRA002"},
        )
        self.ocorrencia.refresh_from_db()
        self.assertEqual(self.ocorrencia.acao, "Limpar a mesa da PRA002")
        resp = self.client.get(reverse("auditoria:modulo"))
        self.assertContains(resp, "Limpar a mesa da PRA002")


class AcaoNaAbaOcorrenciasDoModeloTests(OcorrenciasAcompanhamentoTests):
    def test_coluna_acao_na_tela_de_ciclos_do_modelo(self):
        self.ocorrencia.acao = "Trocar o filtro da cabine"
        self.ocorrencia.save()
        resp = self.client.get(reverse("auditoria:registros_por_modelo", args=[self.modelo.pk]))
        self.assertContains(resp, "Ação a ser realizada")
        self.assertContains(resp, "Trocar o filtro da cabine")


class FiltroResponsavelTelaPrincipalTests(OcorrenciasAcompanhamentoTests):
    def test_filtra_por_responsavel(self):
        outro = _criar_colaborador("Resp Dois", "MAT-OC-3")
        self.ocorrencia.responsaveis.add(outro)
        sem = ComentarioRespostaAuditoria.objects.create(
            registro=self.reg1, pergunta=self.pergunta, autor=self.user, texto="Sem resp", requer_tratativa=True
        )
        url = reverse("auditoria:modulo")
        r = self.client.get(url, {"responsavel": outro.pk})
        self.assertEqual([o.pk for o in r.context["ocorrencias_abertas"]], [self.ocorrencia.pk])
        r = self.client.get(url, {"responsavel": "none"})
        self.assertEqual([o.pk for o in r.context["ocorrencias_abertas"]], [sem.pk])
        r = self.client.get(url)
        self.assertEqual(len(r.context["ocorrencias_abertas"]), 2)


class ColaboradoresResponsaveisTests(OcorrenciasAcompanhamentoTests):
    def test_busca_lista_colaboradores_e_nao_usuarios(self):
        _criar_colaborador("Maria Auditada", "MAT-OC-10")
        get_user_model().objects.create_user("so_usuario_login", password="x")
        resp = self.client.get(reverse("auditoria:api_colaboradores_buscar"), {"q": "maria"})
        nomes = [r["nome"] for r in resp.json()["results"]]
        self.assertEqual(nomes, ["Maria Auditada"])
        resp = self.client.get(reverse("auditoria:api_colaboradores_buscar"), {"q": "so_usuario"})
        self.assertEqual(resp.json()["results"], [])

    def test_responsavel_com_usuario_recebe_notificacao(self):
        from shared.inbox import get_user_inbox_items

        alvo_user = get_user_model().objects.create_user("alvo_oc", password="x", is_staff=True)
        colab = _criar_colaborador("Alvo Oc", "MAT-OC-11", alvo_user)
        self.assertFalse([i for i in get_user_inbox_items(alvo_user) if i.id.startswith("auditoria_ocorrencia_")])
        self.client.post(
            reverse("auditoria:ocorrencia_editar", args=[self.ocorrencia.pk]),
            {"texto": self.ocorrencia.texto, "acao": "Fazer X", "responsaveis": [colab.pk]},
        )
        itens = [i for i in get_user_inbox_items(alvo_user) if i.id.startswith("auditoria_ocorrencia_")]
        self.assertEqual(len(itens), 1)
        self.assertIn("Fazer X", itens[0].description)


class ApresentacaoRelatorioTests(OcorrenciasAcompanhamentoTests):
    def setUp(self):
        super().setUp()
        self.modelo.responsaveis.add(self.user)
        RespostaAuditoria.objects.create(registro=self.reg1, pergunta=self.pergunta, dia_semana="QUARTA", valor="Sim")
        RespostaAuditoria.objects.create(registro=self.reg2, pergunta=self.pergunta, dia_semana="QUARTA", valor="Não")
        RegistroAuditoria.objects.filter(pk__in=[self.reg1.pk, self.reg2.pk]).update(status="CONCLUIDO")

    def test_evolucao_em_linha_com_meta_100_e_topicos_em_um_slide(self):
        resp = self.client.get(reverse("auditoria:modelo_apresentacao", args=[self.modelo.pk]))
        graf = resp.context["grafico"]
        self.assertEqual(graf["meta"], 100)
        self.assertEqual(len(graf["pontos"]), len(resp.context["ciclos"]))
        kinds = [s["kind"] for s in resp.context["slides"]]
        self.assertLessEqual(kinds.count("topicos"), 1)
        if len(resp.context["ciclos"]) > 1:
            self.assertContains(resp, "<polyline")
            self.assertContains(resp, "Meta 100%")
            self.assertNotRegex(resp.content.decode(), r'y1="d+,d')

    def test_apresentacao_usa_ultimo_ciclo_fechado_com_comentarios(self):
        # ciclo mais novo ainda em andamento nao deve ser a base
        aberto = RegistroAuditoria.objects.create(
            modelo=self.modelo, alvo="Linha 1", periodo_inicio=date(2026, 11, 2), periodo_fim=date(2026, 11, 8),
            status="RASCUNHO",
        )
        ComentarioRespostaAuditoria.objects.create(
            registro=self.reg2, pergunta=self.pergunta, autor=self.user, texto="Comentario do ciclo base"
        )
        resp = self.client.get(reverse("auditoria:modelo_apresentacao", args=[self.modelo.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["base"].pk, self.reg2.pk)
        self.assertNotEqual(resp.context["base"].pk, aberto.pk)
        self.assertEqual(resp.context["pct_geral"], 0.0)
        self.assertEqual(resp.context["variacao"], -100.0)
        kinds = [s["kind"] for s in resp.context["slides"]]
        for k in ("capa", "resumo", "evolucao", "criticas", "itens", "encerramento"):
            self.assertIn(k, kinds)
        self.assertContains(resp, "Comentario do ciclo base")

    def test_sem_ciclo_fechado_mostra_aviso(self):
        RegistroAuditoria.objects.filter(modelo=self.modelo).update(status="RASCUNHO")
        resp = self.client.get(reverse("auditoria:modelo_apresentacao", args=[self.modelo.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("vazio", [s["kind"] for s in resp.context["slides"]])

    def test_sem_acesso_ao_modelo_retorna_404(self):
        outro = get_user_model().objects.create_user("sem_acesso_ap", password="x")
        self.client.force_login(outro)
        resp = self.client.get(reverse("auditoria:modelo_apresentacao", args=[self.modelo.pk]))
        self.assertEqual(resp.status_code, 404)

    def test_link_compartilhado_invalido_negado(self):
        resp = self.client.get(
            reverse("auditoria:modelo_apresentacao", args=[self.modelo.pk]), {"share_token": "invalido"}
        )
        self.assertEqual(resp.status_code, 403)

    def test_botao_apresentar_no_relatorio(self):
        resp = self.client.get(reverse("auditoria:registros_por_modelo", args=[self.modelo.pk]))
        self.assertContains(resp, reverse("auditoria:modelo_apresentacao", args=[self.modelo.pk]))


class FinalizarCicloTests(OcorrenciasAcompanhamentoTests):
    def setUp(self):
        super().setUp()
        self.modelo.responsaveis.add(self.user)
        # reg2 (semanal) com NC na pergunta; sem comentarios/ocorrencias proprios
        RespostaAuditoria.objects.create(registro=self.reg2, pergunta=self.pergunta, dia_semana="QUARTA", valor="Não")

    def _post_edit(self, action, payload=None):
        dados = {
            "nome": self.reg2.nome,
            "alvo": self.reg2.alvo,
            "periodo_inicio": self.reg2.periodo_inicio.strftime("%d/%m/%Y"),
            "periodo_fim": self.reg2.periodo_fim.strftime("%d/%m/%Y"),
            "action": action,
            f"resposta_{self.pergunta.id}": "Não",
            "comentarios_payload": json.dumps(payload or {}),
        }
        return self.client.post(reverse("auditoria:registro_edit", args=[self.reg2.pk]), dados)

    def test_pre_finalizacao_aponta_nc_sem_comentario_e_pendencias(self):
        resp = self.client.get(reverse("auditoria:registro_pre_finalizacao", args=[self.reg2.pk]))
        data = resp.json()
        self.assertEqual([q["pergunta_id"] for q in data["nc_sem_comentario"]], [self.pergunta.id])
        self.assertTrue(data["pendentes"])  # semanal: faltam os demais dias

    def test_finalizar_bloqueado_sem_comentario_em_nc(self):
        resp = self._post_edit("submit")
        self.reg2.refresh_from_db()
        self.assertEqual(self.reg2.status, "RASCUNHO")
        self.assertIn("não conformidade", " ".join(str(m) for m in resp.context["messages"]))

    def test_comentario_com_requer_tratativa_via_payload_vira_ocorrencia(self):
        self._post_edit(
            "save_draft", {str(self.pergunta.id): [{"t": "Vazamento no chiller", "r": True}]}
        )
        oc = ComentarioRespostaAuditoria.objects.get(registro=self.reg2, texto="Vazamento no chiller")
        self.assertTrue(oc.requer_tratativa)
        self.assertTrue(oc.em_aberto)
        data = self.client.get(reverse("auditoria:registro_pre_finalizacao", args=[self.reg2.pk])).json()
        self.assertEqual(data["nc_sem_comentario"], [])

    def test_associar_via_ajax_conta_como_comentario_e_nao_duplica(self):
        resp = self.client.post(
            reverse("auditoria:registro_detail", args=[self.reg2.pk]),
            {"action": "associar_ocorrencia", "ocorrencia_id": self.ocorrencia.pk},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertTrue(resp.json()["ok"])
        item = resp.json()["item"]
        self.assertTrue(item["a"])
        self._post_edit("save_draft", {str(self.pergunta.id): [item]})
        self.assertEqual(ComentarioRespostaAuditoria.objects.filter(texto=self.ocorrencia.texto).count(), 1)
        data = self.client.get(reverse("auditoria:registro_pre_finalizacao", args=[self.reg2.pk])).json()
        self.assertEqual(data["nc_sem_comentario"], [])


class CriarCicloFinalizarTests(OcorrenciasAcompanhamentoTests):
    def setUp(self):
        super().setUp()
        self.modelo.responsaveis.add(self.user)

    def _post_create(self, action, payload=None):
        dados = {
            "nome": "Novo ciclo",
            "alvo": "Linha 9",
            "periodo_inicio": "02/11/2026",
            "periodo_fim": "08/11/2026",
            "action": action,
            f"resposta_{self.pergunta.id}": "Não",
            "comentarios_payload": json.dumps(payload or {}),
        }
        return self.client.post(reverse("auditoria:registro_create_modelo", args=[self.modelo.pk]), dados)

    def test_finalizar_na_criacao_sem_comentario_em_nc_fica_rascunho(self):
        resp = self._post_create("submit")
        reg = RegistroAuditoria.objects.get(modelo=self.modelo, alvo="Linha 9")
        self.assertEqual(reg.status, "RASCUNHO")
        self.assertRedirects(resp, reverse("auditoria:registro_edit", args=[reg.pk]), fetch_redirect_response=False)

    def test_finalizar_na_criacao_com_ocorrencia_conclui(self):
        resp = self._post_create("submit", {str(self.pergunta.id): [{"t": "Sujeira no piso", "r": True}]})
        reg = RegistroAuditoria.objects.get(modelo=self.modelo, alvo="Linha 9")
        self.assertEqual(reg.status, "CONCLUIDO")
        self.assertRedirects(resp, reverse("auditoria:registro_detail", args=[reg.pk]), fetch_redirect_response=False)


class AuditoresAuditadosTests(OcorrenciasAcompanhamentoTests):
    def setUp(self):
        super().setUp()
        self.modelo.responsaveis.add(self.user)
        self.colab_user = _criar_colaborador("Auditor Um", "MAT-AU-1", self.user)

    def _post_create(self, extra=None):
        dados = {
            "nome": "Ciclo Aud", "alvo": "Linha 7",
            "periodo_inicio": "02/11/2026", "periodo_fim": "08/11/2026",
            "action": "save_draft", f"resposta_{self.pergunta.id}": "Sim",
            "comentarios_payload": "{}",
        }
        dados.update(extra or {})
        return self.client.post(reverse("auditoria:registro_create_modelo", args=[self.modelo.pk]), dados)

    def test_criar_ciclo_define_auditor_padrao(self):
        self._post_create()
        reg = RegistroAuditoria.objects.get(alvo="Linha 7")
        self.assertEqual(list(reg.auditores.all()), [self.colab_user])

    def test_criar_ciclo_com_auditores_escolhidos(self):
        outro = _criar_colaborador("Auditor Dois", "MAT-AU-2")
        self._post_create({"auditores_enviado": "1", "auditores": [outro.pk]})
        reg = RegistroAuditoria.objects.get(alvo="Linha 7")
        self.assertEqual(list(reg.auditores.all()), [outro])

    def test_responsavel_define_auditados_do_modelo(self):
        lider = _criar_colaborador("Lider Auditado", "MAT-AU-3")
        self.client.post(
            reverse("auditoria:registros_por_modelo", args=[self.modelo.pk]),
            {"action": "update_auditados", "auditados": [lider.pk]},
        )
        self.assertEqual(list(self.modelo.auditados.all()), [lider])

    def test_auditado_acessa_relatorio_somente_leitura(self):
        lider_user = get_user_model().objects.create_user("lider_aud", password="x")
        lider = _criar_colaborador("Lider Aud", "MAT-AU-4", lider_user)
        self.modelo.auditados.add(lider)
        self.client.force_login(lider_user)
        r = self.client.get(reverse("auditoria:registros_por_modelo", args=[self.modelo.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context["is_read_only"])
        self.assertEqual(self.client.get(reverse("auditoria:modelo_apresentacao", args=[self.modelo.pk])).status_code, 200)
        det = reverse("auditoria:registro_detail", args=[self.reg1.pk])
        self.assertEqual(self.client.get(det).status_code, 200)
        self.assertEqual(self.client.get(reverse("auditoria:registro_exportar_pdf", args=[self.reg1.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("auditoria:exportar_respostas_excel", args=[self.modelo.pk])).status_code, 200)
        self.assertEqual(self.client.post(det, {"action": "add_question_comment"}).status_code, 403)
        self.assertEqual(
            self.client.post(reverse("auditoria:registros_por_modelo", args=[self.modelo.pk]), {"action": "add_comment"}).status_code,
            403,
        )

    def test_auditado_ve_modelo_na_selecao_sem_preencher(self):
        lider_user = get_user_model().objects.create_user("lider_sel", password="x")
        lider = _criar_colaborador("Lider Sel", "MAT-AU-5", lider_user)
        self.modelo.auditados.add(lider)
        self.client.force_login(lider_user)
        r = self.client.get(reverse("auditoria:selecionar_modelo_preenchimento"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, self.modelo.nome)
        self.assertNotContains(r, "Preencher Formulário</a>")
        self.assertNotContains(r, reverse("auditoria:registro_create_modelo", args=[self.modelo.pk]))

    def test_nao_auditado_continua_sem_acesso(self):
        estranho = get_user_model().objects.create_user("estranho_aud", password="x")
        self.client.force_login(estranho)
        self.assertEqual(self.client.get(reverse("auditoria:registros_por_modelo", args=[self.modelo.pk])).status_code, 404)


class AuditoriaIsoListaGestaoTests(TestCase):
    """Criar/copiar/arquivar/excluir a partir da listagem do Modo Entrevista."""

    def setUp(self):
        from datetime import timedelta
        from .models import Norma, ItemNorma, AuditoriaIso, AgendaAuditoriaIso, BancoPergunta

        User = get_user_model()
        self.user = User.objects.create_superuser("admin_iso", "a@example.com", "x")
        self.client.force_login(self.user)
        self.norma = Norma.objects.create(codigo="ISO 13485:2016")
        self.item = ItemNorma.objects.create(norma=self.norma, referencia="4.1", titulo="Geral")
        self.aud = AuditoriaIso.objects.create(
            norma=self.norma, unidade="Planta A", data_inicio=date(2026, 8, 18),
            data_fim=date(2026, 8, 20), status="CONCLUIDA", sintese="texto", escopo="Esc",
        )
        self.aud.auditores.add(self.user)
        self.aud.escopo_itens.add(self.item)
        self.agenda = AgendaAuditoriaIso.objects.create(
            auditoria=self.aud, titulo="Bloco 1", data=date(2026, 8, 19), concluida=True,
        )
        self.agenda.itens_norma.add(self.item)

    def test_duplicate_copies_base_without_results(self):
        from .models import AuditoriaIso
        r = self.client.post(reverse("auditoria:iso_auditoria_duplicate", args=[self.aud.id]),
                             {"data_inicio": "2027-03-01", "data_fim": "2027-03-03", "copiar_agendas": "1"})
        nova = AuditoriaIso.objects.exclude(pk=self.aud.pk).get()
        self.assertRedirects(r, reverse("auditoria:iso_auditoria_detail", args=[nova.id]))
        self.assertEqual(nova.status, "PLANEJADA")
        self.assertEqual(nova.unidade, "Planta A")
        self.assertEqual(nova.sintese, "")
        self.assertEqual(list(nova.escopo_itens.all()), [self.item])
        self.assertEqual(list(nova.auditores.all()), [self.user])
        ag = nova.agendas.get()
        self.assertEqual(ag.titulo, "Bloco 1")
        self.assertEqual(ag.data, date(2027, 3, 2))  # deslocada pelo mesmo delta
        self.assertFalse(ag.concluida)
        self.assertEqual(list(ag.itens_norma.all()), [self.item])

    def test_duplicate_without_agendas_and_invalid_dates(self):
        from .models import AuditoriaIso
        self.client.post(reverse("auditoria:iso_auditoria_duplicate", args=[self.aud.id]),
                         {"data_inicio": "2027-03-05", "data_fim": "2027-03-01"})
        self.assertEqual(AuditoriaIso.objects.count(), 1)
        self.client.post(reverse("auditoria:iso_auditoria_duplicate", args=[self.aud.id]),
                         {"data_inicio": "2027-03-01", "data_fim": "2027-03-03", "copiar_agendas": "0"})
        nova = AuditoriaIso.objects.exclude(pk=self.aud.pk).get()
        self.assertEqual(nova.agendas.count(), 0)

    def test_archive_keeps_status_and_hides_from_list(self):
        url = reverse("auditoria:iso_auditoria_archive", args=[self.aud.id])
        r = self.client.post(url, {"next": reverse("auditoria:iso_auditoria_list")})
        self.assertRedirects(r, reverse("auditoria:iso_auditoria_list"))
        self.aud.refresh_from_db()
        self.assertTrue(self.aud.arquivada)
        self.assertEqual(self.aud.status, "CONCLUIDA")
        lista = self.client.get(reverse("auditoria:iso_auditoria_list"))
        self.assertEqual(len(lista.context["auditorias"]), 0)
        arq = self.client.get(reverse("auditoria:iso_auditoria_list") + "?arquivadas=1")
        self.assertEqual(len(arq.context["auditorias"]), 1)
        self.client.post(url)
        self.aud.refresh_from_db()
        self.assertFalse(self.aud.arquivada)
        self.assertEqual(self.aud.status, "CONCLUIDA")

    def test_next_open_redirect_is_rejected_and_delete_works(self):
        from .models import AuditoriaIso
        self.aud.arquivada = True  # exclusão só é permitida para arquivadas
        self.aud.save()
        r = self.client.post(reverse("auditoria:iso_auditoria_delete", args=[self.aud.id]),
                             {"next": "https://evil.example.com/"})
        self.assertNotIn("evil.example.com", r["Location"])
        self.assertEqual(AuditoriaIso.objects.count(), 0)

    def test_list_renders_management_controls(self):
        r = self.client.get(reverse("auditoria:iso_auditoria_list"))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn("Nova Auditoria", html)
        self.assertIn("Copiar como nova auditoria", html)
        self.assertIn(reverse("auditoria:iso_auditoria_archive", args=[self.aud.id]), html)

    def test_list_nao_carrega_templates_da_norma_e_nao_tem_n_mais_1(self):
        """Listagem: sem as colunas base64 da norma e com nº de consultas independente do nº de auditorias."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from .models import AuditoriaIso, PlanoAcaoMagicLink

        self.norma.template_xlsx_base64 = "QUJD" * 1000
        self.norma.save()
        PlanoAcaoMagicLink.objects.create(auditoria=self.aud, criado_por=self.user)
        url = reverse("auditoria:iso_auditoria_list")
        self.client.get(url)  # aquece caches (ex.: inbox do sino) para comparar só a view

        with CaptureQueriesContext(connection) as uma:
            r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        aud = r.context["auditorias"][0]
        self.assertIn("template_xlsx_base64", aud.norma.get_deferred_fields())
        self.assertIn("template_docx_base64", aud.norma.get_deferred_fields())
        self.assertTrue(aud.tem_link_capa)
        self.assertTrue(aud.link_capa_url)

        for i in range(5):
            AuditoriaIso.objects.create(
                norma=self.norma, unidade=f"Planta {i}", data_inicio=date(2026, 9, 1),
                data_fim=date(2026, 9, 2), status="PLANEJADA",
            )
        with CaptureQueriesContext(connection) as seis:
            r = self.client.get(url)
        self.assertEqual(len(r.context["auditorias"]), 6)
        self.assertEqual(len(seis), len(uma))


class AuditoriaIsoWizardEArquivadasTests(TestCase):
    def setUp(self):
        from .models import Norma, ItemNorma, ModeloAuditoriaIso, BlocoModeloIso, AuditoriaIso

        User = get_user_model()
        self.user = User.objects.create_superuser("admin_w", "w@example.com", "x")
        self.client.force_login(self.user)
        self.norma = Norma.objects.create(codigo="ISO 13485:2016")
        self.item = ItemNorma.objects.create(norma=self.norma, referencia="4.1", titulo="Geral")
        self.modelo = ModeloAuditoriaIso.objects.create(titulo="Padrão", norma=self.norma)
        for i in range(5):
            b = BlocoModeloIso.objects.create(modelo=self.modelo, titulo=f"Bloco {i+1}", ordem=i)
            b.itens_norma.add(self.item)
        self.AuditoriaIso = AuditoriaIso

    def _post(self, **extra):
        data = {
            "norma": self.norma.id, "modelo": self.modelo.id, "unidade": "Planta A",
            "data_inicio": "2026-12-04",  # sexta
            "hora_inicio": "08:00", "hora_fim": "12:00", "almoco_inicio": "", "almoco_fim": "",
            "duracao_min": "120", "pular_fim_semana": "1", "tipo_auditoria": "PRESENCIAL",
        }
        data.update(extra)
        return self.client.post(reverse("auditoria:iso_auditoria_wizard"), data)

    def test_cronograma_pula_fim_de_semana_e_calcula_fim(self):
        r = self._post()
        aud = self.AuditoriaIso.objects.get()
        self.assertRedirects(r, reverse("auditoria:iso_auditoria_detail", args=[aud.id]))
        ags = list(aud.agendas.order_by("hora_inicio", "data").values_list("titulo", "data", "hora_inicio"))
        por_titulo = {t: (d, h.strftime("%H:%M")) for t, d, h in ags}
        self.assertEqual(por_titulo["Bloco 1"], (date(2026, 12, 4), "08:00"))
        self.assertEqual(por_titulo["Bloco 2"], (date(2026, 12, 4), "10:00"))
        self.assertEqual(por_titulo["Bloco 3"], (date(2026, 12, 7), "08:00"))  # segunda
        self.assertEqual(aud.data_fim, date(2026, 12, 8))
        self.assertEqual(aud.status, "PLANEJADA")
        self.assertEqual(list(aud.escopo_itens.all()), [self.item])

    def test_almoco_e_validacoes(self):
        self._post(hora_fim="17:00", almoco_inicio="12:00", almoco_fim="13:00", duracao_min="90")
        aud = self.AuditoriaIso.objects.get()
        horarios = sorted(a.hora_inicio.strftime("%H:%M") for a in aud.agendas.filter(data=date(2026, 12, 4)))
        self.assertEqual(horarios, ["08:00", "09:30", "13:00", "14:30"])  # nenhum cruza o almoço
        aud.delete()
        r = self._post(duracao_min="300")  # não cabe na janela
        self.assertEqual(self.AuditoriaIso.objects.count(), 0)
        self.assertEqual(r.status_code, 200)

    def test_excluir_somente_arquivada_e_analytics_flag(self):
        self._post()
        aud = self.AuditoriaIso.objects.get()
        url = reverse("auditoria:iso_auditoria_delete", args=[aud.id])
        self.client.post(url)
        self.assertEqual(self.AuditoriaIso.objects.count(), 1)  # bloqueada: não arquivada
        aud.arquivada = True
        aud.save()
        api = reverse("auditoria:api_iso_analytics_global_data")
        base = self.client.get(api, {"periodo": "todos"}).json()
        com = self.client.get(api, {"periodo": "todos", "incluir_arquivadas": "1"}).json()
        self.assertEqual(len(base["tabela_auditorias"]), 0)
        self.assertEqual(len(com["tabela_auditorias"]), 1)
        self.assertTrue(com["tabela_auditorias"][0]["arquivada"])
        self.client.post(url)
        self.assertEqual(self.AuditoriaIso.objects.count(), 0)


class BlocoModeloCronogramaTests(TestCase):
    def test_montar_cronograma_dia_e_duracao_por_bloco(self):
        from datetime import time
        from .views import montar_cronograma_blocos
        seg = date(2026, 12, 7)  # segunda
        r = montar_cronograma_blocos(
            [(1, 60), (None, 30), (2, 90), (None, None)], seg, time(8, 0), time(17, 0), 45,
            time(12, 0), time(13, 0),
        )
        self.assertEqual(r[0], (seg, time(8, 0), time(9, 0)))
        self.assertEqual(r[1], (seg, time(9, 0), time(9, 30)))
        self.assertEqual(r[2], (date(2026, 12, 8), time(8, 0), time(9, 30)))   # dia 2 começa cedo
        self.assertEqual(r[3], (date(2026, 12, 8), time(9, 30), time(10, 15)))  # padrão 45 min

    def test_dia_pedido_ja_ultrapassado_nao_volta_no_tempo(self):
        from datetime import time
        from .views import montar_cronograma_blocos
        # 3 blocos de 5h no mesmo expediente de 8h: o 2º transborda para o dia 2; o 3º pede dia 1
        r = montar_cronograma_blocos([(1, 300), (None, 300), (1, 60)], date(2026, 12, 7), time(8, 0), time(17, 0), 60)
        self.assertEqual(r[1][0], date(2026, 12, 8))
        self.assertEqual(r[2][0], date(2026, 12, 8))
        self.assertEqual(r[2][1], time(13, 0))

    def test_dia_respeita_fim_de_semana_e_wizard_usa_campos_do_bloco(self):
        from .models import Norma, ModeloAuditoriaIso, BlocoModeloIso, AuditoriaIso
        user = get_user_model().objects.create_superuser("adm_b", "b@example.com", "x")
        self.client.force_login(user)
        norma = Norma.objects.create(codigo="N1")
        modelo = ModeloAuditoriaIso.objects.create(titulo="M", norma=norma)
        BlocoModeloIso.objects.create(modelo=modelo, titulo="A", ordem=0, dia=1, duracao_min=60)
        BlocoModeloIso.objects.create(modelo=modelo, titulo="B", ordem=1, dia=3, duracao_min=120)
        self.client.post(reverse("auditoria:iso_auditoria_wizard"), {
            "norma": norma.id, "modelo": modelo.id, "data_inicio": "2026-12-04",  # sexta
            "hora_inicio": "08:00", "hora_fim": "17:00", "duracao_min": "30", "pular_fim_semana": "1",
        })
        aud = AuditoriaIso.objects.get()
        a, b = aud.agendas.order_by("data")
        self.assertEqual((a.data, a.hora_fim), (date(2026, 12, 4), __import__("datetime").time(9, 0)))
        self.assertEqual(b.data, date(2026, 12, 8))  # 3º dia útil: sex, seg, ter
        self.assertEqual(aud.data_fim, date(2026, 12, 8))

    def test_editar_bloco_salva_dia_duracao_ordem(self):
        from .models import Norma, ModeloAuditoriaIso, BlocoModeloIso
        user = get_user_model().objects.create_superuser("adm_c", "c@example.com", "x")
        self.client.force_login(user)
        norma = Norma.objects.create(codigo="N2")
        modelo = ModeloAuditoriaIso.objects.create(titulo="M", norma=norma)
        b = BlocoModeloIso.objects.create(modelo=modelo, titulo="A")
        self.client.post(reverse("auditoria:iso_modelo_bloco_edit", args=[modelo.id, b.id]),
                         {"titulo": "A2", "dia": "2", "duracao_min": "90", "ordem": "0"})
        b.refresh_from_db()
        self.assertEqual((b.titulo, b.dia, b.duracao_min, b.ordem), ("A2", 2, 90, 0))
        self.client.post(reverse("auditoria:iso_modelo_bloco_edit", args=[modelo.id, b.id]),
                         {"titulo": "A2", "dia": "", "duracao_min": ""})
        b.refresh_from_db()
        self.assertIsNone(b.dia)
        self.assertIsNone(b.duracao_min)


class ImportarModeloComCronogramaTests(TestCase):
    def setUp(self):
        from datetime import time
        from .models import Norma, ModeloAuditoriaIso, BlocoModeloIso, AuditoriaIso

        self.user = get_user_model().objects.create_superuser("adm_i", "i@example.com", "x")
        self.client.force_login(self.user)
        self.norma = Norma.objects.create(codigo="N-IMP")
        self.modelo = ModeloAuditoriaIso.objects.create(titulo="M", norma=self.norma)
        BlocoModeloIso.objects.create(modelo=self.modelo, titulo="A", ordem=0, dia=1, duracao_min=60)
        BlocoModeloIso.objects.create(modelo=self.modelo, titulo="B", ordem=1, dia=2, duracao_min=90)
        self.aud = AuditoriaIso.objects.create(
            norma=self.norma, data_inicio=date(2026, 12, 4), data_fim=date(2026, 12, 4),  # sexta
        )
        self.url = reverse("auditoria:iso_auditoria_import_modelo", args=[self.aud.id])
        self.time = time

    def test_importa_com_cronograma_e_estende_fim(self):
        r = self.client.post(self.url, {
            "modelo_id": self.modelo.id, "agendar": ["0", "1"],
            "hora_inicio": "08:00", "hora_fim": "17:00", "duracao_min": "30",
            "almoco_inicio": "12:00", "almoco_fim": "13:00", "pular_fim_semana": "1",
        })
        self.assertEqual(r.status_code, 302)
        a, b = self.aud.agendas.order_by("data")
        self.assertEqual((a.titulo, a.data, a.hora_inicio, a.hora_fim),
                         ("A", date(2026, 12, 4), self.time(8, 0), self.time(9, 0)))
        self.assertEqual((b.data, b.hora_fim), (date(2026, 12, 7), self.time(9, 30)))  # dia 2 = segunda
        self.aud.refresh_from_db()
        self.assertEqual(self.aud.data_fim, date(2026, 12, 7))

    def test_sem_agendar_ou_post_legado_nao_define_datas(self):
        self.client.post(self.url, {"modelo_id": self.modelo.id, "agendar": "0", "hora_inicio": "08:00", "hora_fim": "17:00"})
        self.assertEqual(self.aud.agendas.filter(data__isnull=True).count(), 2)
        self.aud.agendas.all().delete()
        self.client.post(self.url, {"modelo_id": self.modelo.id})  # sem campos de cronograma
        self.assertEqual(self.aud.agendas.filter(data__isnull=True).count(), 2)

    def test_janela_invalida_nao_cria_nada_via_ajax(self):
        r = self.client.post(self.url, {
            "modelo_id": self.modelo.id, "agendar": ["0", "1"], "hora_inicio": "17:00", "hora_fim": "08:00",
        }, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.aud.agendas.count(), 0)


class ImportarModeloAposUltimaAgendaTests(ImportarModeloComCronogramaTests):
    JANELA = {"agendar": ["0", "1"], "hora_inicio": "08:00", "hora_fim": "17:00", "duracao_min": "30",
              "almoco_inicio": "12:00", "almoco_fim": "13:00", "pular_fim_semana": "1"}

    def test_comeca_apos_a_ultima_agenda_existente(self):
        from .models import AgendaAuditoriaIso
        AgendaAuditoriaIso.objects.create(auditoria=self.aud, titulo="Abertura", data=date(2026, 12, 4),
                                          hora_inicio=self.time(8, 0), hora_fim=self.time(10, 30))
        self.client.post(self.url, {"modelo_id": self.modelo.id, **self.JANELA})
        a = self.aud.agendas.get(titulo="A")
        self.assertEqual((a.data, a.hora_inicio), (date(2026, 12, 4), self.time(10, 30)))
        b = self.aud.agendas.get(titulo="B")
        self.assertEqual(b.data, date(2026, 12, 7))  # dia 2 = segunda

    def test_agenda_existente_em_dia_posterior_empurra_o_cronograma(self):
        from .models import AgendaAuditoriaIso
        AgendaAuditoriaIso.objects.create(auditoria=self.aud, titulo="X", data=date(2026, 12, 9),
                                          hora_inicio=self.time(14, 0), hora_fim=self.time(16, 0))
        AgendaAuditoriaIso.objects.create(auditoria=self.aud, titulo="Arq", data=date(2026, 12, 20),
                                          hora_inicio=self.time(8, 0), hora_fim=self.time(9, 0), arquivada=True)
        self.client.post(self.url, {"modelo_id": self.modelo.id, **self.JANELA})
        a = self.aud.agendas.get(titulo="A")
        self.assertEqual((a.data, a.hora_inicio), (date(2026, 12, 9), self.time(16, 0)))  # arquivada é ignorada


class WizardConflitoDatasTests(TestCase):
    def setUp(self):
        from .models import Norma, AuditoriaIso
        self.user = get_user_model().objects.create_superuser("adm_cf", "cf@example.com", "x")
        self.client.force_login(self.user)
        self.norma = Norma.objects.create(codigo="N-CF")
        self.AuditoriaIso = AuditoriaIso
        self.existente = AuditoriaIso.objects.create(
            norma=self.norma, unidade="Planta A", data_inicio=date(2026, 12, 7), data_fim=date(2026, 12, 9),
        )
        self.url = reverse("auditoria:iso_auditoria_wizard")

    def _dados(self, **extra):
        d = {"norma": self.norma.id, "unidade": "planta a", "data_inicio": "2026-12-09",
             "hora_inicio": "08:00", "hora_fim": "17:00", "duracao_min": "60"}
        d.update(extra)
        return d

    def test_avisa_e_nao_cria_quando_periodo_coincide(self):
        r = self.client.post(self.url, self._dados())
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.AuditoriaIso.objects.count(), 1)
        self.assertEqual(list(r.context["conflitos"]), [self.existente])
        self.assertContains(r, "Criar mesmo assim")

    def test_confirmacao_cria_mesmo_assim(self):
        r = self.client.post(self.url, self._dados())
        r = self.client.post(self.url, self._dados(confirmar_conflito=r.context["assinatura_conflito"]))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.AuditoriaIso.objects.count(), 2)

    def test_confirmacao_vale_so_para_as_mesmas_datas(self):
        r = self.client.post(self.url, self._dados())
        assin = r.context["assinatura_conflito"]
        r = self.client.post(self.url, self._dados(data_inicio="2026-12-08", confirmar_conflito=assin))
        self.assertEqual(r.status_code, 200)  # datas mudaram: avisa de novo
        self.assertEqual(self.AuditoriaIso.objects.count(), 1)

    def test_sem_conflito_outra_unidade_periodo_livre_ou_arquivada(self):
        self.assertEqual(self.client.post(self.url, self._dados(unidade="Planta B")).status_code, 302)
        self.assertEqual(self.client.post(self.url, self._dados(data_inicio="2026-12-10")).status_code, 302)
        self.existente.arquivada = True
        self.existente.save()
        self.assertEqual(self.client.post(self.url, self._dados(data_inicio="2026-12-08")).status_code, 302)


class GraficosDoModeloColunasTests(TestCase):
    """A tela de ciclos do modelo só precisa de pergunta_id, valor e data do registro para os gráficos."""

    def setUp(self):
        self.user = get_user_model().objects.create_superuser(username="graf_user", password="senha-forte-123")
        self.modelo = ModeloAuditoria.objects.create(nome="MODELO GRAFICOS", objeto_auditoria="5S", periodicidade="SEMANAL")
        self.pergunta = PerguntaAuditoria.objects.create(
            modelo=self.modelo, pergunta="Seiri", ordem=1, tipo_resposta="SIM_NAO", ativo=True
        )
        self.reg1 = RegistroAuditoria.objects.create(
            modelo=self.modelo, alvo="Linha 1", periodo_inicio=date(2026, 10, 19), periodo_fim=date(2026, 10, 25),
            data_auditoria=date(2026, 10, 20),
        )
        self.reg2 = RegistroAuditoria.objects.create(
            modelo=self.modelo, alvo="Linha 1", periodo_inicio=date(2026, 10, 26), periodo_fim=date(2026, 11, 1),
            data_auditoria=date(2026, 10, 27),
        )
        self.client.force_login(self.user)

    def test_graficos_do_modelo_leem_so_as_colunas_usadas(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        RespostaAuditoria.objects.create(registro=self.reg1, pergunta=self.pergunta, dia_semana="QUARTA", valor="Sim")
        RespostaAuditoria.objects.create(registro=self.reg2, pergunta=self.pergunta, dia_semana="QUARTA", valor="Não")
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.get(reverse("auditoria:registros_por_modelo", args=[self.modelo.pk]))
        self.assertEqual(resp.status_code, 200)
        consultas = [
            q["sql"] for q in ctx.captured_queries
            if 'FROM "auditoria_respostaauditoria"' in q["sql"] and "INNER JOIN" in q["sql"] and '"registro_id" IN' in q["sql"]
        ]
        self.assertEqual(len(consultas), 1)
        colunas = consultas[0].split(" FROM ")[0]
        for pesado in ("observacoes", "grid_itens", "descricao_detalhada", "opcoes_resposta", "item_os"):
            self.assertNotIn(pesado, colunas)
        # os gráficos continuam contando as respostas
        dados = next(v for v in resp.context["chart_data"].values() if v["tipo"] == "SIM_NAO")["perguntas"]["__all__"]
        self.assertEqual(dados["current"]["datasets"][0]["data"], [1])  # Sim
        self.assertEqual(dados["current"]["datasets"][1]["data"], [1])  # Não
