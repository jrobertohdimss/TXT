"""
app_micros.py  –  Portal de recepción de archivos TXT por Micro (v3)
Arrancar: uvicorn app_micros:app --host 0.0.0.0 --port 8020 --reload
"""

import os, json, re
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional
from io import BytesIO

import pandas as pd
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Depends
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel
from dotenv import load_dotenv

load_dotenv()

# ══════════════════════════════════════════════════════════════════════════════
#  CONFIG
# ══════════════════════════════════════════════════════════════════════════════
JWT_SECRET  = os.getenv("JWT_SECRET_MICROS", "micros_secreto_cambia_2026")
ALGORITHM   = "HS256"
TOKEN_HOURS = 8

SAVE_ROOT = Path(os.getenv(
    "MICROS_SAVE_ROOT",
    r"C:\Users\jose.hernandezdia\Documents\Supervicion Personal\movimientos plantilla\txt"
))
DATA_DIR      = Path(os.getenv("MICROS_DATA_DIR", "data_micros"))
USERS_FILE    = DATA_DIR / "usuarios.json"
EXCEL_META    = DATA_DIR / "excel_activo.json"
REGISTROS_FILE = DATA_DIR / "registros.json"
ENTREGAS_FILE = DATA_DIR / "entregas.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)
PORT      = int(os.getenv("MICROS_PORT", 8020))
MEXICO_TZ = timezone(timedelta(hours=-6))

# ══════════════════════════════════════════════════════════════════════════════
#  CATÁLOGO MICROS → CORREOS
# ══════════════════════════════════════════════════════════════════════════════
MICRO_CORREOS: dict[int, list[str]] = {
    1: ["alejandra.fernandezh@imss.gob.mx","jose.hernandezdia@imss.gob.mx",
        "josefina.perezval@imss.gob.mx","naharay.herrera@imss.gob.mx",
        "sergio.guerreror@imss.gob.mx","subdele.zacmor@imss.gob.mx",
        "yuliana.lopezh@imss.gob.mx"],
    2: ["andres.hernandezhzd@imss.gob.mx","arielrm24@hotmail.com",
        "idda.alvarez@imss.gob.mx","jazmin.estrada@imss.gob.mx"],
    3: ["amayrany.vazquez@imss.gob.mx","diana.sanchezba@imss.gob.mx",
        "miguel.gorrostieta@imss.gob.mx","leticia.martinezba@imss.gob.mx",
        "isabel.cedano@imss.gob.mx","omar.arenas@imss.gob.mx",
        "steffany.quintanilla@imss.gob.mx"],
    4: ["adriel.rivera@imss.gob.mx","jose.brito@imss.gob.mx",
        "nancy.salgado@imss.gob.mx","yuridia.rivas@imss.gob.mx"],
    5: ["alma.razo@imss.gob.mx","german.tapia@imss.gob.mx",
        "rodolfo.garciaf@imss.gob.mx"],
    7: ["josue.jaimeh@imss.gob.mx","miguel.alvarez@imss.gob.mx"],
}

# Correos que son administradores (pueden registrarse con ADMIN_SECRET aunque no estén en CORREO_MICROS)
ADMIN_CORREOS = {
    "jose.hernandezdia@imss.gob.mx",
    "angel.cuevas@imss.gob.mx",
    "alberto.garciame@imss.gob.mx",
    "isbeidy.leana@imss.gob.mx",
    "alejandra.fernandezh@imss.gob.mx",
    "alan.torrest@imss.gob.mx",
    "sergio.guerreror@imss.gob.mx",
}

CORREO_MICROS: dict[str, list[int]] = {}
for _m, _cs in MICRO_CORREOS.items():
    for _c in _cs:
        CORREO_MICROS.setdefault(_c, []).append(_m)

