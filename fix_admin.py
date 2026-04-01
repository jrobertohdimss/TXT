import json, hashlib, os
from pathlib import Path

# Hash simple con hashlib para evitar el problema de bcrypt
import subprocess, sys
subprocess.run([sys.executable, '-m', 'pip', 'install', 'bcrypt==4.0.1', '-q'])

from passlib.context import CryptContext
pwd = CryptContext(schemes=['bcrypt'], deprecated='auto')

p = Path('data_micros/usuarios.json')
p.parent.mkdir(exist_ok=True)
data = {'jose.hernandezdia@imss.gob.mx': {'nombre': 'Administrador', 'hash': pwd.hash('gato123'), 'es_admin': True}}
p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
print('Listo:', p.read_text()[:100])
