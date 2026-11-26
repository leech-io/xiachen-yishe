# 夏晨衣舍完整本地 Kubernetes 部署实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让既有 Docker Desktop kind 集群运行夏晨衣舍完整应用和独立 MySQL/Redis，并验证网页登录、公开 API 与数据持久化。

**Architecture:** 使用 xiachen-local 命名空间、原生 Kubernetes 清单/Kustomize、三个应用镜像和单副本数据服务。镜像在 Mac 构建并显式导入 kind 节点；通过 localhost 端口转发访问。数据库独立且持久化，配置与 Secret 分开。

**Tech Stack:** Docker Desktop kind / Kubernetes v1.36.1（实施时核实）、Java 21 / Spring Boot 3.4.1、Maven、Node.js 22、React/Vite、MySQL 8.4、Redis、Nginx、kubectl、Python 3、Shell。

**Spec:** docs/superpowers/specs/2026-11-26-local-kubernetes-design.md。状态：用户已于 2026-11-26 确认；实施完成；复选框按实际验证更新。

## Global Constraints

- 项目 /Users/silent/Developer/personal/xiachen-yishe；保留当前 main 分支和无关未跟踪文件。
- 固定 context=docker-desktop、namespace=xiachen-local；不操作 k8s-lab 或其他项目。
- 两个后端和网页各 1 副本，MySQL 单副本 StatefulSet，Redis 单副本 Deployment。
- Java 21；构建与归档平台取自目标节点，当前预期 linux/arm64；三个应用使用唯一构建ID，不覆盖 latest。
- MySQL 5Gi PVC；停止默认保留 PVC/Secret；不删除 namespace，不运行全局 prune，不重置集群。
- 迁移只扫描 db/migration + db/demo；不同时扫描 db/production；不修改已执行 SQL。
- COS 只导入明确的开发配置，固定前缀 dev/k8s-lab；验收不调用云端上传或真实微信接口。
- 独立 DB、MySQL root/应用密码、API/admin JWT 密钥和初始管理员密码；Secret 输入文件权限 600，重复执行不换已有数据库密码。
- 不修改业务 Java/React、服务器 Compose/发布脚本/工作流；如果发现必须修改，先更新方案再确认。
- 计划批准后在当前聊天内直接执行；本计划不授权远程提交/推送/PR/发布、清空数据库或云端写入。

## Review Focus

1. 默认 Java 8 / 节点 ARM64 与本机缓存镜像平台不一致：预检和镜像导入阶段必须检出并停止。
2. 已有 MySQL PVC 配合重新生成 Secret 导致拒绝连接：配置准备重复执行必须稳定，凭据遗失时禁止重新随机覆盖。
3. 缺少开发 COS 配置或读取到生产连接：仅白名单取开发 COS 字段，其他本地应用连接全部由实验生成。
4. 节点镜像导入失败、拉取策略或镜像名称不一致：失败必须阻止发布，节点内按完整引用检查。
5. 后端未启动时网页反代启动失败、SPA 深层路径 404、迁移未完成时错误就绪：按依赖部署并做真实 HTTP 验收。

## 文件布局

新增 deploy/k8s/local/ 下的 README.md、namespace.yaml、config.yaml、mysql.yaml、redis.yaml、apps.yaml、kustomization.yaml、Dockerfile.web、nginx.conf、preflight.sh、prepare-secrets.py、build-images.sh、load-images.sh、deploy.sh、verify.sh、stop.sh；新增 deploy/tests/test_local_k8s.py。

不修改现有部署文件。运行时 .env.local 和 Secret 文件被 Git 忽略；构建归档、临时渲染与诊断存放权限受限的临时目录，并有退出清理。配置文件中不能出现真实密钥。各脚本在自身目录解析路径，不依赖用户启动它时的 cwd。

## 执行工作区

建议使用分支 chore/local-k8s，隔离工作区 /Users/silent/Developer/personal/.worktrees/xiachen-yishe-local-k8s。批准此计划也确认该分支和目录的用途；实施前使用 using-git-worktrees 检查是否已有可复用隔离环境、目标是否存在，不覆盖同名目录。若目标路径冲突或需换位置，再说明后确认。