# ══════════════════════════════════════════════════════════════════════════════
#  JSON HELPERS
# ══════════════════════════════════════════════════════════════════════════════
def _read(path: Path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default
    return default

def _write(path: Path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8"
    )

def now_mx() -> str:
    return datetime.now(MEXICO_TZ).strftime("%Y%m%d_%H%M%S")

def now_mx_iso() -> str:
    return datetime.now(MEXICO_TZ).isoformat()

# ══════════════════════════════════════════════════════════════════════════════
#  SEGURIDAD
# ══════════════════════════════════════════════════════════════════════════════
pwd_ctx       = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/token")

def _load_users() -> dict:  return _read(USERS_FILE, {})
def _save_users(u: dict):   _write(USERS_FILE, u)

def _make_token(correo: str) -> str:
    from datetime import datetime as dt
    exp = dt.utcnow() + timedelta(hours=TOKEN_HOURS)
    return jwt.encode({"sub": correo, "exp": exp}, JWT_SECRET, algorithm=ALGORITHM)

async def get_current_user(token: str = Depends(oauth2_scheme)) -> dict:
    exc = HTTPException(status_code=401, detail="Sesión inválida o expirada")
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[ALGORITHM])
        correo  = payload.get("sub")
        if not correo: raise exc
    except JWTError:
        raise exc
    users = _load_users()
    if correo not in users: raise exc
    u = dict(users[correo])
    u["correo"] = correo
    return u

# ══════════════════════════════════════════════════════════════════════════════
#  APP
# ══════════════════════════════════════════════════════════════════════════════
app = FastAPI(title="Portal Micros TXT v3")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)

# ─────────────────────────────────────────────────────────────────────────────
#  AUTH
# ─────────────────────────────────────────────────────────────────────────────
@app.post("/api/token")
async def login(form: OAuth2PasswordRequestForm = Depends()):
    correo = form.username.lower().strip()
    users  = _load_users()
    u      = users.get(correo)
    if not u or not pwd_ctx.verify(form.password, u["hash"]):
        raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos")

    if u.get("es_admin"):
        micros = sorted(MICRO_CORREOS.keys())  # admin ve TODAS
    else:
        # micros guardadas en el registro del usuario (asignadas por admin)
        micros = sorted(u.get("micros", CORREO_MICROS.get(correo, [])))

    return {
        "access_token": _make_token(correo),
        "token_type":   "bearer",
        "correo":        correo,
        "nombre":        u.get("nombre", correo),
        "es_admin":      u.get("es_admin", False),
        "micros":        micros,
    }

class RegPayload(BaseModel):
    correo:       str
    nombre:       str
    password:     str
    admin_secret: Optional[str] = None
    micros:       list[int] = []   # micros que el usuario podrá ver

@app.post("/api/register")
async def register(p: RegPayload):
    secret_env   = os.getenv("ADMIN_SECRET", "")
    es_admin_req = bool(secret_env and p.admin_secret == secret_env)
    correo       = p.correo.lower().strip()

    es_correo_admin = correo in ADMIN_CORREOS
    es_correo_micro = correo in CORREO_MICROS

    # Con código de admin → puede registrar CUALQUIER correo con las micros que elija
    # Sin código → solo correos del catálogo
    if not es_admin_req and not es_correo_admin and not es_correo_micro:
        raise HTTPException(status_code=400,
            detail=f"El correo '{correo}' no está en la lista autorizada. "
                   f"Si eres administrador, usa el código de acceso para registrar este correo.")

    users = _load_users()
    if correo in users:
        raise HTTPException(status_code=409, detail="Usuario ya existe. Inicia sesión.")

    # Asignar micros y rol
    if es_correo_admin:
        micros_asignadas = [1,2,3,4,5,7]
        is_admin = True
    elif es_admin_req and p.micros:
        # Admin creando usuario con micros específicas
        micros_asignadas = sorted(p.micros)
        is_admin = False
    elif es_admin_req:
        micros_asignadas = sorted(CORREO_MICROS.get(correo, []))
        is_admin = False
    else:
        micros_asignadas = sorted(CORREO_MICROS.get(correo, []))
        is_admin = False

    users[correo] = {
        "nombre":   p.nombre,
        "hash":     pwd_ctx.hash(p.password),
        "es_admin": is_admin,
        "micros":   micros_asignadas,
    }
    _save_users(users)
    return {"ok": True, "micros": micros_asignadas}

