import time
import os
import logging
import pandas as pd
from sqlalchemy import create_engine, text
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from dotenv import load_dotenv
import traceback

# --- 1. CONFIGURACIÓN ---
load_dotenv()
SERVER = os.getenv('DB_SERVER', 'PC-LEWIS-GENERAL')
DATABASE = os.getenv('DB_NAME', 'SAGA_DB')
DRIVER = os.getenv('DB_DRIVER', 'ODBC Driver 17 for SQL Server').replace(' ', '+')
CONEXION_DB = f'mssql+pyodbc://{SERVER}/{DATABASE}?driver={DRIVER}&trusted_connection=yes'
CARPETA_A_VIGILAR = r'C:\SAGA_DATA'

# Configurar Log
logging.basicConfig(
    filename='saga_monitor.log',
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

class CargadorSaga(FileSystemEventHandler):
    def on_created(self, event):
        if not event.is_directory and (event.src_path.endswith('.csv') or event.src_path.endswith('.txt')):
            time.sleep(2) 
            print(f"--> DETECTADO: {event.src_path}")
            self.analizar_y_procesar(event.src_path)

    # --- LECTOR INTELIGENTE ---
    def leer_archivo_inteligente(self, ruta):
        print("--> Buscando cabecera correcta...")
        for i in range(10):
            try:
                try: df = pd.read_csv(ruta, sep=';', encoding='latin-1', header=i, low_memory=False)
                except: df = pd.read_csv(ruta, sep=',', encoding='utf-8', header=i, low_memory=False)
                
                cols = [str(c).strip().replace(" ", "_").replace(".", "").upper() for c in df.columns]
                
                if 'NRO_HOJA_REFERENCIA' in cols or 'EESS_DESTINO' in cols or 'UPS_DESTINO' in cols:
                    print(f"--> Cabecera REFERENCIAS encontrada en fila {i+1}")
                    df.columns = cols
                    return df, 'REFERENCIAS'
                
                if 'DOC_IDENTIDAD' in cols or 'BENEFICIARIO' in cols:
                    print(f"--> Cabecera ATENCIONES encontrada en fila {i+1}")
                    df.columns = cols
                    return df, 'ATENCIONES'
            except: continue

        print("--> Advertencia: No se detectó cabecera estándar. Usando fila 1.")
        try:
            df = pd.read_csv(ruta, sep=';', encoding='latin-1', header=0, low_memory=False)
            df.columns = [str(c).strip().replace(" ", "_").replace(".", "").upper() for c in df.columns]
            return df, 'DESCONOCIDO'
        except: return None, None

    def analizar_y_procesar(self, ruta):
        try:
            df, tipo_detectado = self.leer_archivo_inteligente(ruta)
            if df is None or df.empty: print("--> Error: Archivo vacío."); return

            if tipo_detectado == 'DESCONOCIDO':
                cols = df.columns.tolist()
                if any('REF' in c for c in cols) or any('DESTINO' in c for c in cols): tipo_detectado = 'REFERENCIAS'
                else: tipo_detectado = 'ATENCIONES'

            if tipo_detectado == 'REFERENCIAS':
                print("--> MODO CONFIRMADO: REFERENCIAS MEDICAS")
                self.procesar_referencias(df)
            else:
                print("--> MODO CONFIRMADO: ATENCIONES (FUAS)")
                self.procesar_atenciones(df)

        except Exception as e:
            print(f"Error crítico: {e}")
            traceback.print_exc()

    # ---------------------------------------------------------
    # MÓDULO 1: ATENCIONES
    # ---------------------------------------------------------
    def procesar_atenciones(self, df):
        try:
            print(f"--> [ATENCIONES] Procesando {len(df)} registros...")
            
            col_eess = next((c for c in df.columns if 'NOMBRE' in c and 'EESS' in c), None)
            if not col_eess: col_eess = df.columns[0]
            df[col_eess] = df[col_eess].fillna('EESS DESCONOCIDO').astype(str)
            
            col_cod_s = next((c for c in df.columns if 'COD' in c and 'SERVICIO' in c), None)
            col_des_s = next((c for c in df.columns if 'DESCRIPCION' in c and 'SERVICIO' in c), None)
            if col_cod_s and col_des_s: df['TEMP_SERVICIO'] = df[col_cod_s].fillna('').astype(str) + " - " + df[col_des_s].fillna('').astype(str)
            elif col_des_s: df['TEMP_SERVICIO'] = df[col_des_s].fillna('SERVICIO DESCONOCIDO')
            else: df['TEMP_SERVICIO'] = 'DESCONOCIDO'
            
            col_prof = next((c for c in df.columns if 'NOMBRE' in c and 'PROFESIONAL' in c), None)
            col_tipo_prof = next((c for c in df.columns if 'TIPO' in c and 'PROFESIONAL' in c), None)
            df['NOMBRE_PROF_FINAL'] = df[col_prof].fillna('NO REGISTRADO') if col_prof else 'NO REGISTRADO'
            df['TIPO_PROF_FINAL'] = df[col_tipo_prof].fillna('NO ESPECIFICADO') if col_tipo_prof else 'NO ESPECIFICADO'

            col_doc = next((c for c in df.columns if 'DOC' in c or 'DNI' in c), None)
            col_pac_nom = next((c for c in df.columns if 'BENEFICIARIO' in c), None)
            col_sexo = 'SEXO' if 'SEXO' in df.columns else None
            
            if col_doc: df[col_doc] = df[col_doc].fillna('S/D').astype(str)
            else: df['DOC_DUMMY'] = 'SD-' + df.index.astype(str); col_doc = 'DOC_DUMMY'
            if col_pac_nom: df[col_pac_nom] = df[col_pac_nom].fillna('PACIENTE ANONIMO')
            else: df['PAC_DUMMY'] = 'ANONIMO'; col_pac_nom = 'PAC_DUMMY'
            if col_sexo: df[col_sexo] = df[col_sexo].fillna('NO DEFINIDO')
            else: df['SEXO_DUMMY'] = 'NO DEFINIDO'; col_sexo = 'SEXO_DUMMY'
            
            col_fecha = next((c for c in df.columns if 'FECHA' in c and 'ATENCION' in c), None)
            if col_fecha:
                df['FECHA_ATENCION'] = pd.to_datetime(df[col_fecha], dayfirst=True, errors='coerce')
                df['ANIO'] = df['FECHA_ATENCION'].dt.year.fillna(0).astype(int)
                df['MES'] = df['FECHA_ATENCION'].dt.month.fillna(0).astype(int)
            else: df['FECHA_ATENCION'] = None; df['ANIO'] = 0; df['MES'] = 0

            df['EDAD_CLEAN'] = pd.to_numeric(df['EDAD'], errors='coerce').fillna(0).astype(int)
            col_prest = next((c for c in df.columns if 'PRESTACION' in c), None)
            df['PRESTACION_FINAL'] = df[col_prest].fillna('NO DEFINIDO') if col_prest else 'NO DEFINIDO'
            col_periodo = next((c for c in df.columns if 'PERIODO' in c), None)
            df['PERIODO_FINAL'] = df[col_periodo].fillna('') if col_periodo else ''

            print("--> [ATENCIONES] Generando Modelo Estrella...")
            dim_eess = pd.DataFrame({'Nombre_EESS': df[col_eess].unique()}); dim_eess['ID_EESS'] = dim_eess.index + 1
            dim_serv = pd.DataFrame({'Nombre_Servicio': df['TEMP_SERVICIO'].unique()}); dim_serv['ID_Servicio'] = dim_serv.index + 1
            dim_pers = df[['NOMBRE_PROF_FINAL', 'TIPO_PROF_FINAL']].drop_duplicates().reset_index(drop=True); dim_pers['ID_Personal'] = dim_pers.index + 1
            dim_pers.rename(columns={'NOMBRE_PROF_FINAL': 'Nombre_Personal', 'TIPO_PROF_FINAL': 'Tipo_Profesional'}, inplace=True)
            dim_pac = df[[col_doc, col_sexo, col_pac_nom]].drop_duplicates(subset=[col_doc]).reset_index(drop=True); dim_pac['ID_Paciente'] = dim_pac.index + 1
            dim_pac.rename(columns={col_doc: 'Documento', col_sexo: 'Sexo', col_pac_nom: 'Beneficiario'}, inplace=True)

            df = df.merge(dim_eess, left_on=col_eess, right_on='Nombre_EESS', how='left')
            df = df.merge(dim_serv, left_on='TEMP_SERVICIO', right_on='Nombre_Servicio', how='left')
            df = df.merge(dim_pers, left_on=['NOMBRE_PROF_FINAL', 'TIPO_PROF_FINAL'], right_on=['Nombre_Personal', 'Tipo_Profesional'], how='left')
            df = df.merge(dim_pac, left_on=col_doc, right_on='Documento', how='left')

            fact_table = df[['ID_EESS', 'ID_Servicio', 'ID_Personal', 'ID_Paciente', 'FECHA_ATENCION', 'ANIO', 'MES', 'PERIODO_FINAL', 'EDAD_CLEAN', 'PRESTACION_FINAL']].copy()
            fact_table.rename(columns={'FECHA_ATENCION': 'Fecha_Atencion', 'ANIO': 'Anio', 'MES': 'Mes', 'PERIODO_FINAL': 'Periodo', 'EDAD_CLEAN': 'Edad', 'PRESTACION_FINAL': 'Tipo_Prestacion'}, inplace=True)

            engine = create_engine(CONEXION_DB, fast_executemany=True)
            print("--> [ATENCIONES] Actualizando SQL Server...")
            with engine.connect() as conn:
                for t in ['Fact_Atenciones','Dim_Pacientes','Dim_Personal','Dim_Servicios','Dim_EESS']: conn.execute(text(f"DELETE FROM {t}")); conn.commit()
            
            dim_eess.to_sql('Dim_EESS', engine, if_exists='append', index=False)
            dim_serv.to_sql('Dim_Servicios', engine, if_exists='append', index=False)
            dim_pers.to_sql('Dim_Personal', engine, if_exists='append', index=False)
            dim_pac.to_sql('Dim_Pacientes', engine, if_exists='append', index=False)
            fact_table.to_sql('Fact_Atenciones', engine, if_exists='append', index=False, chunksize=10000)
            print("--> [ATENCIONES] ¡CARGA FINALIZADA!")

        except Exception as e: traceback.print_exc()

    # ---------------------------------------------------------
    # MÓDULO 2: REFERENCIAS (CON FIX DE FECHAS)
    # ---------------------------------------------------------
    def procesar_referencias(self, df):
        try:
            print(f"--> [REFERENCIAS] Procesando {len(df)} registros...")
            
            # Búsqueda de columnas
            def get_col(keys):
                return next((c for c in df.columns if any(k == c for k in keys)), None) or \
                       next((c for c in df.columns if any(k in c for k in keys)), None)

            c_hoja = get_col(['NRO_HOJA_REFERENCIA', 'HOJA_REF', 'NRO_REFERENCIA'])
            c_origen = get_col(['EESS_ORIGEN', 'ORIGEN', 'IPRESS_ORIGEN'])
            c_destino = get_col(['EESS_DESTINO', 'DESTINO', 'IPRESS_DESTINO'])
            c_esp = get_col(['ESPECIALIDAD'])
            c_motivo = get_col(['MOTIVO_REFERENCIA', 'MOTIVO'])
            c_estado = get_col(['ESTADO', 'SITUACION', 'EST_REFERENCIA'])
            c_ups = get_col(['UPS_DESTINO', 'UPS'])
            c_dni = get_col(['DOC_IDENTIDAD', 'DNI', 'NRO_DOC'])
            c_pac = get_col(['BENEFICIARIO', 'PACIENTE', 'NOMBRE_PACIENTE'])
            c_sexo = get_col(['SEXO'])
            c_fecha = get_col(['FECHA_SOLICITUD', 'FECHA_REF', 'FECHA_REGISTRO']) # Prioridad a registro

            # Rellenos
            df[c_origen] = df[c_origen].fillna('DESCONOCIDO')
            df[c_destino] = df[c_destino].fillna('DESCONOCIDO')
            df[c_esp] = df[c_esp].fillna('NO REGISTRADO')
            
            # Truncamos textos largos para evitar errores SQL
            df[c_motivo] = df[c_motivo].fillna('S/D').astype(str).str.slice(0, 450)
            df[c_estado] = df[c_estado].fillna('PENDIENTE').astype(str).str.slice(0, 450)
            
            df[c_dni] = df[c_dni].fillna('S/D').astype(str)
            df[c_pac] = df[c_pac].fillna('ANONIMO')
            df[c_sexo] = df[c_sexo].fillna('S/D')

            # --- FECHAS (FIX: EVITAR DESBORDAMIENTO) ---
            if c_fecha:
                # 1. Convertir a datetime
                df['FECHA_REAL'] = pd.to_datetime(df[c_fecha], dayfirst=True, errors='coerce')
                
                # 2. Filtrar fechas locas (año < 1900 o > 2100)
                mask_invalid = (df['FECHA_REAL'].dt.year < 1900) | (df['FECHA_REAL'].dt.year > 2100)
                df.loc[mask_invalid, 'FECHA_REAL'] = None
                
                df['ANIO'] = df['FECHA_REAL'].dt.year.fillna(0).astype(int)
                df['MES'] = df['FECHA_REAL'].dt.month.fillna(0).astype(int)
                
                # 3. Convertir a string ISO (YYYY-MM-DD) para SQL Server
                # Esto evita que SQL intente parsear milisegundos raros
                df['FECHA_REAL'] = df['FECHA_REAL'].dt.strftime('%Y-%m-%d')
            else:
                df['FECHA_REAL'] = None; df['ANIO'] = 0; df['MES'] = 0

            # Dimensiones
            print("--> [REFERENCIAS] Creando dimensiones...")
            d_dest = pd.DataFrame({'Nombre_Destino': df[c_destino].unique()}); d_dest['ID_EESS_Destino'] = d_dest.index + 1
            d_esp = pd.DataFrame({'Nombre_Especialidad': df[c_esp].unique()}); d_esp['ID_Especialidad'] = d_esp.index + 1
            d_mot = pd.DataFrame({'Nombre_Motivo': df[c_motivo].unique()}); d_mot['ID_Motivo'] = d_mot.index + 1
            d_est = pd.DataFrame({'Descripcion_Estado': df[c_estado].unique()}); d_est['ID_Estado'] = d_est.index + 1
            
            d_pac = df[[c_dni, c_pac, c_sexo]].drop_duplicates(c_dni); d_pac['ID_Paciente_Ref'] = d_pac.index + 1
            d_pac.columns = ['Documento','Beneficiario','Sexo','ID_Paciente_Ref']
            d_orig = pd.DataFrame({'Nombre_EESS': df[c_origen].unique()}); d_orig['ID_EESS'] = d_orig.index + 1

            # Join
            df = df.merge(d_dest, left_on=c_destino, right_on='Nombre_Destino')
            df = df.merge(d_esp, left_on=c_esp, right_on='Nombre_Especialidad')
            df = df.merge(d_mot, left_on=c_motivo, right_on='Nombre_Motivo')
            df = df.merge(d_est, left_on=c_estado, right_on='Descripcion_Estado')
            df = df.merge(d_orig, left_on=c_origen, right_on='Nombre_EESS')
            df = df.merge(d_pac, left_on=c_dni, right_on='Documento')

            fact = df[['ID_Paciente_Ref', 'ID_EESS', 'ID_EESS_Destino', 'ID_Especialidad', 'ID_Motivo', 'ID_Estado', 'FECHA_REAL', 'ANIO', 'MES']].copy()
            fact['Numero_Hoja_Ref'] = df.get(c_hoja, 'S/N').fillna('S/N')
            fact['Ups_Destino'] = df.get(c_ups, '').fillna('').astype(str).str.slice(0, 200)
            
            fact.rename(columns={'ID_EESS': 'ID_EESS_Origen', 'FECHA_REAL': 'Fecha_Solicitud', 'ANIO': 'Anio', 'MES': 'Mes'}, inplace=True)

            engine = create_engine(CONEXION_DB, fast_executemany=True)
            print("--> [REFERENCIAS] Actualizando SQL Server...")
            with engine.connect() as conn:
                for t in ['Fact_Referencias','Dim_Pacientes_Ref','Dim_EESS_Destino','Dim_Especialidad_Ref','Dim_Motivo_Ref','Dim_Estado_Ref']:
                    conn.execute(text(f"DELETE FROM {t}")); conn.commit()

            d_dest.to_sql('Dim_EESS_Destino', engine, if_exists='append', index=False)
            d_esp.to_sql('Dim_Especialidad_Ref', engine, if_exists='append', index=False)
            d_mot.to_sql('Dim_Motivo_Ref', engine, if_exists='append', index=False)
            d_est.to_sql('Dim_Estado_Ref', engine, if_exists='append', index=False)
            d_pac.to_sql('Dim_Pacientes_Ref', engine, if_exists='append', index=False)
            fact.to_sql('Fact_Referencias', engine, if_exists='append', index=False, chunksize=10000)
            
            print("--> [REFERENCIAS] ¡CARGA COMPLETADA!")

        except Exception as e:
            print(f"Error Ref: {e}")
            traceback.print_exc()

if __name__ == "__main__":
    for sub in ['', 'ATENCIONES', 'REFERENCIAS']:
        if not os.path.exists(os.path.join(CARPETA_A_VIGILAR, sub)): os.makedirs(os.path.join(CARPETA_A_VIGILAR, sub))
    
    print(f"--- MONITOR SAGA v26.1 (FECHA FIX) ACTIVO ---")
    for root, dirs, files in os.walk(CARPETA_A_VIGILAR):
        for f in files:
            if f.endswith('.csv') or f.endswith('.txt'):
                CargadorSaga().analizar_y_procesar(os.path.join(root, f))

    obs = Observer(); obs.schedule(CargadorSaga(), CARPETA_A_VIGILAR, recursive=True); obs.start()
    try:
        while True: time.sleep(1)
    except KeyboardInterrupt: obs.stop(); obs.join()