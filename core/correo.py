"""Remitente de los correos de la aplicación: el nombre de la empresa con su correo (Ajustes →
Empresa) o, si no tiene, el de DEFAULT_FROM_EMAIL."""

from email.utils import formataddr

from django.conf import settings


def remitente() -> str:
    from empresa.models import Empresa

    empresa = Empresa.objects.first()
    direccion = (empresa.email if empresa else "") or settings.DEFAULT_FROM_EMAIL
    return formataddr((str(empresa), direccion)) if empresa else direccion