原项目中的未提交文件不迁移、不清理。仅将本次两份方案文档复制到实施工作区，并只读使用原工作区的开发 COS 配置；私密文件不得复制进受版本控制的内容。暂不自动 git commit/push，完成后交付 diff 和验证结果。

## Task 1: 环境预检与凭据准备

**Files:** deploy/k8s/local/preflight.sh、prepare-secrets.py；deploy/tests/test_local_k8s.py。

**Interfaces:**
- preflight.sh：检查固定 context 的 API、Ready 节点、架构、默认 StorageClass、CPU/内存申请情况和目标端口；输出非敏感诊断，失败退出非零。
- prepare-secrets.py：从原项目开发 YAML 的白名单字段和一次性随机凭据生成 .env.local；重跑复用已存在凭据；显式参数指定开发配置路径，不扫描其他秘密文件。
- 后续脚本读取同一 .env.local，消费构建ID、镜像引用、数据库/Redis配置和 Secret；生成时拒绝换行/无效 env 值，防止污染 Kustomize 输入。

- [x] 使用 executing-plans、using-git-worktrees 按上述路径准备隔离分支；读取该路径适用 AGENTS.md，记录原仓库 dirty 状态。
- [x] 编写并先运行少量有实际意义的脚本边界测试：指定非本地 context 被拒绝；非 Ready 节点/缺失动态 StorageClass 报错；Secret 二次生成字节不变；PVC 已存在但本地配置遗失时拒绝覆盖；缺失 COS 开发配置时报错且无密钥回显。确认测试首先因工具未实现失败。
- [x] 实现预检和配置生成。生成器优先按环境内已有 Secret/PVC 状态做保护；本地文件缺失但集群已有相关状态时停止并指导恢复，不自动导出/打印集群秘密。
- [x] 显式选择 Java 21：JAVA_HOME=/Users/silent/Library/Java/JavaVirtualMachines/temurin-21.jdk/Contents/Home；核对 node 主版本为 22，npm/mvn/docker/kubectl 可用。
- [x] 开发 YAML 如需解析器，优先复用现有 Python 环境；缺少时在受忽略的本地工具环境安装声明过的最小依赖，不用正则伪解析通用 YAML，不读取或打印整个配置。
- [x] 执行 python3 -m unittest discover -s deploy/tests -p 'test_local_k8s.py'；预期上述边界通过。记录批准后还需取得的具体文件/网络权限，不把权限请求当作产品设计问题。

## Task 2: 构建和节点导入

**Files:** build-images.sh、load-images.sh、Dockerfile.web、nginx.conf、test_local_k8s.py。

**Consumes:** Task 1 的节点平台、可用工具与本地配置。
**Produces:** 三个应用的唯一版本镜像；五个工作负载所需镜像在目标节点内可见；生成供 Kustomize images 使用的版本元数据（不含秘密）。

- [x] 加入边界测试：任一构建/导入子命令失败后不继续；平台参数与节点一致；镜像 tag 在构建/导入/渲染环节一致；导入目标不匹配 Docker 集群标签时拒绝。
- [x] 保留后端 Dockerfile。只在上述隔离工作区构建，先断言其中不含 application-local.yml。用指定 Java 21 运行 mvn -B -f xc/pom.xml clean verify，确保迁移资源没有陈旧 target；不使用旧 JAR 冒充新构建结果。对两份最终 JAR 运行 jar tf 并检查不得包含 application-local.yml，发现即停止；私有配置只从构建区外读取为 Secret。
- [x] 网页执行 npm ci、npm run build；构建运行镜像仅复制 dist 和 nginx.conf。nginx.conf 保留 /api 原路径反代 xc-admin:8082、SPA fallback、12MB 请求限制。
- [x] docker buildx build --load --platform <节点平台> --build-arg MODULE=xc-api / xc-admin 生成两个后端镜像；网页使用相同平台。基础镜像版本及解析摘要写入非敏感构建记录。
- [x] MySQL 选 8.4 明确补丁版本/摘要、Redis 选已有 8.4.8-alpine 或实施时核验可用的固定版本；先在宿主机拉取目标平台镜像。应用标签用短提交号+构建标识，记录构建时源码是否 dirty。
- [x] docker image save --platform <节点平台> --output <临时归档> 导出；已有 kind CLI 则核对 get clusters 的集群标签映射后使用 load image-archive --name <核对后的名称>。CLI 不存在则将归档通过标准输入传给核对后的节点 docker exec ctr --namespace k8s.io images import --platform <节点平台> -。
- [x] 所有目标节点内 ctr --namespace k8s.io images list 核对完整引用及平台；临时归档退出清理。该步骤未成功则不能进入 Task 4。
- [x] 重跑脚本边界测试，检查运行镜像内容和构建上下文无 application-local.yml/.env/云密钥。此处构建通过不等于集群部署通过。

