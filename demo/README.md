# POS Demo (versi?n p?blica aislada)

Esta carpeta (`demo/`) es una **copia independiente** del POS para demostraci?n p?blica. No usa base de datos real, no usa credenciales reales y no modifica nada de `../restaurant/`.

## Qu? hace esta demo

- Entra directo al sistema (sin login, sin 2FA, sin `/admin/logout` real).
- Carga datos ficticios coherentes (productos, inventario, mesas, ventas, caja, cr?ditos, abonos, reportes, configuraci?n, etc.).
- Funciona como app real: CRUD, cobros, facturas PDF, exportaciones Excel/PDF, cierres/consolidados, caja menor, recordatorios simulados.
- Cada visitante obtiene un estado temporal **solo en RAM** (aislado).
- Al navegar internamente (links/formularios/AJAX) el estado se conserva.
- Al recargar la p?gina (F5), cerrar/reabrir o entrar por la URL normal, se crea un estado nuevo con datos semilla.
- No escribe en disco de negocio: sin `db.sqlite3`, sin `media/` persistente, sin backups.
- No usa LocalStorage/IndexedDB/sessionStorage para estado de negocio.
- No env?a correos reales (SMTP bloqueado): los correos quedan en la bandeja simulada `/demo/outbox/`.
- Licencia simulada local: siempre activa, sin llamadas externas.

## Usuario demo interno (autom?tico)

La app crea internamente un usuario/vendedor demo (sin pantalla de login):
- Nombre: Usuario Demo
- C?dula/usuario: 1000000001
- Email: demo@ejemplo.com
- Permisos: administrador completo (todos los permisos)
- Contrase?a: inutilizable (no se usa)

## Arquitectura t?cnica (resumen)

- `config/settings_demo.py`: settings aislados de demo.
- `demo_core/runtime.py`: plantilla SQLite en memoria RAM + clonaci?n por visitante (`sqlite backup`) + TTL/LRU.
- `demo_core/db_backend/`: backend SQLite que apunta cada request al estado del visitante.
- `demo_core/middleware.py`: asigna/recupera estado por token interno `dk`, inyecta JS para mantener `dk` en navegaci?n interna y limpia la URL visible (para que F5 reinicie), bloquea cookies.
- `demo_core/storage.py`: archivos subidos (logo/QR/soportes) en directorio temporal por visitante.
- `demo_core/email_backend.py`: outbox en RAM por visitante.
- `apps/licencias/services.py`: validaci?n local simulada (sin red).
- `demo_core/management/commands/seed_demo.py`: datos ficticios coherentes.

## Ejecutar con Docker (recomendado)

Requisitos: Docker Desktop / Docker Engine + Compose.

```bash
cd demo
docker compose up -d --build
```

Abrir: `http://localhost:8081`

Cambiar puerto:

```bash
# Windows PowerShell
$env:HTTP_PORT='8090'; docker compose up -d --build

# Linux/macOS
HTTP_PORT=8090 docker compose up -d --build
```

Detener:

```bash
docker compose down
```

## Despliegue en VPS (Hostinger / Linux)

1. Copiar solo la carpeta `demo/` al VPS.
2. Crear `.env` desde `.env.example` y ajustar:
   - `HTTP_PORT=8081` (o el puerto libre)
   - `DJANGO_ALLOWED_HOSTS=tu-dominio.com` (o `*` para prueba)
   - `DEMO_STATE_TTL_MINUTES=45`
   - `DEMO_MAX_STATES=200`
3. Levantar:
   ```bash
   docker compose up -d --build
   ```
4. HTTPS: poner reverse proxy del VPS (Nginx/Traefik/Caddy) hacia `127.0.0.1:8081`.

## Ejecutar local (sin Docker)

```bash
cd demo
python -m venv .venv
.venv\Scripts\activate   # Windows
pip install -r requirements.txt
python manage.py runserver 127.0.0.1:8095
```

Abrir `http://127.0.0.1:8095`.

## Comprobaciones r?pidas

- Login no aparece: `/acceder/` redirige al dashboard.
- Cambios temporales: crea/edita algo, navega por el sistema (se mantiene), luego recarga F5 (se reinicia).
- Aislamiento: abre en navegador normal e inc?gnito (o dos navegadores); los datos no se mezclan.
- Sin cookies de sesi?n/CSRF persistentes de Django para la demo.
- Bandeja de correos simulada: `/demo/outbox/`.
- Salud: `/healthz/`.

## Notas importantes

- Demo intencionalmente ef?mera: **no usar para operaci?n real**.
- Gunicorn corre con `--workers 1 --threads N` porque el estado vive en RAM del proceso.
- Si necesitas m?s capacidad, sube RAM/threads; para escala horizontal real habr?a que usar un store compartido (fuera del alcance de esta demo sin BD).
- Los datos se cargan desde `demo_core/management/commands/seed_demo.py` al crear la plantilla.
