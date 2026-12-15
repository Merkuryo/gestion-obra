# Con Docker: docker compose exec web make <orden>
.PHONY: run test lint fmt migrate migrations superuser shell check aceptacion demo run-demo documentos-demo

run:          ## Arranca el servidor: http://localhost:8001 en tu navegador
	python manage.py runserver 0.0.0.0:8000

test:         ## Tests
	pytest

aceptacion:   ## Pruebas de aceptación: qué pasa, qué falla y qué está pendiente
	pytest -m aceptacion -rA

lint:         ## Revisión de estilo
	ruff check . && ruff format --check .

fmt:          ## Formatea el código
	ruff check --fix . && ruff format .

migrations:   ## Crea migraciones
	python manage.py makemigrations

migrate:      ## Aplica migraciones
	python manage.py migrate

superuser:    ## Crea tu usuario administrador
	python manage.py createsuperuser

shell:
	python manage.py shell

check: lint   ## Lo que pasa la CI (las pruebas, en paralelo: una base de pruebas por proceso)
	pytest -n auto
	python manage.py makemigrations --check --dry-run

# Base de datos aparte con los datos de demostración, sin tocar la de trabajo. La contraseña de
# los usuarios de demostración va en la variable de entorno DEMO_CONTRASENA.
DEMO_BASE = gestion_obra_demo
DEMO = DATABASE_NAME=$(DEMO_BASE) MEDIA_ROOT=media/demo

demo:         ## Crea de cero la base de demostración (gestion_obra_demo), la migra y la carga
	python manage.py base_demo $(DEMO_BASE)
	rm -rf media/demo
	$(DEMO) python manage.py migrate --no-input -v 0
	$(DEMO) python manage.py cargar_demo
	$(DEMO) python manage.py documentos_demo

documentos-demo:  ## Escribe en media/demo/documentos el PDF, el Excel y los BC3 que importa la demo
	$(DEMO) python manage.py documentos_demo

run-demo:     ## Arranca la app contra la base de demostración (para antes «make run»): http://localhost:8001
	$(DEMO) python manage.py runserver 0.0.0.0:8000
