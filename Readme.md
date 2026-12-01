# GastuApp

Sistema de gestión financiera personal desarrollado como proyecto formativo en SENA (ficha 3065834-1).

---

## Stack técnico

| Capa | Tecnología |
|---|---|
| Backend | Django 5.2 |
| Base de datos | SQLite (desarrollo) / PostgreSQL 16 en Docker (producción) |
| ORM | Django ORM nativo |
| Frontend | Django Templates + Tailwind CSS 4 (`django-tailwind`) + ApexCharts + Lucide |
| Fuentes | Plus Jakarta Sans (display) + DM Sans (cuerpo) |
| Auth | Email + Contraseña (vistas propias) / Google OAuth via `django-allauth` |
| Exportación | openpyxl (Excel) + xhtml2pdf / reportlab (PDF) + csv stdlib |
| IA / Agente | Groq (`openai/gpt-oss-120b` con modelos de respaldo) |
| Tiempo real | Django Channels + Daphne (Redis en producción) |
| Python | 3.14 |
| Entorno | Windows, venv en GastuDjango/venv/ |

---

## Setup desde cero

### 1. Clonar el repositorio

```bash
git clone https://github.com/1Zamuken1/GastuDjango.git
cd GastuDjango
```

### 2. Crear y activar entorno virtual

```bash
python -m venv venv

# Windows
venv\Scripts\activate
```

### 3. Instalar dependencias

```bash
pip install -r requirements.txt
```

### 4. Configurar variables de entorno

Crear un archivo `.env` en la raíz del proyecto con el siguiente contenido. Para generar una `SECRET_KEY` propia:

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

```env
SECRET_KEY=cambia-esto-por-una-clave-segura
DEBUG=True

# Cambiar a False para usar PostgreSQL
USE_SQLITE=True

# Solo necesario cuando USE_SQLITE=False
# DATABASE_URL=postgresql://<usuario>:<PASSWORD>@localhost:5432/gastu_db
GROQ_API_KEY=
```

### 5. Aplicar migraciones

```bash
python manage.py migrate
```

> Cada miembro del equipo debe correr este comando en su propia máquina.
> El archivo `db.sqlite3` es local y no se sube al repositorio.

### 6. Crear superusuario (para acceder al admin y gestionar categorías)

```bash
python manage.py createsuperuser
```

### 7. Cargar categorías iniciales

```bash
python manage.py loaddata categorias_iniciales
```

Carga las categorías base (`categorias/fixtures/categorias_iniciales.json`). Para la carga masiva, subir `categorias/fixtures/categorias_carga_masiva.csv` desde **Importar CSV** en el panel de administración (columnas `nombre,tipo,descripcion,activo`; las categorías que ya existen se omiten).

### 8. Ejecutar el servidor

```bash
python manage.py runserver
```

¡Listo! Ya puedes acceder a `http://127.0.0.1:8000/`.

---

## Notas para Desarrolladores

### Tailwind CSS
El proyecto utiliza [Tailwind CSS](https://tailwindcss.com/) a través del paquete `django-tailwind` (app `theme`) en toda la aplicación, la landing y el panel de administración. No se usa el CDN.
Hemos incluido el archivo CSS ya compilado (`theme/static/css/dist/styles.css`) en el repositorio para que no tengas que instalar Node.js ni compilar el CSS si solo vas a trabajar en el backend o en el frontend público de GastuApp.

**Si necesitas modificar estilos (clases de Tailwind):**
Deberás regenerar el CSS. Para ello, asegúrate de tener [Node.js](https://nodejs.org/) instalado y ejecuta:
```bash
python manage.py tailwind install
python manage.py tailwind start
```
Esto iniciará un proceso en segundo plano que vigilará tus cambios en los templates y actualizará el archivo `styles.css`.

---

## Switch de base de datos

El proyecto soporta dos modos sin modificar código:

| `USE_SQLITE` en `.env` | Base de datos activa |
|---|---|
| `True` | SQLite local — carga instantánea, ideal para desarrollo |
| `False` o no definido | PostgreSQL (`DATABASE_URL`) — para producción |

Para usar PostgreSQL: cambiar `USE_SQLITE=False` en `.env` y asegurarse de que `DATABASE_URL` esté definido.

---

## Estructura de apps

```
GastuDjango/
├── gastu_django/       # Configuración central (settings, urls, asgi)
├── usuarios/           # Usuario personalizado, login, registro, perfil
├── movimientos/        # Ingresos y egresos: CRUD, exportación y API para el agente
├── categorias/         # Categorías compartidas (gestión solo para staff)
├── dashboard/          # ResumenMensual y vista principal post-login
├── ahorros/            # Metas de ahorro y aportes
├── presupuesto/        # Presupuestos por categoría
├── programaciones/     # Movimientos recurrentes y programados
├── notificaciones/     # Alertas automáticas en tiempo real (WebSockets)
├── agente_financiero/  # Agente GASTU con Groq (chat y alertas)
├── captura_bancaria/   # Captura de movimientos desde correos bancarios
├── historial/          # Auditoría de acciones (30 días)
├── panel_admin/        # Panel de administración propio
├── landing/            # Landing page pública
├── theme/              # Tailwind CSS (django-tailwind)
├── deploy/             # Guía de Oracle Cloud, nginx y systemd
└── templates/
    └── base_app.html   # Layout global (todas las vistas app)
```

---

## Módulo de exportación

Los reportes se generan desde las vistas de ingresos y egresos.

Formatos disponibles: **CSV**, **Excel (.xlsx)**, **PDF**

| Parámetro | Descripción |
|---|---|
| `tipo` | `INGRESO`, `EGRESO` o `AMBOS` |
| `fecha_desde` | `YYYY-MM-DD` |
| `fecha_hasta` | `YYYY-MM-DD` |
| `categorias` | IDs separados por coma (vacío = todas) |

---

## Convenciones del proyecto

- **Commits:** en español, con prefijo convencional (`feat:`, `fix:`, `refactor:`, `perf:`, `style:`)
- **Vistas:** FBV únicamente, sin CBV
- **Lógica de negocio:** en `services.py`, no en vistas ni modelos
- **Sin emojis** en código, templates, comentarios ni docstrings
- **CSS/JS:** archivos separados por vista en `static/app/css/` y `static/app/js/`
- **Templates:** siempre extienden `base_app.html`, nunca crean layouts propios

---

## Notas

- `venv/`, `.env` y `db.sqlite3` no se suben al repositorio.
- El CSS de Tailwind ya compilado está en el repo: solo se necesita Node.js para modificar estilos.
- `openpyxl`, `xhtml2pdf` y `reportlab` son necesarios para la exportación de reportes.
- Producción: máquina virtual de Oracle Cloud con Docker Compose (PostgreSQL, Redis, Daphne y Nginx). Pasos de instalación y de despliegue en [deploy/GUIA_MIGRACION_ORACLE_CLOUD.md](deploy/GUIA_MIGRACION_ORACLE_CLOUD.md).
- La captura automática de movimientos bancarios se enciende con `CAPTURA_HABILITADA=True`; en producción está apagada hasta montar el servidor de correo.

## Ejecutar tests

El proyecto incluye tests unitarios que pueden ejecutarse con pytest:

```bash
# Instalar dependencias de testing (solo primera vez)
pip install pytest pytest-django

# Ejecutar todas las pruebas
pytest

# Ejecutar tests de una app específica
pytest usuarios/tests.py
```
