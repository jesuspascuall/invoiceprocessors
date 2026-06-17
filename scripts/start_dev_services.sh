#!/bin/bash
# Script para iniciar todos los servicios necesarios para desarrollo local
# Requiere: Redis, Python virtual environment

echo "===================================="
echo " Invoice Processor - Dev Services"
echo "===================================="
echo ""

# Verificar si Redis está corriendo
echo "[1/3] Verificando Redis..."
if ! redis-cli -p 6380 ping &> /dev/null; then
    echo "[ERROR] Redis no esta corriendo en puerto 6380"
    echo "Por favor inicia Redis con: redis-server --port 6380"
    echo ""
    exit 1
fi
echo "[OK] Redis esta corriendo"
echo ""

# Verificar entorno virtual
echo "[2/3] Verificando entorno virtual..."
if [ ! -f "webapp/.venv/bin/activate" ]; then
    echo "[ERROR] Entorno virtual no encontrado en webapp/.venv"
    echo "Por favor ejecuta: cd webapp && python -m venv .venv"
    echo ""
    exit 1
fi
echo "[OK] Entorno virtual encontrado"
echo ""

# Función para iniciar servicios
echo "[3/3] Iniciando servicios..."
echo ""

# Celery Worker en background
echo "Iniciando Celery Worker..."
cd webapp
source .venv/bin/activate
celery -A make_celery.celery_app worker --loglevel=info -Q manual_queue,email_queue,celery &
CELERY_PID=$!
cd ..

# Esperar 2 segundos para que Celery se inicie
sleep 2

# Flask App en background
echo "Iniciando Flask App..."
cd webapp
python app.py &
FLASK_PID=$!
cd ..

echo ""
echo "===================================="
echo " Servicios iniciados correctamente"
echo "===================================="
echo ""
echo "Servicios corriendo:"
echo "  - Redis:        redis://localhost:6380"
echo "  - Celery:       Worker con 3 colas (manual_queue, email_queue, celery) [PID: $CELERY_PID]"
echo "  - Flask:        http://localhost:5000 [PID: $FLASK_PID]"
echo ""
echo "Para testear email import:"
echo "  python scripts/test_email_import.py <processor_id> <archivo.pdf>"
echo ""
echo "Para detener los servicios:"
echo "  kill $CELERY_PID $FLASK_PID"
echo ""

# Guardar PIDs en archivo para fácil cleanup
echo "$CELERY_PID" > .dev_services.pid
echo "$FLASK_PID" >> .dev_services.pid

# Esperar a que el usuario termine
trap "kill $CELERY_PID $FLASK_PID 2>/dev/null; rm -f .dev_services.pid; echo 'Servicios detenidos'; exit" INT TERM

echo "Presiona Ctrl+C para detener todos los servicios..."
wait
