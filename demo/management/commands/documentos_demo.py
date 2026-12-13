"""Escribe en una carpeta los documentos de los clientes que importa la demo, completos (el
libro del proyecto en PDF, el Excel del promotor y el BC3 de la reforma y su modificado), para
subirlos a mano, por ejemplo al grabar un vídeo. Sin carpeta, en «documentos» dentro de la de
ficheros subidos (MEDIA_ROOT; con make documentos-demo, media/demo/documentos)."""

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from demo import documentos


class Command(BaseCommand):
    help = (
        "Escribe en una carpeta los documentos de los clientes de la demo (PDF, Excel y BC3) y "
        "el Excel de estados de la plataforma de CAE."
    )

    def add_arguments(self, parser):
        parser.add_argument("carpeta", nargs="?", help="Por defecto, MEDIA_ROOT/documentos.")

    def handle(self, *args, carpeta=None, **opciones):
        carpeta = Path(carpeta) if carpeta else Path(settings.MEDIA_ROOT) / "documentos"
        carpeta.mkdir(parents=True, exist_ok=True)
        for nombre, contenido in documentos.para_probar(timezone.localdate()).items():
            (carpeta / nombre).write_bytes(contenido)
            self.stdout.write(f"{carpeta / nombre} ({len(contenido) // 1024 or 1} KB)")
        self.stdout.write(self.style.SUCCESS(f"Documentos de la demo en {carpeta}."))