# ─── Gestión de usuarios (solo admin) ─────────────────────────────────────────
@app.get("/api/usuarios")
async def listar_usuarios(user: dict = Depends(get_current_user)):
    if not user.get("es_admin"):
        raise HTTPException(status_code=403, detail="Solo administradores")
    users = _load_users()
    return [
        {
            "correo":   c,
            "nombre":   u.get("nombre", ""),
            "es_admin": u.get("es_admin", False),
            "micros":   u.get("micros", CORREO_MICROS.get(c, [])),
        }
        for c, u in users.items()
    ]

class UserUpdatePayload(BaseModel):
    nombre:   Optional[str]      = None
    micros:   Optional[list[int]] = None
    password: Optional[str]      = None
    es_admin: Optional[bool]     = None

@app.patch("/api/usuarios/{correo_target}")
async def actualizar_usuario(
    correo_target: str,
    p: UserUpdatePayload,
    user: dict = Depends(get_current_user),
):
    if not user.get("es_admin"):
        raise HTTPException(status_code=403, detail="Solo administradores")
    users = _load_users()
    ct = correo_target.lower().strip()
    if ct not in users:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    if p.nombre   is not None: users[ct]["nombre"]   = p.nombre
    if p.micros   is not None: users[ct]["micros"]   = sorted(p.micros)
    if p.es_admin is not None: users[ct]["es_admin"] = p.es_admin
    if p.password:             users[ct]["hash"]     = pwd_ctx.hash(p.password)
    _save_users(users)
    return {"ok": True, "correo": ct, "micros": users[ct].get("micros", [])}

@app.delete("/api/usuarios/{correo_target}")
async def eliminar_usuario(correo_target: str, user: dict = Depends(get_current_user)):
    if not user.get("es_admin"):
        raise HTTPException(status_code=403, detail="Solo administradores")
    users = _load_users()
    ct = correo_target.lower().strip()
    if ct not in users:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    if ct == user["correo"]:
        raise HTTPException(status_code=400, detail="No puedes eliminarte a ti mismo")
    del users[ct]
    _save_users(users)
    return {"ok": True}

