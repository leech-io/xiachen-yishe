#!/usr/bin/env python3
"""Authorized local-only dynamic config, persistence, and outage experiments.
Restores the original runtime configs and starts Nacos again even on failure.
"""
import base64
from contextlib import contextmanager
import json
import socket
import subprocess
import time
import local
import nacos_config as nacos

@contextmanager
def forward(service,target):
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    process=subprocess.Popen(['kubectl','--context',local.CONTEXT,'-n',local.NS,'port-forward','--address=127.0.0.1','service/'+service,str(port)+':'+str(target)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        url='http://127.0.0.1:'+str(port)
        for attempt in range(100):
            if process.poll() is not None:raise ValueError('App port forward exited')
            try:
                local.request(url+'/actuator/health');break
            except OSError:time.sleep(.1)
        yield url
    finally:process.terminate();process.wait(timeout=10)

def main():
    local.preflight()
    assert local.deployed_mode()=='nacos','Deploy nacos mode before this experiment'
    credentials=nacos.read_env();values=local.read_env()
    checks=[];report={'checks':checks}
    def info(url):return json.loads(local.request(url+'/actuator/info')[1])['config']['runtime']
    def login(url):
        status,body=local.request(url+'/api/admin/auth/login',{'username':'admin','password':values['ADMIN_INIT_PASSWORD']})
        result=json.loads(body);assert status==200 and result['code']==0
        return result['data']
    def claims(token):return json.loads(base64.urlsafe_b64decode(token.split('.')[1]+'==='))
    def pod_uids():
        return {i['metadata']['labels']['app']:i['metadata']['uid'] for i in local.kj('-n',local.NS,'get','pods','-o','json')['items'] if i['metadata']['labels'].get('app') in ('xc-api','xc-admin')}
    def pvc_uids():return {i['metadata']['name']:i['metadata']['uid'] for i in local.kj('-n',local.NS,'get','pvc','-o','json')['items']}
    def publish(client,data_id,content):
        previous=client.get(data_id)
        nacos.publish_checked(client,data_id,content,nacos.md5(previous),local.STATE/'nacos-backups')
    def wait_revision(url,revision):
        start=time.monotonic()
        for attempt in range(75):
            if info(url)['revision']==revision:return round(time.monotonic()-start,2)
            time.sleep(.2)
        raise AssertionError('Runtime update did not become visible within 15 seconds')
    def redis(*args):return local.kube('-n',local.NS,'exec','deployment/redis','--','redis-cli','-n','2',*args).strip()
    original={};before_pvc=pvc_uids();before_pods=pod_uids()
    report['pvc_uids']=before_pvc
    try:
        with nacos.forwarded() as base, forward('xc-api',8081) as api,forward('xc-admin',8082) as admin:
            client=nacos.Client(base,'nacos',credentials['NACOS_ADMIN_PASSWORD'])
            original={data_id:client.get(data_id) for data_id in ('xc-api-runtime.json','xc-admin-runtime.json')}
            old=login(admin);old_claims=claims(old['token'])
            publish(client,'xc-api-runtime.json',json.dumps({'revision':'accept-api-60','homeTtlSeconds':60,'productTtlSeconds':300,'listTtlSeconds':60}))
            report['api_refresh_seconds']=wait_revision(api,'accept-api-60')
            redis('DEL','xc:home:1')
            assert local.request(api+'/api/v1/home?storeId=1')[0]==200
            ttl=int(redis('TTL','xc:home:1'));assert 48<=ttl<=72
            report['observed_home_ttl_seconds']=ttl
            publish(client,'xc-admin-runtime.json',json.dumps({'revision':'accept-admin-1','adminTokenTtlHours':1}))
            report['admin_refresh_seconds']=wait_revision(admin,'accept-admin-1')
            new=login(admin);new_claims=claims(new['token'])
            assert new['expiresIn']==3600 and new_claims['exp']-new_claims['iat']==3600
            assert old['expiresIn']==old_claims['exp']-old_claims['iat']
            assert local.request(admin+'/api/admin/stores',token=old['token'])[0]==200
            assert pod_uids()==before_pods
            checks.append('API cache TTL and admin token TTL change within 15s; existing token works; Pod UIDs unchanged')
            # Verify invalid messages really reached each reader by observing its rejection counter.
            for service,url,invalid in [('xc-api',api,'{bad'),('xc-admin',admin,'{"revision":"invalid","adminTokenTtlHours":0}')]:
                count=local.kube('-n',local.NS,'logs','deployment/'+service).count('Rejected runtime policy update')
                expected=info(url)
                publish(client,service+'-runtime.json',invalid)
                for attempt in range(75):
                    if local.kube('-n',local.NS,'logs','deployment/'+service).count('Rejected runtime policy update')>count:break
                    time.sleep(.2)
                else:raise AssertionError('Invalid update was not observed by reader')
                assert info(url)==expected
                publish(client,service+'-runtime.json',json.dumps({'revision':'accept-api-60','homeTtlSeconds':60,'productTtlSeconds':300,'listTtlSeconds':60} if service=='xc-api' else {'revision':'accept-admin-1','adminTokenTtlHours':1}))
            checks.append('Malformed/out-of-range updates rejected after actual delivery; last good snapshot retained')
            # Initialization must preserve console edits and DB credentials.
            nacos.initialize(base,credentials,values)
            assert json.loads(client.get('xc-api-runtime.json'))['revision']=='accept-api-60'
            checks.append('Repeat ensure preserves manually edited configs and existing credentials')
        hashes={}
        with nacos.forwarded() as base:
            client=nacos.Client(base,'nacos',credentials['NACOS_ADMIN_PASSWORD'])
            hashes={data_id:nacos.md5(client.get(data_id)) for data_id in nacos.IDS}
        local.kube('-n',local.NS,'delete','pod','xc-nacos-0','--wait=true','--timeout=60s')
        local.rollout('statefulset','xc-nacos')
        with nacos.forwarded() as base:
            client=nacos.initialize(base,credentials,values)
            assert {data_id:nacos.md5(client.get(data_id)) for data_id in nacos.IDS}==hashes
        assert pvc_uids()==before_pvc
        checks.append('Nacos Pod recreation preserves configs, accounts, and both PVC UIDs')
        # Capture actual SDK disk cache, privately, for a cold startup while Nacos is unavailable.
        pod=local.kj('-n',local.NS,'get','pods','-l','app=xc-api','-o','json')['items'][0]
        cache=subprocess.run(['kubectl','--context',local.CONTEXT,'-n',local.NS,'exec',pod['metadata']['name'],'--','tar','-C','/root','-cf','-','nacos/config'],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        assert cache.returncode==0 and len(cache.stdout)>1024,'SDK cache snapshot not found'
        local.kube('-n',local.NS,'scale','statefulset/xc-nacos','--replicas=0')
        local.kube('-n',local.NS,'wait','--for=delete','pod/xc-nacos-0','--timeout=60s')
        with forward('xc-api',8081) as api,forward('xc-admin',8082) as admin:
            assert json.loads(local.request(api+'/actuator/health')[1])['status']=='UP'
            assert json.loads(local.request(admin+'/actuator/health')[1])['status']=='UP'
            assert local.request(api+'/api/v1/home?storeId=1')[0]==200
            assert login(admin)['expiresIn']==3600
        cold_name='xc-nacos-cold-probe'
        container=dict(pod['spec']['containers'][0]);container['name']='probe'
        for field in ('startupProbe','readinessProbe','livenessProbe'):container.pop(field,None)
        container['command']=['/bin/sh','-c','sleep 15; exec java -jar /app/app.jar']
        container.pop('args',None)
        container.pop('volumeMounts',None) # Do not copy the source Pod's injected service-account volume.
        cold={'apiVersion':'v1','kind':'Pod','metadata':{'name':cold_name,'namespace':local.NS},'spec':{'restartPolicy':'Never','automountServiceAccountToken':False,'containers':[container]}}
        local.apply_objects([cold])
        local.kube('-n',local.NS,'wait','--for=jsonpath={.status.phase}=Running','pod/'+cold_name,'--timeout=60s')
        local.kube('-n',local.NS,'exec','-i',cold_name,'--','tar','-C','/root','-xf','-',data=cache.stdout)
        for attempt in range(100):
            state=local.kj('-n',local.NS,'get','pod',cold_name,'-o','json')['status']
            if state.get('phase') in ('Failed','Succeeded'):break
            time.sleep(.5)
        else:raise AssertionError('Cold Nacos app unexpectedly remained running')
        assert state['phase']=='Failed'
        logs=local.kube('-n',local.NS,'logs',cold_name)
        assert 'Nacos startup verification failed' in logs or 'Nacos' in logs and 'ConfigData' in logs
        checks.append('Running apps serve through Nacos outage; cold probe with real SDK disk cache refuses startup')
        local.kube('-n',local.NS,'delete','pod',cold_name,'--wait=false')
        local.kube('-n',local.NS,'scale','statefulset/xc-nacos','--replicas=1');local.rollout('statefulset','xc-nacos')
        with nacos.forwarded() as base,forward('xc-api',8081) as api:
            client=nacos.Client(base,'nacos',credentials['NACOS_ADMIN_PASSWORD'])
            publish(client,'xc-api-runtime.json',json.dumps({'revision':'accept-reconnected','homeTtlSeconds':60,'productTtlSeconds':300,'listTtlSeconds':60}))
            wait_revision(api,'accept-reconnected')
        checks.append('Listener reconnects after Nacos restart/outage')
        assert pod_uids()==before_pods
        report['result']='PASS'
    finally:
        local.kube('-n',local.NS,'scale','statefulset/xc-nacos','--replicas=1')
        local.rollout('statefulset','xc-nacos')
        with nacos.forwarded() as base:
            client=nacos.Client(base,'nacos',credentials['NACOS_ADMIN_PASSWORD'])
            for data_id,content in original.items():publish(client,data_id,content)
        local.kube('-n',local.NS,'delete','pod','xc-nacos-cold-probe','--ignore-not-found','--wait=false')
        (local.STATE/'nacos-acceptance.json').write_text(json.dumps(report,indent=2)+'\n')
    print('PASS:', '; '.join(checks))

if __name__=='__main__':main()