## Task 3: 编写 Kubernetes 清单

**Files:** namespace.yaml、config.yaml、mysql.yaml、redis.yaml、apps.yaml、kustomization.yaml、test_local_k8s.py。

**Consumes:** 本地 env、镜像版本元数据、设计资源表。
**Produces:** 可用于 kubectl apply -k 的本地清单；敏感值仅来自被忽略文件生成的 Secret。

- [x] 创建 namespace xiachen-local 和标准标签；每个 selector 与模板一致。
- [x] MySQL：Service 3306、StatefulSet 单副本、5Gi RWO PVC、显式 whenDeleted/whenScaled=Retain、环境变量初始化数据库和账号；配置有限 buffer pool、启动探针和认证 SELECT 1 就绪检查。Redis：Service 6379、单副本、64mb 缓存上限/allkeys-lru、PING 探针。
- [x] 两后端配置 k8s-local profile、集群 DB/Redis 地址、demo Flyway 路径、SERVER_ADDRESS、独立 JWT Secret；xc-api 开 WX_MOCK；xc-admin 配初始账号和开发 COS Secret。
- [x] 后端设置设计中的 requests/limits、-Xmx320m -Xss512k；HTTP startup/readiness /actuator/health、TCP liveness。所有容器 imagePullPolicy=IfNotPresent。
- [x] 网页使用 Service 80 和 HTTP 探针，反代 /api/ 到 xc-admin。清单容器端口保持 API 8081/admin 8082，与设计一致。
- [x] Kustomize 负责 namespace、ConfigMap、Secret 和镜像映射；Secret 命名与引用保持稳定。渲染产物可能含明文 Secret，必须放权限受限临时目录，不能打印或提交。
- [x] 验证迁移扫描路径、Secret 引用、Service selectors、requests/limits 和探针端口与源码一致。静态配置不额外编写镜像实现的快照测试；在集群使用 server-side dry-run 校验 API schema。

## Task 4: 部署、访问与实际验收

**Files:** deploy.sh、verify.sh、test_local_k8s.py。

**Consumes:** Tasks 1–3 的预检、配置、节点镜像、清单。
**Produces:** 正常运行的五个工作负载、两条本地访问命令、脱敏验收结果。

- [x] 添加部署门控测试：预检/镜像导入验证失败时不执行 apply；MySQL 未就绪时不启动应用；单一步骤失败不能继续并报成功。
- [x] deploy.sh 先创建命名空间与配置，执行服务端 dry-run，再按 mysql/redis → xc-api → xc-admin → xc-web 分阶段 apply。不要先 apply 全部 Deployment 再等待，以免无法兑现启动顺序；可以使用同一渲染结果按资源名筛选分组，不重复维护相同 YAML。
- [x] 等待 StatefulSet/Deployment 就绪，每步明确超时；失败输出对应 Events 与有限尾部日志并脱敏，保留现场/PVC。
- [x] verify.sh 验证 PVC Bound、工作负载 Ready、Service/EndpointSlice、API health、公开首页/门店接口、admin 未登录 401；不能只看 HTTP 200 而忽略业务 envelope。
- [x] 启动临时 loopback 端口转发（18080→xc-web:80、18081→xc-api:8081）进行 HTTP 检查；脚本退出只终止自己创建的进程。端口冲突报错，不 kill 用户进程。
- [x] 使用本地初始账号验证后台登录、令牌和门店/商品查询，敏感响应不写聊天或普通日志。网页 /login、深层 /products 都返回正确 SPA，/api/admin 被反代到管理服务。
- [ ] 用浏览器实际验证登录和列表，无 COS 上传；图片若不可达单独记录网络依赖。给用户持续 port-forward 命令和密码文件定位方式，不直接回显密码。
- [x] 数据持久化实测：在独立数据库创建专用可清理数据标记；确认磁盘写入后重建仅 mysql Pod，等待数据库与应用恢复并校验标记，再清理标记。
- [x] 重跑配置与部署，检查凭据/PVC 不变化，避免密码与数据库初始化状态不匹配。单个应用用同一构建镜像滚动重启，确认 rollout 成功；回退命令注明仅恢复模板，不能回退数据库迁移。

