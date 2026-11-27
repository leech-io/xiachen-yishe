#!/usr/bin/env python3
"""Local-only Nacos 2.x administration. Never print credentials or configuration bodies."""
import argparse
import base64
from contextlib import contextmanager
import hashlib
import json
import os
import re
from pathlib import Path
import secrets
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

HERE=Path(__file__).resolve().parent
ENV=HERE/'.env.nacos.local'
NAMESPACE='xiachen-local'
GROUP='XIACHEN_YISHE'
IDS=('xc-shared.yaml','xc-api.yaml','xc-admin.yaml','xc-api-runtime.json','xc-admin-runtime.json')

def guard_target(namespace):
    if namespace!=NAMESPACE: raise ValueError('Only xiachen-local is permitted')

def md5(content): return hashlib.md5(content.encode()).hexdigest()

def secure_write(path,content):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as f: f.write(content)

def read_env(path=ENV):
    return dict(line.split('=',1) for line in path.read_text().splitlines() if line and not line.startswith('#'))

def prepare_credentials(path=ENV,existing=False):
    if path.exists():
        values=read_env(path)
        required=('NACOS_ADMIN_PASSWORD','NACOS_AUTH_TOKEN','NACOS_AUTH_IDENTITY_KEY','NACOS_AUTH_IDENTITY_VALUE','API_NACOS_PASSWORD','ADMIN_NACOS_PASSWORD')
        if not all(values.get(k) for k in required): raise ValueError('Restore complete Nacos credentials; do not rotate persistent accounts')
        path.chmod(0o600);return values
    if existing: raise ValueError('Existing Nacos storage/Secret: restore original credentials')
    values={k:secrets.token_urlsafe(32) for k in ('NACOS_ADMIN_PASSWORD','NACOS_AUTH_IDENTITY_VALUE','API_NACOS_PASSWORD','ADMIN_NACOS_PASSWORD')}
    values['NACOS_AUTH_TOKEN']=base64.b64encode(secrets.token_bytes(48)).decode()
    values['NACOS_AUTH_IDENTITY_KEY']='xc-server-identity'
    secure_write(path,''.join(k+'='+v+'\n' for k,v in values.items()))
    return values

class NacosHttpError(ValueError):
    def __init__(self,method,path,status):
        self.status=status
        super().__init__('Nacos request rejected: '+method+' '+path+' HTTP '+str(status))

class Client:
    def __init__(self,base,username,password,namespace=NAMESPACE):
        guard_target(namespace)
        self.base=base.rstrip('/')+'/nacos/v1';self.namespace=namespace;self.token=None
        self.token=json.loads(self.call('POST','/auth/login',{'username':username,'password':password}))['accessToken']
    def call(self,method,path,values=None,missing=False,headers=None):
        values=dict(values or {})
        if self.token: values['accessToken']=self.token
        body=urllib.parse.urlencode(values).encode()
        url=self.base+path
        if method=='GET': url+='?'+body.decode();body=None
        req=urllib.request.Request(url,data=body,method=method,headers={'Content-Type':'application/x-www-form-urlencoded',**(headers or {})})
        try:
            with urllib.request.urlopen(req,timeout=12) as response:
                result=response.read().decode()
        except urllib.error.HTTPError as error:
            if missing and error.code==404:return None
            raise NacosHttpError(method,path,error.code) from None
        except (OSError,ValueError): raise ValueError('Nacos unavailable or invalid response: '+path) from None
        try:
            parsed=json.loads(result)
            if isinstance(parsed,dict) and isinstance(parsed.get('code'),int) and parsed['code'] not in (0,200): raise ValueError('Nacos operation rejected: '+path)
        except json.JSONDecodeError: pass
        return result
    def get(self,data_id):
        if data_id not in IDS:raise ValueError('Unknown Data ID')
        return self.call('GET','/cs/configs',{'tenant':self.namespace,'group':GROUP,'dataId':data_id},missing=True)
    def publish(self,data_id,content,expected=None,create=False):
        args={'tenant':self.namespace,'group':GROUP,'dataId':data_id,'content':content,'type':'json' if data_id.endswith('.json') else 'yaml'}
        headers={'casMd5':expected} if expected else {}
        if create:
            # Nacos INSERT path is used only for absent configs. A non-matching CAS protects
            # an existing row if a concurrent operator creates it after our read.
            headers['casMd5']='create-only-must-not-match-existing-md5'
        if self.call('POST','/cs/configs',args,headers=headers).strip()!='true':raise ValueError('Nacos publish CAS conflict')

