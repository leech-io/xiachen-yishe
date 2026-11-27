"""Regression: console AJAX must not overwrite the browser's edge credentials."""
import importlib.util
import json
from pathlib import Path
import subprocess
import unittest

HELPER = Path(__file__).resolve().parents[1] / 'nacos/caddy/prepare-console.py'


class NacosConsoleCompatibilityTests(unittest.TestCase):
    def helper(self):
        if not HELPER.exists():
            self.fail('Nacos console edge-auth compatibility helper is not implemented')
        spec = importlib.util.spec_from_file_location('console_compat', HELPER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_ajax_preserves_nacos_access_token_without_overwriting_browser_auth(self):
        source = (b'const headers={Authorization:localStorage.getItem("token")||void 0,'
                  b'AccessToken:"test-nacos-token",Accept:"application/json"};'
                  b'console.log(JSON.stringify(headers));')
        patched = self.helper().remove_conflicting_header(source)
        script = 'const localStorage={getItem:()=>"nacos-token-json"};\n' + patched.decode()
        result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
        headers = json.loads(result.stdout)
        self.assertNotIn('Authorization', headers)
        self.assertEqual(headers['AccessToken'], 'test-nacos-token')
        self.assertEqual(headers['Accept'], 'application/json')

    def test_missing_or_duplicate_assignments_are_rejected(self):
        helper = self.helper()
        for source in (b'const headers={AccessToken:"token"};', helper.AUTH_ASSIGNMENT * 2):
            with self.subTest(source_length=len(source)), self.assertRaises(ValueError):
                helper.remove_conflicting_header(source)

    def test_unknown_bundle_is_rejected_even_if_it_contains_expected_assignment(self):
        helper = self.helper()
        with self.assertRaises(ValueError):
            helper.prepare(helper.AUTH_ASSIGNMENT + b'AccessToken:"token"')
