# Development Scripts

Este directorio contiene scripts útiles para desarrollo y testing.

## Inicio Rápido de Servicios

### Windows
```bash
.\scripts\start_dev_services.bat
```

### Linux/Mac
```bash
chmod +x scripts/start_dev_services.sh
./scripts/start_dev_services.sh
```

Este script:
- ✅ Verifica que Redis esté corriendo
- ✅ Verifica el entorno virtual
- ✅ Inicia Celery Worker con todas las colas configuradas
- ✅ Inicia Flask App

## Scripts Disponibles

### `start_dev_services.bat / .sh`
Inicia todos los servicios necesarios para desarrollo local:
- Celery Worker (con colas: manual_queue, email_queue, celery)
- Flask Application (puerto 5000)

**Prerequisitos**:
- Redis corriendo (opciones):
  - **Docker** (recomendado): `docker run -d --name redis-dev -p 6380:6379 redis:latest`
  - Nativo: `redis-server --port 6380`
- Entorno virtual creado en la raíz del proyecto (`.venv`)

### `test_email_import.py`
Testea el webhook de importación de emails localmente.

**Uso básico**:
```bash
python scripts/test_email_import.py <processor_id> <archivo.pdf>
```

**Opciones**:
```bash
python scripts/test_email_import.py abc-123 invoice.pdf \
  --url http://localhost:5000/api/webhooks/email/inbound \
  --sender test@example.com \
  --secret "change-me-in-prod"
```

**Parámetros**:
- `processor_id`: UUID del processor a usar
- `archivo.pdf`: Ruta al archivo de factura a procesar
- `--url`: URL del webhook (default: localhost:5000)
- `--sender`: Email del remitente (default: test@example.com)
- `--secret`: Secret HMAC (default: usa EMAIL_WEBHOOK_SECRET de .env)

### `toggle_email.py`
Habilita/deshabilita la integración de email para un processor.

**Uso**:
```bash
python scripts/toggle_email.py <processor_id> [enable|disable]
```

## Flujo de Testing Local

1. **Iniciar Redis**:

   **Opción A - Docker (recomendado)**:
   ```bash
   # Primera vez
   docker run -d --name redis-dev -p 6380:6379 redis:latest

   # Días posteriores (si ya existe el contenedor)
   docker start redis-dev

   # Verificar
   docker exec redis-dev redis-cli ping
   ```

   **Opción B - Nativo**:
   ```bash
   redis-server --port 6380
   ```

2. **Iniciar servicios** (Celery + Flask):
   ```bash
   # Windows
   .\scripts\start_dev_services.bat

   # Linux/Mac
   ./scripts/start_dev_services.sh
   ```

3. **Habilitar email import** para un processor:
   ```bash
   python scripts/toggle_email.py <processor_id> enable
   ```

4. **Enviar test email**:
   ```bash
   python scripts/test_email_import.py <processor_id> path/to/invoice.pdf
   ```

5. **Verificar resultados**:
   - Logs de Flask (ventana "Flask App")
   - Logs de Celery (ventana "Celery Worker")
   - Base de datos (tabla `email_import_history`)
   - Storage (bucket `invoices` → `incoming_emails/`)

## Troubleshooting

### Redis no conecta
```bash
# Verificar que Redis está corriendo (Docker)
docker exec redis-dev redis-cli ping
# Debería retornar: PONG

# Si no está corriendo (Docker):
docker start redis-dev

# O crear nuevo contenedor:
docker run -d --name redis-dev -p 6380:6379 redis:latest

# Verificar logs:
docker logs redis-dev
```

### Celery no procesa tareas
```bash
# Verificar colas en Redis
redis-cli -p 6380
> KEYS *
> LLEN manual_queue
> LLEN email_queue
```

### Worker no inicia

**Error: AttributeError: Can't get local object 'celery_init_app.<locals>.FlaskTask'**

Este es un problema conocido de Celery en Windows. Solución: usa `--pool=solo`

```bash
# Verificar que estás en el directorio correcto
cd webapp

# Activar entorno virtual
.venv\Scripts\activate  # Windows
source .venv/bin/activate  # Linux/Mac

# Iniciar manualmente con debug
# Windows (DEBE usar --pool=solo)
celery -A make_celery.celery_app worker --loglevel=debug -Q manual_queue,email_queue,celery --pool=solo

# Linux/Mac (puede usar el pool por defecto)
celery -A make_celery.celery_app worker --loglevel=debug -Q manual_queue,email_queue,celery
```

**Nota sobre Windows**: El pool `solo` procesa tareas de una en una (single worker). Para desarrollo local esto es más que suficiente. En producción Linux puedes usar `prefork` (múltiples workers) sin problemas.

### Webhook retorna 401/403
- Verificar que `EMAIL_WEBHOOK_SECRET` en `.env` coincide con el secret usado en el test
- Por defecto: `"change-me-in-prod"`
- El script usa este valor si no se especifica `--secret`