def ensure_configs(client,configs):
    for data_id,content in configs.items():
        if client.get(data_id) is None:
            client.publish(data_id,content,create=True)
            for attempt in range(50):
                if client.get(data_id) is not None:break
                time.sleep(.1)
            else:raise ValueError('Published config not visible after initialization')

def publish_checked(client,data_id,content,expected,backup_dir):
    previous=client.get(data_id)
    if previous is None or md5(previous)!=expected:raise ValueError('Expected MD5 does not match; no changes made')
    secure_write(backup_dir/(data_id+'.'+str(time.time_ns())+'.backup'),previous)
    client.publish(data_id,content,expected=expected)

def initial_configs(values):
    # JSON is valid YAML and avoids interpolating secrets into unsafe YAML syntax.
    shared={'spring':{'datasource':{'url':'jdbc:mysql://mysql:3306/xiachen_yishe?useUnicode=true&characterEncoding=utf8&serverTimezone=Asia/Shanghai&useSSL=false&allowPublicKeyRetrieval=true','username':'xiachen','password':values['DB_PASSWORD']},'data':{'redis':{'host':'redis','port':6379,'database':2,'username':'','password':''}}}}
    api={'wechat':{'mock':True,'apps':[{'appid':'local-xiachen','secret':'','label':'xiachen'}]}}
    admin={'xc':{'upload':{'cos':{k.lower().replace('_','-'):values['COS_'+k] for k in ('SECRET_ID','SECRET_KEY','REGION','BUCKET','PUBLIC_BASE','KEY_PREFIX')}}}}
    runtime_api={'revision':'initial-1','homeTtlSeconds':600,'productTtlSeconds':300,'listTtlSeconds':60}
    runtime_admin={'revision':'initial-1','adminTokenTtlHours':8}
    return dict(zip(IDS,[json.dumps(o,ensure_ascii=False,indent=2)+'\n' for o in (shared,api,admin,runtime_api,runtime_admin)]))

def permission_resource(data_id):
    return NAMESPACE+':'+GROUP+':config/'+data_id.replace('.','[.]')

def audit_permissions(service,roles,permissions):
    expected={permission_resource(data_id) for data_id in ('xc-shared.yaml',service+'.yaml',service+'-runtime.json')}
    if {row['role'] for row in roles}!={service+'-config-reader'} or {(row['resource'],row['action']) for row in permissions}!={(resource,'r') for resource in expected}:
        raise ValueError('Application account roles/permissions must remain exactly service-scoped read-only')