## Task 5: 操作手册、停止与交付

**Files:** README.md、stop.sh；必要时更新两份方案文档中的实际偏差记录。

**Consumes:** 实测后的构建与部署接口。
**Produces:** 用户能独立重复执行的一轮完整实验与真实验证报告。

- [x] README 列清六阶段调用顺序：预检、准备配置、构建、导入、部署、验收；给出从任何 cwd 调用的方法、浏览器地址、后台账号密码文件、查看日志/Events、常见镜像/代理/COS问题。
- [x] stop.sh 仅缩容本命名空间的五个工作负载到 0，明确会中断本地环境；PVC/Secret 不变。单独文档说明删除 PVC/namespace 属于丢数据操作，不默认执行。
- [x] 说明恢复：deploy.sh 还原规定副本并验证；更新：新构建ID → 导入 → apply → rollout；历史镜像保留用于回退，不自动删除。
- [x] Shell 用 bash -n 检查；Python 用 py_compile 检查；运行本次脚本边界测试及现有 deploy/tests 测试；执行 check-migrations.py、Java verify、网页 build 各一轮，若此前结果有效且无相关改动不重复昂贵构建。
- [x] 对最终 diff 做一次部署配置审查，重点核对 namespace/context、Secret 泄露、COS 前缀、数据持久化、镜像导入与生产发布路径隔离。
- [x] 交付修改文件列表、构建ID、浏览器访问命令、验证结果与未完成项；记录源项目和隔离工作区绝对路径。不得声称未运行的检查通过；不自动提交、推送或清理工作区。

## 本轮文档确认项

用户确认时同时覆盖：完整本地 K8s 拓扑；上述隔离分支/工作区；独立本地数据库与演示数据；只读引入开发 COS 配置、固定 dev/k8s-lab 前缀、无上传验收；默认保留 PVC；确认后在当前聊天内由主助手执行计划。

本轮尚未实现任何脚本或清单，也未构建镜像或变更集群。实施中的权限不足将按实际路径请求；若镜像导入命令或应用启动行为需要实质改变方案，先更新文档再说明。

## 实施记录（2026-11-26）

用户已批准开始本地部署，禁止推送或合并。实测开发 YAML 的 COS 字段为 Spring 环境占位符；用户另行明确同意临时仅白名单复用原 deploy/.env 的 COS 配置，固定 dev/k8s-lab，不执行上传。其余 Secret 仍本地独立生成。新增 local.py 作为脚本共享实现；Node.js 22 在网页构建容器运行，不修改全局 Node。

### 验证结果

41 项 Python 部署测试、10 项 Java 测试、Maven verify、Node 22 网页构建、迁移唯一性、Shell/Python 语法、服务端清单校验通过。五个工作负载就绪，5Gi PVC Bound；真实 HTTP 登录/鉴权/列表、公开 API、SPA 路由、MySQL Pod 重建持久化、停止恢复和滚动重启通过。浏览器可视检查确认登录页；宿主沙箱阻止独立 headless Chrome 启动，因此未完成浏览器登录后的点击流程，该条保持未勾选。

## 用户要求的原项目迁移（2026-11-26）

已将全部改动迁回原项目 /Users/silent/Developer/personal/xiachen-yishe，并在该目录签出 chore/local-k8s。旧 worktree 已解除 Git 登记，不再占用分支。保持修改暂存且未提交、不推送、不合并 main。私有 .env.local、构建状态和执行记录已迁入，Python venv 按新路径重建。原项目的 application-local.yml 保留，后端构建改为在临时副本中排除私有配置和旧 target，再运行 Maven 与 Docker 构建，已通过回归测试、实际 Maven verify 和 JAR 内容校验。
