# 夏晨衣舍：本地 Nacos 配置中心与线上 Compose 兼容设计

状态：已按用户确认及修订完成本地实施，详见验收报告。日期：2026-11-26。本文只描述方案，不代表依赖兼容性或线上切换已验证。

## 1. 目标、工作位置和边界

在原项目 /Users/silent/Developer/personal/xiachen-yishe 的 chore/local-k8s 分支实施，不新建 worktree、不切换 main。本轮只新增设计和实施计划，不写实现、不安装依赖、不修改集群或线上。

批准后交付本地完整 Nacos 配置中心，管理 xc-api 和 xc-admin；同一份应用镜像兼容现有 Docker Compose。以后用户把分支合入 main 并触发既有 CI/CD 时，未显式启用 Nacos 的线上服务必须继续按原 prod + .env 工作。未来可以在服务器独立部署 Nacos、准备配置并显式启用，不要求改成 K8s。

不改 .github/workflows、scripts/ci-plan.py、现有 deploy/docker-compose.yml、现有生产发布/回滚脚本和数据库 Flyway SQL。本次不执行生产 SSH、远程配置发布、镜像推送、分支推送/合并或真实云端上传。需要改这些边界时先更新方案确认。

## 2. 已核对现状

- Spring Boot 3.4.1、Java 21，无 Spring Cloud/Nacos 依赖；保持版本，不为了接入配置中心升级整个框架。
- 本地 K8s namespace=xiachen-local，API/admin/web/Redis/MySQL 各一个 Pod，MySQL 有独立 PVC；应用当前从 ConfigMap/Secret 注入配置。
- 现有生产 Compose 对两个服务都声明 env_file: [.env]，固定 SPRING_PROFILES_ACTIVE=prod、端口/网络/JVM 参数，并为两个服务分别映射 JWT_SECRET。
- 发布脚本使用 docker compose up --no-deps，只更新选定服务；发布成功后把独立镜像摘要和版本写回 .env。因此 .env 同时包含部署元数据，不能整体删除。
- JWT 与 COS 客户端在构造器固定读取参数，普通 @Value 不会自动刷新；API 缓存 TTL 来自 CacheTtl 常量：HOME=600、PRODUCT=300、LIST=60 秒。
- 管理端 token 默认 8 小时；现有 .env 的敏感值不读取到文档，也不以生产配置作为本地 Nacos 初始配置。

## 3. 方案和取舍

选择“可选 Nacos profile + 同一镜像双配置来源”。这是对用户已选的“先本地、后线上”路线的具体实现建议，随本文确认。

- 选定：默认保留环境配置模式，显式启用 nacos profile 后加载远端配置。本地可验证 Nacos，第一次合入 main 不引入线上硬依赖。
- 不选：所有环境立即强制 Nacos。这会让未部署 Nacos 的线上服务/现有 CI 冒烟启动失败，违反兼容要求。
- 不选：为接入同时升级 Spring Boot/引入整套 Spring Cloud、服务注册和网关。当前只需要配置中心，扩大改动和发布风险没有必要。

K8s 继续负责 Pod、Service、滚动发布；Nacos 只负责应用配置。现有 K8s Service 和线上 Docker 网络服务名继续用于服务发现，不增加 Nacos Discovery 注册。

## 4. 依赖版本与实现前门槛

候选锁定 com.alibaba.cloud:spring-alibaba-nacos-config:2023.0.3.2，采用 Spring Boot 3 的独立接入组件，不使用 spring-cloud-starter-alibaba-nacos-config，不引入 Spring Cloud BOM。该版本有官方独立接入文档和可核对的 auto-configuration 条件；配置前缀是 spring.nacos.config，不能混用 spring.cloud.nacos.config。

服务端候选 nacos/nacos-server:v2.5.5（官方仍维护的 2.x 补丁线），部署前检查镜像清单的 linux/arm64 与 linux/amd64，记录摘要。客户端实际传递版本通过 dependency:tree 固定记录。版本号在此是候选，不是已证明与 Boot 3.4.1 兼容的声明。

