# Guía de Migración y Despliegue en Oracle Cloud (OCI Always Free)

Esta guía explica paso a paso cómo desplegar **GastuApp** en una máquina virtual de Oracle Cloud Always Free con **costo $0**.

---

## 1. Crear la Instancia en Oracle Cloud

1. Entra a la consola de [Oracle Cloud](https://cloud.oracle.com/).
2. Ve a **Compute > Instances > Create Instance**.
3. **Imagen:** Elige **Ubuntu 24.04 LTS** (o 22.04 LTS).
4. **Shape (Hardware):**
   - **Opción A (Recomendada):** `Ampere (ARM)` — Selecciona 2 a 4 OCPUs y 12 a 24 GB de RAM (100% Gratis dentro de la cuota Always Free de 3000 OCPU hours / 18000 GB hours al mes).
   - **Opción B:** `VM.Standard.E2.1.Micro (AMD)` — 1 OCPU y 1 GB de RAM.
5. **Red (VCN):** Asigna una IP pública IPv4.
6. **Claves SSH:** Descarga la clave privada `.key` para conectarte desde tu terminal.

---

## 2. Abrir los Puertos de Red (Doble Firewall)

### A. Firewall de Oracle Cloud (Security Lists)
1. En la consola de OCI, ve a **Networking > Virtual Cloud Networks > [Tu VCN] > Security Lists > Default Security List**.
2. Haz clic en **Add Ingress Rules**:
   - **Source CIDR:** `0.0.0.0/0`
   - **IP Protocol:** TCP
   - **Destination Port Range:** `80,443`
   - Guarda los cambios.

### B. Firewall del Sistema Operativo en la VM
Conéctate por SSH a tu instancia:
```bash
ssh -i tu_clave.key ubuntu@TU_IP_PUBLICA
```

Ejecuta en la terminal de la VM:
```bash
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
sudo netfilter-persistent save || sudo iptables-save | sudo tee /etc/iptables/rules.v4
```

---

## 3. Despliegue con Docker (Método Recomendado)

### A. Instalar Docker y Docker Compose
En la máquina virtual ejecuta:
```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y curl git
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh
sudo usermod -aG docker $USER
newgrp docker
```

### B. Clonar el Repositorio y Configurar `.env`
```bash
git clone https://github.com/1Zamuken1/GastuDjango.git
cd GastuDjango
cp .env.example .env
nano .env
```

Edita las siguientes variables en `.env`:
```env
DEBUG=False
ALLOWED_HOSTS=127.0.0.1,localhost,TU_IP_PUBLICA,tudominio.com
CSRF_TRUSTED_ORIGINS=http://TU_IP_PUBLICA,https://tudominio.com

# Base de datos (con Docker Compose se conecta al contenedor db)
USE_SQLITE=False
DATABASE_URL=postgresql://gastu_user:CONTRASENA_SEGURA@db:5432/gastu_db
POSTGRES_PASSWORD=CONTRASENA_SEGURA   # la misma de DATABASE_URL

# Superusuario inicial: sin esta variable no se crea
DJANGO_SUPERUSER_PASSWORD=CONTRASENA_SEGURA_ADMIN

# Redis local en Docker
REDIS_URL=redis://redis:6379/0

# API Keys y Correos
GROQ_API_KEY=gsk_...
GEMINI_API_KEY=...
CEREBRAS_API_KEY=...
OPENROUTER_API_KEY=...
EMAIL_HOST_USER=soporte.gastuapp@gmail.com
EMAIL_HOST_PASSWORD=...
GOOGLE_OAUTH_CLIENT_ID=...
GOOGLE_OAUTH_CLIENT_SECRET=...

# Captura automatica de movimientos bancarios: apagada hasta montar el
# servidor de correo (sin esta variable tambien queda apagada con DEBUG=False)
CAPTURA_HABILITADA=False
```

### C. Iniciar los Contenedores
```bash
docker compose up -d --build
```

Esto levantará automáticamente:
- **PostgreSQL 16**
- **Redis**
- **Daphne (Django + WebSockets + Migraciones automáticas + Collectstatic)**
- **Nginx (Reverse proxy en puertos 80 y 443)**

Para verificar que todo esté corriendo:
```bash
docker compose ps
docker compose logs -f web
```

---

## 4. (Opcional) Configurar Dominio y SSL Gratis (HTTPS) con Certbot

Si asocias un dominio (ej. `app.midominio.com` o uno gratuito de DuckDNS):

1. Instala Certbot en la VM:
   ```bash
   sudo apt install -y certbot
   ```
2. Detén temporalmente Nginx o genera el certificado:
   ```bash
   sudo certbot certonly --standalone -d tudominio.com
   ```
3. O monta los certificados en el contenedor de Nginx.

---

## 5. Comandos Útiles

- **Ver logs en vivo:** `docker compose logs -f web`
- **Reiniciar servicios:** `docker compose restart`
- **Actualizar cambios de código:** ver la sección 6.
- **Hacer backup de la base de datos a mano:** `deploy/respaldo_bd.sh` (ver la sección 5.2).

---

## 5.2 Respaldo diario fuera de la VM

`deploy/respaldo_bd.sh` saca un `pg_dump -Fc`, comprueba que se pueda leer, lo deja
en `~/respaldos/` (7 días) y lo sube a un bucket de Object Storage de Oracle Cloud.

1. **Bucket** (consola de Oracle, Storage → Buckets): nombre `gastu-respaldos`,
   privado, tier Standard. En *Lifecycle Policy Rules* agregar una regla
   *Delete* para objetos de más de 30 días.
2. **URL de subida**: en el bucket, *Pre-Authenticated Requests* → *Create*:
   *Bucket*, acceso *Permit object writes*, vencimiento lejano (por ejemplo un
   año; anotar la fecha para renovarla). Copiar la URL completa (termina en `/o/`)
   al `.env` del servidor como `RESPALDO_PAR_URL=...`. Solo deja subir: con ella
   no se pueden leer ni borrar respaldos.
3. **Probar y programar:**
   ```bash
   chmod +x ~/GastuDjango/deploy/respaldo_bd.sh
   ~/GastuDjango/deploy/respaldo_bd.sh
   (crontab -l 2>/dev/null; echo "0 8 * * * ~/GastuDjango/deploy/respaldo_bd.sh >> ~/respaldo_cron.log 2>&1") | crontab -
   ```
   08:00 UTC = 3:00 a. m. de Colombia. El script sale con código 2 si falta
   `RESPALDO_PAR_URL` y con error si el dump o la subida fallan.

**Restaurar** (descargar el `.dump` desde la consola del bucket):
```bash
docker compose exec -T db pg_restore -U gastu_user -d gastu_db --clean --if-exists --no-owner < gastu_AAAAMMDD_HHMM.dump
```
Para probar sin tocar producción, restaurarlo en una base aparte:
```bash
docker compose exec -T db createdb -U gastu_user gastu_prueba
docker compose exec -T db pg_restore -U gastu_user -d gastu_prueba --no-owner < gastu_AAAAMMDD_HHMM.dump
docker compose exec -T db psql -U gastu_user -d gastu_prueba -c "select count(*) from usuarios_usuario"
docker compose exec -T db dropdb -U gastu_user gastu_prueba
```

---

## 5.1 Proveedores de IA y limpieza diaria

- Las keys de IA solo viven en el `.env` (`GROQ_API_KEY`, `GEMINI_API_KEY`,
  `CEREBRAS_API_KEY`, `OPENROUTER_API_KEY`); la base de datos guarda unicamente el
  nombre de la variable. Un proveedor sin key configurada se omite solo.
- Probar las keys: `docker compose exec web python manage.py probar_proveedores_ia`
- Registro de uso de IA: programar una vez al dia con cron en el host
  (borra lo anterior a 90 dias; `--dias` cambia el plazo):
  ```bash
  0 3 * * * cd ~/GastuDjango && docker compose exec -T web python manage.py purgar_uso_ia
  ```

---

## 6. Desplegar una nueva versión

No hay ambiente de staging ni CI/CD: los cambios se prueban en local con la rama
`develop` (SQLite o `docker compose up`), se fusionan en `main` por PR y se
despliegan a mano por SSH. Producción solo recibe lo que está en `main`.

1. **Respaldo de la base de datos** (antes de cada despliegue con migraciones):
   ```bash
   cd ~/GastuDjango
   docker compose exec db pg_dump -U gastu_user gastu_db > backup_$(date +%Y%m%d_%H%M).sql
   ```
2. **Revisar el `.env`** si la versión trae variables nuevas (compararlo con `.env.example`).
3. **Traer el código y reconstruir:**
   ```bash
   git pull origin main
   docker compose up -d --build
   ```
   Al arrancar, el contenedor `web` ejecuta `collectstatic` y `migrate` solo.
   Si solo cambió código de Django (sin dependencias nuevas en `requirements.txt`
   ni migraciones), basta con `docker restart gastu_web`.
4. **Verificar:**
   ```bash
   docker compose ps
   docker compose logs --tail=100 web
   ```
   Entrar a la app, iniciar sesión y revisar dashboard, ingresos, egresos y el agente.
5. **Si algo sale mal:** volver al commit anterior (`git checkout <commit>` y
   `docker compose up -d --build`; al corregirlo, `git checkout main` antes del
   siguiente `git pull`). Si una migración dañó datos, restaurar el respaldo:
   ```bash
   docker compose exec -T db psql -U gastu_user gastu_db < backup_AAAAMMDD_HHMM.sql
   ```

> `deploy/systemd/gastu.service` es de una prueba anterior sin Docker y no está en uso.
