import ast
import pathlib
import re
import string
import sys
import unittest
from unittest import mock

from cctv_desktop import i18n
from cctv_desktop.i18n import EN, tr

SRC = pathlib.Path(i18n.__file__).parent
THAI = re.compile('[\u0e00-\u0e7f]')
ALLOWED = {('settings.py', 'ไทย'), ('desktop_entry.py', 'Keywords=cctv;camera;nvr;กล้อง;วงจรปิด;'), ('desktop_entry.py', 'ดู'),
           ('desktop_entry.py', '\u0e00'), ('desktop_entry.py', '\u0e7f')}   # ช่วงอักขระไทย


def scan():
    """คืน (คีย์ที่ใช้ใน tr/N_, ข้อความไทยที่ลืมครอบ tr)"""
    keys, bare = set(), []
    for path in SRC.glob('*.py'):
        if path.name == 'i18n.py':
            continue
        tree = ast.parse(path.read_text('utf-8'))
        skip = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):   # docstring
                skip.add(n.value)
            if isinstance(n, ast.Call):
                f = n.func
                if isinstance(f, ast.Name) and f.id in ('tr', 'N_') and isinstance(n.args[0], ast.Constant):
                    keys.add(n.args[0].value)
                    skip.add(n.args[0])
                elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == 'log':
                    skip.update(ast.walk(n))
        for n in ast.walk(tree):
            if (isinstance(n, ast.Constant) and isinstance(n.value, str) and THAI.search(n.value) and n not in skip
                    and (path.name, n.value) not in ALLOWED):
                bare.append(f'{path.name}:{n.lineno}: {n.value}')
    return keys, bare


def fields(s):
    return sorted((name, spec) for _, name, spec, _ in string.Formatter().parse(s) if name)


class Translations(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, i18n.language())

    def test_every_text_is_translated(self):
        keys, bare = scan()
        self.assertEqual(bare, [], 'ข้อความไทยที่ไม่ได้ครอบด้วย tr()')
        self.assertEqual(sorted(k for k in keys if THAI.search(k) and k not in EN), [], 'ยังไม่มีคำแปลใน EN')
        self.assertEqual(sorted(set(EN) - keys), [], 'คำแปลที่ไม่ได้ใช้แล้ว')

    def test_translations_keep_placeholders(self):
        for th, en in EN.items():
            self.assertEqual(fields(th), fields(en), th)
            self.assertIsNone(THAI.search(en), en)

    def test_tr(self):
        i18n.set_language('en')
        self.assertEqual(tr('ถอยหลัง {text}', text='10 s'), 'Back 10 s')
        i18n.set_language('th')
        self.assertEqual(tr('ถอยหลัง {text}', text='10 วิ'), 'ถอยหลัง 10 วิ')

    @unittest.skipIf(sys.platform == 'win32', 'Windows ถามภาษาจากระบบ ไม่ใช่ตัวแปร LANG')
    def test_auto_follows_system(self):
        for lang, want in (('th_TH.UTF-8', 'th'), ('en_US.UTF-8', 'en'), ('C', 'en'), ('ja_JP.UTF-8', 'en')):
            with mock.patch.dict('os.environ', {'LANG': lang}, clear=True):
                self.assertEqual(i18n.set_language('auto'), want)
                self.assertEqual(i18n.set_language('en'), 'en')
