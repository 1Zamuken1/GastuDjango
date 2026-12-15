#!/usr/bin/env bash
# Respaldo diario de la base de produccion de GastuApp.
#
# 1. Saca un pg_dump en formato custom (ya comprimido) del contenedor `db`.
# 2. Comprueba que el archivo se pueda leer con pg_restore.
# 3. Lo sube al bucket de Object Storage de Oracle Cloud con una URL
#    pre-autenticada de solo escritura (RESPALDO_PAR_URL en el .env).
# 4. Borra los respaldos locales de mas de RESPALDO_DIAS_LOCALES dias.
#
# Uso (desde cron, ver deploy/GUIA_MIGRACION_ORACLE_CLOUD.md):
#   ~/GastuDjango/deploy/respaldo_bd.sh >> ~/respaldo_cron.log 2>&1
set -euo pipefail

PROYECTO="${PROYECTO:-$HOME/GastuDjango}"
DESTINO="${RESPALDO_DIR:-$HOME/respaldos}"
DIAS_LOCALES="${RESPALDO_DIAS_LOCALES:-7}"

cd "$PROYECTO"

# Lee una variable del .env sin ejecutarlo.
leer_env() {
  { grep -E "^$1=" .env 2>/dev/null || true; } | tail -n 1 | cut -d '=' -f 2- | sed -e 's/^["'\'']//' -e 's/["'\'']$//'
}

DB="$(leer_env POSTGRES_DB)"; DB="${DB:-gastu_db}"
USUARIO="$(leer_env POSTGRES_USER)"; USUARIO="${USUARIO:-gastu_user}"
PAR_URL="$(leer_env RESPALDO_PAR_URL)"

mkdir -p "$DESTINO"
ARCHIVO="gastu_$(date -u +%Y%m%d_%H%M).dump"
RUTA="$DESTINO/$ARCHIVO"

echo "[$(date -u +%FT%TZ)] Respaldando $DB en $RUTA"
docker compose exec -T db pg_dump -U "$USUARIO" -d "$DB" -Fc > "$RUTA.tmp"

# Un dump cortado o vacio no se lista: mejor fallar aqui que descubrirlo al restaurar.
docker compose exec -T db pg_restore --list < "$RUTA.tmp" > /dev/null
mv "$RUTA.tmp" "$RUTA"
echo "[$(date -u +%FT%TZ)] Dump listo: $(du -h "$RUTA" | cut -f1)"

if [ -n "$PAR_URL" ]; then
  curl --fail --silent --show-error --retry 3 --retry-delay 10 \
       -X PUT --data-binary @"$RUTA" "${PAR_URL%/}/$ARCHIVO" > /dev/null
  echo "[$(date -u +%FT%TZ)] Subido al bucket como $ARCHIVO"
else
  echo "[$(date -u +%FT%TZ)] AVISO: RESPALDO_PAR_URL no esta en el .env; el respaldo quedo solo en la VM" >&2
  exit 2
fi

find "$DESTINO" -name 'gastu_*.dump' -mtime +"$DIAS_LOCALES" -delete
echo "[$(date -u +%FT%TZ)] Listo"
