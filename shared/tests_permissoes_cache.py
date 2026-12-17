from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from shared import permissoes_cache as pc
from shared.permissions import MODULES_PERMISSIONS, _has_legacy_module_group_access, _user_has_direct_perm


class _CacheFake:
    """Imita o django-redis o suficiente (tem .client.get_client) para exercitar o cache compartilhado."""

    class client:
        get_client = staticmethod(lambda *a, **k: None)

    def __init__(self):
        self.dados = {}
        self.comandos = 0

    def get(self, chave, default=None):
        self.comandos += 1
        return self.dados.get(chave, default)

    def get_many(self, chaves):
        self.comandos += 1
        return {c: self.dados[c] for c in chaves if c in self.dados}

    def set(self, chave, valor, timeout=None):
        self.comandos += 1
        self.dados[chave] = valor


def _consultas_perm(ctx):
    return [q for q in ctx.captured_queries if "auth_permission" in q["sql"] or "auth_group" in q["sql"]]


def _usuario(nome="perm.cache"):
    return get_user_model().objects.create_user(username=nome, password="x")


def _permissao(codigo="nav_teste", app="core"):
    ct, _ = ContentType.objects.get_or_create(app_label=app, model="navteste")
    return Permission.objects.get_or_create(content_type=ct, codename=codigo, defaults={"name": codigo})[0]


class MemoPorRequisicaoTests(TestCase):
    def test_varias_checagens_fazem_uma_unica_leitura(self):
        user = _usuario()
        user.user_permissions.add(_permissao())
        user = get_user_model().objects.get(pk=user.pk)
        with CaptureQueriesContext(connection) as ctx:
            for _ in range(20):
                self.assertTrue(_user_has_direct_perm(user, "core.nav_teste"))
                self.assertFalse(_user_has_direct_perm(user, "core.nav_outra"))
        self.assertEqual(len(_consultas_perm(ctx)), 2)  # permissões + grupos, uma vez só

    def test_usuario_sem_pk_nao_quebra(self):
        self.assertEqual(pc.permissoes_diretas(get_user_model()()), frozenset())

    def test_entradas_invalidas_continuam_false(self):
        user = _usuario()
        self.assertFalse(_user_has_direct_perm(user, None))
        self.assertFalse(_user_has_direct_perm(user, "semponto"))


class MemoNoMesmoObjetoTests(TestCase):
    def test_alterar_permissao_no_mesmo_objeto_vale_na_hora(self):
        user = _usuario()
        perm = _permissao()
        self.assertFalse(_user_has_direct_perm(user, "core.nav_teste"))  # preenche o memo
        user.user_permissions.add(perm)
        self.assertTrue(_user_has_direct_perm(user, "core.nav_teste"))
        user.user_permissions.remove(perm)
        self.assertFalse(_user_has_direct_perm(user, "core.nav_teste"))


class GrupoLegadoTests(TestCase):
    def test_equivale_a_grupo_existente_e_usuario_membro(self):
        modulo = next(iter(MODULES_PERMISSIONS))
        nome = MODULES_PERMISSIONS[modulo]["name"]
        user = _usuario()
        self.assertFalse(_has_legacy_module_group_access(user, modulo))  # grupo nem existe
        grupo = Group.objects.create(name=nome)
        user = get_user_model().objects.get(pk=user.pk)
        self.assertFalse(_has_legacy_module_group_access(user, modulo))  # existe, usuário fora
        user.groups.add(grupo)
        user = get_user_model().objects.get(pk=user.pk)
        self.assertTrue(_has_legacy_module_group_access(user, modulo))


class CacheCompartilhadoTests(TestCase):
    def setUp(self):
        self.fake = _CacheFake()
        patcher = mock.patch.object(pc, "cache", self.fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.user = _usuario()
        self.perm = _permissao()

    def _nova_requisicao(self):
        return get_user_model().objects.get(pk=self.user.pk)

    def test_segunda_requisicao_nao_consulta_o_banco(self):
        self.user.user_permissions.add(self.perm)
        self.assertTrue(pc.tem_permissao_direta(self._nova_requisicao(), "core.nav_teste"))
        with CaptureQueriesContext(connection) as ctx:
            self.assertTrue(pc.tem_permissao_direta(self._nova_requisicao(), "core.nav_teste"))
        self.assertEqual(_consultas_perm(ctx), [])

    def test_um_comando_de_leitura_por_requisicao(self):
        self.assertFalse(pc.tem_permissao_direta(self._nova_requisicao(), "core.nav_teste"))  # miss: get_many + set
        antes = self.fake.comandos
        user = self._nova_requisicao()
        for _ in range(10):
            pc.tem_permissao_direta(user, "core.nav_teste")
            pc.esta_no_grupo(user, "X")
        self.assertEqual(self.fake.comandos - antes, 1)

    def test_adicionar_e_remover_permissao_invalida(self):
        self.assertFalse(pc.tem_permissao_direta(self._nova_requisicao(), "core.nav_teste"))
        self.user.user_permissions.add(self.perm)
        self.assertTrue(pc.tem_permissao_direta(self._nova_requisicao(), "core.nav_teste"))
        self.user.user_permissions.remove(self.perm)
        self.assertFalse(pc.tem_permissao_direta(self._nova_requisicao(), "core.nav_teste"))

    def test_lado_reverso_e_clear_invalidam(self):
        self.perm.user_set.add(self.user)  # instance = Permission
        self.assertTrue(pc.tem_permissao_direta(self._nova_requisicao(), "core.nav_teste"))
        self.user.user_permissions.clear()
        self.assertFalse(pc.tem_permissao_direta(self._nova_requisicao(), "core.nav_teste"))

    def test_grupos_invalidam_ao_entrar_sair_e_renomear(self):
        grupo = Group.objects.create(name="Isentos 2FA")
        self.assertFalse(pc.esta_no_grupo(self._nova_requisicao(), "Isentos 2FA"))
        self.user.groups.add(grupo)
        self.assertTrue(pc.esta_no_grupo(self._nova_requisicao(), "Isentos 2FA"))
        grupo.name = "Outro nome"
        grupo.save()  # renomear também invalida
        self.assertFalse(pc.esta_no_grupo(self._nova_requisicao(), "Isentos 2FA"))
        self.assertTrue(pc.esta_no_grupo(self._nova_requisicao(), "Outro nome"))
        self.user.groups.remove(grupo)
        self.assertFalse(pc.esta_no_grupo(self._nova_requisicao(), "Outro nome"))

    def test_ttl_zero_desliga_o_cache_compartilhado(self):
        with mock.patch.dict("os.environ", {"PERMISSOES_CACHE_SEGUNDOS": "0"}):
            pc.tem_permissao_direta(self._nova_requisicao(), "core.nav_teste")
        self.assertFalse([c for c in self.fake.dados if c.startswith("perm:u:")])
