# 夏晨衣舍：Mac Docker Desktop 完整本地 Kubernetes 环境

仅操作 context `docker-desktop`、namespace `xiachen-local`。五个组件均由 K8s 管理；Docker 用于镜像构建与节点导入。云端 GitHub/CNB/TCR/Compose 发布配置不变。

## 前提

- Docker Desktop 的 kind 集群已启动，节点 Ready，有默认动态 StorageClass。
- 可在原项目的 `chore/local-k8s` 分支运行；构建使用 Java 21。后端会复制到临时目录，排除私有 `application-local.yml` 与旧 target，再编译和构建镜像；原项目的 IDE 本地配置保留。
- Python 3、Maven、Docker、kubectl；网页使用容器中的 Node.js 22，不要求修改本机 Node。
- 可访问镜像仓库、Maven/npm/PyPI；使用本机 Docker Desktop 既有网络设置。
- 开发 COS YAML 路径作为显式输入，仅取 COS 字段，不加载其中数据库配置。

以下假定已切到当前工作区根目录；也可使用每个脚本的绝对路径。脚本不依赖调用时 cwd。

## 首次完整部署

```bash
bash deploy/k8s/local/setup.sh
bash deploy/k8s/local/preflight.sh
python3 deploy/k8s/local/prepare-secrets.py \
  --cos-config /Users/silent/Developer/personal/xiachen-yishe/xc/xc-admin/src/main/resources/application-local.yml \
  --cos-env /Users/silent/Developer/personal/xiachen-yishe/deploy/.env
bash deploy/k8s/local/build-images.sh
bash deploy/k8s/local/load-images.sh
bash deploy/k8s/local/deploy.sh
bash deploy/k8s/local/verify.sh
```

本次用户已批准临时复用原 deploy/.env 中的 COS 字段。`--cos-env` 只取 COS_SECRET_ID/KEY、BUCKET、REGION、PUBLIC_BASE；不会导入数据库、JWT 或生产目录。以后可换为开发专用凭据文件。Spring `${...}` 占位符必须解析为真实值，否则拒绝准备/部署。

每步成功后再执行下一步。失败时停止并查看对应阶段；不得为解决错误自动 reset cluster、删除 PVC 或清空数据库。

Java 构建、Docker 构建和拉取日志在 `.state/`，生成的镜像版本/ID/平台在 `.state/images.json`。所有镜像构建为目标节点平台，当前为 linux/arm64。单平台归档导入节点的 containerd `k8s.io` 存储，避免误以为宿主机镜像自动共享给 kind。

`verify.sh` 检查五个工作负载、PVC、公开 API、前端 SPA 深路径、管理接口匿名 401、管理员登录和列表读取。会暂时使用 18080/18081，完成后关闭自己的端口转发；如果已有同端口转发，请先在相应终端 Ctrl+C，脚本不会结束其他进程。

## 浏览器访问

两个终端分别保持下面命令运行：

```bash
kubectl --context docker-desktop -n xiachen-local port-forward --address=127.0.0.1 service/xc-web 18080:80
```

```bash
kubectl --context docker-desktop -n xiachen-local port-forward --address=127.0.0.1 service/xc-api 18081:8081
```

- 后台：http://localhost:18080/login
- 公开 API：http://localhost:18081/api/v1/home
- 后台用户名：`admin`；首次密码在本地 `.env.local` 的 `ADMIN_INIT_PASSWORD`。用编辑器打开文件查看，不把文件或密码发到聊天/截图/仓库。
- `.env.local` 包含敏感值，权限 600，已被忽略。只在首次部署生成，重跑沿用。已有 Secret/PVC 但文件遗失时拒绝随机换密码，需从原文件安全恢复，不能重建一套密码后沿用旧数据库。

网页 `/api/` 转发至集群内 xc-admin:8082；公开 API 单独访问 18081。关闭端口转发不会停止集群。后端 Pod 更新后可能需重开转发。

只刷新 COS（不会更换数据库/JWT/管理员密码）：

```bash
python3 deploy/k8s/local/prepare-secrets.py --cos-env /path/to/development-cos.env --refresh-cos
bash deploy/k8s/local/deploy.sh
```

