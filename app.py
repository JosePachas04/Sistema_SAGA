import os
import logging
from dotenv import load_dotenv
from flask import Flask, render_template, request, redirect, url_for, session, jsonify
from sqlalchemy import create_engine, text
from werkzeug.utils import secure_filename
import pandas as pd
import traceback

load_dotenv()
app = Flask(__name__)
app.secret_key = os.getenv('FLASK_SECRET_KEY', 'saga_final_key')
app.config['UPLOAD_FOLDER'] = r'C:\SAGA_DATA'

SERVER = os.getenv('DB_SERVER', 'PC-LEWIS-GENERAL')
DATABASE = os.getenv('DB_NAME', 'SAGA_DB')
DRIVER = os.getenv('DB_DRIVER', 'ODBC Driver 17 for SQL Server').replace(' ', '+')
CONEXION_DB = f'mssql+pyodbc://{SERVER}/{DATABASE}?driver={DRIVER}&trusted_connection=yes'
engine = create_engine(CONEXION_DB)

# --- RUTAS DE PÁGINAS ---
@app.route('/')
def home(): return redirect(url_for('dashboard')) if 'usuario' in session else render_template('login.html')

@app.route('/login', methods=['POST'])
def login():
    try:
        u = request.form['username']; p = request.form['password']
        with engine.connect() as conn:
            if conn.execute(text("SELECT * FROM Usuarios WHERE Username=:u AND Password=:p"), {'u': u, 'p': p}).fetchone():
                session['usuario'] = u; return redirect(url_for('dashboard'))
        return render_template('login.html', error="Incorrecto")
    except: return render_template('login.html', error="Error DB")

@app.route('/logout')
def logout(): session.pop('usuario', None); return redirect(url_for('home'))

@app.route('/dashboard')
def dashboard(): return render_template('dashboard.html', usuario=session.get('usuario')) if 'usuario' in session else redirect(url_for('home'))

@app.route('/fidelizacion')
def fidelizacion(): return render_template('fidelizacion.html', usuario=session.get('usuario')) if 'usuario' in session else redirect(url_for('home'))

@app.route('/referencias')
def referencias(): return render_template('referencias.html', usuario=session.get('usuario')) if 'usuario' in session else redirect(url_for('home'))

@app.route('/configuracion')
def configuracion(): return render_template('configuracion.html', usuario=session.get('usuario')) if 'usuario' in session else redirect(url_for('home'))

# --- RUTA DE CARGA ---
@app.route('/subir_archivo', methods=['POST'])
def subir_archivo():
    if 'usuario' not in session: return redirect(url_for('home'))
    file = request.files.get('archivo_csv'); tipo = request.form.get('tipo_carga')
    
    if file and tipo and (file.filename.endswith('.csv') or file.filename.endswith('.txt')):
        try:
            filename = secure_filename(file.filename)
            dest = os.path.join(app.config['UPLOAD_FOLDER'], tipo)
            if not os.path.exists(dest): os.makedirs(dest)
            file.save(os.path.join(dest, filename))
            return render_template('configuracion.html', msg=f"Archivo guardado en {tipo}. El Monitor procesará los datos.", tipo="success", usuario=session['usuario'])
        except Exception as e: return render_template('configuracion.html', msg=f"Error: {e}", tipo="danger", usuario=session['usuario'])
    return render_template('configuracion.html', msg="Error de formato", tipo="danger", usuario=session['usuario'])

# --- HELPERS ---
def construir_filtros(req):
    sql = ["1=1"]; params = {}
    if req.args.get('anio') and req.args.get('anio') != 'Todos': sql.append("Anio = :anio"); params['anio'] = req.args.get('anio')
    if req.args.get('eess') and req.args.get('eess') != 'Todos': sql.append("Nombre_EESS = :eess"); params['eess'] = req.args.get('eess')
    if req.args.get('servicio') and req.args.get('servicio') != 'Todos': sql.append("SERVICIO_FULL = :serv"); params['serv'] = req.args.get('servicio')
    if req.args.get('inicio') and req.args.get('fin'): sql.append("Fecha_Atencion >= :ini AND Fecha_Atencion <= :fin"); params['ini'] = req.args.get('inicio'); params['fin'] = req.args.get('fin')
    return " AND ".join(sql), params