# ─────────────────────────────────────────────────────────────────────────────
#  CARGA EXCEL  (admin)
# ─────────────────────────────────────────────────────────────────────────────
@app.post("/api/excel/cargar")
async def cargar_excel(
    archivo: UploadFile = File(...),
    user:    dict = Depends(get_current_user),
):
    if not user.get("es_admin"):
        raise HTTPException(status_code=403, detail="Solo administradores")

    content = await archivo.read()
    try:
        df = pd.read_excel(BytesIO(content), engine="openpyxl", dtype=str)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"No se pudo leer el Excel: {e}")

    df.columns = [c.strip() for c in df.columns]

    # Detectar columna Micro
    col_micro = next((c for c in df.columns if c.lower() in ("micro","microregión","microregion")), None)
    if col_micro is None:
        raise HTTPException(status_code=422,
            detail=f"No se encontró columna 'Micro'. Columnas: {list(df.columns)}")

    # Detectar columnas clave
    col_nombre    = next((c for c in df.columns if c.lower() == "nombre"),              "Nombre")
    col_matricula = next((c for c in df.columns if c.lower() == "matricula"),           "Matricula")
    col_fecha     = next((c for c in df.columns if c.lower() == "fecha"),               "Fecha")
    col_quincena  = next((c for c in df.columns if c.lower() in ("quincena","quincina")), None)

    df[col_micro] = pd.to_numeric(df[col_micro], errors="coerce")
    df = df.dropna(subset=[col_micro]).copy()
    df[col_micro] = df[col_micro].astype(int)
    df = df.fillna("").astype(str)
    df[col_micro] = df[col_micro].astype(int)

    # Construye registros indexados por micro, cada fila con id único
    registros: dict[str, list] = {}
    quincenas_encontradas: set = set()

    for idx, row in df.iterrows():
        m        = str(int(float(row[col_micro])))
        quincena = row.get(col_quincena, "").strip() if col_quincena else ""
        if quincena:
            quincenas_encontradas.add(quincena)
        rec = {
            "id":        f"{m}_{idx}",
            "Nombre":    row.get(col_nombre, ""),
            "Matricula": row.get(col_matricula, ""),
            "Fecha":     row.get(col_fecha, ""),
            "Quincena":  quincena,
            "Micro":     int(float(row[col_micro])),
        }
        # Incluye todas las demás columnas
        for c in df.columns:
            if c not in (col_micro, col_nombre, col_matricula, col_fecha, col_quincena or ""):
                rec[c] = row.get(c, "")
        registros.setdefault(m, []).append(rec)

    _write(REGISTROS_FILE, registros)
    meta = {
        "nombre_archivo":    archivo.filename,
        "cargado_en":        now_mx_iso(),
        "cargado_por":       user["correo"],
        "total_filas":       len(df),
        "micros_en_excel":   sorted(registros.keys()),
        "filas_por_micro":   {m: len(v) for m, v in registros.items()},
        "quincenas":         sorted(quincenas_encontradas),
        "col_quincena":      col_quincena or "",
    }
    _write(EXCEL_META, meta)

    return {"ok": True, "total_filas": len(df),
            "micros": sorted(registros.keys()),
            "filas_por_micro": meta["filas_por_micro"],
            "quincenas": sorted(quincenas_encontradas)}

@app.get("/api/excel/info")
async def excel_info(user: dict = Depends(get_current_user)):
    return _read(EXCEL_META, None)

@app.get("/api/excel/registros/{micro}")
async def registros_micro(micro: int, user: dict = Depends(get_current_user)):
    correo = user["correo"]
    micros_usuario = set(user.get("micros", CORREO_MICROS.get(correo, [])))
    if not user.get("es_admin") and micro not in micros_usuario:
        raise HTTPException(status_code=403, detail="Sin acceso a esta micro")
    registros = _read(REGISTROS_FILE, {})
    return registros.get(str(micro), [])

