"""Keep the production workflow and default deployment contracts intact."""
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[2]
class NacosComposeTests(unittest.TestCase):
    def test_existing_compose_remains_default_prod_and_no_nacos_requirement(self):
        text=(ROOT/'deploy/docker-compose.yml').read_text()
        self.assertEqual(2,text.count('SPRING_PROFILES_ACTIVE: prod'))
        self.assertNotIn('NACOS_',text)
        self.assertNotIn('depends_on',text)
    def test_new_server_is_opt_in_persistent_and_loopback(self):
        text=(ROOT/'deploy/nacos/docker-compose.yml').read_text()
        for expected in ['nacos/nacos-server:v2.5.5','NACOS_AUTH_ENABLE:','nacos-data:/home/nacos/data','127.0.0.1:', 'external: true']:
            self.assertIn(expected,text)
    def test_smoke_is_isolated_and_preserves_prod_include_semantics(self):
        text=(ROOT/'deploy/nacos/compose-smoke.yml').read_text()
        self.assertNotIn('external: true',text)
        self.assertNotIn('container_name:',text)
        self.assertEqual(2,text.count('SPRING_PROFILES_ACTIVE: prod'))
        self.assertEqual(2,text.count('SPRING_PROFILES_INCLUDE:'))