第一实施任务必须验证：Boot 3.4.1/Java21 编译和启动、无 Nacos 时原 prod 启动、nacos profile 的 ConfigData 导入与后台读取、候选服务端鉴权和 gRPC、依赖冲突。不得通过关闭版本校验、静默换 Boot/Cloud 大版本或关闭鉴权绕过失败；不兼容时停止并提出带证据的最小版本修订。

## 5. 两种配置来源的契约

### 5.1 默认环境配置模式

- application.yml 中 spring.nacos.config.enabled=false；没有任何无条件 Nacos import、listener、客户端连接或健康依赖。
- 不改变默认 local / 显式 prod 的语义，原 DB_*/REDIS_*/COS_*/JWT_SECRET 等仍生效。
- 不存在 Nacos、没有 NACOS_* 变量时，既有 CI Java 构建、prod 隔离数据库冒烟与 Compose 启动必须通过；不得后台持续连接 127.0.0.1:8848。

### 5.2 显式 Nacos 模式

每个后端新增 application-nacos.yml。部署方显式包含 nacos profile 后打开 spring.nacos.config.enabled，通过 spring.config.import 导入共享启动配置和本服务启动配置，使用 refreshEnabled=false、remote preference；不能 optional 导入后悄悄沿用缺失的业务配置。

启动连接的最小输入：NACOS_SERVER_ADDR、NACOS_NAMESPACE（ID）、NACOS_GROUP（默认 XIACHEN_YISHE）、NACOS_USERNAME、NACOS_PASSWORD。这些输入不能只放在 Nacos 自己里面；它们必须通过 Secret/环境变量提供。

- 本地 K8s：SPRING_PROFILES_ACTIVE=k8s-local,nacos。
- 未来线上 Compose：保留固定的 prod，通过 .env 里新增 SPRING_PROFILES_INCLUDE=nacos 显式开启；原 env_file 会透传，不改生产 Compose 和发布脚本。
- 未来线上关闭：移除 nacos include，保留并验证旧模式需要的环境配置后重建选定服务；移除 include 本身不会让已运行容器自动更新。
- 同一镜像不能依据是否“恰好找到 NACOS_SERVER_ADDR”自动切模式，防止发布环境误启用。

Nacos 启用时，必需启动配置缺失、YAML 无效、账号无权限、环境/配置类型不符，必须启动失败，不能静默回退到 legacy。启动验证器在业务 DataSource/COS 初始化前校验远端来源与完整性；默认要求实时可达，不把 SDK 本地快照或 optional 的隐式回退当成功。实现时由 NacosBootstrapVerifier（ConfigData 后的 EnvironmentPostProcessor）执行鉴权的 HTTP 配置读取，避免 getConfig 的本地缓存掩盖冷启动故障；不得输出内容或 token。若导入内容与实时读取不一致，启动失败并提示重试，避免使用混合快照。

运行中 Nacos 暂时不可用：保留最后合法的运行参数，继续处理请求，恢复后继续后台检查；不要每个业务请求同步访问 Nacos。K8s readiness 不应单独因 Nacos 短暂失联摘除健康应用，startup 仍需通过配置验证。重启服务时再次执行启动校验，不能以运行中容错推导出离线重启保证。

## 6. 哪些配置迁移、哪些动态生效

| 配置类型 | 来源和生效方式 |
| --- | --- |
| 数据库 URL/账号/密码、Redis 地址/端口/库 | Nacos 启用时由启动 YAML 提供，修改后需滚动重启 |
| COS 连接配置、开发图片目录、微信参数 | 启动 YAML 提供，修改后需重启；不重建连接客户端做热切换 |
| JWT 签名密钥 | 首期继续由 Secret/Compose 既有环境变量提供，API/admin 分开；本次不做热轮换 |
| 首次管理员初始化密码 | 继续本地 Secret/原线上环境注入；Nacos 修改不能重置数据库已有账号 |
| API 首页/商品详情/列表缓存 TTL | Nacos runtime JSON，合法变更不重启生效；默认 600/300/60 秒 |
| 后台新签发 token 有效期 | Nacos runtime JSON，默认 8 小时；仅影响之后新签发的 token，既有 token 的 exp 不改 |
| Nacos 地址/鉴权、镜像引用、端口/网络、JVM 参数 | 仍是部署/启动输入，不由远端配置反向控制 |
| Flyway 路径、服务监听端口和环境 profile | 仍由应用/部署约束管理，不允许通过运行时 JSON 切换 |

