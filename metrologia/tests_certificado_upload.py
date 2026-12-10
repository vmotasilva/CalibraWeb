from datetime import date

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.test import TestCase
from django.urls import reverse

from metrologia.models import HistoricoCalibracao


class CertificadoUploadTests(TestCase):
    def setUp(self):
        self.h = HistoricoCalibracao.objects.create(data_calibracao=date(2026, 1, 1), numero_certificado='X1')

    def test_sem_arquivo_e_pendente(self):
        self.assertTrue(self.h.certificado_pendente_upload)
        self.assertFalse(self.h.certificado_tem_upload)

    def test_nome_gravado_sem_arquivo_e_pendente(self):
        HistoricoCalibracao.objects.filter(pk=self.h.pk).update(certificado='certificados/fantasma.pdf')
        h = HistoricoCalibracao.objects.get(pk=self.h.pk)
        self.assertTrue(h.certificado_upload_quebrado)
        self.assertTrue(h.certificado_pendente_upload)

    def test_link_tira_da_pendencia_de_link_mas_nao_conta_como_upload(self):
        self.h.link_certificado = 'https://drive.test/x'
        self.assertFalse(self.h.certificado_pendente_upload)
        self.assertFalse(self.h.certificado_tem_upload)

    def test_link_publico_sem_login(self):
        self.h.certificado.save('c.pdf', ContentFile(b'%PDF-1.4 x'))
        self.assertTrue(self.h.certificado_tem_upload)
        r = self.client.get(reverse('certificado_publico', args=[self.h.token_publico]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'application/pdf')

    def test_link_publico_sem_upload_404(self):
        r = self.client.get(reverse('certificado_publico', args=[self.h.token_publico]))
        self.assertEqual(r.status_code, 404)

    def test_salvar_link(self):
        u = User.objects.create_superuser('a', 'a@a.com', 'p')
        self.client.force_login(u)
        self.client.post(reverse('anexar_link_certificado_historico', args=[self.h.id]),
                         {'link_certificado': 'https://drive.test/ok'})
        self.h.refresh_from_db()
        self.assertEqual(self.h.link_certificado, 'https://drive.test/ok')
        self.client.post(reverse('anexar_link_certificado_historico', args=[self.h.id]), {'link_certificado': 'lixo'})
        self.h.refresh_from_db()
        self.assertEqual(self.h.link_certificado, 'https://drive.test/ok')


class CarimboFisicoTests(TestCase):
    def test_flag_conta_como_carimbado(self):
        h = HistoricoCalibracao.objects.create(data_calibracao=date(2026, 1, 1), numero_certificado='Y1')
        self.assertFalse(h.certificado_carimbado_ok)
        u = User.objects.create_superuser('b', 'b@b.com', 'p')
        self.client.force_login(u)
        self.client.post(reverse('marcar_carimbo_fisico', args=[h.id]), {'carimbo_fisico': '1'})
        h.refresh_from_db()
        self.assertTrue(h.carimbo_fisico)
        self.assertTrue(h.certificado_carimbado_ok)
        self.client.post(reverse('marcar_carimbo_fisico', args=[h.id]), {'carimbo_fisico': '0'})
        h.refresh_from_db()
        self.assertFalse(h.carimbo_fisico)
