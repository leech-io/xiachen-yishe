# 夏晨衣舍本地 Kubernetes 部署设计

状态：用户已于 2026-11-26 确认；本文不代表已构建或部署。日期：2026-11-26。

## 目标与验收边界

将现有项目的 xc-api、xc-admin、React 管理网页、MySQL、Redis 部署到 Mac Docker Desktop 的既有 kind 单节点集群。复用源码、后端 Dockerfile 和数据库迁移，提供可重复执行的本地镜像构建、导入、部署、诊断与停止流程。用户已选择完整部署到 K8s。

验收包括后台登录、门店/商品列表读取、公开 API、服务发现、滚动更新与数据在数据库 Pod 重建后的保留。图片依赖现有外部 COS；本地全栈不表示 COS 也在集群内。微信使用模拟登录。小程序开发工具接入、真实微信认证、图片上传云端验收、公网域名/TLS、多节点高可用、生产发布不在本次范围。

## 已核对的现状

- 项目位于 /Users/silent/Developer/personal/xiachen-yishe；当前分支 main，已有无关未跟踪文件，必须保留。
- Spring Boot 3.4.1 / Java 21；xc-api 容器端口 8081，xc-admin 为 8082。
- xc/Dockerfile 接收 MODULE 参数并复制预先构建的 JAR；复用它。Maven 当前没有排除 application-local.yml，因此不能直接在含私有 YAML 的原目录构建。
- React/Vite 网页使用相对 /api/admin 路径和 BrowserRouter；部署必须有 API 反向代理与 SPA 回退。
- deploy/docker-compose.yml 用于服务器，使用共享外部数据网络；保持原文件和发布脚本不变。
- 两后端要求不同的至少 32 字节 JWT 密钥；xc-admin 要求 COS 凭据及目录；空 staff 表通过 ADMIN_INIT_PASSWORD 初始化。
- 本机有 Java 21，但默认 java 指向 Java 8；所有构建显式设置 JAVA_HOME。
- 集群连接固定 docker-desktop，命名空间 xiachen-local；以实施时预检为准，不把旧截图当实时证据。

## 方案取舍

1. 完整 K8s（已选择）：独立 MySQL、Redis 与三个应用，隔离数据库，可演练 PVC、服务发现、探针和更新；需要额外配置与资源。
2. 混合：应用进 K8s、数据服务在宿主机/Docker；配置少一些，但增加跨环境网络耦合，无法完整演练数据服务。

选定第一种。不另起一套 Compose，不推送远程镜像。Docker 负责构建与本机镜像缓存；Kubernetes 节点的 containerd 负责运行应用容器。采用 kubectl 原生清单和 Kustomize，不引入 Helm 或 Ingress 控制器。

## 拓扑和访问

所有组件放在 xiachen-local，各一个副本：

| 工作负载 | Kubernetes 对象 | Service 端口 | 本机入口 |
| --- | --- | --- | --- |
| mysql | StatefulSet + PVC | 3306 | 默认不转发 |
| redis | Deployment（临时缓存） | 6379 | 默认不转发 |
| xc-api | Deployment | 8081 | 127.0.0.1:18081 |
| xc-admin | Deployment | 8082 | 仅集群内部 |
| xc-web | Deployment，Nginx 静态站 | 80 | 127.0.0.1:18080 |

网页 Nginx 将 /api/ 原路径转发给 xc-admin:8082；其他路径 try_files 回退 index.html，client_max_body_size 与后台 12MB 请求上限匹配。浏览器只访问 localhost:18080，避免跨域。公开 API 通过独立的 18081 转发访问。端口被占用时直接报错并提示换端口，不结束其他进程。

## 数据、迁移和配置

