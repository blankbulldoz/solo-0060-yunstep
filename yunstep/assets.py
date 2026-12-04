from pathlib import Path

WEB = Path(__file__).with_name('web')
REPO = Path(__file__).resolve().parents[1]
LINK_UNITS = REPO / 'examples' / 'link_units'
LINK_UNIT_FILES = {
    'collector.json',
    'reachability.json',
    'reachability_cycle.json',
    'reachability_bad_order.json',
    'link_good.json',
    'link_cycle.json',
    'link_bad_order.json',
}
ASSETS = {
    '/': ('index.html', 'text/html'),
    '/link': ('link.html', 'text/html'),
    '/yunstep/style.css': ('style.css', 'text/css'),
    '/yunstep/app.js': ('app.js', 'text/javascript'),
    '/yunstep/render.js': ('render.js', 'text/javascript'),
    '/yunstep/witness.js': ('witness.js', 'text/javascript'),
    '/yunstep/link.js': ('link.js', 'text/javascript'),
    '/yunstep/propagation.json': ('propagation.json', 'application/json'),
}


def read_asset(path):
    entry = ASSETS.get(path)
    if entry:
        file, media = entry
        return (WEB / file).read_bytes(), media
    prefix = '/yunstep/link-units/'
    if path.startswith(prefix):
        name = path[len(prefix):]
        if name in LINK_UNIT_FILES:
            return (LINK_UNITS / name).read_bytes(), 'application/json'
    return None