# ─────────────────────────────────────────────────────────────────────────────
#  SUBIR TXT POR REGISTRO INDIVIDUAL
# ─────────────────────────────────────────────────────────────────────────────
@app.post("/api/upload/{micro}/{registro_id}")
async def upload_txt(
    micro:         int,
    registro_id:   str,
    archivo:       UploadFile = File(...),
    justificacion: str        = Form(...),
    user:          dict       = Depends(get_current_user),
):
    correo = user["correo"]
    # El usuario tiene acceso si es admin, si está en el catálogo, O si tiene la micro asignada
    micros_usuario = set(user.get("micros", CORREO_MICROS.get(correo, [])))
    if micro not in MICRO_CORREOS:
        raise HTTPException(status_code=404, detail="Micro no registrada")
    if not user.get("es_admin") and micro not in micros_usuario:
        raise HTTPException(status_code=403, detail="Sin permiso para esta micro")
    if len(justificacion.strip()) < 30:
        raise HTTPException(status_code=422,
            detail=f"Justificación muy corta ({len(justificacion.strip())} chars). Mínimo 30.")

    fname = (archivo.filename or "archivo.pdf").strip()
    if not fname.lower().endswith(".pdf"):
        raise HTTPException(status_code=422, detail="Solo archivos .pdf")

    content = await archivo.read()
    if len(content) > 100 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Archivo > 100 MB")

    # Verificar que el registro existe
    registros = _read(REGISTROS_FILE, {})
    regs_micro = registros.get(str(micro), [])
    registro = next((r for r in regs_micro if r["id"] == registro_id), None)
    if not registro:
        raise HTTPException(status_code=404, detail="Registro no encontrado en el Excel")

    # Guardar archivo — carpeta: SAVE_ROOT / quincena_XXXX / micro_X / fecha /
    ts        = now_mx()
    quincena  = registro.get("Quincena", "").strip().replace("/", "-") or "sin_quincena"
    safe_quin = re.sub(r"[^\w\-]", "_", quincena)
    dest_dir  = SAVE_ROOT / f"quincena_{safe_quin}" / f"micro_{micro}"
    dest_dir.mkdir(parents=True, exist_ok=True)

    safe_name   = re.sub(r"[^\w.\-]", "_", fname)
    safe_correo = correo.split("@")[0].replace(".", "_")
    matricula   = re.sub(r"\W", "", registro.get("Matricula", "sin_mat"))
    dest_file   = dest_dir / f"{ts}_{matricula}_{safe_name}"

    try:
        dest_file.write_bytes(content)
    except OSError as e:
        raise HTTPException(status_code=500,
            detail=f"No se pudo guardar en '{dest_dir}': {e}")

    # Registrar entrega + evento de auditoría
    entregas = _read(ENTREGAS_FILE, [])
    entrada = {
        "id":               f"{ts}_{micro}_{registro_id}",
        "ts":               ts,
        "fecha_iso":        now_mx_iso(),
        "micro":            micro,
        "quincena":         quincena,
        "registro_id":      registro_id,
        "matricula":        registro.get("Matricula", ""),
        "nombre_empleado":  registro.get("Nombre", ""),
        "fecha_registro":   registro.get("Fecha", ""),
        "correo":           correo,
        "nombre_usuario":   user.get("nombre", correo),
        "archivo_original": fname,
        "ruta_guardada":    str(dest_file),
        "bytes":            len(content),
        "justificacion":    justificacion.strip(),
        "activo":           True,   # False cuando se elimina
    }
    entregas.append(entrada)
    _write(ENTREGAS_FILE, entregas)

    # Auditoría
    _registrar_auditoria({
        "accion":       "SUBIDA",
        "entrega_id":   entrada["id"],
        "micro":        micro,
        "registro_id":  registro_id,
        "matricula":    registro.get("Matricula", ""),
        "empleado":     registro.get("Nombre", ""),
        "archivo":      fname,
        "correo":       correo,
        "nombre":       user.get("nombre", correo),
        "ts":           ts,
        "fecha_iso":    now_mx_iso(),
        "ruta":         str(dest_file),
    })

    return {"ok": True, "micro": micro, "guardado_en": str(dest_file), "bytes": len(content)}

# ─────────────────────────────────────────────────────────────────────────────
#  AUDITORÍA
# ─────────────────────────────────────────────────────────────────────────────
AUDITORIA_FILE = DATA_DIR / "auditoria.json"

def _registrar_auditoria(evento: dict):
    log = _read(AUDITORIA_FILE, [])
    log.append(evento)
    _write(AUDITORIA_FILE, log)

@app.get("/api/auditoria")
async def get_auditoria(user: dict = Depends(get_current_user)):
    if not user.get("es_admin"):
        raise HTTPException(status_code=403, detail="Solo administradores")
    return _read(AUDITORIA_FILE, [])

