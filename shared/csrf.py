from django.contrib import messages
from django.http import HttpResponseRedirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.csrf import csrf_failure as default_csrf_failure

LOGIN_PATHS = ("/account/login/", "/admin/login/")


def csrf_failure(request, reason="", template_name="403_csrf.html"):
    """Em falhas de CSRF nas telas de login (token velho/cookie rotacionado),
    volta ao formulario com um token novo em vez de mostrar o 403."""
    if request.method == "POST" and request.path.startswith(LOGIN_PATHS):
        try:
            messages.warning(request, "Sua sessão de login expirou. Tente entrar novamente.")
        except Exception:
            pass
        target = request.get_full_path()
        if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
            target = request.path
        return HttpResponseRedirect(target)
    return default_csrf_failure(request, reason=reason, template_name=template_name)