不承诺“改 Nacos 后所有配置立即生效”。配置中心替代的是业务配置来源，不替代部署控制或连接生命周期。

动态数据进入不可变 RuntimePolicySnapshot，经校验后用原子引用整批替换。API 请求读取当前快照计算下一次缓存写入 TTL，保留原 ±20% jitter；已有缓存项的剩余 TTL 不追溯修改，也不自动批量清缓存。后台 JwtService 继续固定使用当前签名密钥；每次签发只捕获一次快照，同时返回 token 和 expiresInSeconds，AuthController 用同一签发结果构建响应，避免配置变更瞬间 token.exp 与响应 expiresIn 不一致。

runtime JSON 只接受对应服务的字段：
- xc-api：revision（1–64 字符）、homeTtlSeconds/productTtlSeconds/listTtlSeconds（各整数 1–86400）。
- xc-admin：revision（1–64 字符）、adminTokenTtlHours（整数 1–168）。

拒绝未知字段、缺字段、非整数、越界和非法 JSON；启动时非法则失败，运行中非法则保留最后好值并输出不含配置内容的告警。回滚 runtime 通过发布上个合法 JSON 完成，不触发 Kubernetes rollout。revision 用于识别版本，不作为安全凭证。

## 7. Nacos 的配置划分与权限

K8s namespace 和 Nacos namespace 是两种独立概念。本地两者可以同名 xiachen-local，但配置不能据此跨环境共享。

- 本地 Nacos namespace ID=xiachen-local；未来线上独立实例使用 ID=xiachen-prod。
- Group 固定 XIACHEN_YISHE（所有启动和后台读取路径一致，支持显式 NACOS_GROUP，不能拼错后回落 DEFAULT_GROUP）。
- Data ID：xc-shared.yaml（公共启动连接）、xc-api.yaml、xc-admin.yaml（各自启动参数）、xc-api-runtime.json、xc-admin-runtime.json（各自动态参数）。
- shared 不放服务专用 JWT/COS/微信凭据；不得把本机地址、demo 迁移或 WX_MOCK=true 自动发布到生产 namespace。

应用用只读账号，只可读取本 namespace 下共享及本服务配置；初始化/发布工具使用单独管理账号。开启 Nacos 鉴权，随机管理员密码、token signing secret 和服务端 identity 不用官方示例固定值，保存在独立 .env.nacos.local（权限 600，Git 忽略）和专用 K8s Secret xc-nacos-secrets。

配置会包含 DB/COS 等敏感值，因此不打印 config export、HTTP token、Secret YAML 或 Nacos DEBUG 配置全文；模板仅包含占位说明，实际发布文件/备份位于 .state 的受限目录。Nacos 不是凭据加密保险箱；本方案不宣称完成 KMS/IAM 或数据库静态加密。

## 8. 本地 K8s 拓扑与数据

在既有 xiachen-local 内增加 xc-nacos StatefulSet 单副本、Service（8848 HTTP/API + 9848 客户端 gRPC）、2Gi RWO PVC，挂载 /home/nacos/data。使用单机 Derby 存储，避免与现有业务 Flyway/数据库共享初始化和产生环形依赖。不改业务 MySQL/PVC/账号，也不重放 demo 迁移。

初始资源：CPU request=100m/limit=1000m，memory request=512Mi/limit=1Gi，JVM heap 512Mi。数据 PVC Retain，日志使用有限大小临时卷。预检须核对镜像 ARM 支持和当前节点资源；原 8GiB VM 不足时报告，不自动增加 Docker 内存或停止其他项目。

启动顺序：MySQL/Redis 与 Nacos 基础设施就绪 → 初始化 Nacos 鉴权/namespace/权限 → 仅创建缺失的 5 个 Data ID → 校验现有远端配置 → xc-api → xc-admin → xc-web。