def cargar_catalogos():
    f = {'eess': [], 'servicios': [], 'anios': []}
    try:
        with engine.connect() as conn:
            f['eess'] = [r[0] for r in conn.execute(text("SELECT Nombre_EESS FROM Dim_EESS ORDER BY Nombre_EESS"))]
            f['servicios'] = [r[0] for r in conn.execute(text("SELECT Nombre_Servicio FROM Dim_Servicios ORDER BY Nombre_Servicio"))]
            f['anios'] = [str(r[0]) for r in conn.execute(text("SELECT DISTINCT Anio FROM Fact_Atenciones ORDER BY Anio DESC"))]
    except: pass
    return f

# --- API 1: DASHBOARD GENERAL ---
@app.route('/api/datos')
def datos_grafico():
    try:
        where, p = construir_filtros(request)
        df = pd.read_sql(text(f"SELECT * FROM Vista_Saga_Completa WHERE {where}"), engine, params=p)
        if df.empty: df = pd.DataFrame(columns=['DOC_IDENTIDAD','Nombre_EESS','SERVICIO_FULL','PROFESIONAL','Periodo','Edad','Sexo','Tipo_Prestacion'])

        kpis = {
            'total': f"{len(df):,}",
            'pacientes': f"{df['DOC_IDENTIDAD'].nunique():,}",
            'medicos': f"{df['PROFESIONAL'].nunique():,}",
            'eess': f"{df['Nombre_EESS'].nunique():,}"
        }
        g = {}
        if 'Periodo' in df.columns: 
            m = df['Periodo'].value_counts().sort_index()
            g['mensual'] = {'labels': m.index.tolist(), 'values': m.values.tolist()}
        else: g['mensual'] = {'labels':[], 'values':[]}

        if not df.empty:
            ts = df['SERVICIO_FULL'].value_counts().head(10); g['servicios'] = {'labels': ts.index.astype(str).tolist(), 'values': ts.values.tolist()}
            te = df['Nombre_EESS'].value_counts().head(10); g['eess'] = {'labels': te.index.astype(str).tolist(), 'values': te.values.tolist()}
            tm = df['PROFESIONAL'].value_counts().head(10); g['medicos'] = {'labels': tm.index.astype(str).tolist(), 'values': tm.values.tolist()}
            pe = df.groupby('Nombre_EESS')['DOC_IDENTIDAD'].nunique().sort_values(ascending=False).head(10); g['pacientes_eess'] = {'labels': pe.index.astype(str).tolist(), 'values': pe.values.tolist()}
            g['genero'] = {'labels': df['Sexo'].value_counts().index.tolist(), 'values': df['Sexo'].value_counts().values.tolist()}
            g['prestacion'] = {'labels': df['Tipo_Prestacion'].value_counts().index.tolist(), 'values': df['Tipo_Prestacion'].value_counts().values.tolist()}
            
            def ce(e): return 'Niño' if int(e)<=11 else 'Adolescente' if int(e)<=17 else 'Joven' if int(e)<=29 else 'Adulto' if int(e)<=59 else 'Mayor'
            ge = df['Edad'].apply(ce).value_counts().reindex(['Niño','Adolescente','Joven','Adulto','Mayor']).fillna(0)
            g['edad'] = {'labels': ge.index.tolist(), 'values': ge.values.tolist()}
        else:
            for k in ['edad','genero','prestacion','servicios','eess','medicos','pacientes_eess']: g[k] = {'labels':[], 'values':[]}

        return jsonify({'kpis': kpis, 'graficos': g, 'filtros': cargar_catalogos()})
    except Exception as e: return jsonify({'error': str(e)}), 500

# --- API 2: FIDELIZACIÓN ---
@app.route('/api/fidelizacion_data')
def fidelizacion_data():
    try:
        sql_p = ["1=1"]; p = {}
        if request.args.get('inicio') and request.args.get('fin'):
            sql_p.append("Fecha_Atencion >= :ini AND Fecha_Atencion <= :fin")
            p['ini'] = request.args.get('inicio'); p['fin'] = request.args.get('fin')
        
        # Top Sunampe
        sql = f"SELECT TOP 20 DOC_IDENTIDAD, MAX(Beneficiario), COUNT(DISTINCT Fecha_Atencion) FROM Vista_Saga_Completa WHERE {' AND '.join(sql_p)} AND Nombre_EESS LIKE '%SUNAMPE%' GROUP BY DOC_IDENTIDAD ORDER BY 3 DESC"
        with engine.connect() as conn: res = conn.execute(text(sql), p).fetchall()
        return jsonify({'dnis': [r[0] for r in res], 'labels': [r[1] for r in res], 'values': [r[2] for r in res]})
    except Exception as e: return jsonify({'error': str(e)})

