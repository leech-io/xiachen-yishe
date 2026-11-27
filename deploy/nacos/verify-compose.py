#!/usr/bin/env python3
"""Run the same local app images in isolated prod env and explicit prod+nacos modes.
No SSH, production network, release workflow, or cloud upload is used.
"""
import argparse
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import tempfile
import urllib.request

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
STATE=HERE/'.state'
sys.path.insert(0,str(ROOT/'deploy/k8s/local'))
import nacos_config as nacos


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--keep',action='store_true');args=parser.parse_args()
    STATE.mkdir(exist_ok=True)
    record=json.loads((ROOT/'deploy/k8s/local/.state/images.json').read_text())
    credentials={k:secrets.token_urlsafe(32) for k in ('NACOS_ADMIN_PASSWORD','NACOS_AUTH_IDENTITY_VALUE','API_NACOS_PASSWORD','ADMIN_NACOS_PASSWORD')}
    import base64
    credentials.update(NACOS_AUTH_TOKEN=base64.b64encode(secrets.token_bytes(48)).decode(),NACOS_AUTH_IDENTITY_KEY='smoke-server-identity')
    values={**credentials,'SPRING_PROFILES_ACTIVE':'prod','DB_URL':'jdbc:mysql://mysql:3306/xiachen_ci?useSSL=false&allowPublicKeyRetrieval=true&serverTimezone=Asia/Shanghai','DB_USER':'root','DB_PASSWORD':'ci-db-only','REDIS_HOST':'redis','REDIS_PORT':'6379','REDIS_DB':'2','WX_MOCK':'false','ADMIN_INIT_PASSWORD':'ci-admin-only','COS_SECRET_ID':'ci-placeholder','COS_SECRET_KEY':'ci-placeholder','COS_BUCKET':'ci-placeholder-1513506595','COS_KEY_PREFIX':'prod/smoke','NACOS_SERVER_ADDR':'xc-nacos:8848','NACOS_NAMESPACE':'xiachen-prod','NACOS_GROUP':nacos.GROUP}
    values.update(XC_API_NACOS_USERNAME='xc-api',XC_API_NACOS_PASSWORD=credentials['API_NACOS_PASSWORD'],XC_ADMIN_NACOS_USERNAME='xc-admin',XC_ADMIN_NACOS_PASSWORD=credentials['ADMIN_NACOS_PASSWORD'])
    envfile=STATE/'smoke.env'
    if envfile.exists():envfile.unlink()
    nacos.secure_write(envfile,''.join(k+'='+v+'\n' for k,v in values.items()))
    env=dict(os.environ,XC_API_IMAGE=record['images']['xc-api'],XC_ADMIN_IMAGE=record['images']['xc-admin'],SMOKE_API_PASSWORD=credentials['API_NACOS_PASSWORD'],SMOKE_ADMIN_PASSWORD=credentials['ADMIN_NACOS_PASSWORD'])
    project='xc-nacos-smoke-'+secrets.token_hex(4)
    command=['docker','compose','--project-name',project,'-f',str(HERE/'compose-smoke.yml')]
    report={'project':project,'images':record['images'],'checks':[]}
    def compose(*parts,capture=False):
        result=subprocess.run([*command,*parts],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        if result.returncode:
            raise RuntimeError('Compose command failed: '+' '.join(parts[:2]))
        return result.stdout.decode()
    def get(port,path='/actuator/health',payload=None,token=None):
        headers={'Content-Type':'application/json'}
        if token:headers['Authorization']='Bearer '+token
        request=urllib.request.Request('http://127.0.0.1:'+str(port)+path,data=json.dumps(payload).encode() if payload is not None else None,headers=headers)
        with urllib.request.urlopen(request,timeout=10) as response:return json.load(response)
    def healthy(port):
        for attempt in range(150):
            try:
                if get(port)['status']=='UP':return
            except Exception:pass
            time.sleep(1)
        raise RuntimeError('Application health timeout on local smoke port '+str(port))
    def business():
        assert len(get(28091,'/api/v1/stores')['data'])==3
        assert get(28091,'/api/v1/products')['data']['total']==2, 'Expected only the two CI collection-smoke fixtures'
        try:get(28092,'/api/admin/products')
        except urllib.error.HTTPError as error:assert error.code==401
        else:raise AssertionError('Anonymous admin access allowed')
        result=get(28092,'/api/admin/auth/login',{'username':'admin','password':'ci-admin-only'})
        assert result['code']==0 and result['data']['token']
        assert get(28092,'/api/admin/stores',token=result['data']['token'])['code']==0
        return result['data']
    try:
        for port in (23316,26386,28848,28091,28092):
            with socket.socket() as sock:
                sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);sock.bind(('127.0.0.1',port))
        compose('up','-d','mysql','redis')
        for attempt in range(100):
            status=compose('ps','--format','json','mysql')
            if 'healthy' in status:break
            time.sleep(1)
        else:raise RuntimeError('Isolated MySQL did not become healthy')
        # Run original CI smoke scripts on host, unchanged, against isolated CI data.
        legacy={**os.environ,**values,'DB_URL':values['DB_URL'].replace('mysql:3306','127.0.0.1:23316'),'REDIS_HOST':'127.0.0.1','REDIS_PORT':'26386','JWT_SECRET':'ci-only-signing-secret-at-least-32-bytes','JAVA_HOME':'/Users/silent/Library/Java/JavaVirtualMachines/temurin-21.jdk/Contents/Home'}
        legacy['PATH']=legacy['JAVA_HOME']+'/bin:'+legacy['PATH'];legacy.pop('SPRING_PROFILES_INCLUDE',None)
        for module in ('xc-api','xc-admin'):
            with (STATE/(module+'-original-smoke.log')).open('w') as log:
                outcome=subprocess.run(['bash','deploy/scripts/smoke-test.sh',module],cwd=ROOT,env=legacy,stdout=log,stderr=subprocess.STDOUT)
            if outcome.returncode:raise RuntimeError('Original CI smoke failed: '+module)
        report['checks'].append('original CI prod smoke: both services, no Nacos server running')
        compose('up','-d','xc-api','xc-admin');healthy(28091);healthy(28092);business()
        for port in (28091,28092):assert 'config' not in get(port,'/actuator/info')
        logs=compose('logs','xc-api','xc-admin')
        assert 'NacosConfigManager' not in logs and 'NacosConfigService' not in logs and 'Remote gRPC' not in logs
        report['checks'].append('new Docker images: legacy prod mode, health/business/login, Nacos absent')
        compose('stop','xc-api','xc-admin');compose('up','-d','xc-nacos')
        base='http://127.0.0.1:28848'
        for attempt in range(100):
            try:
                urllib.request.urlopen(base+'/nacos/v1/console/health/readiness',timeout=1).close();break
            except OSError:time.sleep(1)
        else:raise RuntimeError('Smoke Nacos not ready')
        req=urllib.request.Request(base+'/nacos/v1/auth/users/admin',data=__import__('urllib.parse').parse.urlencode({'password':credentials['NACOS_ADMIN_PASSWORD']}).encode(),method='POST')
        urllib.request.urlopen(req,timeout=10).close()
        client=nacos.Client(base,'nacos',credentials['NACOS_ADMIN_PASSWORD'])
        client.call('POST','/console/namespaces',{'customNamespaceId':'xiachen-prod','namespaceName':'xiachen-prod','namespaceDesc':'Disposable local production-mode verification'})
        client.namespace='xiachen-prod'  # Explicit isolated local test instance only; never accepted by the local CLI.
        shared={'spring':{'datasource':{'url':values['DB_URL'],'username':'root','password':values['DB_PASSWORD']},'data':{'redis':{'host':'redis','port':6379,'database':2,'username':'','password':''}}}}
        api={'wechat':{'mock':False,'apps':[{'appid':'ci-placeholder','secret':'ci-placeholder','label':'xiachen'}]}}
        admin={'xc':{'upload':{'cos':{'secret-id':values['COS_SECRET_ID'],'secret-key':values['COS_SECRET_KEY'],'region':'ap-guangzhou','bucket':values['COS_BUCKET'],'public-base':'https://example.com','key-prefix':'prod/smoke'}}}}
        configs=dict(zip(nacos.IDS,[json.dumps(v) for v in (shared,api,admin,{'revision':'smoke-1','homeTtlSeconds':600,'productTtlSeconds':300,'listTtlSeconds':60},{'revision':'smoke-1','adminTokenTtlHours':8})]))
        nacos.ensure_configs(client,configs)
        for service,key in [('xc-api','API_NACOS_PASSWORD'),('xc-admin','ADMIN_NACOS_PASSWORD')]:
            role=service+'-reader'
            client.call('POST','/auth/users',{'username':service,'password':credentials[key]})
            client.call('POST','/auth/roles',{'role':role,'username':service})
            for data_id in ('xc-shared.yaml',service+'.yaml',service+'-runtime.json'):
                client.call('POST','/auth/permissions',{'role':role,'resource':'xiachen-prod:'+nacos.GROUP+':config/'+data_id.replace('.','[.]'),'action':'r'})
        # Render the exact existing production file with one shared env_file and two service accounts.
        with tempfile.TemporaryDirectory(prefix='xc-compose-contract-') as temporary:
            path=Path(temporary)
            (path/'docker-compose.yml').write_bytes((ROOT/'deploy/docker-compose.yml').read_bytes())
            contract={**values,'SPRING_PROFILES_INCLUDE':'nacos','XC_IMAGE_REPO':'local',
                      'XC_API_IMAGE':record['images']['xc-api'],'XC_ADMIN_IMAGE':record['images']['xc-admin'],
                      'XC_API_JWT_SECRET':'contract-api-key-01234567890123456789','XC_ADMIN_JWT_SECRET':'contract-admin-key-01234567890123456789'}
            nacos.secure_write(path/'.env',''.join(k+'='+v+'\n' for k,v in contract.items()))
            result=subprocess.run(['docker','compose','--env-file',str(path/'.env'),'-f',str(path/'docker-compose.yml'),'config','--format','json'],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            if result.returncode:raise RuntimeError('Existing production Compose render failed')
            rendered=json.loads(result.stdout)
            for service in ('xc-api','xc-admin'):
                supplied=rendered['services'][service]['environment']
                assert supplied['SPRING_PROFILES_ACTIVE']=='prod' and supplied['SPRING_PROFILES_INCLUDE']=='nacos'
                assert supplied['XC_API_NACOS_USERNAME']=='xc-api' and supplied['XC_ADMIN_NACOS_USERNAME']=='xc-admin'
            report['checks'].append('original production Compose bytes render prod+include and service-specific bootstrap without changes')
        # Preserve prod and explicitly include nacos exactly as the original env_file contract supports.
        env['SMOKE_INCLUDE']='nacos'
        compose('up','-d','--force-recreate','xc-api','xc-admin');healthy(28091);healthy(28092);business()
        for port in (28091,28092):assert get(port,'/actuator/info')['config']['runtime']['revision']=='smoke-1'
        report['checks'].append('same Docker images: prod + profiles.include=nacos, remote canonical startup config')
        old=client.get('xc-admin-runtime.json');client.publish('xc-admin-runtime.json',json.dumps({'revision':'smoke-2','adminTokenTtlHours':1}),expected=nacos.md5(old))
        for attempt in range(75):
            if get(28092,'/actuator/info')['config']['runtime']['revision']=='smoke-2':break
            time.sleep(.2)
        else:raise AssertionError('Dynamic admin config did not refresh')
        assert business()['expiresIn']==3600
        report['checks'].append('prod Compose dynamic token TTL without app restart')
        report['result']='PASS'
        print('PASS: original CI smoke, Docker Compose env mode, prod+nacos mode and dynamic token TTL')
    finally:
        try:
            log=compose('logs','--no-color')
            for key,value in values.items():
                if value and any(word in key for word in ('PASSWORD','SECRET','TOKEN','IDENTITY')):log=log.replace(value,'[REDACTED]')
            # Do not save config bodies or token-containing startup diagnostics.
            (STATE/'compose.log').write_text(log)
            (STATE/'compose.log').chmod(0o600)
        finally:
            (STATE/'report.json').write_text(json.dumps(report,indent=2)+'\n')
            if not args.keep:compose('down','--volumes','--remove-orphans')

if __name__=='__main__':
    try:main()
    except Exception as error:
        import traceback;traceback.print_exc()
        print('Local Compose verification failed ('+type(error).__name__+'): '+str(error)[:160],file=sys.stderr)
        sys.exit(1)
