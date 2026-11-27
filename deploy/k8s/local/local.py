#!/usr/bin/env python3
"""Explicitly local deployment. Secrets never go to command lines or output."""
import argparse
import base64
import hashlib
import re
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CONTEXT = 'docker-desktop'
NS = 'xiachen-local'
ENV = HERE / '.env.local'
STATE = HERE / '.state'
IMAGES = STATE / 'images.json'
MYSQL = 'mysql:8.4.8'
REDIS = 'redis:8.4.8-alpine'
NACOS = 'nacos/nacos-server:v2.5.5'
NACOS_ENV = HERE / '.env.nacos.local'
JAVA = '/Users/silent/Library/Java/JavaVirtualMachines/temurin-21.jdk/Contents/Home'


def guard_context(context):
    if context != CONTEXT:
        raise ValueError('Only docker-desktop is permitted')


def node_platform(nodes):
    platforms = set()
    for node in nodes['items']:
        status = node['status']
        if not any(c['type'] == 'Ready' and c['status'] == 'True' for c in status['conditions']):
            raise ValueError('All nodes must be Ready')
        info = status['nodeInfo']
        platforms.add(info.get('operatingSystem', 'linux') + '/' + info['architecture'])
    if len(platforms) != 1:
        raise ValueError('Exactly one node platform is required')
    return platforms.pop()


def storage_class(classes):
    for item in classes['items']:
        annotations = item['metadata'].get('annotations', {})
        if annotations.get('storageclass.kubernetes.io/is-default-class') == 'true' and item.get('provisioner') != 'kubernetes.io/no-provisioner':
            return item['metadata']['name']
    raise ValueError('A default dynamic StorageClass is required')


def check_node_container(name, container):
    labels = container['Config'].get('Labels', {})
    if labels.get('io.x-k8s.kind.cluster') != 'desktop' or not labels.get('io.x-k8s.kind.role'):
        raise ValueError('Node container does not match Docker Desktop kind cluster: ' + name)


def env_line(key, value):
    if any(c in str(value) for c in '\r\n\x00'):
        raise ValueError('Multiline env values are not supported: ' + key)
    return key + '=' + str(value) + '\n'


def read_env(path=ENV):
    return dict(line.split('=', 1) for line in path.read_text().splitlines() if line and not line.startswith('#'))


def prepare_credentials(path, cos, existing):
    if path.exists():
        values = read_env(path)
        required = ('MYSQL_ROOT_PASSWORD','DB_PASSWORD','API_JWT_SECRET','ADMIN_JWT_SECRET','ADMIN_INIT_PASSWORD','COS_SECRET_ID','COS_SECRET_KEY','COS_BUCKET','COS_REGION','COS_PUBLIC_BASE','COS_KEY_PREFIX')
        if not all(values.get(k) and '${' not in values[k] for k in required) or values.get('COS_KEY_PREFIX') != 'dev/k8s-lab':
            raise ValueError('Existing local credentials incomplete; restore them without rotating database passwords')
        path.chmod(0o600)
        return
    if existing:
        raise ValueError('Refusing new credentials with existing Secret/PVC; restore original local file')
    if not cos.get('secret-id') or not cos.get('secret-key') or any('${' in str(v) for v in cos.values()):
        raise ValueError('Development COS credentials are required')
    values = {
        'MYSQL_ROOT_PASSWORD': secrets.token_hex(24), 'DB_PASSWORD': secrets.token_hex(24),
        'API_JWT_SECRET': secrets.token_hex(32), 'ADMIN_JWT_SECRET': secrets.token_hex(32),
        'ADMIN_INIT_PASSWORD': secrets.token_urlsafe(24),
        'COS_SECRET_ID': cos['secret-id'], 'COS_SECRET_KEY': cos['secret-key'],
        'COS_BUCKET': cos.get('bucket') or 'xiachenchen-images-1513506595',
        'COS_REGION': cos.get('region') or 'ap-guangzhou',
        'COS_PUBLIC_BASE': cos.get('public-base') or 'https://img.xiachen.xyz',
        'COS_KEY_PREFIX': 'dev/k8s-lab',
    }
    content = ''.join(env_line(k,v) for k,v in values.items())
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd,'w') as f:
        f.write(content)


