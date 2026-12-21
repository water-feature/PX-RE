#!/usr/bin/env python3
"""Check browser recipe integrity and Python-source drift without firmware."""
import hashlib
import json
from pathlib import Path
import re
from browser_sources import source_paths

ROOT = Path(__file__).resolve().parents[1]


def main():
    script = (ROOT / 'website/recipe.js').read_text()
    assignment = script.split('globalThis.PX_RECIPE_JSON = ', 1)[1].strip().removesuffix(';')
    payload = json.loads(assignment)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    pin = re.search(r'"([0-9a-f]{64})"', (ROOT / 'website/recipe-pin.js').read_text())[1]
    if digest != pin:
        raise SystemExit('Browser recipe integrity mismatch')
    recipe = json.loads(payload)
    expected_paths = {str(p.relative_to(ROOT)) for p in source_paths(ROOT)}
    if set(recipe['sources']) != expected_paths:
        raise SystemExit('Direct builder source inventory changed; regenerate browser recipe')
    for name, expected in recipe['sources'].items():
        path = ROOT / name
        if not path.is_relative_to(ROOT / 'firmware_builder/direct') or '..' in Path(name).parts:
            raise SystemExit('Unsafe recipe source path')
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise SystemExit('Direct builder changed; regenerate browser recipe: ' + name)
    patcher = (ROOT / 'website/patcher.js').read_text()
    page = (ROOT / 'website/index.html').read_text()
    validator = (ROOT / 'firmware_builder/direct/build.py').read_text()
    count = re.search(r'len\(pairs\)\s*!=\s*(\d+)', validator)[1]
    if (f"const FINAL_SHA256 = '{recipe['final_sha256']}'" not in patcher
            or recipe['final_sha256'] not in page
            or f'count === {count} ' not in patcher
            or f'{count} unwind' not in page):
        raise SystemExit('Browser output identity or unwind count differs from direct builder')
    for component in recipe['components']:
        cursor = component['factory_size']
        previous_end = 0
        for w in component['writes']:
            end = w['offset'] + w['size']
            if w['offset'] < previous_end or end > component['final_size'] or w['size'] <= 0:
                raise SystemExit('Invalid recipe ownership')
            if end > cursor:
                if w['offset'] > cursor:
                    raise SystemExit('Unowned recipe extension')
                cursor = end
            previous_end = end
        if cursor != component['final_size']:
            raise SystemExit('Incomplete recipe extension')
    print('PASS: browser recipe integrity, source pins and ownership extents')


if __name__ == '__main__':
    main()