原 .env.local 保留数据库/JWT/初始密码的恢复用途；新的 Nacos 凭据单独增量生成，不旋转旧 Secret。运行中的 API/admin 在 Nacos 模式不再接收 DB_*/REDIS_*/COS_* 作为配置来源，只注入启动连接、JWT、初始管理员输入和必要环境约束。ConfigMap/Secret 仍服务于基础设施与启动，不试图清空它们。

重跑 deploy 不覆盖控制台已编辑的配置。初始导入 create-only；现有 Data ID 内容无效/数据库凭据与已建 PVC 不符时停止，不能重置密码或无声覆盖。显式配置发布需文件输入、预期 MD5 条件和备份；仅针对本地 namespace，冲突则拒绝覆盖。任何 reset 都不属于默认命令。

停止时六个工作负载缩至 0，两个 StatefulSet 的 PVC、配置和鉴权保留；恢复先验证原 Secret/PVC，再按依赖顺序启动。Nacos Pod 重建后须验证 Data ID、控制台变更和账号权限保留。

控制台本机入口为 http://localhost:18848/nacos，通过 loopback port-forward 18848:8848，不公开 NodePort/Ingress。若在宿主机 IDE 使用 Nacos 客户端，另转发 19848:9848，与 HTTP 端口保持 +1000 偏移；集群内客户端直接使用 xc-nacos:8848/9848。

## 9. 同一镜像兼容 Compose 的交付方式

现有生产 deploy/docker-compose.yml 字节级保持不变。新增独立 deploy/nacos/docker-compose.yml 和 .env.example、README；该 Nacos Compose 使用独立项目名 xiachen-nacos，持久命名卷、随机鉴权、显式内存限制，加入 XC_DATA_NETWORK 指定的既有外部网络，服务别名 xc-nacos。只绑定本机 127.0.0.1 管理端口，服务间通过容器网络 8848/9848 通信；不把控制台发布公网。

这份新增文件不会由现有 backend-release.sh 自动上传或启用。未来线上需要单独部署该 Nacos 实例（或使用已有内网 Nacos）、导入生产配置、准备只读账号；应用镜像使用同样的 nacos profile。不能把本地 Nacos 地址给线上使用。

新增本机专用 Compose 验证编排 deploy/nacos/compose-smoke.yml：启动全新隔离 MySQL/Redis/Nacos 及应用容器，验证新镜像在 env 和 nacos 两种来源下运行；不连接生产数据网络。该测试不塞进现有 CI 工作流，但命令与结果随交付提供。

## 10. 合并 main 与线上逐步启用

A. 代码合并后的第一次自动发布：未增加 nacos include 的服务器仍按旧方式启动，两后端原端口、JWT、迁移路径、COS 目录和健康/业务验收不变，现有 CI 无 Nacos 冒烟必须照常通过。

B. 线上独立准备 Nacos：先核对服务器内存/CPU、磁盘、网络和备份。单机 Nacos 不具备 HA，资源预算与其可用性是未来启用前检查项；不声称本机验证证明服务器容量足够。

C. 导入生产配置：独立 prod namespace；逐字段核对数据库/Redis/COS/微信；禁入 demo 迁移、本机地址、WX_MOCK=true、dev 图片目录。保留原 .env 的恢复副本和应用依赖字段，第一阶段不移除所有旧凭据。

D. 显式开启：添加 SPRING_PROFILES_INCLUDE=nacos 及最小 NACOS_* 到服务器现有 .env，经只读配置账号校验后先重建 xc-api，再重建 xc-admin；沿用 docker compose --no-deps 和既有发布机制，不能因为应用 depends_on 而拉起整套基础设施。

E. 后续逐项移除原 .env 的冗余业务配置：所有 Nacos 启动配置使用规范键（spring.datasource.*、spring.data.redis.*、xc.upload.cos.* 等）和实际解析值，不继续引用 ${DB_URL} 等旧变量。直接映射这些规范键的高优先级环境变量会覆盖 Nacos，Nacos 模式启动时检出冲突并拒绝；JWT 和初始化密码是明确保留的例外。

