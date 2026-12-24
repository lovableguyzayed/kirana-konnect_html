"""Search as people type it: static/js/search.js, run with Node (skipped without it)."""
import json
import os
import shutil
import subprocess

import pytest

JS = os.path.join(os.path.dirname(__file__), '..', 'static', 'js')
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(not NODE, reason='needs Node')

RUN = '''
const fs = require('fs'); global.window = global; global.KK = {};
(0, eval)(fs.readFileSync(process.argv[1] + '/search.js', 'utf8'));
const { names, asked } = JSON.parse(process.argv[2]);
console.log(JSON.stringify(asked.map(q => KK.search(q, names, x => x).map(x => x.name))));
'''

SHOP = [{'name': n} for n in ('Basmati Chawal', 'Atta 5 kg', 'Amul Doodh 500 ml', 'Parle-G 10 Rs', 'Chini', 'Dalda 1 kg', 'Toor Dal',
                              'Namak Tata', 'Chana', 'Sarso Tel', 'Til', 'Lux Sabun', 'Maggi 70 g', 'Urad Dal')]


def search(names, asked):
    out = subprocess.run([NODE, '-e', RUN, JS, json.dumps({'names': names, 'asked': asked})], capture_output=True, text=True, check=True)
    return dict(zip(asked, json.loads(out.stdout)))


def test_every_spelling_finds_the_item():
    want = {'Basmati Chawal': ['chawal', 'chaval', 'chawl', 'चावल', 'rice'], 'Atta 5 kg': ['atta', 'aata', 'आटा'], 'Amul Doodh 500 ml': ['doodh', 'dudh', 'दूध', 'milk', '500'],
            'Parle-G 10 Rs': ['parle g', 'parleg', 'पारले'], 'Chini': ['chini', 'cheeni', 'चीनी', 'sugar'], 'Namak Tata': ['namak', 'tata namak', 'नमक', 'salt'],
            'Lux Sabun': ['sabun', 'साबुन', 'soap'], 'Maggi 70 g': ['magi', 'maggie', 'मैगी'], 'Toor Dal': ['dal', 'daal', 'दाल', 'toor', 'tur'], 'Urad Dal': ['उड़द']}
    found = search(SHOP, [q for qs in want.values() for q in qs])
    wrong = {q: found[q] for name, qs in want.items() for q in qs if not found[q] or found[q][0] != name}
    assert not wrong


def test_different_things_stay_apart():
    found = search(SHOP, ['til', 'tel', 'chini', 'chana', 'xyz', '   '])
    assert found['til'] == ['Til'] and found['tel'] == ['Sarso Tel']
    assert found['chini'] == ['Chini'] and found['chana'] == ['Chana']
    assert found['xyz'] == [] and found['   '] == []


def test_barcode_phone_and_type():
    shop = [{'name': 'Lays', 'code': '8901491101837', 'type': 'snacks'}, {'name': 'Sunita Devi', 'phone': '9812345678'}, {'name': 'रमेश'}]
    found = search(shop, ['8901491101837', '890149', 'snacks', '345678', 'सुनीता', 'sunitha', 'ramesh'])
    assert found['8901491101837'] == ['Lays'] and found['890149'] == [] and found['snacks'] == ['Lays']
    assert found['345678'] == found['सुनीता'] == found['sunitha'] == ['Sunita Devi'] and found['ramesh'] == ['रमेश']


def test_every_ready_item_is_found_by_its_hindi_name():
    code = open(os.path.join(JS, 'ready-list.js'), encoding='utf-8').read()
    rows = [line.split('|') for line in code.replace('`', '\n').split('\n') if '|' in line]
    items = [(r[0].strip(), r[1].strip()) for r in rows if any('\u0900' <= c <= '\u097f' for c in r[1])]
    assert len(items) > 150
    found = search([{'name': n} for n, _ in items], [h for _, h in items])
    missing = [(n, h) for n, h in items if n not in found[h]]
    assert len(missing) <= 3, missing