def initialize(base,credentials,values):
    # The admin init endpoint refuses an existing admin; login must then use our saved password.
    req=urllib.request.Request(base+'/nacos/v1/auth/users/admin',data=urllib.parse.urlencode({'password':credentials['NACOS_ADMIN_PASSWORD']}).encode(),method='POST')
    try:
        with urllib.request.urlopen(req,timeout=12) as response: response.read()
    except urllib.error.HTTPError as error:
        if error.code!=409:raise ValueError('Nacos administrator initialization failed') from None
    client=Client(base,'nacos',credentials['NACOS_ADMIN_PASSWORD'])
    namespaces=json.loads(client.call('GET','/console/namespaces'))['data']
    if not any(n['namespace']==NAMESPACE for n in namespaces):client.call('POST','/console/namespaces',{'customNamespaceId':NAMESPACE,'namespaceName':NAMESPACE,'namespaceDesc':'Local development only'})
    for service,key in [('xc-api','API_NACOS_PASSWORD'),('xc-admin','ADMIN_NACOS_PASSWORD')]:
        users=json.loads(client.call('GET','/auth/users',{'pageNo':1,'pageSize':100,'search':'accurate','username':service}))
        if not any(u['username']==service for u in users.get('pageItems',[])):client.call('POST','/auth/users',{'username':service,'password':credentials[key]})
        role=service+'-config-reader'
        roles=json.loads(client.call('GET','/auth/roles',{'pageNo':1,'pageSize':100,'search':'accurate','username':service}))
        if not any(r['role']==role for r in roles.get('pageItems',[])):client.call('POST','/auth/roles',{'role':role,'username':service})
        permissions=json.loads(client.call('GET','/auth/permissions',{'pageNo':1,'pageSize':100,'search':'accurate','role':role}))
        for data_id in ('xc-shared.yaml',service+'.yaml',service+'-runtime.json'):
            resource=permission_resource(data_id)
            if not any(p['resource']==resource and p['action']=='r' for p in permissions.get('pageItems',[])):client.call('POST','/auth/permissions',{'role':role,'resource':resource,'action':'r'})
    for service in ('xc-api','xc-admin'):
        for attempt in range(50):
            roles=json.loads(client.call('GET','/auth/roles',{'pageNo':1,'pageSize':100,'search':'accurate','username':service}))
            permissions=json.loads(client.call('GET','/auth/permissions',{'pageNo':1,'pageSize':100,'search':'accurate','role':service+'-config-reader'}))
            try:
                audit_permissions(service,roles.get('pageItems',[]),permissions.get('pageItems',[]));break
            except ValueError:
                if attempt==49:raise
                time.sleep(.1)
    ensure_configs(client,initial_configs(values))
    validate(client,values)
    # Read-only account must actually authenticate, read own files and be unable to read peer.
    for service,key in [('xc-api','API_NACOS_PASSWORD'),('xc-admin','ADMIN_NACOS_PASSWORD')]:
        reader=Client(base,service,credentials[key])
        for data_id in ('xc-shared.yaml',service+'.yaml',service+'-runtime.json'):
            if reader.get(data_id) is None:raise ValueError('Read-only config missing')
        peer='xc-admin.yaml' if service=='xc-api' else 'xc-api.yaml'
        try:reader.get(peer)
        except NacosHttpError as error:
            if error.status!=403:raise
        else:raise ValueError('Application account can access peer secrets')
        try:
            reader.call('POST','/cs/configs',{'tenant':NAMESPACE,'group':GROUP,'dataId':service+'-runtime.json','content':reader.get(service+'-runtime.json'),'casMd5':'must-not-match'})
        except NacosHttpError as error:
            if error.status!=403:raise
        else:raise ValueError('Application account has config write permission')
    return client