数据库、Redis 等 DB_*/REDIS_* 自定义变量仅用于旧 YAML 占位，不等同于规范 Spring 属性；不能粗略地把所有 env 都当成一定覆盖远端。应通过真实优先级测试逐项验证。Compose 显式 JWT_SECRET 一直保留，保证原签名边界。

线上启用/停用、远程 Data ID 写入、服务器扩容及生产回滚均不包含在本轮本地实施授权内。未来使用文档人工确认操作，不由本地 deploy 脚本猜测切换。

## 11. 回退、风险与验收

- 模式回退：本地显式 config-mode=env，应用恢复原环境配置注入并移除 nacos profile，按序 rollout。MySQL/Redis 和 PVC 不变，Nacos 配置保留。线上恢复旧输入、移除 include 并只重建目标服务，不回退数据库迁移。
- runtime 回退：恢复原 JSON，轮询观察生效，不修改 Pod UID。启动类变更只在下次受控重启生效。
- 当前不做跨服务同时更新的事务保证；shared 变更可能需要两个后端分批重启，需发布记录。
- 生产 CI/CD 文件不改不代表这次合入不发布：修改 xc/pom.xml/xc-common/两个后端属于原规则的运行代码变化，合入 main 后会按原规则触发构建和发布。兼容性测试正是为了这次发布安全启动，而不是绕过发布判断。

验收必须同时覆盖：
1. 无 Nacos 的原 prod 启动/鉴权/业务接口，且无 Nacos 连接线程或网络请求。
2. 本地 Nacos 模式六 Pod Ready、两个 PVC Bound、5 个 Data ID、只读权限、启动配置来源确为 Nacos。
3. UI/HTTP 发布合法 runtime 后 15 秒内 API/admin 无重启生效；非法值保留最后好值；TTL jitter/既有缓存和 token 的契约不变。
4. Nacos 暂停期间已运行应用继续用合法快照；冷启动不可达则失败；恢复后定时读取续接。
5. Nacos Pod 重建、停止恢复后数据、账号和控制台变更保留；重复部署不覆盖编辑。
6. 新镜像通过本机隔离 Compose 的 env/nacos 双模式；既有生产 Compose 渲染、发布回滚测试不变。
7. 实际秘密值未进提交/镜像/日志，K8s 动作固定 docker-desktop/xiachen-local；原生产服务和数据未访问。

## 12. 文件范围

应用：xc/pom.xml、xc/xc-common/pom.xml、两服务 application.yml 与新增 application-nacos.yml；新增 common.config 的 RuntimePolicySnapshot/Provider、NacosRuntimePolicyLoader、NacosBootstrapVerifier（含 Spring EPP 注册）；API HomeController/ProductController、admin JwtService/AuthController 与对应测试；两个后端各新增受 nacos profile 限定的 RuntimePolicyInfoContributor（使用各自现有 Actuator 依赖），只暴露来源/版本/TTL，不改变旧模式的 info 响应。默认行为保持现有值。

基础设施：deploy/k8s/local/nacos.yaml、config.yaml、apps.yaml、kustomization.yaml、local.py、README.md；新增 deploy/k8s/local/nacos_config.py（鉴权/初始化/备份/CAS 发布），templates/nacos/ 下五个脱敏样例；新增 deploy/nacos 的 Compose/验证说明与本机验证编排、deploy/tests/test_nacos_local.py、test_nacos_compose.py。

文档：本设计与 docs/superpowers/plans/2026-11-26-nacos-config.md、未来启用操作说明。测试可扩展既有 deploy/tests/test_compose.py，但不改生产 Compose 或工作流来迁就测试。

## 13. 依据与验证范围

