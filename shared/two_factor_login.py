# -*- coding: utf-8 -*-
"""Login com 2FA que respeita o grupo 'Isentos 2FA' (nao pede o codigo do autenticador)."""
from two_factor.views import LoginView

from shared.permissoes_cache import esta_no_grupo

GRUPO_ISENTOS_2FA = 'Isentos 2FA'


def _usuario_isento(user):
    return bool(user) and esta_no_grupo(user, GRUPO_ISENTOS_2FA)


class LoginViewIsentos2FA(LoginView):
    def has_token_step(self):
        return not _usuario_isento(self.get_user()) and super().has_token_step()

    def has_backup_step(self):
        return not _usuario_isento(self.get_user()) and super().has_backup_step()

    condition_dict = {
        LoginView.TOKEN_STEP: has_token_step,
        LoginView.BACKUP_STEP: has_backup_step,
    }