# ─────────────────────────────────────────────────────────────────────────────
#  VER ARCHIVO PDF
# ─────────────────────────────────────────────────────────────────────────────
@app.get("/api/ver")
async def ver_pdf(id: str, user: dict = Depends(get_current_user)):
    """Sirve el PDF. Uso: /api/ver?id=<entrega_id>"""
    correo         = user["correo"]
    es_admin       = user.get("es_admin", False)
    micros_usuario = set(user.get("micros", CORREO_MICROS.get(correo, [])))

    entregas = _read(ENTREGAS_FILE, [])
    entrega  = next((e for e in entregas if e.get("id") == id), None)
    if not entrega:
        raise HTTPException(status_code=404, detail=f"Entrega no encontrada: {id}")

    micro = entrega.get("micro", 0)
    if not es_admin and micro not in micros_usuario:
        raise HTTPException(status_code=403, detail="Sin acceso a este archivo")

    ruta = entrega.get("ruta_guardada", "")
    if not ruta or not Path(ruta).exists():
        raise HTTPException(status_code=404, detail=f"Archivo no encontrado en disco: {ruta}")

    return FileResponse(
        ruta,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{entrega["archivo_original"]}"'}
    )

# ─────────────────────────────────────────────────────────────────────────────
#  CONSULTA ENTREGAS
# ─────────────────────────────────────────────────────────────────────────────
@app.get("/api/entregas/{micro}")
async def get_entregas(micro: int, user: dict = Depends(get_current_user)):
    correo = user["correo"]
    micros_usuario = set(user.get("micros", CORREO_MICROS.get(correo, [])))
    if not user.get("es_admin") and micro not in micros_usuario:
        raise HTTPException(status_code=403, detail="Sin acceso")
    todas = _read(ENTREGAS_FILE, [])
    # Incluye entregas sin campo "activo" (compatibilidad con datos anteriores)
    return [e for e in todas if e.get("micro") == micro and e.get("activo", True)]

@app.get("/api/entregas")
async def get_todas(user: dict = Depends(get_current_user)):
    if not user.get("es_admin"):
        raise HTTPException(status_code=403, detail="Solo administradores")
    # Admin ve todas incluyendo eliminadas (para auditoría)
    return _read(ENTREGAS_FILE, [])

@app.get("/api/quincenas")
async def get_quincenas(user: dict = Depends(get_current_user)):
    todas = _read(ENTREGAS_FILE, [])
    # Incluye entregas sin campo "activo" (compatibilidad con datos anteriores)
    qs = sorted(
        set(e.get("quincena","") for e in todas
            if e.get("quincena","") and e.get("activo", True)),
        reverse=True
    )
    return qs

@app.delete("/api/entregas/{entrega_id}")
async def eliminar_entrega(entrega_id: str, user: dict = Depends(get_current_user)):
    """
    Elimina una entrega:
    - Admin: puede eliminar cualquier entrega
    - Usuario normal: solo puede eliminar sus propias entregas
    Siempre deja registro en auditoría y marca la entrega como inactiva.
    """
    correo         = user["correo"]
    es_admin       = user.get("es_admin", False)
    micros_usuario = set(user.get("micros", CORREO_MICROS.get(correo, [])))

    entregas = _read(ENTREGAS_FILE, [])
    idx      = next((i for i, e in enumerate(entregas) if e.get("id") == entrega_id), None)
    if idx is None:
        raise HTTPException(status_code=404, detail="Entrega no encontrada")

    entrega = entregas[idx]

    # Verificar permiso: admin o dueño de la entrega con acceso a esa micro
    es_duenio = entrega.get("correo") == correo
    micro     = entrega.get("micro", 0)
    tiene_micro = micro in micros_usuario

    if not es_admin and not (es_duenio and tiene_micro):
        raise HTTPException(status_code=403,
            detail="Solo puedes eliminar archivos que tú mismo hayas subido")

    # Borrar archivo físico
    ruta = entrega.get("ruta_guardada", "")
    archivo_borrado = False
    if ruta:
        try:
            p = Path(ruta)
            if p.exists():
                p.unlink()
                archivo_borrado = True
        except OSError:
            pass

    # Marcar como inactiva (no borrar del historial)
    entregas[idx]["activo"]          = False
    entregas[idx]["eliminado_por"]   = correo
    entregas[idx]["eliminado_nombre"]= user.get("nombre", correo)
    entregas[idx]["eliminado_ts"]    = now_mx()
    entregas[idx]["eliminado_iso"]   = now_mx_iso()
    _write(ENTREGAS_FILE, entregas)

    # Auditoría
    _registrar_auditoria({
        "accion":          "ELIMINACION",
        "entrega_id":      entrega_id,
        "micro":           micro,
        "registro_id":     entrega.get("registro_id", ""),
        "matricula":       entrega.get("matricula", ""),
        "empleado":        entrega.get("nombre_empleado", ""),
        "archivo":         entrega.get("archivo_original", ""),
        "subido_por":      entrega.get("correo", ""),
        "eliminado_por":   correo,
        "eliminado_nombre": user.get("nombre", correo),
        "ts":              now_mx(),
        "fecha_iso":       now_mx_iso(),
        "archivo_borrado": archivo_borrado,
        "ruta":            ruta,
    })

    return {
        "ok":              True,
        "entrega_id":      entrega_id,
        "archivo_borrado": archivo_borrado,
    }

