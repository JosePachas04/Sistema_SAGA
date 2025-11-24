from flask import Flask, render_template, request, redirect, url_for, session, jsonify
from sqlalchemy import create_engine, text
import pandas as pd
import numpy as np
import traceback

app = Flask(__name__)
app.secret_key = 'saga_v17_full_system'

# --- CONEXIÓN ---
CONEXION_DB = 'mssql+pyodbc://PC-LEWIS-GENERAL/SAGA_DB?driver=ODBC+Driver+17+for+SQL+Server&trusted_connection=yes'
engine = create_engine(CONEXION_DB)

# --- RUTAS DE NAVEGACIÓN ---
@app.route('/')
def home(): return redirect(url_for('dashboard')) if 'usuario' in session else render_template('login.html')

@app.route('/login', methods=['POST'])
def login():
    try:
        u = request.form['username']; p = request.form['password']
        with engine.connect() as conn:
            if conn.execute(text("SELECT * FROM Usuarios WHERE Username=:u AND Password=:p"), {'u': u, 'p': p}).fetchone():
                session['usuario'] = u; return redirect(url_for('dashboard'))
        return render_template('login.html', error="Credenciales incorrectas")
    except: return render_template('login.html', error="Error de conexión")

@app.route('/dashboard')
def dashboard(): return render_template('dashboard.html', usuario=session.get('usuario')) if 'usuario' in session else redirect(url_for('home'))

@app.route('/fidelizacion')
def fidelizacion(): return render_template('fidelizacion.html', usuario=session.get('usuario')) if 'usuario' in session else redirect(url_for('home'))

@app.route('/logout')
def logout(): session.pop('usuario', None); return redirect(url_for('home'))

# --- LÓGICA DE FILTROS ---
def construir_filtros(req):
    sql = ["1=1"]; params = {}
    
    # Filtros Dropdown
    if req.args.get('anio') and req.args.get('anio') != 'Todos':
        sql.append("Anio = :anio"); params['anio'] = req.args.get('anio')
    if req.args.get('eess') and req.args.get('eess') != 'Todos':
        sql.append("Nombre_EESS = :eess"); params['eess'] = req.args.get('eess')
    if req.args.get('servicio') and req.args.get('servicio') != 'Todos':
        sql.append("SERVICIO_FULL = :serv"); params['serv'] = req.args.get('servicio')
        
    # Filtros Fecha
    if req.args.get('inicio') and req.args.get('fin'):
        sql.append("Fecha_Atencion >= :ini AND Fecha_Atencion <= :fin")
        params['ini'] = req.args.get('inicio'); params['fin'] = req.args.get('fin')
        
    return " AND ".join(sql), params

def cargar_catalogos():
    filtros = {'eess': [], 'servicios': [], 'anios': []}
    try:
        with engine.connect() as conn:
            filtros['eess'] = [r[0] for r in conn.execute(text("SELECT Nombre_EESS FROM Dim_EESS ORDER BY Nombre_EESS"))]
            filtros['servicios'] = [r[0] for r in conn.execute(text("SELECT Nombre_Servicio FROM Dim_Servicios ORDER BY Nombre_Servicio"))]
            filtros['anios'] = [str(r[0]) for r in conn.execute(text("SELECT DISTINCT Anio FROM Fact_Atenciones ORDER BY Anio DESC"))]
    except: pass
    return filtros

