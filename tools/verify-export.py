"""Compare the reconstructed files with the import manifest without running services."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def verify():
    manifest = json.loads((ROOT / 'MANIFEST.json').read_text(encoding='utf-8'))
    seen = set()
    errors = []
    for entry in manifest['files']:
        name = entry['path']
        relative_path = Path(name)
        path = ROOT / relative_path
        if name in seen or relative_path.is_absolute() or not path.resolve().is_relative_to(ROOT):
            errors.append(f'Chemin invalide ou dupliqué : {name}')
            continue
        seen.add(name)
        if path.is_symlink() or not path.is_file():
            errors.append(f'Fichier absent ou lien symbolique : {name}')
            continue
        with path.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if digest != entry['sha256']:
            errors.append(f'Empreinte différente : {name}')
    for error in errors:
        print(error, file=sys.stderr)
    if not errors:
        print(f'{len(seen)} imports vérifiés selon MANIFEST.json')
    return int(bool(errors))


if __name__ == '__main__':
    sys.exit(verify())
