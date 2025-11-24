from sqlalchemy import create_engine, text

# --- CAMBIA ESTO POR TU SERVIDOR REAL ---
# Ejemplo: 'LOCALHOST\SQLEXPRESS' o '.' o 'DESKTOP-XXXXXX'
NOMBRE_SERVIDOR = 'PC-LEWIS-GENERAL' 
BASE_DATOS = 'SAGA_DB'

# Cadena de conexión
CONEXION_DB = f'mssql+pyodbc://{NOMBRE_SERVIDOR}/{BASE_DATOS}?driver=ODBC+Driver+17+for+SQL+Server&trusted_connection=yes'

try:
    print(f"Intentando conectar a: {NOMBRE_SERVIDOR}...")
    engine = create_engine(CONEXION_DB)
    
    with engine.connect() as conn:
        result = conn.execute(text("SELECT 1")).fetchone()
        print("------------------------------------------------")
        print("✅ ¡ÉXITO! CONEXIÓN ESTABLECIDA CORRECTAMENTE.")
        print("------------------------------------------------")
        
except Exception as e:
    print("------------------------------------------------")
    print("❌ ERROR DE CONEXIÓN:")
    print(e)
    print("------------------------------------------------")
    print("Posibles causas:")
    print("1. El nombre del servidor está mal escrito.")
    print("2. No tienes instalado el 'ODBC Driver 17 for SQL Server'.")