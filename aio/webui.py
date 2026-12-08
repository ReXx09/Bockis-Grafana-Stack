"""Fixed asset routes; never resolve a user-provided path on disk."""
from pathlib import Path
ROOT = Path(__file__).with_name('web')
ASSETS = {'/': ('index.html','text/html; charset=utf-8'), '/index.html': ('index.html','text/html; charset=utf-8'), '/assets/control.css': ('control.css','text/css; charset=utf-8'), '/assets/control.js': ('control.js','application/javascript; charset=utf-8')}

def asset(path):
    if path not in ASSETS:
        return None
    filename, content_type = ASSETS[path]
    return (ROOT / filename).read_bytes(), content_type