- MySQL 8.4，独立数据库 xiachen_yishe、独立应用账号；使用默认 StorageClass 的 5Gi ReadWriteOnce PVC。预检要求支持动态供给；缺失时停止并报告，不偷偷使用 emptyDir。
- MySQL 单副本，不提供 HA；StatefulSet PVC retention 在删除/缩容时均设 Retain；PVC 仅保证普通 Pod 重建保留数据，不保证 Docker Desktop 重置集群、磁盘故障或删除命名空间后的保留。Redis 为可重建缓存，使用 DB 2，无持久卷。
- 使用 classpath:db/migration + classpath:db/demo，绝不同时扫描 db/production 与 db/demo 的两个 V7；通过显式环境变量覆盖迁移路径，不加载开发者私有 local YAML。
- 先等待 mysql/redis 就绪，再启动 xc-api 并等待迁移完成，再启动 xc-admin，最后网页。重跑依赖 Flyway 的已有迁移记录，不重放 demo SQL。
- 显式使用 k8s-local profile、SERVER_ADDRESS=0.0.0.0、WX_MOCK=true。数据库与 Redis 使用集群 Service 名，禁止复用 deploy/.env 中的生产数据库地址。
- Secret 保存本地生成的 MySQL root/应用密码、两套 JWT 密钥、初始 admin 密码及选定的开发 COS 凭据；ConfigMap 保存非敏感连接配置。重复部署沿用已生成的凭据，不在已有 PVC 上重新随机数据库密码。若输入文件丢失而集群已有相关 Secret/PVC，默认停止并指导安全恢复既有凭据，不自动覆盖或回显集群 Secret；只有首次部署且相关状态均不存在时允许初始化。
- 本地 Secret 输入文件存放 deploy/k8s/local/.env.local（现有 .gitignore 已忽略 .env.*）；权限 600，只读文件或忽略其渲染目录，绝不输出 kubectl Secret YAML、明文密码或把凭据写入归档/文档。
- 实施时从现有 xc-admin/application-local.yml 的 COS 字段读取开发凭据，校验齐全；不从生产 deploy/.env 盲目导入全部配置。允许沿用开发 COS bucket/public-base（未配置时依据应用默认值核验），固定 COS_KEY_PREFIX=dev/k8s-lab。缺失开发凭据则停止并说明，不使用伪凭据掩盖启动问题。
- 现有 COS 配置没有证明其账号权限被限制到 dev；本方案只限定应用写入前缀，不宣称云端 IAM 隔离。验收不发送 COS 写请求；之后手动上传会产生开发目录云端写入。
- demo 迁移引用已有 dev 图片；若图片网络不可达，需记录外部依赖失败，不误报为 Pod 部署失败。迁移脚本保持原内容。

## 镜像和构建

- 本机架构由节点 architecture 核实；当前预期 linux/arm64。明确构建平台，避免误用现有 linux/amd64 服务器镜像。
- 应用镜像标签为 local/xc-api:<构建ID>、local/xc-admin:<构建ID>、local/xc-web:<构建ID>；构建ID包含短提交号和本次构建标识，避免覆盖同标签。记录三个镜像 ID 和源码状态。
- 后端必须在不含私有 application-local.yml 的隔离工作区用 Java 21 执行 Maven clean verify，再从当前构建的 JAR 生成镜像；打包后分别检查两份 JAR（包括 BOOT-INF/classes）不得包含 application-local.yml，发现即停止，不生成运行镜像。开发 COS 原配置只在构建区外作为 Secret 输入；网页先 npm ci、npm run build，再将 dist 复制到 Nginx 镜像，不把源码配置或 node_modules 复制进运行镜像。
- 基础镜像复用项目现有 eclipse-temurin:21-jre，网页使用固定版本 Nginx，Redis/MySQL 使用明确版本；实施时记录解析到的镜像摘要。
- 不假设 Docker Desktop 镜像自动出现在 kind 节点。使用 docker image save --platform <节点平台> 生成单平台归档，导入明确匹配当前集群的节点 containerd k8s.io 命名空间；优先用已安装 kind 的 load image-archive，发现 CLI 不存在时不默认安装，使用核对后的 docker exec ctr import 等效导入。
- 匹配 Kubernetes 节点名、Docker 容器标签及节点架构后才能导入；不只根据名字猜集群。导入全部需要的节点，不创建/重置集群。包含三个应用及 mysql/redis 的镜像，基础设施镜像也先缓存在宿主机，再导入，降低节点代理差异。
- 清单显式 imagePullPolicy: IfNotPresent，部署前核对节点可见镜像引用；清理临时归档，不运行全局 prune。

## 探针和资源预算

| 组件 | CPU request / limit | 内存 request / limit |
| --- | --- | --- |
| mysql | 250m / 1000m | 512Mi / 1Gi |
| redis | 50m / 250m | 64Mi / 128Mi |
| xc-api | 100m / 1000m | 256Mi / 640Mi |
| xc-admin | 100m / 1000m | 256Mi / 640Mi |
| xc-web | 50m / 250m | 32Mi / 128Mi |

这是初始预算，不是性能承诺。后端 JAVA_TOOL_OPTIONS=-Xmx320m -Xss512k；MySQL 明确限制 buffer pool，Redis maxmemory=64mb、allkeys-lru。8GiB Docker 虚拟机需为 Kubernetes 和其他工作负载保留空间；预检检查可分配资源和已申请资源，不随意停止其他项目。

后端 startup/readiness 检查 /actuator/health；liveness 使用 TCP 端口检查，避免数据库短暂故障导致后端重启风暴。MySQL 使用带认证的就绪查询，不把 mysqladmin ping 当作授权成功；密码从容器环境读取且不在输出暴露。Redis 用 PING，网页用 HTTP /。后端启动预算至少 180 秒，迁移等待可扩展到 300 秒。默认滚动更新保留可用旧副本；数据库保持 StatefulSet 单副本。