def require_images(required, listing):
    present = {line.split()[0] for line in listing.splitlines() if line.strip()}
    for image in required:
        first = image.split('/')[0]
        qualified = '/' in image and ('.' in first or ':' in first or first == 'localhost')
        canonical = image if qualified else 'docker.io/' + (image if '/' in image else 'library/' + image)
        if image not in present and canonical not in present:
            raise ValueError('Node is missing required image: ' + image)


def run_stages(stages, execute):
    for stage in stages:
        execute(stage)


def config_checksum(values):
    return hashlib.sha256(json.dumps(values,sort_keys=True).encode()).hexdigest()


def validate_existing_database(values, existing):
    for key in ('DB_PASSWORD','MYSQL_ROOT_PASSWORD'):
        if values.get(key) != existing.get(key):
            raise ValueError('Local database credentials differ from existing Secret; restore original input')


def redact(text):
    for path in (ENV,NACOS_ENV):
        if path.exists():
            for value in read_env(path).values():
                if value:
                    text=text.replace(value,'[REDACTED]').replace(base64.b64encode(value.encode()).decode(),'[REDACTED]')
    return text


def validate_input():
    prepare_credentials(ENV,{},True)
    values=read_env()
    if kube('get','namespace',NS,'--ignore-not-found','-o','name').strip():
        if kj('-n',NS,'get','pvc','-o','json')['items']:
            prior=kj('-n',NS,'get','secret','xc-local-secrets','-o','json')
            decoded={k:base64.b64decode(v).decode() for k,v in prior['data'].items()}
            validate_existing_database(values,decoded)
    return values


def run(args, *, data=None, env=None, quiet=False):
    result = subprocess.run([str(a) for a in args], input=data, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env)
    if result.returncode:
        # Do not echo commands, inputs or server diagnostics that might include Secret values.
        detail = '' if data and b'kind: Secret' in data else redact(result.stderr.decode(errors='replace'))[-1800:]
        raise RuntimeError(str(args[0]) + ' failed (exit ' + str(result.returncode) + '): ' + detail)
    if not quiet and result.stderr and args[0] in ('mvn','docker'):
        pass
    return result.stdout.decode()


def kube(*args, data=None):
    return run(['kubectl','--context',CONTEXT,'--request-timeout=30s',*args],data=data)


def kj(*args):
    return json.loads(kube(*args))


def nodes():
    return kj('get','nodes','-o','json')


def node_names():
    return [n['metadata']['name'] for n in nodes()['items']]


def preflight():
    guard_context(os.environ.get('K8S_CONTEXT',CONTEXT))
    ns = nodes()
    platform = node_platform(ns)
    storage = storage_class(kj('get','storageclass','-o','json'))
    run(['docker','info','--format','{{.ServerVersion}}'])
    for name in node_names():
        check_node_container(name,json.loads(run(['docker','inspect',name]))[0])
    print('Ready:',CONTEXT,'platform='+platform,'StorageClass='+storage,flush=True)
    # Read current resource commitments instead of stopping unrelated workloads.
    summary=kube('describe','nodes')
    start=summary.find('Allocated resources:')
    if start >= 0:
        print(summary[start:summary.find('Events:',start)].strip(),flush=True)
    return platform


