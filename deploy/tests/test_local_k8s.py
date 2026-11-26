"""Safety boundaries for the local deploy tool; no Docker/Kubernetes required."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

TOOL = Path(__file__).resolve().parents[1] / 'k8s/local/local.py'

class LocalK8sTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(TOOL.exists(), 'local deployment tool has not been implemented')
        spec = importlib.util.spec_from_file_location('local_k8s', TOOL)
        self.tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.tool)

    def test_backend_copy_preserves_original_but_excludes_private_config(self):
        with tempfile.TemporaryDirectory() as t:
            source=Path(t)/'xc'; target=Path(t)/'clean-xc'
            resources=source/'xc-api/src/main/resources'
            resources.mkdir(parents=True)
            (resources/'application-local.yml').write_text('private: do-not-package')
            (resources/'application.yml').write_text('server: safe')
            (source/'xc-api/target').mkdir()
            (source/'xc-api/target/stale.jar').write_text('old')
            (source/'deploy').symlink_to('../deployment-files',target_is_directory=True)
            self.tool.copy_backend_sources(source,target)
            self.assertFalse((target/'xc-api/src/main/resources/application-local.yml').exists())
            self.assertFalse((target/'xc-api/target').exists())
            self.assertFalse((target/'deploy').is_symlink())
            self.assertEqual('server: safe',(target/'xc-api/src/main/resources/application.yml').read_text())
            self.assertEqual('private: do-not-package',(resources/'application-local.yml').read_text())

    def test_reject_nonlocal_context(self):
        with self.assertRaisesRegex(ValueError, 'docker-desktop'):
            self.tool.guard_context('production')

    def test_reject_unready_node(self):
        with self.assertRaisesRegex(ValueError, 'Ready'):
            self.tool.node_platform({'items':[{'status':{'conditions':[], 'nodeInfo':{'architecture':'arm64'}}}]})

    def test_reject_missing_dynamic_storage(self):
        with self.assertRaisesRegex(ValueError, 'StorageClass'):
            self.tool.storage_class({'items':[]})

    def test_target_must_match_kind_labels(self):
        with self.assertRaisesRegex(ValueError, 'kind'):
            self.tool.check_node_container('desktop-control-plane', {'Config':{'Labels':{'io.x-k8s.kind.cluster':'other'}}})

    def test_repeated_credentials_are_identical(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'.env.local'
            self.tool.prepare_credentials(p, {'secret-id':'local-id','secret-key':'local-key'}, False)
            first=p.read_bytes()
            self.tool.prepare_credentials(p, {}, True)
            self.assertEqual(first,p.read_bytes())
            self.assertEqual(0o600,p.stat().st_mode & 0o777)

    def test_missing_credentials_with_existing_pvc_refuses_generation(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'.env.local'
            with self.assertRaisesRegex(ValueError, 'existing'):
                self.tool.prepare_credentials(p, {}, True)
            self.assertFalse(p.exists())

    def test_missing_cos_does_not_create_credentials(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'.env.local'
            with self.assertRaisesRegex(ValueError, 'COS'):
                self.tool.prepare_credentials(p, {}, False)
            self.assertFalse(p.exists())

    def test_env_values_cannot_inject_extra_keys(self):
        with self.assertRaises(ValueError):
            self.tool.env_line('COS_SECRET_ID', 'x\nDB_URL=production')

    def test_import_requires_every_image(self):
        with self.assertRaisesRegex(ValueError, 'missing'):
            self.tool.require_images(['local/xc-api:build-1'], 'docker.io/local/xc-api:other')

    def test_canonical_image_reference_accepted(self):
        self.tool.require_images(['local/xc-api:build-1'], 'docker.io/local/xc-api:build-1')

    def test_library_image_with_dotted_tag_is_canonicalized(self):
        self.tool.require_images(['mysql:8.4.8'], 'docker.io/library/mysql:8.4.8')

    def test_cos_placeholders_are_not_credentials(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaisesRegex(ValueError, 'COS'):
                self.tool.prepare_credentials(Path(t)/'.env.local', {'secret-id':'${COS_SECRET_ID:}','secret-key':'${COS_SECRET_KEY:}'}, False)

    def test_render_rejects_changed_database_credentials(self):
        with self.assertRaisesRegex(ValueError, 'database'):
            self.tool.validate_existing_database({'DB_PASSWORD':'new','MYSQL_ROOT_PASSWORD':'root'}, {'DB_PASSWORD':'old','MYSQL_ROOT_PASSWORD':'root'})

    def test_config_checksum_changes_when_secret_changes(self):
        self.assertNotEqual(self.tool.config_checksum({'COS_SECRET_KEY':'a'}),self.tool.config_checksum({'COS_SECRET_KEY':'b'}))

    def test_persistence_writes_and_reads_before_deletion(self):
        calls=[]
        def fake(*args,data=None):
            calls.append((args,data))
            if 'exec' in args:
                if '-i' not in args:
                    return ''
                return '37\n' if data.startswith(b'SELECT') else ''
            if 'get' in args:return 'pod/mysql-0'
            return ''
        with patch.object(self.tool,'preflight'),patch.object(self.tool,'kube',side_effect=fake):
            self.tool.persistence()
        delete=next(i for i,(a,d) in enumerate(calls) if 'delete' in a)
        self.assertTrue(any(d and d.startswith(b'SELECT') for a,d in calls[:delete]),'must read back committed marker before restart')

    def test_apply_avoids_replica_field_ownership_conflicts(self):
        import json
        from types import SimpleNamespace
        fake_yaml=SimpleNamespace(safe_dump_all=lambda objects: json.dumps(objects[0]))
        calls=[]
        obj={'apiVersion':'apps/v1','kind':'Deployment','metadata':{'name':'xc-api'},'spec':{'replicas':1,'selector':{},'template':{}}}
        with patch.dict('sys.modules',{'yaml':fake_yaml}),patch.object(self.tool,'kube',side_effect=lambda *a,**kw:calls.append((a,kw))):
            self.tool.apply_objects([obj])
        submitted=json.loads(calls[0][1]['data'])
        self.assertNotIn('replicas',submitted['spec'])
        self.assertTrue(any('scale' in a and '--replicas=1' in a for a,k in calls[1:]))
        self.assertEqual(1,obj['spec']['replicas'])

    def test_stop_uses_supported_patch_and_preserves_storage(self):
        calls=[]
        with patch.object(self.tool,'preflight'),patch.object(self.tool,'kube',side_effect=lambda *a,**kw:calls.append(a)):
            self.tool.stop()
        self.assertEqual(5,len(calls))
        self.assertTrue(all('patch' in a and 'delete' not in a for a in calls))
        self.assertTrue(all('--field-manager=kubectl' in a for a in calls))

    def test_failed_dependency_prevents_next_stage(self):
        calls=[]
        def execute(stage):
            calls.append(stage)
            if stage == 'data':
                raise RuntimeError('data failed')
        with self.assertRaises(RuntimeError):
            self.tool.run_stages(['check-images','data','api','admin','web'],execute)
        self.assertEqual(['check-images','data'],calls)

    def test_unhealthy_node_platform_is_not_assumed(self):
        nodes={'items':[{'status':{'conditions':[{'type':'Ready','status':'True'}], 'nodeInfo':{'architecture':'arm64','operatingSystem':'linux'}}}]}
        self.assertEqual('linux/arm64', self.tool.node_platform(nodes))

if __name__ == '__main__':
    unittest.main()