已阅读项目源码、Compose、发布脚本和 CI 范围判断，并核对官方文档/源码：
- https://nacos.io/en/docs/latest/ecology/use-nacos-with-spring-boot3/
- https://raw.githubusercontent.com/alibaba/spring-cloud-alibaba/2023.0.3.2/spring-cloud-alibaba-starters/spring-alibaba-nacos-config/pom.xml
- https://raw.githubusercontent.com/alibaba/spring-cloud-alibaba/2023.0.3.2/spring-cloud-alibaba-starters/spring-alibaba-nacos-config/src/main/java/com/alibaba/cloud/nacos/NacosConfigEnabledCondition.java
- https://nacos.io/en/docs/v2.5/manual/admin/deployment/deployment-overview/
- https://nacos.io/en/docs/v2.5/manual/admin/auth/
- https://github.com/alibaba/nacos/releases/tag/2.5.5
- https://github.com/nacos-group/nacos-docker

本地已安装 Nacos，构建并导入镜像；Boot3.4.1、原 CI prod 冒烟和 Compose 双模式已实际验证。线上资源容量及真正线上启用仍未执行，本地证据另见验收报告。

设计复核：已按 builder-check 要求完成只读审查，未发现必须补充的重要决策。候选兼容性留给批准后的第一项实测，不宣称已通过。

## 14. 实施中发现的协议限制与已批准修订（2026-11-26）

实测：候选依赖通过 Boot3.4.1 Maven 验证，SDK 为2.4.2；原 prod 生产冒烟和同镜像 Compose 的 env/prod+nacos 启动、业务、鉴权均通过。Nacos 2.5.5 ARM64/AMD64 平台已核对。本地 Nacos与2Gi PVC已创建，5份配置和独立只读账号可正常初始化。

**动态监听未通过**：HTTP与gRPC单条配置读取按 namespace/group/Data ID鉴权，而 ConfigBatchListenRequest 仅提供 namespace 给鉴权解析器，group/name为空。服务端实际连续返回 listen HTTP/协议状态403。为应用增加整个namespace的权限会破坏已批准的服务配置隔离，不能以此绕过。

依据：Nacos2.5.5 `auth/parser/grpc/ConfigGrpcResourceParser.java`、`plugin/auth/impl/roles/NacosRoleServiceImpl.java`。本地故障证据为服务端config-client-request.log的listen403，以及两个服务15秒刷新验收失败；未扩大权限。

用户已批准的修订：保留Nacos2.5.5、独立组件、启动ConfigData与严格实时校验；仅将runtime loader改为每3秒后台执行经过鉴权的实时HTTP配置读取，按内容摘要去重并全量校验后原子替换。业务请求始终读内存，不逐请求访问Nacos；非法/断线保留最后合法值，冷启动仍需实时服务器。首次读取仍严格失败，关闭模式仍零Nacos客户端。取消服务端批量订阅，因此仅需共享与自己Data ID的读权限。测试改为定时任务生命周期、无重叠执行与恢复；保留15秒生效、Pod UID不变、实际缓存/JWT等验收标准。

该修订已批准并实现；原批量监听方案不再使用。后台固定延迟3000ms，单线程执行，网络请求最长5000ms，避免检查重叠；首次读取严格校验，后续相同内容不重复替换。线上 `.env` 可分别设置 XC_API_NACOS_USERNAME/PASSWORD 与 XC_ADMIN_NACOS_USERNAME/PASSWORD；它们优先于通用 NACOS_USERNAME/PASSWORD，兼容既有共享 env_file，不改生产 Compose。

2026-11-26 用户明确批准第14节修订：runtime 每3秒后台实时读取，保留服务独立只读权限与原15秒验收标准；继续原仓库原分支实施。此修订替代前文批量监听相关要求。


## 15. 最终审查修复

启动验证对每份YAML比较完整导入Map与实时Map（含删除的可选键），再检查最终有效属性，防止源混用。首次runtime直接使用已鉴权的实时文档；后台运行时也使用带令牌缓存的实时HTTP读取，不使用SDK磁盘快照兜底。外部行为仍是已批准的3秒后台检查，不新增批量监听权限；SDK仅承担启动ConfigData读取。

本地Nacos Secret存在时，部署前逐键比较本地专用凭据与集群Secret，不一致在任何apply前停止。显式env回退不依赖Nacos凭据文件，也不应用Nacos专有资源。配置发布前严格检查与Java启动相同的必需字段，不允许仅COS前缀或空微信app覆盖正常文档。
