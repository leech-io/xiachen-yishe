"""Nacos initialization and CAS boundaries; no live server needed."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

PATH = Path(__file__).resolve().parents[1] / 'k8s/local/nacos_config.py'
class NacosLocalTests(unittest.TestCase):
    def setUp(self):
        spec=importlib.util.spec_from_file_location('nacos_config',PATH)
        self.tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.tool)
    def test_existing_config_is_never_replaced_by_ensure(self):
        client=Mock(); client.get.return_value='manual-edit'
        self.tool.ensure_configs(client,{'xc-api-runtime.json':'initial'})
        client.publish.assert_not_called()
    def test_missing_config_created(self):
        client=Mock(); client.get.side_effect=[None,'initial']
        self.tool.ensure_configs(client,{'xc-api-runtime.json':'initial'})
        client.publish.assert_called_once_with('xc-api-runtime.json','initial',create=True)
    def test_publish_requires_expected_digest_and_backs_up(self):
        client=Mock();client.get.return_value='old'
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ValueError): self.tool.publish_checked(client,'xc-api-runtime.json','new','bad',Path(temp))
            client.publish.assert_not_called()
            digest=self.tool.md5('old')
            self.tool.publish_checked(client,'xc-api-runtime.json','new',digest,Path(temp))
            client.publish.assert_called_once_with('xc-api-runtime.json','new',expected=digest)
            self.assertEqual(1,len(list(Path(temp).iterdir())))
    def test_refuses_new_credentials_over_existing_storage(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ValueError): self.tool.prepare_credentials(Path(temp)/'.env',True)
    def test_local_target_cannot_be_production(self):
        with self.assertRaises(ValueError): self.tool.guard_target('prod')

class CachedImageTests(unittest.TestCase):
    def test_cached_matching_platform_does_not_require_registry(self):
        import sys
        sys.path.insert(0,str(PATH.parent))
        import local
        from unittest.mock import patch
        with patch.object(local,'run',return_value='[{"Architecture":"arm64","Os":"linux"}]') as run, patch.object(local,'streamed') as streamed:
            local.cache_image('mysql:8.4.8','linux/arm64',Path('/tmp/cache.log'))
            streamed.assert_not_called()

class VisibilityTests(unittest.TestCase):
    def test_create_waits_for_embedded_store_read_visibility(self):
        spec=importlib.util.spec_from_file_location('nacos_visibility',PATH)
        tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)
        client=Mock();client.get.side_effect=[None,None,'created']
        from unittest.mock import patch
        with patch.object(tool.time,'sleep'):
            tool.ensure_configs(client,{'xc-api-runtime.json':'created'})
        self.assertEqual(3,client.get.call_count)

class ResourceTests(unittest.TestCase):
    def test_nacos_25_permission_uses_config_resource_type(self):
        spec=importlib.util.spec_from_file_location('nacos_resource',PATH)
        tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)
        self.assertEqual('xiachen-local:XIACHEN_YISHE:config/xc-api[.]yaml',tool.permission_resource('xc-api.yaml'))

class StopTests(unittest.TestCase):
    def test_stop_includes_nacos_without_deleting_persistent_storage(self):
        import sys
        sys.path.insert(0,str(PATH.parent));import local
        from unittest.mock import patch
        with patch.object(local,'preflight'),patch.object(local,'kube') as kube:
            local.stop()
        self.assertTrue(any('statefulset/xc-nacos' in call.args for call in kube.call_args_list))
        self.assertFalse(any('delete' in call.args for call in kube.call_args_list))

class ConfigValidationTests(unittest.TestCase):
    def setUp(self):
        spec=importlib.util.spec_from_file_location('nacos_schema',PATH)
        self.tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.tool)
    def test_runtime_file_requires_strict_json_and_matching_schema(self):
        for value in ['revision: yaml\nadminTokenTtlHours: 8','{"revision":"ok","adminTokenTtlHours":8,"adminTokenTtlHours":1}','{"revision":"bad revision","adminTokenTtlHours":8}']:
            with self.assertRaises(ValueError):self.tool.validate_content('xc-admin-runtime.json',value,{})
    def test_startup_cannot_add_a_protected_key(self):
        with self.assertRaises(ValueError):self.tool.validate_content('xc-api.yaml','{"wechat":{"mock":true},"jwt":{"secret":"bad"}}',{})

class PermissionAuditTests(unittest.TestCase):
    def test_extra_role_or_write_permission_is_rejected(self):
        spec=importlib.util.spec_from_file_location('nacos_audit',PATH)
        tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)
        role='xc-api-config-reader'
        permissions=[{'resource':tool.permission_resource(i),'action':'r'} for i in ('xc-shared.yaml','xc-api.yaml','xc-api-runtime.json')]
        tool.audit_permissions('xc-api',[{'role':role}],permissions)
        with self.assertRaises(ValueError):tool.audit_permissions('xc-api',[{'role':role},{'role':'ROLE_ADMIN'}],permissions)
        with self.assertRaises(ValueError):tool.audit_permissions('xc-api',[{'role':role}],permissions+[{'resource':'*:*:*','action':'rw'}])

class CredentialRecoveryTests(unittest.TestCase):
    def test_complete_but_different_file_cannot_replace_existing_secret(self):
        import sys,base64,json
        sys.path.insert(0,str(PATH.parent));import local
        from unittest.mock import patch
        existing={'NACOS_ADMIN_PASSWORD':'good'}
        secret={'data':{k:base64.b64encode(v.encode()).decode() for k,v in existing.items()}}
        with patch.object(local,'kube',return_value=json.dumps(secret)),patch('nacos_config.prepare_credentials',return_value={'NACOS_ADMIN_PASSWORD':'wrong'}),patch.object(local,'apply_objects') as apply:
            with self.assertRaises(ValueError):local.prepare_nacos_credentials()
            apply.assert_not_called()
    def test_env_rollback_does_not_require_nacos_file_or_touch_nacos_objects(self):
        import sys,json,types
        sys.path.insert(0,str(PATH.parent));import local
        from unittest.mock import patch
        yaml=types.SimpleNamespace(safe_load=lambda text:{'resources':['namespace.yaml','nacos.yaml'],'secretGenerator':[{'name':'xc-local-secrets'},{'name':'xc-nacos-secrets'}]},safe_dump=json.dumps,safe_load_all=json.loads)
        with tempfile.TemporaryDirectory() as temp:
            env=Path(temp)/'.env.local';env.write_text('safe=test\n')
            def kube(*args,**kwargs):
                self.assertEqual('kustomize',args[0])
                config=json.loads((Path(args[1])/'kustomization.yaml').read_text())
                self.assertNotIn('nacos.yaml',config['resources'])
                self.assertEqual([{'name':'xc-local-secrets'}],config['secretGenerator'])
                return '[]'
            with patch.dict(sys.modules,{'yaml':yaml}),patch.object(local,'ENV',env),patch.object(local,'NACOS_ENV',Path(temp)/'missing'),patch.object(local,'validate_input',return_value={}),patch.object(local,'record',return_value={'images':{},'mysql':'mysql:8.4.8','redis':'redis:8.4.8-alpine'}),patch.object(local,'kube',side_effect=kube):
                self.assertEqual([],local.render('env'))

class RequiredStartupFieldsTests(unittest.TestCase):
    def test_admin_prefix_alone_and_empty_api_app_cannot_be_published(self):
        spec=importlib.util.spec_from_file_location('nacos_required',PATH)
        tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)
        for data_id,value in [('xc-admin.yaml','{"xc":{"upload":{"cos":{"key-prefix":"dev/k8s-lab"}}}}'),('xc-api.yaml','{"wechat":{"mock":true,"apps":[{}]}}')]:
            with self.assertRaises(ValueError):tool.validate_content(data_id,value,{})


class BlankCredentialPublicationTests(unittest.TestCase):
    def test_blank_cos_credentials_cannot_replace_working_startup_config(self):
        import json
        spec=importlib.util.spec_from_file_location('nacos_blank',PATH)
        tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)
        content=json.dumps({'xc':{'upload':{'cos':{'secret-id':'','secret-key':'example','region':'ap-guangzhou','bucket':'example','public-base':'','key-prefix':'dev/k8s-lab'}}}})
        with self.assertRaises(ValueError):tool.validate_content('xc-admin.yaml',content,{})

class EnvImageIndependenceTests(unittest.TestCase):
    def test_env_rollback_does_not_require_nacos_image(self):
        import sys
        sys.path.insert(0,str(PATH.parent));import local
        record={'images':{'xc-api':'local/api:1'},'mysql':'mysql:8.4.8','redis':'redis:8.4.8-alpine','nacos':'nacos/nacos-server:v2.5.5'}
        self.assertNotIn(record['nacos'],local.required_images(record,include_nacos=False))

class CasTransportTests(unittest.TestCase):
    def test_expected_md5_is_sent_as_http_header_not_ignored_form_field(self):
        import urllib.parse
        from unittest.mock import patch
        spec=importlib.util.spec_from_file_location('nacos_cas_header',PATH)
        tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)
        client=tool.Client.__new__(tool.Client);client.base='http://127.0.0.1/nacos/v1';client.namespace='xiachen-local';client.token='unit-token'
        response=Mock();response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False);response.read.return_value=b'true'
        with patch.object(tool.urllib.request,'urlopen',return_value=response) as urlopen:
            client.publish('xc-api-runtime.json','{}',expected='1'*32)
            request=urlopen.call_args.args[0]
            self.assertEqual('1'*32,request.get_header('Casmd5'))
            self.assertNotIn('casMd5',urllib.parse.parse_qs(request.data.decode()))