def prepare(source, cos_env=None, refresh_cos=False):
    preflight()
    exists = kube('get','namespace',NS,'--ignore-not-found','-o','name').strip()
    existing = bool(exists and kj('-n',NS,'get','secret,pvc','-o','json')['items'])
    cos={}
    if refresh_cos or (not ENV.exists() and not existing):
        import yaml
        try:
            config=yaml.safe_load(Path(source).read_text())
        except Exception:
            raise ValueError('Cannot parse developer COS YAML (private details suppressed)') from None
        cos=config.get('xc',{}).get('upload',{}).get('cos',{})
        allowed=('COS_SECRET_ID','COS_SECRET_KEY','COS_BUCKET','COS_REGION','COS_PUBLIC_BASE')
        supplied={k:v for k,v in os.environ.items() if k in allowed}
        if cos_env:
            supplied.update({k:v.strip().strip('\"\'') for k,v in read_env(Path(cos_env)).items() if k in allowed})
        for key in ('secret-id','secret-key','bucket','region','public-base'):
            envkey='COS_'+key.upper().replace('-','_')
            value=str(cos.get(key,''))
            match=re.fullmatch(r'\$\{([A-Z_]+)(?::(.*))?\}',value)
            if match:
                value=supplied.get(match[1]) or match[2] or ''
            cos[key]=supplied.get(envkey) or value
        cos['key-prefix']='dev/k8s-lab'
    if refresh_cos:
        values=read_env()
        if not cos.get('secret-id') or not cos.get('secret-key') or any('${' in str(v) for v in cos.values()):
            raise ValueError('Real development COS credentials are required')
        keys={'secret-id':'COS_SECRET_ID','secret-key':'COS_SECRET_KEY','bucket':'COS_BUCKET','region':'COS_REGION','public-base':'COS_PUBLIC_BASE'}
        for key,name in keys.items():
            if cos.get(key):values[name]=cos[key]
        values['COS_KEY_PREFIX']='dev/k8s-lab'
        # Database credentials must stay byte-for-byte identical during COS-only refresh.
        if existing:
            prior=kj('-n',NS,'get','secret','xc-local-secrets','-o','json')
            validate_existing_database(values,{k:base64.b64decode(v).decode() for k,v in prior['data'].items()})
        fd,tmp=tempfile.mkstemp(prefix='.env.',dir=HERE)
        with os.fdopen(fd,'w') as out:
            out.write(''.join(env_line(k,v) for k,v in values.items()))
        os.replace(tmp,ENV)
    prepare_credentials(ENV,cos,existing)
    print('Local Secret input ready (values hidden):',ENV,flush=True)


def streamed(args, logfile, env=None):
    with open(logfile,'w') as log:
        result=subprocess.run(args,stdout=log,stderr=subprocess.STDOUT,env=env)
    if result.returncode:
        raise RuntimeError('Build failed; inspect local log: '+str(logfile))


def copy_backend_sources(source, destination):
    # Preserve IDE config in the real project; compile only an isolated clean copy.
    shutil.copytree(source,destination,symlinks=True,
                    ignore=shutil.ignore_patterns('target','application-local.yml','.idea','docs','deploy','.env','.env.*'))
    if any(p.is_symlink() for p in destination.rglob('*')):
        raise ValueError('Backend build copy contains symlinks; inspect before building')


def cache_image(ref,platform,logfile):
    try:
        image=json.loads(run(['docker','image','inspect',ref]))[0]
        if image['Os']+'/'+image['Architecture']==platform:
            return
    except (RuntimeError,KeyError,ValueError):
        pass
    streamed(['docker','pull','--platform',platform,ref],logfile)


def build():
    platform=preflight()
    STATE.mkdir(exist_ok=True)
    if not Path(JAVA,'bin/java').exists():
        raise ValueError('Java 21 not found; set up the documented JDK')
    revision=run(['git','-C',ROOT,'rev-parse','--short=12','HEAD']).strip()
    tag=revision+'-'+time.strftime('%Y%m%d%H%M%S',time.gmtime())+'-'+secrets.token_hex(2)
    refs={name:'local/'+name+':'+tag for name in ('xc-api','xc-admin','xc-web')}
    with tempfile.TemporaryDirectory(prefix='xc-backend-build-') as temporary:
        backend=Path(temporary)/'xc'
        copy_backend_sources(ROOT/'xc',backend)
        env=dict(os.environ,JAVA_HOME=JAVA)
        print('Maven clean verify (Java 21, isolated source copy)...',flush=True)
        streamed(['mvn','-B','-f',str(backend/'pom.xml'),'clean','verify'],STATE/'maven.log',env)
        for module in ('xc-api','xc-admin'):
            jars=list((backend/module/'target').glob('*.jar'))
            if len(jars)!=1:
                raise ValueError('Expected one current application JAR: '+module)
            with zipfile.ZipFile(jars[0]) as jar:
                if any('application-local.yml' in name for name in jar.namelist()):
                    raise ValueError('Private local YAML found in JAR; refusing build')
            print('Building',refs[module],flush=True)
            streamed(['docker','buildx','build','--load','--platform',platform,'--build-arg','MODULE='+module,'-t',refs[module],'-f',str(backend/'Dockerfile'),str(backend)],STATE/(module+'-build.log'))
    print('Building web (isolated Node.js 22 builder)...',flush=True)
    streamed(['docker','buildx','build','--load','--platform',platform,'-t',refs['xc-web'],'-f',str(HERE/'Dockerfile.web'),str(ROOT)],STATE/'web-build.log')
    for ref in (MYSQL,REDIS,NACOS):
        print('Caching',ref,flush=True)
        cache_image(ref,platform,STATE/(ref.split(':')[0].replace('/','-')+'-pull.log'))
    record={'platform':platform,'tag':tag,'images':refs,'mysql':MYSQL,'redis':REDIS,'nacos':NACOS,
            'source_dirty':bool(run(['git','-C',ROOT,'status','--porcelain']).strip()),'identities':{}}
    for ref in [*refs.values(),MYSQL,REDIS,NACOS]:
        info=json.loads(run(['docker','image','inspect',ref]))[0]
        record['identities'][ref]={'id':info['Id'],'digests':info.get('RepoDigests',[]),'architecture':info['Architecture']}
    IMAGES.write_text(json.dumps(record,indent=2)+'\n')
    print('Build ready:',tag,flush=True)