## 交付文件及命令接口

- deploy/k8s/local/{namespace.yaml,config.yaml,mysql.yaml,redis.yaml,apps.yaml,kustomization.yaml}：本地清单；Secret 由被忽略的 env 文件生成，禁止提交真实值。
- deploy/k8s/local/Dockerfile.web、nginx.conf：网页运行镜像和反代配置。
- deploy/k8s/local/{preflight.sh,prepare-secrets.py,build-images.sh,load-images.sh,deploy.sh,verify.sh,stop.sh}：职责独立；共享固定 context/namespace，set -euo pipefail，步骤失败即停止。
- deploy/k8s/local/README.md：依赖、执行顺序、浏览器地址、凭据查看方式、诊断、更新/停止/破坏性清理的区别。
- 本轮不改业务 Java/React、服务器 Compose、生产脚本、GitHub Actions、数据库迁移；如发现必须改业务行为，更新方案后另行确认。

脚本提供预检、配置准备、构建、导入、部署、验收六个完整阶段，用户无需逐条手写 Kubernetes 对象。stop.sh 将应用和数据工作负载缩到 0、保留 PVC；数据库删除/PVC 删除/namespace 删除不属于默认命令，也不自动执行。恢复时由 deploy.sh 恢复规定副本数。

## 验证与回退

1. 清单服务端 dry-run 通过，目标 context 与 namespace 校验通过。
2. 五个工作负载就绪，MySQL PVC Bound；应用无 ImagePullBackOff/CrashLoopBackOff。
3. API /actuator/health 为 UP，/api/v1/home、/api/v1/stores 返回成功。
4. 网页 /login 和 /products 的 SPA 回退通过；未登录管理接口返回 401，使用独立初始账号登录成功、可读门店与商品数据。
5. Web /api/admin 请求正确落到集群管理服务，不能访问 localhost 上已有服务来冒充验收。
6. 新建本地测试业务记录或专用探针表的数据标记，重建 MySQL Pod 后确认标记仍在，随后清理该标记；不对生产数据库执行。
7. 测试配置准备和部署重跑，确保 Secret/PVC 复用；启动期间捕获失败事件和日志，输出脱敏诊断。
8. 记录构建ID，使用同一镜像滚动重启一个应用并等待就绪；回滚清单同时恢复上次镜像和配置，数据库迁移不自动逆向执行。首次失败保留现场，不自动删除命名空间或 PVC。

浏览器通过两个本地 port-forward 进程访问；进程关闭只影响访问。后台账号密码从权限 600 的本地输入文件查看，最终聊天不回显密码。

## 实施授权边界

本轮只新增设计和计划，不构建、不导入、不 apply、不安装工具、不提交或推送。用户确认两份文档后，在当前聊天内按计划执行本机部署。拟使用分支 chore/local-k8s、隔离工作区 /Users/silent/Developer/personal/.worktrees/xiachen-yishe-local-k8s；该用途随本次设计/计划一并确认。已有其他分支 worktree 不视为自动可复用，实施前只读核对；若拟定路径冲突则另行说明。保留原 main 和已有未提交内容，不在 main 实现。两份方案文档复制进隔离工作区，私有 local YAML 不复制。远程推送、生产发布、清空数据、云端写入验收不包含在本地部署授权内。

## 参考依据

- https://docs.docker.com/desktop/use-desktop/kubernetes/
- https://kind.sigs.k8s.io/docs/user/quick-start/#loading-an-image-into-your-cluster
- https://kind.sigs.k8s.io/docs/user/known-issues/#unable-to-kind-load-docker-images
- https://kubernetes.io/docs/concepts/containers/images/

本文已核对源码与配置，并核对官方镜像导入说明；实际命令兼容性、集群资源和应用验收将在批准后实测。

## 实施记录（2026-11-26）

用户已批准开始本地部署，禁止推送或合并。实测开发 YAML 的 COS 字段为 Spring 环境占位符；用户另行明确同意临时仅白名单复用原 deploy/.env 的 COS 配置，固定 dev/k8s-lab，不执行上传。其余 Secret 仍本地独立生成。新增 local.py 作为脚本共享实现；Node.js 22 在网页构建容器运行，不修改全局 Node。

## 用户要求的原项目迁移（2026-11-26）

已将全部改动迁回原项目 /Users/silent/Developer/personal/xiachen-yishe，并在该目录签出 chore/local-k8s。旧 worktree 已解除 Git 登记，不再占用分支。保持修改暂存且未提交、不推送、不合并 main。私有 .env.local、构建状态和执行记录已迁入，Python venv 按新路径重建。原项目的 application-local.yml 保留，后端构建改为在临时副本中排除私有配置和旧 target，再运行 Maven 与 Docker 构建，已通过回归测试、实际 Maven verify 和 JAR 内容校验。