# ==========================================================
# === 1. API DASHBOARD (LA QUE ESTABA FALTANDO) ===
# ==========================================================
@app.route('/api/datos')
def datos_grafico():
    try:
        where, params = construir_filtros(request)
        # Consultamos la VISTA MAESTRA
        df = pd.read_sql(text(f"SELECT * FROM Vista_Saga_Completa WHERE {where}"), engine, params=params)
        
        if df.empty:
            df = pd.DataFrame(columns=['DOC_IDENTIDAD','Nombre_EESS','SERVICIO_FULL','PROFESIONAL','Periodo','Edad','Sexo','Tipo_Prestacion'])

        # KPIs
        kpis = {
            'total': f"{len(df):,}",
            'pacientes': f"{df['DOC_IDENTIDAD'].nunique():,}",
            'medicos': f"{df['PROFESIONAL'].nunique():,}",
            'eess': f"{df['Nombre_EESS'].nunique():,}"
        }

        graficos = {}
        
        # Gráfico 1: Cantidad de FUAS por Periodo
        if 'Periodo' in df.columns and not df.empty:
            # Ordenamos por Mes si es posible, sino por nombre
            mensual = df['Periodo'].value_counts().sort_index()
            graficos['mensual'] = {'labels': mensual.index.tolist(), 'values': mensual.values.tolist()}
        else: graficos['mensual'] = {'labels':[], 'values':[]}

        # Gráfico 2: Edad
        def clas_edad(e): 
            try: return 'Niño (0-11)' if int(e)<=11 else 'Adolescente (12-17)' if int(e)<=17 else 'Joven (18-29)' if int(e)<=29 else 'Adulto (30-59)' if int(e)<=59 else 'Adulto Mayor (60+)'
            except: return 'No Definido'
        
        if not df.empty:
            df['GrupoEdad'] = df['Edad'].apply(clas_edad)
            grupo = df['GrupoEdad'].value_counts().reindex(['Niño (0-11)','Adolescente (12-17)','Joven (18-29)','Adulto (30-59)','Adulto Mayor (60+)']).fillna(0)
            graficos['edad'] = {'labels': grupo.index.tolist(), 'values': grupo.values.tolist()}
            
            g = df['Sexo'].value_counts()
            graficos['genero'] = {'labels': g.index.tolist(), 'values': g.values.tolist()}
            
            p = df['Tipo_Prestacion'].value_counts()
            graficos['prestacion'] = {'labels': p.index.tolist(), 'values': p.values.tolist()}
            
            # Top Rankings
            ts = df['SERVICIO_FULL'].value_counts().head(10)
            graficos['servicios'] = {'labels': ts.index.astype(str).tolist(), 'values': ts.values.tolist()}
            
            te = df['Nombre_EESS'].value_counts().head(10)
            graficos['eess'] = {'labels': te.index.astype(str).tolist(), 'values': te.values.tolist()}
            
            tm = df['PROFESIONAL'].value_counts().head(10)
            graficos['medicos'] = {'labels': tm.index.astype(str).tolist(), 'values': tm.values.tolist()}
            
            # Pacientes únicos por EESS
            pe = df.groupby('Nombre_EESS')['DOC_IDENTIDAD'].nunique().sort_values(ascending=False).head(10)
            graficos['pacientes_eess'] = {'labels': pe.index.astype(str).tolist(), 'values': pe.values.tolist()}
        else:
            # Estructura vacía si no hay datos para evitar error JS
            for k in ['edad','genero','prestacion','servicios','eess','medicos','pacientes_eess']:
                graficos[k] = {'labels':[], 'values':[]}

        return jsonify({'kpis': kpis, 'graficos': graficos, 'filtros': cargar_catalogos()})

    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

# ==========================================================
# === 2. API FIDELIZACIÓN (LOGICA SUNAMPE) ===
# ==========================================================
@app.route('/api/fidelizacion_data')
def fidelizacion_data():
    try:
        # Filtro solo por fechas (ignoramos EESS/Servicio para ver global)
        sql_parts = ["1=1"]
        params = {}
        if request.args.get('inicio') and request.args.get('fin'):
            sql_parts.append("Fecha_Atencion >= :ini AND Fecha_Atencion <= :fin")
            params['ini'] = request.args.get('inicio'); params['fin'] = request.args.get('fin')
        
        where = " AND ".join(sql_parts)

        # Lógica: TOP 20 Pacientes de SUNAMPE con más VISITAS REALES (días únicos)
        sql = f"""
            SELECT TOP 20 
                DOC_IDENTIDAD, 
                MAX(Beneficiario) as Paciente, 
                COUNT(DISTINCT Fecha_Atencion) as Visitas
            FROM Vista_Saga_Completa
            WHERE {where} AND Nombre_EESS LIKE '%SUNAMPE%'
            GROUP BY DOC_IDENTIDAD
            ORDER BY Visitas DESC
        """
        
        with engine.connect() as conn:
            res = conn.execute(text(sql), params).fetchall()
        
        return jsonify({
            'dnis': [r[0] for r in res],
            'labels': [r[1] for r in res],
            'values': [r[2] for r in res]
        })
    except Exception as e: return jsonify({'error': str(e)})

@app.route('/api/detalle_paciente')
def detalle_paciente():
    try:
        dni = request.args.get('dni')
        
        sql_parts = ["1=1"]
        params = {}
        if request.args.get('inicio') and request.args.get('fin'):
            sql_parts.append("Fecha_Atencion >= :ini AND Fecha_Atencion <= :fin")
            params['ini'] = request.args.get('inicio'); params['fin'] = request.args.get('fin')
        
        where = " AND ".join(sql_parts)

        # ¿Dónde más se atendió este DNI?
        sql = f"""
            SELECT Nombre_EESS, COUNT(DISTINCT Fecha_Atencion) as Visitas
            FROM Vista_Saga_Completa
            WHERE {where} AND DOC_IDENTIDAD = :dni
            GROUP BY Nombre_EESS
            ORDER BY Visitas DESC
        """
        params['dni'] = dni
        
        with engine.connect() as conn: res = conn.execute(text(sql), params).fetchall()
        
        # Nombre del paciente
        paciente = "Paciente"
        with engine.connect() as conn:
             r = conn.execute(text("SELECT TOP 1 Beneficiario FROM Dim_Pacientes WHERE Documento=:d"), {'d': dni}).fetchone()
             if r: paciente = r[0]

        return jsonify({
            'paciente': paciente,
            'eess_labels': [r[0] for r in res],
            'eess_values': [r[1] for r in res]
        })
    except Exception as e: return jsonify({'error': str(e)})

if __name__ == '__main__':
    app.run(debug=True, port=5000, threaded=True)