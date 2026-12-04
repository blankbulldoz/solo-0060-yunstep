from pathlib import Path

WEB = Path(__file__).with_name('web')
ASSETS = {
    '/': ('index.html', 'text/html'),
    '/yunstep/style.css': ('style.css', 'text/css'),
    '/yunstep/app.js': ('app.js', 'text/javascript'),
    '/yunstep/batch.js': ('batch.js', 'text/javascript'),
    '/yunstep/render.js': ('render.js', 'text/javascript'),
    '/yunstep/witness.js': ('witness.js', 'text/javascript'),
    '/yunstep/propagation.json': ('propagation.json', 'application/json'),
    '/yunstep/batch-request-low.json': ('batch-request-low.json', 'application/json'),
}


def read_asset(path):
    entry = ASSETS.get(path)
    if entry:
        file, media = entry
        return (WEB / file).read_bytes(), media
    return None