@app.get("/api/historico/{quincena}")
async def historico_quincena(quincena: str, user: dict = Depends(get_current_user)):
    correo   = user["correo"]
    es_admin = user.get("es_admin", False)
    micros_u = set(user.get("micros", CORREO_MICROS.get(correo, [])))
    todas    = _read(ENTREGAS_FILE, [])
    resultado = []
    for e in todas:
        if e.get("quincena", "") != quincena:
            continue
        if not e.get("activo", True):
            continue  # ocultar eliminadas en histórico normal
        micro = e.get("micro", 0)
        if es_admin or micro in micros_u:
            resultado.append(e)
    return resultado

# ─────────────────────────────────────────────────────────────────────────────
#  FRONTEND
# ─────────────────────────────────────────────────────────────────────────────
@app.get("/")
async def index():
    for p in ("index_micros.html", "ui/index.html", "index.html"):
        if Path(p).exists():
            return FileResponse(p, media_type="text/html")
    raise HTTPException(status_code=404, detail="Frontend no encontrado")

# ─────────────────────────────────────────────────────────────────────────────
#  STARTUP SEED
# ─────────────────────────────────────────────────────────────────────────────
@app.on_event("startup")
async def seed():
    ap = os.getenv("ADMIN_PASS", "")
    if not ap:
        return

    # Lista de administradores — todos con acceso a todas las micros
    ADMINS = [
        ("jose.hernandezdia@imss.gob.mx",    "Jose Roberto Hernandez Diaz"),
        ("angel.cuevas@imss.gob.mx",         "Angel Cuevas"),
        ("alberto.garciame@imss.gob.mx",     "Alberto Garcia"),
        ("isbeidy.leana@imss.gob.mx",        "Isbeidy Leana"),
        ("alejandra.fernandezh@imss.gob.mx", "Alejandra Fernandez"),
        ("alan.torrest@imss.gob.mx",         "Alan Torres"),
        ("sergio.guerreror@imss.gob.mx",     "Sergio Guerrero"),
    ]
    # También el ADMIN_CORREO del .env si está definido
    ac = os.getenv("ADMIN_CORREO", "").lower().strip()
    if ac and not any(a[0] == ac for a in ADMINS):
        ADMINS.append((ac, "Administrador"))

    users = _load_users()
    changed = False
    for correo, nombre in ADMINS:
        if correo not in users:
            users[correo] = {
                "nombre":   nombre,
                "hash":     pwd_ctx.hash(ap),
                "es_admin": True,
                "micros":   [1, 2, 3, 4, 5, 7],
            }
            changed = True
        else:
            # Asegurar que es_admin y micros estén correctos aunque ya exista
            updated = False
            if not users[correo].get("es_admin"):
                users[correo]["es_admin"] = True
                updated = True
            if users[correo].get("micros") != [1,2,3,4,5,7]:
                users[correo]["micros"] = [1,2,3,4,5,7]
                updated = True
            if updated:
                changed = True
    if changed:
        _save_users(users)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=PORT)