部署前会校验固定目录及现有 PVC 对应的数据库凭据；配置指纹变化会使后端 Pod 滚动更新，避免环境变量继续使用旧 Secret。

## 数据与外部功能

- 独立 MySQL 数据库 xiachen_yishe，5Gi PVC；数据库 Pod 重建/缩容保留数据。
- 初始数据使用 db/migration + db/demo；严禁同时扫描 production/demo 两套 V7。迁移和 demo 数据不会重复应用。
- Redis 仅缓存，无持久化；允许丢失缓存。微信使用 WX_MOCK，不访问真实登录接口。
- COS 仍是外部云服务。开发配置只供启动/功能使用，上传前缀固定 dev/k8s-lab；自动验收不执行上传。此前缀不是云端 IAM 权限隔离。手动上传将真实写入该开发目录。
- 演示图片依赖已有 dev 图片与网络；图片加载失败应与数据库/接口部署区分。
- PVC 不是备份。删除命名空间/PVC、重置 Docker Desktop 或损坏其虚拟磁盘可能丢数据。

可选持久化实验（只重建本环境 MySQL Pod，应用会短暂受影响）：

```bash
deploy/k8s/local/.venv/bin/python deploy/k8s/local/local.py persistence
```

会创建随机临时探针表、插入标记、重建 mysql-0、验证标记仍在并删除探针表。不操作正式业务表。

## 日常操作

```bash
kubectl --context docker-desktop -n xiachen-local get pods,svc,pvc
kubectl --context docker-desktop -n xiachen-local get events --sort-by=.metadata.creationTimestamp
kubectl --context docker-desktop -n xiachen-local logs deployment/xc-api --tail=60
kubectl --context docker-desktop -n xiachen-local logs deployment/xc-admin --tail=60
```

重新发布：保留 `.env.local`，重新执行 build-images、load-images、deploy、verify。每次构建生成唯一标签，部署前必须在节点核对所有镜像。临时镜像归档自动清理，不自动删除历史镜像。

滚动重启实验：

```bash
kubectl --context docker-desktop -n xiachen-local rollout restart deployment/xc-api
kubectl --context docker-desktop -n xiachen-local rollout status deployment/xc-api --timeout=180s
```

回退前先记录 `.state/images.json` 和对应非敏感配置版本。`rollout undo deployment/xc-api` 只恢复工作负载模板，不能恢复 ConfigMap/Secret 或逆转 Flyway；完整回退需要恢复匹配的配置/镜像记录后重新部署。不要用重新随机 Secret 代替回退。

停止并保留数据：

```bash
bash deploy/k8s/local/stop.sh
```

恢复：`deploy.sh`，然后 `verify.sh`。不要用删除 namespace 代替停止；PVC/数据库删除属于破坏性操作，需要另外确认。

## 故障定位

- ImagePullBackOff / ErrImageNeverPull：检查 build → load 顺序、节点架构与 `.state/images.json`，不要只查看宿主机 Docker 镜像列表。
- Pending：检查 PVC 是否 Bound、默认 StorageClass，以及节点的 requests/allocatable；不自动停止其他项目。
- API/admin 启动失败：先检查 MySQL/Redis 就绪、JWT 配置、demo 迁移路径与开发 COS；不要输出 Secret YAML 或整个 env 文件。
- Secret 丢失：保留现有 PVC/Secret，安全恢复原 `.env.local`。数据库已经初始化后，改 MYSQL_PASSWORD 环境变量不会自动更改数据库账号密码。
- 网页正常但接口失败：检查 xc-admin 的就绪探针、Service/EndpointSlice、Nginx `/api/` 转发；不要把宿主机其他服务当作本环境。
- `.state/*-build.log` / `*-pull.log` 记录构建错误；这些文件均不提交。

## 验证与 CI/CD

```bash
python3 -m unittest discover -s deploy/tests -p 'test_*.py'
python3 deploy/scripts/check-migrations.py
```

新增本地配置位于 deploy/k8s/local，不命中现有生产发布路径。deploy/tests 和文档变更仅触发现有检查；单独变更本目录目前不新增 GitHub Actions 检查。与业务运行代码一起提交时仍会按原规则触发生产发布资格。Nacos 接入修改了应用源码和新增本地编排；GitHub 工作流、原生产 Compose、生产发布脚本与 Flyway SQL 保持不变。