def validate_content(data_id,content,values):
    if content is None:raise ValueError('Missing '+data_id)
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError('Duplicate JSON field')
            result[key]=value
        return result
    if data_id.endswith('.json') or content.lstrip().startswith(('{','[')):
        obj=json.loads(content,object_pairs_hook=unique)
    else:
        import yaml
        obj=yaml.safe_load(content)
    if not isinstance(obj,dict):raise ValueError('Invalid '+data_id)
    if data_id.endswith('.json'):
        fields={'revision','adminTokenTtlHours'} if 'admin' in data_id else {'revision','homeTtlSeconds','productTtlSeconds','listTtlSeconds'}
        if set(obj)!=fields or not isinstance(obj['revision'],str) or not re.fullmatch(r'[A-Za-z0-9._-]{1,64}',obj['revision']):raise ValueError('Invalid runtime schema')
        for key in fields-{'revision'}:
            if type(obj[key]) is not int or not 1<=obj[key]<=(168 if key=='adminTokenTtlHours' else 86400):raise ValueError('Invalid runtime range')
        return
    def flatten(value,prefix=''):
        result={}
        if isinstance(value,dict):
            for key,child in value.items():result.update(flatten(child,prefix+'.'+key if prefix else key))
        elif isinstance(value,list):
            for index,child in enumerate(value):result.update(flatten(child,prefix+'['+str(index)+']'))
        else:result[prefix]=value
        return result
    flat=flatten(obj)
    allowed={
        'xc-shared.yaml':{'spring.datasource.url','spring.datasource.username','spring.datasource.password','spring.data.redis.host','spring.data.redis.port','spring.data.redis.database','spring.data.redis.username','spring.data.redis.password'},
        'xc-admin.yaml':{'xc.upload.cos.'+key for key in ('secret-id','secret-key','region','bucket','public-base','key-prefix')},
    }
    if data_id=='xc-api.yaml':
        if any(key!='wechat.mock' and not re.fullmatch(r'wechat\.apps\[[0-9]+]\.(appid|secret|label)',key) for key in flat):raise ValueError('Protected startup key')
        if obj['wechat']['mock'] is not True or not obj['wechat'].get('apps'):raise ValueError('Local Wechat mock and apps required')
    elif data_id not in allowed or not set(flat).issubset(allowed[data_id]):raise ValueError('Protected startup key')
    required={
        'xc-shared.yaml':{'spring.datasource.url','spring.datasource.username','spring.datasource.password','spring.data.redis.host','spring.data.redis.port','spring.data.redis.database'},
        'xc-admin.yaml':allowed['xc-admin.yaml'],
        'xc-api.yaml':{'wechat.mock','wechat.apps[0].appid','wechat.apps[0].secret'},
    }
    if not required[data_id].issubset(flat):raise ValueError('Missing required startup fields')
    if any(value is None or isinstance(value,str) and '${' in value for value in flat.values()):raise ValueError('Unresolved startup value')
    if data_id=='xc-shared.yaml':
        db=obj['spring']['datasource']
        if db['password']!=values['DB_PASSWORD'] or db['username']!='xiachen' or not db['url'].startswith('jdbc:mysql://mysql:3306/xiachen_yishe?'):raise ValueError('Nacos config differs from initialized local database')
        redis=obj['spring']['data']['redis']
        if redis['host']!='redis' or redis['port']!=6379 or redis['database']!=2:raise ValueError('Local Redis target must remain isolated')
    if data_id=='xc-admin.yaml':
        cos=obj['xc']['upload']['cos']
        if any(not isinstance(cos[key],str) or not cos[key].strip() for key in ('secret-id','secret-key','region','bucket','key-prefix')):raise ValueError('Required COS credentials cannot be blank')
        if cos['key-prefix']!='dev/k8s-lab':raise ValueError('Local COS prefix must remain isolated')

def validate(client,values):
    for data_id in IDS:validate_content(data_id,client.get(data_id),values)

@contextmanager
def forwarded():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    process=subprocess.Popen(['kubectl','--context','docker-desktop','-n',NAMESPACE,'port-forward','--address=127.0.0.1','service/xc-nacos',str(port)+':8848'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for attempt in range(100):
            if process.poll() is not None:raise ValueError('Nacos port forward failed')
            try:
                with urllib.request.urlopen('http://127.0.0.1:'+str(port)+'/nacos/v1/console/health/readiness',timeout=1) as response:
                    if response.status==200:break
            except OSError:time.sleep(.2)
        else:raise ValueError('Nacos not ready')
        yield 'http://127.0.0.1:'+str(port)
    finally:process.terminate();process.wait(timeout=10)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['ensure','validate','publish','export']);parser.add_argument('--data-id',choices=IDS);parser.add_argument('--file',type=Path);parser.add_argument('--expected-md5');args=parser.parse_args()
    guard_target(os.environ.get('K8S_NAMESPACE',NAMESPACE))
    if os.environ.get('K8S_CONTEXT','docker-desktop')!='docker-desktop':raise ValueError('Only docker-desktop permitted')
    values=read_env(HERE/'.env.local');credentials=prepare_credentials(existing=True)
    with forwarded() as base:
        if args.action=='ensure':initialize(base,credentials,values)
        else:
            client=Client(base,'nacos',credentials['NACOS_ADMIN_PASSWORD'])
            if args.action=='validate':validate(client,values)
            elif not args.file or not args.data_id:raise ValueError('--file and --data-id required')
            elif args.action=='export':secure_write(args.file,client.get(args.data_id))
            else:
                if not args.expected_md5:raise ValueError('--expected-md5 required')
                content=args.file.read_text()
                validate_content(args.data_id,content,values)
                publish_checked(client,args.data_id,content,args.expected_md5,HERE/'.state/nacos-backups')
    print('Nacos '+args.action+' complete; config bodies and credentials suppressed')

if __name__=='__main__':
    try:main()
    except Exception as error:
        # Never echo server response or config values; detailed class is sufficient for diagnostics.
        raise SystemExit('Nacos operation failed ('+type(error).__name__+'); check local target, credentials, schema and expected digest')
