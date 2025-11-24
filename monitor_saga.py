import time
import os
import pandas as pd
from sqlalchemy import create_engine, text
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
import traceback

# --- CONFIGURACIÓN ---
CARPETA_A_VIGILAR = r'C:\SAGA_DATA'
# Ajusta el servidor si es necesario
CONEXION_DB = 'mssql+pyodbc://PC-LEWIS-GENERAL/SAGA_DB?driver=ODBC+Driver+17+for+SQL+Server&trusted_connection=yes'

class CargadorSaga(FileSystemEventHandler):
    def on_created(self, event):
        # Detectar nuevo archivo (CSV o TXT)
        if not event.is_directory and (event.src_path.endswith('.csv') or event.src_path.endswith('.txt')):
            time.sleep(2) # Esperamos a que el archivo termine de copiarse
            print(f"--> DETECTADO NUEVO ARCHIVO: {event.src_path}")
            self.procesar_y_cargar(event.src_path)

    def procesar_y_cargar(self, ruta_archivo):
        try:
            print(f"--> 1. Leyendo archivo...")
            # low_memory=False evita advertencias con archivos grandes
            df = pd.read_csv(ruta_archivo, sep=';', encoding='latin-1', low_memory=False)
            
            # Normalizar columnas (Mayúsculas, sin espacios, sin puntos)
            df.columns = [c.strip().replace(" ", "_").replace(".", "").upper() for c in df.columns]
            total_filas = len(df)
            print(f"--> 2. Procesando {total_filas} registros (Modo: Sin Pérdida de Datos)...")

            # --- LIMPIEZA Y PREPARACIÓN (RELLENAR VACÍOS EN LUGAR DE BORRAR) ---
            
            # 1. EESS (Establecimiento)
            col_eess = next((c for c in df.columns if 'NOMBRE' in c and 'EESS' in c), 'NOMBRE_EESS')
            df[col_eess] = df[col_eess].fillna('EESS DESCONOCIDO').astype(str)
            
            # 2. SERVICIO (Código + Descripción)
            col_cod_s = next((c for c in df.columns if 'COD' in c and 'SERVICIO' in c), None)
            col_des_s = next((c for c in df.columns if 'DESCRIPCION' in c and 'SERVICIO' in c), None)
            
            if col_cod_s and col_des_s: 
                # Concatenamos rellenando vacíos con cadena vacía para que no falle
                df['TEMP_SERVICIO'] = df[col_cod_s].fillna('').astype(str) + " - " + df[col_des_s].fillna('').astype(str)
            else: 
                # Si no hay código, usamos solo descripción
                df['TEMP_SERVICIO'] = df[col_des_s].fillna('SERVICIO DESCONOCIDO') if col_des_s else 'DESCONOCIDO'
            
            # 3. PERSONAL (Profesional)
            col_prof = next((c for c in df.columns if 'NOMBRE' in c and 'PROFESIONAL' in c), None)
            col_tipo_prof = next((c for c in df.columns if 'TIPO' in c and 'PROFESIONAL' in c), None)
            
            if not col_prof: 
                df['NOMBRE_PROF_FINAL'] = 'NO REGISTRADO'
            else:
                df['NOMBRE_PROF_FINAL'] = df[col_prof].fillna('NO REGISTRADO')

            df['TIPO_PROF_FINAL'] = df[col_tipo_prof].fillna('NO ESPECIFICADO') if col_tipo_prof else 'NO ESPECIFICADO'

            # 4. PACIENTE (Documento y Nombre)
            col_doc = next((c for c in df.columns if 'DOC' in c or 'DNI' in c), None)
            col_pac_nom = next((c for c in df.columns if 'BENEFICIARIO' in c), None)
            col_sexo = 'SEXO' if 'SEXO' in df.columns else None
            
            # Lógica robusta: Si falta DNI, generamos uno temporal basado en el índice
            if col_doc: 
                df[col_doc] = df[col_doc].fillna('S/D').astype(str)
            else: 
                df['DOC_DUMMY'] = 'SD-' + df.index.astype(str)
                col_doc = 'DOC_DUMMY'
            
            if col_pac_nom: 
                df[col_pac_nom] = df[col_pac_nom].fillna('PACIENTE ANONIMO')
            else: 
                df['PAC_DUMMY'] = 'ANONIMO'
                col_pac_nom = 'PAC_DUMMY'

            if col_sexo: 
                df[col_sexo] = df[col_sexo].fillna('NO DEFINIDO')
            else: 
                df['SEXO_DUMMY'] = 'NO DEFINIDO'
                col_sexo = 'SEXO_DUMMY'
            
            # 5. FECHAS Y EDAD
            col_fecha = next((c for c in df.columns if 'FECHA' in c and 'ATENCION' in c), None)
            if col_fecha:
                # Convertimos fecha, los errores se vuelven NaT (Not a Time)
                df['FECHA_ATENCION'] = pd.to_datetime(df[col_fecha], dayfirst=True, errors='coerce')
                df['ANIO'] = df['FECHA_ATENCION'].dt.year.fillna(0).astype(int)
                df['MES'] = df['FECHA_ATENCION'].dt.month.fillna(0).astype(int)
            else:
                df['FECHA_ATENCION'] = None
                df['ANIO'] = 0
                df['MES'] = 0

            df['EDAD_CLEAN'] = pd.to_numeric(df['EDAD'], errors='coerce').fillna(0).astype(int)
            
            col_prest = next((c for c in df.columns if 'PRESTACION' in c), None)
            df['PRESTACION_FINAL'] = df[col_prest].fillna('NO DEFINIDO') if col_prest else 'NO DEFINIDO'
            
            col_periodo = next((c for c in df.columns if 'PERIODO' in c), None)
            df['PERIODO_FINAL'] = df[col_periodo].fillna('') if col_periodo else ''

            # --- CREACIÓN DE DIMENSIONES (Tablas únicas) ---
            print("--> 3. Generando catálogos únicos...")

            # Dimensión EESS
            dim_eess = pd.DataFrame({'Nombre_EESS': df[col_eess].unique()})
            dim_eess['ID_EESS'] = dim_eess.index + 1
            
            # Dimensión Servicios
            dim_serv = pd.DataFrame({'Nombre_Servicio': df['TEMP_SERVICIO'].unique()})
            dim_serv['ID_Servicio'] = dim_serv.index + 1
            
            # Dimensión Personal
            dim_pers = df[['NOMBRE_PROF_FINAL', 'TIPO_PROF_FINAL']].drop_duplicates().reset_index(drop=True)
            dim_pers['ID_Personal'] = dim_pers.index + 1
            dim_pers.rename(columns={'NOMBRE_PROF_FINAL': 'Nombre_Personal', 'TIPO_PROF_FINAL': 'Tipo_Profesional'}, inplace=True)
            
            # Dimensión Pacientes
            dim_pac = df[[col_doc, col_sexo, col_pac_nom]].drop_duplicates(subset=[col_doc]).reset_index(drop=True)
            dim_pac['ID_Paciente'] = dim_pac.index + 1
            dim_pac.rename(columns={col_doc: 'Documento', col_sexo: 'Sexo', col_pac_nom: 'Beneficiario'}, inplace=True)

            print("--> 4. Mapeando datos (JOIN)...")
            
            # Cruzamos los datos originales con los IDs generados (LEFT JOIN para no perder nada)
            df = df.merge(dim_eess, left_on=col_eess, right_on='Nombre_EESS', how='left')
            df = df.merge(dim_serv, left_on='TEMP_SERVICIO', right_on='Nombre_Servicio', how='left')
            df = df.merge(dim_pers, left_on=['NOMBRE_PROF_FINAL', 'TIPO_PROF_FINAL'], right_on=['Nombre_Personal', 'Tipo_Profesional'], how='left')
            df = df.merge(dim_pac, left_on=col_doc, right_on='Documento', how='left')

            # Preparamos la Tabla de Hechos (Solo IDs y Valores numéricos/fechas)
            fact_table = df[[
                'ID_EESS', 'ID_Servicio', 'ID_Personal', 'ID_Paciente',
                'FECHA_ATENCION', 'ANIO', 'MES', 'PERIODO_FINAL', 'EDAD_CLEAN', 'PRESTACION_FINAL'
            ]].copy()
            
            fact_table.rename(columns={
                'FECHA_ATENCION': 'Fecha_Atencion', 
                'ANIO': 'Anio', 
                'MES': 'Mes', 
                'PERIODO_FINAL': 'Periodo',
                'EDAD_CLEAN': 'Edad', 
                'PRESTACION_FINAL': 'Tipo_Prestacion'
            }, inplace=True)

            # --- CARGA A SQL SERVER ---
            engine = create_engine(CONEXION_DB, fast_executemany=True)
            
            print("--> 5. Limpiando base de datos antigua...")
            with engine.connect() as conn:
                # Borramos en orden inverso para respetar las Claves Foráneas
                for t in ['Fact_Atenciones','Dim_Pacientes','Dim_Personal','Dim_Servicios','Dim_EESS']:
                    conn.execute(text(f"DELETE FROM {t}"))
                conn.commit()
            
            print("--> 6. Insertando Dimensiones...")
            dim_eess.to_sql('Dim_EESS', engine, if_exists='append', index=False)
            dim_serv.to_sql('Dim_Servicios', engine, if_exists='append', index=False)
            dim_pers.to_sql('Dim_Personal', engine, if_exists='append', index=False)
            dim_pac.to_sql('Dim_Pacientes', engine, if_exists='append', index=False)
            
            print(f"--> 7. Insertando {len(fact_table)} Atenciones (Hechos)...")
            # Chunksize 10000 evita saturar la memoria RAM
            fact_table.to_sql('Fact_Atenciones', engine, if_exists='append', index=False, chunksize=10000)
            
            print("--> ¡PROCESO TERMINADO CORRECTAMENTE!")

        except Exception as e:
            print(f"--> ERROR CRÍTICO: {e}")
            traceback.print_exc()

def escanear_al_inicio():
    # Busca archivos existentes al arrancar el programa
    archivos = [f for f in os.listdir(CARPETA_A_VIGILAR) if f.endswith('.csv') or f.endswith('.txt')]
    if archivos:
        print(f"--> Archivo encontrado al inicio: {archivos[0]}")
        c = CargadorSaga()
        c.procesar_y_cargar(os.path.join(CARPETA_A_VIGILAR, archivos[0]))
    else:
        print("--> Carpeta vacía. Esperando archivos...")

if __name__ == "__main__":
    # Crear carpeta si no existe
    if not os.path.exists(CARPETA_A_VIGILAR):
        os.makedirs(CARPETA_A_VIGILAR)
    
    print(f"--- MONITOR SAGA ACTIVO ---")
    print(f"Vigilando carpeta: {CARPETA_A_VIGILAR}")
    print("Presiona Ctrl+C para salir.")

    # 1. Escaneo inicial
    escanear_al_inicio()

    # 2. Iniciar vigilancia
    event_handler = CargadorSaga()
    observer = Observer()
    observer.schedule(event_handler, CARPETA_A_VIGILAR, recursive=False)
    observer.start()
    
    # Bucle principal (CORREGIDO)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        observer.stop()
    
    observer.join()