## 2026-11-26 工作区迁移

已按用户要求迁回 /Users/silent/Developer/personal/xiachen-yishe，当前分支 chore/local-k8s。原 worktree 不再用于开发。部署脚本、私有 .env.local、镜像版本记录和日志随迁移保留，Python 工具环境在新路径重建。此前本地 K8s 基础版本已在本地提交；本轮 Nacos 改动保持未提交，不推送或合并。


## Nacos 配置中心

默认 `deploy.sh` 使用 nacos 模式：先 MySQL/Redis，再 Nacos 与账号/配置校验，之后 API、admin、web。共6个工作负载、2份PVC。`.env.local` 保留原业务输入；新的 `.env.nacos.local` 保存专用凭据，均为600权限且不提交。已存在PVC或Secret时缺凭据会拒绝重新生成。

```bash
bash deploy/k8s/local/build-images.sh
bash deploy/k8s/local/load-images.sh
bash deploy/k8s/local/deploy.sh --config-mode nacos
bash deploy/k8s/local/verify.sh
```

API/admin 只注入 Nacos bootstrap、JWT、初始化与环境约束；数据库/Redis/COS/微信启动值来自5份Nacos配置。启动YAML变更需滚动重启；runtime JSON每3秒后台检查，合法更新原子生效，业务请求不访问Nacos。非法值保留上次合法配置，不包含在日志中。冷启动仍要求Nacos实时可用，即使存在SDK磁盘快照也不能离线启动。

控制台仅转发到本机：

```bash
kubectl --context docker-desktop -n xiachen-local port-forward --address=127.0.0.1 service/xc-nacos 18848:8848
```

打开 http://localhost:18848/nacos，管理员用户名 `nacos`；密码查看本机 `.env.nacos.local` 的 NACOS_ADMIN_PASSWORD，请勿复制到聊天或Git。应用使用独立只读账号 xc-api/xc-admin。namespace **ID** 为 xiachen-local，Group为 XIACHEN_YISHE。

| Data ID | 用途 |
| --- | --- |
| xc-shared.yaml | 数据库与Redis，启动读取 |
| xc-api.yaml | 本地微信mock，启动读取 |
| xc-admin.yaml | COS，启动读取 |
| xc-api-runtime.json | revision + homeTtlSeconds/productTtlSeconds/listTtlSeconds，范围1–86400秒 |
| xc-admin-runtime.json | revision + adminTokenTtlHours，范围1–168小时 |

revision限定1–64个字母、数字、点、下划线或短横线。修改TTL只影响新缓存写入/新token；不会批量清缓存或改变已签发token。初始化只创建缺失配置，重复部署不覆盖控制台修改；已有配置也会做格式、数据库凭据与本地环境约束校验。

工具发布可先导出600权限文件，再编辑并以导出前内容MD5进行服务端CAS发布；原配置会先备份到私有`.state/nacos-backups/`：

```bash
# 输出文件必须尚不存在；不要把包含凭据的启动配置导出到共享目录。
deploy/k8s/local/.venv/bin/python deploy/k8s/local/nacos_config.py export --data-id xc-api-runtime.json --file /private/tmp/xc-api-runtime.json
# 编辑前先记录MD5，编辑后填写这个旧摘要，不能使用编辑后的摘要。
md5 -q /private/tmp/xc-api-runtime.json
deploy/k8s/local/.venv/bin/python deploy/k8s/local/nacos_config.py publish --data-id xc-api-runtime.json --file /private/tmp/xc-api-runtime.json --expected-md5 OLD_MD5
```

显式回退原环境变量方式：`bash deploy/k8s/local/deploy.sh --config-mode env`；恢复：`--config-mode nacos`。两种方式均保留现有数据库、JWT和Nacos凭据，不删PVC。`stop.sh` 停6个工作负载并保留两PVC，`deploy.sh`恢复。

完整故障实验：`.venv/bin/python verify-nacos.py`（在本目录运行）会临时改动runtime配置、重建/短暂停止本地Nacos、验证带磁盘快照的冷启动失败，最后恢复原runtime配置并启动Nacos。业务可能短暂受实验影响，不在生产执行。实际证据见项目验收报告。
