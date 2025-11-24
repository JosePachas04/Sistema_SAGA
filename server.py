from waitress import serve
from app import app
import logging

# Configurar Log del Servidor
logging.basicConfig(filename='saga_server.log', level=logging.INFO)

if __name__ == "__main__":
    print("-------------------------------------------------------")
    print(" SAGA SYSTEM ENTERPRISE - SERVIDOR ONLINE")
    print("-------------------------------------------------------")
    print(" Acceso local: http://localhost:8080")
    print("-------------------------------------------------------")
    
    try:
        # 6 Hilos para soportar múltiples usuarios a la vez
        serve(app, host='0.0.0.0', port=8080, threads=6)
    except Exception as e:
        print(f"Error fatal: {e}")
        logging.error(f"Server crash: {e}")