@app.route('/api/detalle_paciente')
def detalle_paciente():
    try:
        dni = request.args.get('dni'); p = {'dni': dni}; sql_p = ["1=1"]
        if request.args.get('inicio') and request.args.get('fin'):
            sql_p.append("Fecha_Atencion >= :ini AND Fecha_Atencion <= :fin")
            p['ini'] = request.args.get('inicio'); p['fin'] = request.args.get('fin')
        
        sql = f"SELECT Nombre_EESS, COUNT(DISTINCT Fecha_Atencion) FROM Vista_Saga_Completa WHERE {' AND '.join(sql_p)} AND DOC_IDENTIDAD = :dni GROUP BY Nombre_EESS ORDER BY 2 DESC"
        with engine.connect() as conn: 
            res = conn.execute(text(sql), p).fetchall()
            pac = conn.execute(text("SELECT TOP 1 Beneficiario FROM Dim_Pacientes WHERE Documento=:d"), {'d': dni}).fetchone()
        return jsonify({'paciente': pac[0] if pac else 'Desc', 'eess_labels': [r[0] for r in res], 'eess_values': [r[1] for r in res]})
    except Exception as e: return jsonify({'error': str(e)})

# --- API 3: REFERENCIAS ---
@app.route('/api/referencias_data')
def referencias_data():
    try:
        sql_where = ["1=1"]; params = {}
        if request.args.get('inicio') and request.args.get('fin'):
            sql_where.append("Fecha_Solicitud >= :ini AND Fecha_Solicitud <= :fin")
            params['ini'] = request.args.get('inicio'); params['fin'] = request.args.get('fin')
        
        where = " AND ".join(sql_where)
        df = pd.read_sql(text(f"SELECT * FROM Vista_Referencias_Completa WHERE {where}"), engine, params=params)
        
        if df.empty: return jsonify({'error': 'Sin datos', 'kpis':{}, 'graficos':{}})

        kpis = {
            'total': f"{len(df):,}",
            'pacientes': f"{df['DNI_PACIENTE'].nunique():,}",
            'destinos': f"{df['EESS_DESTINO'].nunique():,}",
            'aceptadas': f"{len(df[df['ESTADO'].str.contains('ACEPT', case=False, na=False)]):,}"
        }
        # Gráficos
        graficos = {}
        
        # 1. Mensual
        if 'Mes' in df.columns:
            mensual = df['Mes'].value_counts().sort_index()
            meses_map = {1:'Ene', 2:'Feb', 3:'Mar', 4:'Abr', 5:'May', 6:'Jun', 7:'Jul', 8:'Ago', 9:'Sep', 10:'Oct', 11:'Nov', 12:'Dic'}
            labels_mes = [meses_map.get(m, str(m)) for m in mensual.index]
            graficos['mensual'] = {'labels': labels_mes, 'values': mensual.values.tolist()}
        
        # 2. Top Destinos (Mantenemos top 10 aquí porque son muchos)
        dest = df['EESS_DESTINO'].value_counts().head(10)
        graficos['destinos'] = {'labels': dest.index.astype(str).tolist(), 'values': dest.values.tolist()}
        
        # 3. Especialidades (SIN LÍMITE para el Scroll)
        # Quitamos .head(10) y ordenamos
        esp = df['ESPECIALIDAD'].value_counts() 
        graficos['especialidades'] = {'labels': esp.index.astype(str).tolist(), 'values': esp.values.tolist()}
        
        # 4. Estado
        est = df['ESTADO'].value_counts()
        graficos['estado'] = {'labels': est.index.astype(str).tolist(), 'values': est.values.tolist()}

        return jsonify({'kpis': kpis, 'graficos': graficos})
    except Exception as e: return jsonify({'error': str(e)})

if __name__ == '__main__':
    app.run(debug=True, port=5000)