def record():
    if not IMAGES.exists():
        raise ValueError('Build images first; version metadata is missing')
    return json.loads(IMAGES.read_text())


def required_images(rec, include_nacos=True):
    return [*rec['images'].values(),rec['mysql'],rec['redis'],*([rec['nacos']] if include_nacos and 'nacos' in rec else [])]


def check_images(include_nacos=True):
    rec=record()
    if node_platform(nodes())!=rec['platform']:
        raise ValueError('Build and node platforms differ')
    for name in node_names():
        check_node_container(name,json.loads(run(['docker','inspect',name]))[0])
        listing=run(['docker','exec',name,'ctr','--namespace','k8s.io','images','list','--quiet'])
        require_images(required_images(rec,include_nacos),listing)


def load():
    preflight()
    rec=record()
    if rec['platform']!=node_platform(nodes()):
        raise ValueError('Build and node platforms differ')
    with tempfile.TemporaryDirectory(prefix='xc-k8s-images-') as tmp:
        archive=Path(tmp)/'images.tar'
        run(['docker','image','save','--platform',rec['platform'],'-o',archive,*required_images(rec)])
        for name in node_names():
            check_node_container(name,json.loads(run(['docker','inspect',name]))[0])
            print('Importing images into',name,flush=True)
            with archive.open('rb') as src:
                result=subprocess.run(['docker','exec','-i',name,'ctr','--namespace','k8s.io','images','import','--platform',rec['platform'],'-'],stdin=src,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            if result.returncode:
                raise RuntimeError('Node image import failed; no deployment attempted')
    check_images()
    print('All required images verified in node containerd',flush=True)


def prepare_nacos_credentials():
    import nacos_config
    raw=kube('-n',NS,'get','secret','xc-nacos-secrets','--ignore-not-found','-o','json').strip()
    existing=json.loads(raw) if raw else None
    pvc=kube('-n',NS,'get','pvc','data-xc-nacos-0','--ignore-not-found').strip()
    credentials=nacos_config.prepare_credentials(NACOS_ENV,bool(existing or pvc))
    if existing:
        saved={key:base64.b64decode(value).decode() for key,value in existing.get('data',{}).items()}
        if credentials!=saved:
            raise ValueError('Local Nacos credentials differ from existing Secret; restore the original file before applying any resources')
    return credentials


def render(config_mode="env"):
    credentials=prepare_nacos_credentials() if config_mode=='nacos' else None
    import yaml
    values=validate_input()  # Validate every deployment, including existing PVC credentials.
    rec=record()
    with tempfile.TemporaryDirectory(prefix='xc-k8s-render-') as tmp:
        path=Path(tmp)
        for name in ('namespace.yaml','config.yaml','mysql.yaml','redis.yaml','apps.yaml','nacos.yaml','kustomization.yaml'):
            shutil.copy2(HERE/name,path/name)
        shutil.copy2(ENV,path/'.env.local')
        (path/'.env.local').chmod(0o600)
        if config_mode=='nacos':
            shutil.copy2(NACOS_ENV,path/'.env.nacos.local')
            (path/'.env.nacos.local').chmod(0o600)
        config=yaml.safe_load((path/'kustomization.yaml').read_text())
        if config_mode=='env':
            config['resources']=[resource for resource in config['resources'] if resource!='nacos.yaml']
            config['secretGenerator']=[entry for entry in config['secretGenerator'] if entry['name']!='xc-nacos-secrets']
        config['images']=[{'name':name,'newName':ref.rsplit(':',1)[0],'newTag':ref.rsplit(':',1)[1]} for name,ref in {**rec['images'],'mysql':rec['mysql'],'redis':rec['redis']}.items()]
        (path/'kustomization.yaml').write_text(yaml.safe_dump(config))
        docs=list(yaml.safe_load_all(kube('kustomize',str(path))))
        for doc in docs:
            if doc.get('kind')=='Deployment' and doc['metadata']['name'] in ('xc-api','xc-admin'):
                doc['spec']['template']['metadata'].setdefault('annotations',{})['checksum/local-config']=config_checksum(values)
        if config_mode=='nacos':
            for doc in docs:
                if doc.get('kind')=='Deployment' and doc['metadata']['name'] in ('xc-api','xc-admin'):
                    container=doc['spec']['template']['spec']['containers'][0]
                    container.pop('envFrom',None)
                    container['env']=[e for e in container['env'] if not e['name'].startswith(('DB_','REDIS_','COS_','WX_'))]
                    container['env'] += [{'name':k,'value':v} for k,v in {
                        'SPRING_PROFILES_ACTIVE':'k8s-local,nacos','SERVER_ADDRESS':'0.0.0.0',
                        'SPRING_FLYWAY_LOCATIONS':'classpath:db/migration,classpath:db/demo',
                        'JAVA_TOOL_OPTIONS':'-Xmx320m -Xss512k','NACOS_SERVER_ADDR':'xc-nacos:8848',
                        'NACOS_NAMESPACE':'xiachen-local','NACOS_GROUP':'XIACHEN_YISHE',
                        'NACOS_USERNAME':doc['metadata']['name']}.items()]
                    key='API_NACOS_PASSWORD' if doc['metadata']['name']=='xc-api' else 'ADMIN_NACOS_PASSWORD'
                    container['env'].append({'name':'NACOS_PASSWORD','valueFrom':{'secretKeyRef':{'name':'xc-nacos-secrets','key':key}}})
                    doc['spec']['template']['metadata']['annotations']['checksum/local-config']=config_checksum({'business':values,'nacos':credentials})
        return docs


def apply_objects(objects, dry=False):
    import yaml
    if not objects:
        raise ValueError('Empty deployment stage')
    args=['apply','--server-side','--field-manager=kubectl']
    if dry:
        args.append('--dry-run=server')
    # Scale is managed separately so stop/recover cannot conflict with SSA ownership.
    submitted=json.loads(json.dumps(objects))
    targets=[]
    for obj in submitted:
        if obj['kind'] in ('Deployment','StatefulSet'):
            targets.append((obj['kind'].lower()+'/'+obj['metadata']['name'],obj['spec'].pop('replicas',1)))
    # Suppress stdout: rendered Secret values must not reach console or logs.
    kube(*args,'-f','-',data=yaml.safe_dump_all(submitted).encode())
    if not dry:
        for resource,replicas in targets:
            kube('-n',NS,'scale',resource,'--replicas='+str(replicas))


def rollout(kind,name):
    print('Waiting for',kind+'/'+name,flush=True)
    print(kube('-n',NS,'rollout','status',kind+'/'+name,'--timeout=300s').strip(),flush=True)


def deploy(config_mode="nacos"):
    preflight()
    check_images(include_nacos=config_mode=="nacos")
    docs=render(config_mode)
    namespace=[d for d in docs if d['kind']=='Namespace']
    apply_objects(namespace)
    for doc in docs:
        apply_objects([doc],dry=True)
    def stage(name):
        if name=='check-images':
            check_images(include_nacos=config_mode=='nacos')
        elif name=='config':
            apply_objects([d for d in docs if d['kind'] in ('ConfigMap','Secret','Service')])
        elif name=='nacos':
            apply_objects([d for d in docs if d['kind']=='StatefulSet' and d['metadata']['name']=='xc-nacos'])
            rollout('statefulset','xc-nacos')
        elif name=='nacos-config':
            import nacos_config
            with nacos_config.forwarded() as base:
                nacos_config.initialize(base,read_env(NACOS_ENV),read_env())
        elif name=='data':
            apply_objects([d for d in docs if d['kind'] in ('StatefulSet','Deployment') and d['metadata']['name'] in ('mysql','redis')])
            rollout('statefulset','mysql'); rollout('deployment','redis')
        else:
            app={'api':'xc-api','admin':'xc-admin','web':'xc-web'}[name]
            apply_objects([d for d in docs if d['kind']=='Deployment' and d['metadata']['name']==app])
            rollout('deployment',app)
    stages=['check-images','config','data']
    if config_mode=='nacos': stages+=['nacos','nacos-config']
    run_stages(stages+['api','admin','web'],stage)
    (STATE/'config-mode').write_text(config_mode+'\n')
    print('Deployment complete:',NS,'mode='+config_mode,flush=True)


def request(url, payload=None, token=None):
    headers={}
    if payload is not None:
        headers['Content-Type']='application/json'
    if token:
        headers['Authorization']='Bearer '+token
    req=urllib.request.Request(url,data=json.dumps(payload).encode() if payload is not None else None,headers=headers)
    try:
        with urllib.request.urlopen(req,timeout=20) as response:
            return response.status,response.read()
    except urllib.error.HTTPError as response:
        return response.code,response.read()


def verify():
    preflight(); check_images(include_nacos=deployed_mode()=='nacos')
    for kind,name in [('statefulset','mysql'),('deployment','redis'),('deployment','xc-api'),('deployment','xc-admin'),('deployment','xc-web')]:
        rollout(kind,name)
    if deployed_mode()=='nacos':
        rollout('statefulset','xc-nacos')
        import nacos_config
        with nacos_config.forwarded() as base:
            nacos_config.validate(nacos_config.Client(base,'nacos',read_env(NACOS_ENV)['NACOS_ADMIN_PASSWORD']),read_env())
    pvc=kj('-n',NS,'get','pvc','-o','json')
    if not pvc['items'] or any(i['status']['phase']!='Bound' for i in pvc['items']):
        raise ValueError('MySQL PVC is not Bound')
    procs=[]
    ports=[]
    for _ in range(2):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));ports.append(sock.getsockname()[1])
    web_url='http://127.0.0.1:'+str(ports[0])
    api_url='http://127.0.0.1:'+str(ports[1])
    try:
        for port,service,target in [(ports[0],'xc-web',80),(ports[1],'xc-api',8081)]:
            proc=subprocess.Popen(['kubectl','--context',CONTEXT,'-n',NS,'port-forward','--address=127.0.0.1','service/'+service,str(port)+':'+str(target)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            procs.append(proc)
        for attempt in range(50):
            if any(p.poll() is not None for p in procs):
                raise RuntimeError('Port forward exited; check port conflicts')
            try:
                request(api_url+'/actuator/health'); break
            except OSError:
                time.sleep(.2)
        status,body=request(api_url+'/actuator/health')
        assert status==200 and json.loads(body)['status']=='UP','API health failed'
        if deployed_mode()=='nacos':
            status,body=request(api_url+'/actuator/info')
            assert status==200 and json.loads(body)['config']['mode']=='nacos','Nacos source not active'
        for path in ('/api/v1/home','/api/v1/stores'):
            status,body=request(api_url+path)
            assert status==200 and json.loads(body)['code']==0,'Public API failed'
        for path in ('/login','/products'):
            status,body=request(web_url+path)
            assert status==200 and b'<div id="root">' in body,'SPA route failed'
        status,body=request(web_url+'/api/admin/stores')
        assert status==401,'Anonymous admin request must be unauthorized'
        status,body=request(web_url+'/api/admin/auth/login',{'username':'admin','password':read_env()['ADMIN_INIT_PASSWORD']})
        auth=json.loads(body)
        assert status==200 and auth['code']==0,'Admin login failed'
        token=auth['data']['token']
        for path in ('/api/admin/stores','/api/admin/products'):
            status,body=request(web_url+path,token=token)
            assert status==200 and json.loads(body)['code']==0,'Authenticated admin read failed'
        endpoints=kj('-n',NS,'get','endpointslices','-l','kubernetes.io/service-name=xc-web','-o','json')
        assert any(item.get('endpoints') for item in endpoints['items']),'No web endpoints'
        print('PASS: PVC Bound, public API, SPA deep routes, admin 401/login/stores/products, service endpoints',flush=True)
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            proc.wait(timeout=10)


def persistence():
    preflight()
    table='k8s_probe_'+secrets.token_hex(6)
    def sql(statement):
        return kube('-n',NS,'exec','-i','mysql-0','--','sh','-ec',
                    'export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"; exec mysql -u root -N -B xiachen_yishe',data=statement.encode())
    sql('CREATE TABLE '+table+' (id INT PRIMARY KEY); INSERT INTO '+table+' VALUES (37);')
    if sql('SELECT id FROM '+table+';').strip()!='37':
        raise ValueError('Persistence marker was not committed before restart')
    print('Recreating only local mysql-0; PVC retained...',flush=True)
    kube('-n',NS,'delete','pod','mysql-0','--wait=true','--timeout=120s')
    for attempt in range(60):
        if kube('-n',NS,'get','pod','mysql-0','--ignore-not-found','-o','name').strip():
            break
        time.sleep(1)
    kube('-n',NS,'wait','--for=condition=Ready','pod/mysql-0','--timeout=300s')
    value=sql('SELECT id FROM '+table+';').strip()
    if value!='37':
        raise ValueError('Persistence marker was not retained')
    sql('DROP TABLE '+table+';')
    print('PASS: MySQL data survived Pod recreation; temporary marker removed',flush=True)


def deployed_mode():
    deployment=kj('-n',NS,'get','deployment','xc-api','-o','json')
    env=deployment['spec']['template']['spec']['containers'][0].get('env',[])
    return 'nacos' if any(e['name']=='SPRING_PROFILES_ACTIVE' and 'nacos' in e.get('value','').split(',') for e in env) else 'env'


def stop():
    preflight()
    for resource in ('deployment/xc-web','deployment/xc-admin','deployment/xc-api','deployment/redis','statefulset/mysql','statefulset/xc-nacos'):
        kube('-n',NS,'patch',resource,'--type=merge','--field-manager=kubectl','-p','{"spec":{"replicas":0}}')
    print('Stopped workloads; PVC and Secret retained',flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('stage',choices=['preflight','prepare','build','load','deploy','verify','persistence','stop'])
    parser.add_argument('--config-mode',choices=['nacos','env'],default='nacos')
    parser.add_argument('--cos-env',help='Explicit COS-only env input; all other keys ignored')
    parser.add_argument('--refresh-cos',action='store_true',help='Only update COS fields, preserving database credentials')
    parser.add_argument('--cos-config',default='/Users/silent/Developer/personal/xiachen-yishe/xc/xc-admin/src/main/resources/application-local.yml')
    args=parser.parse_args()
    guard_context(os.environ.get('K8S_CONTEXT',CONTEXT))
    if args.stage=='prepare':
        prepare(args.cos_config,args.cos_env,args.refresh_cos)
    elif args.stage=='deploy':
        deploy(args.config_mode)
    else:
        globals()[args.stage]()

if __name__=='__main__':
    try:
        main()
    except (ValueError,RuntimeError,AssertionError,OSError,subprocess.SubprocessError) as error:
        print('STOP:',redact(str(error)),file=sys.stderr)
        if len(sys.argv)>1 and sys.argv[1] in ('deploy','verify','persistence'):
            for args in [('get','pods,pvc','-o','wide'),('get','events','--sort-by=.metadata.creationTimestamp')]:
                try:
                    print(redact(kube('-n',NS,*args))[-5000:],file=sys.stderr)
                except Exception:
                    pass
            for name in ('xc-api','xc-admin'):
                try:
                    print(redact(kube('-n',NS,'logs','deployment/'+name,'--tail=20'))[-4000:],file=sys.stderr)
                except Exception:
                    pass
        sys.exit(1)
