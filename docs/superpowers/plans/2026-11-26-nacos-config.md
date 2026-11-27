# 夏晨衣舍 Nacos 配置中心与 Compose 兼容实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 本地 K8s 为 xc-api/xc-admin 接入 Nacos，证明同一应用镜像默认兼容原 prod/.env Compose，并提供未来线上显式启用的可执行操作说明。

**Architecture:** Spring Boot 3 独立 Nacos 配置组件 + 可选 nacos profile；启动类配置和动态 JSON 分离。K8s 增加单机 Nacos StatefulSet/PVC；动态参数采用经校验的不可变原子快照，基础设施/签名密钥保持原管理边界。

**Tech Stack:** 原 Spring Boot 3.4.1/Java21，候选 spring-alibaba-nacos-config 2023.0.3.2、Nacos Server v2.5.5，Kubernetes、Docker Compose、Maven、Python、JUnit、现有 unittest。

**Spec:** docs/superpowers/specs/2026-11-26-nacos-config-design.md。

状态：已按用户确认及后续修订完成本地实施与验收；具体证据见 docs/superpowers/reports/2026-11-26-nacos-verification.md。

## Global Constraints

- 原项目 /Users/silent/Developer/personal/xiachen-yishe，原分支 chore/local-k8s；不建 worktree，不切换 main。
- .github/workflows、scripts/ci-plan.py、现有 deploy/docker-compose.yml、生产发布/回滚脚本、Flyway SQL 不改；不访问生产、不推送或合并。
- 默认 spring.nacos.config.enabled=false；未包含 nacos profile 的应用不导入/连接 Nacos。
- K8s profile=k8s-local,nacos；未来 Compose 保持 prod，通过 SPRING_PROFILES_INCLUDE=nacos 显式启用。
- 本地目标 docker-desktop/xiachen-local；Nacos 服务 xc-nacos，Nacos namespace ID=xiachen-local，Group=XIACHEN_YISHE；未来 prod 使用独立实例/namespace=xiachen-prod。
- 保留 Boot 3.4.1 / Java21，不引入整套 Spring Cloud/Discovery；候选兼容门槛失败则先修订设计，不绕过验证或自动升级框架。
- Nacos 2Gi PVC Retain、request 100m/512Mi、limit 1000m/1Gi、heap 512Mi；不旋转已有业务 DB/JWT/管理员凭据。
- 动态 TTL 默认值 API=600/300/60 秒、admin=8 小时；范围分别 1–86400 秒和 1–168 小时；仅新缓存写入/新 token 生效。
- DB/Redis/COS/微信为 Nacos 启动配置；JWT 签名密钥和首次管理员密码保留 Secret/原环境输入。禁止生产 namespace 接收 demo/WX_MOCK/dev 图片前缀。
- 配置初始导入 create-only，重跑不覆盖控制台；更新需显式发布/预期摘要/备份，不能静默回退 legacy 或重置 PVC。
- 计划批准仅授权本地实现和本地验收；后续提交由用户明确要求，远程部署/配置写入/推送/合并均另行授权。

## Review Focus

1. 新依赖可能即使没有 import 也连接默认 Nacos：Task 1 用真实 prod 启动和连接计数验证关闭模式，不只断言一条 YAML。
2. 镜像可构建但显式 profile 被现有 Compose 环境覆盖：Task 5 使用实际 Compose config 与新镜像运行测试 include/规范配置优先级。
3. 远端缺配置或 SDK 快照掩盖错误：Task 2/6 验证实时可达、源一致、缺 Data ID/错 namespace/坏权限/缓存快照均不能假装启动成功。
4. 控制台更新非法/并发变化导致部分参数生效或 token 响应不一致：Task 3 用原子快照和单次签发结果、非法值与并发回归测试覆盖。
5. 重跑初始化覆盖控制台、轮换 Secret 破坏 PVC 或运行中 Nacos 掉线触发应用摘除：Task 4/6 用 create-only、UID/摘要和运行态故障实验覆盖。

## 文件与接口约定

应用新增 common.config 包中的 RuntimePolicySnapshot、RuntimePolicyProvider、NacosRuntimePolicyLoader、NacosRuntimeConfigReader、NacosBootstrapVerifier；必要的配置类限定在 nacos profile。EPP 注册放 xc/xc-common/src/main/resources/META-INF/spring.factories。修改 xc/pom.xml、xc/xc-common/pom.xml、两服务 application.yml；分别新增 application-nacos.yml。修改 API HomeController/ProductController、admin JwtService/AuthController，保持公开 HTTP 响应结构。

本地新增 deploy/k8s/local/nacos.yaml、nacos_config.py、templates/nacos/ 下 5 份模板；扩展现有 config/apps/kustomization/local.py/README 和对应测试。新增 deploy/nacos/docker-compose.yml、compose-smoke.yml、.env.example、README.md、verify-compose.py。测试文件按下文精确路径，不新装格式/覆盖率工具。

- RuntimePolicySnapshot：homeTtlSeconds、productTtlSeconds、listTtlSeconds、adminTokenTtlHours、revision；不可变，整数范围按设计。
- RuntimePolicyProvider.current() 返回整份快照；parse(serviceName, content) 按服务严格解析，replace(snapshot) 原子更新。
- NacosRuntimePolicyLoader：仅nacos模式，首次安装由NacosBootstrapVerifier实时鉴权校验的runtime文档；之后通过NacosRuntimeConfigReader每3秒固定延迟执行实时HTTP读取，不批量订阅、无SDK快照兜底。全量合法后一次原子替换，非法/不可达保留原值；退出取消任务并关闭执行器与HTTP客户端。
- NacosBootstrapVerifier：ConfigData 之后、业务 Bean 创建之前执行；只在 nacos 模式发起实时鉴权 HTTP 读取，核对 2 份启动 YAML 和本服务 runtime JSON，校验环境/规范键、与已导入配置一致，禁止 SDK 磁盘快照隐式兜底。
- JwtService.issue(Staff) 返回 IssuedToken(token, expiresInSeconds)，一次读取快照；AuthController 使用这个结果，REST 字段仍是 token/expiresIn/staff。
- nacos_config.py：ensure（仅创建缺失）、validate（只读）、publish（文件+预期 MD5/CAS）、export（权限 600 输出）；target context/namespace 固定，不接受生产猜测值。
- local.py deploy --config-mode nacos|env；默认 nacos，env 为显式回退。verify 读取已部署模式执行对应验收；stop 包含 xc-nacos，保留两个 PVC。现有 .env.local 不替换；新 .env.nacos.local 保存 Nacos 专用输入。

## Task 1: 先证明依赖和关闭模式兼容

**Files:** xc/pom.xml、xc/xc-common/pom.xml；xc/xc-api/src/main/resources/application.yml、xc/xc-admin/src/main/resources/application.yml；两模块 src/test/java/com/xiachen/yishe/{api,admin}/config/NacosDisabledCompatibilityTest.java。

**Consumes:** 原 Boot3.4.1/Java21、生产应用既有环境配置。
**Produces:** 不启用 Nacos 的新镜像可沿用原 CI/Compose；锁定依赖与服务端镜像平台证据。

- [x] 记录原分支/HEAD/dirty 状态和生产文件校验值；不建 worktree。本轮文档先不自动提交。
- [x] 写关闭模式测试，要求原 prod 的两服务无 Nacos import/ConfigService/监听连接，原健康/鉴权/业务行为不变；先确认因依赖开关尚未实现而失败。
- [x] 加候选独立组件与默认 false。运行 dependency:tree，记录 Nacos client、Spring、Jackson、SLF4J 版本，不能带入 Cloud discovery 或改变 Boot BOM 管理。
- [x] 从原项目的干净临时源码副本执行 Java21 mvn clean verify，验证两份 JAR 无私有 YAML。复用并实际执行原无 Nacos 的 prod 隔离数据库冒烟（使用本机隔离容器和 CI 测试凭据，不修改 CI 文件、不连接生产）。
- [x] 核对 Nacos v2.5.5 官方镜像的 arm64/amd64 清单、鉴权开启、SDK gRPC；只在批准后才构建/下载依赖。
- [x] 关闭模式/新依赖/服务端 API 兼容任一项失败，停止后续接入，给出最小依赖修订方案；不能关闭校验或直接升级 Boot。

## Task 2: 启动配置加载、校验与环境隔离

**Files:** 两模块 application-nacos.yml；xc/xc-common/src/main/java/com/xiachen/yishe/common/config/NacosBootstrapVerifier.java 和必要的 profile 配置类；common/src/main/resources/META-INF/spring.factories；common/src/test/java/com/xiachen/yishe/common/config/NacosBootstrapVerifierTest.java。

**Consumes:** Task 1 的可关闭组件。
**Produces:** nacos profile 才加载共享/服务启动 YAML，严格鉴权和配置校验，env 模式不受影响。

- [x] 写失败测试：启用后缺连接参数/缺 Data ID/非法 YAML/错 namespace/坏权限/默认地址回落必须失败；未启用则验证器零请求。
- [x] 写优先级测试：Nacos 规范 spring.datasource.* 能覆盖旧 YAML 占位值；SPRING_DATASOURCE_URL 等直接映射高优先级冲突被识别；JWT_SECRET 和初始化密码允许保留。
- [x] 配置只在 application-nacos.yml import xc-shared.yaml 与本服务 YAML，禁用启动配置刷新，指定正确 spring.nacos.config 前缀、Group 和 namespace ID。
- [x] 实现实时启动验证器：鉴权请求用 POST body，凭据/token/配置内容不写日志；实时 HTTP 读取不能使用 SDK 快照。缺失/不一致/错误环境立即失败；拒绝远端控制 profile/Flyway/端口/启动连接及生产 demo/mock/dev 路径。
- [x] 加带磁盘快照但服务端不可达的回归测试，仍不允许冷启动成功；配置验证在业务 DataSource/COS 创建前执行。
- [x] 验证共享配置不混入服务专用凭据，API/admin 各自只能读取本服务需要的 Data ID。日志保留来源/版本/失败类别，不打印 config content；禁止开启会输出全文的 SDK DEBUG。

## Task 3: 实现两个服务的合法动态参数刷新

**Files:** common/config/RuntimePolicySnapshot.java、RuntimePolicyProvider.java、NacosRuntimePolicyLoader.java、NacosRuntimeConfigReader.java；API controller/HomeController.java、ProductController.java；admin/security/JwtService.java、controller/AuthController.java；两服务 config/RuntimePolicyInfoContributor.java（仅 nacos profile，复用各自现有 Actuator 依赖）；对应 RuntimePolicyProviderTest、NacosRuntimePolicyLoaderTest、API CachePolicyTest、admin JwtPolicyTest及真实HTTP登录验收。

**Consumes:** Task 2 的已验证实时初始文档、两个runtime Data ID与服务独立bootstrap。
**Produces:** 不重启变更真实 API 缓存 TTL 和后台新 token TTL，保持 legacy 默认行为。

- [x] 先写测试：API 600/300/60、admin 8 的原默认值；非整数/越界/缺字段/未知字段/非法 JSON 不替换快照；运行更新原子可见，首次配置非法使启动失败。
- [x] 加 RuntimePolicySnapshot/Provider，env 模式默认从现有绑定值构建（尤其保留旧 jwt.ttl-hours 的自定义输入），不创建 Nacos 后台任务。必要的 Nacos 类仅在 profile 生效。
- [x] 加运行时loader：初始快照复用已验证的实时文档，不再通过SDK二次读取；之后单线程3秒固定延迟实时HTTP检查，合法内容全量校验后一次替换，异常/非法保留最后好值，退出取消任务并释放客户端；不做每请求远程拉取。
- [x] API 写缓存时读取快照，继续用 CacheTtl.jitter，不批量清缓存或追改已有 TTL。测试当前缓存命中不应因配置变更突然被清空。
- [x] admin 签名密钥保持固定；一次 issue 捕获快照并返回 IssuedToken，响应 expiresIn 与该 token.exp 一致。测试更新发生在签发/响应间也不能混用 TTL，既有 token 仍按原 exp 验签。
- [x] 为本地验收提供非敏感版本观测（Actuator info 仅暴露 mode/service/revision/参数范围内的 TTL），不输出数据库/COS/JWT/Nacos 凭据；业务 REST schema 不变。
- [x] 跑该任务单元/控制器测试与 Maven verify，失败先定位，不用“改配置后能启动”替代动态刷新验证。

## Task 4: 本地 Nacos 持久化与幂等部署工具

**Files:** deploy/k8s/local/nacos.yaml、nacos_config.py、templates/nacos/{xc-shared.yaml,xc-api.yaml,xc-admin.yaml,xc-api-runtime.json,xc-admin-runtime.json}；修改 config.yaml、apps.yaml、kustomization.yaml、local.py、README.md；新增 deploy/tests/test_nacos_local.py，扩展 test_local_k8s.py。

**Consumes:** 当前 .env.local 的本地 DB/COS/JWT 输入和镜像构建记录；前三任务的应用配置契约。
**Produces:** 六个工作负载、两个持久卷、独立 Nacos Secret 与 namespace/权限/初始配置。

- [x] 先写边界测试：首次创建所需配置；再次部署不改已有 Data ID；缺凭据但已有 PVC 拒绝重新随机；配置更新摘要冲突拒绝写入；初始化/镜像验证失败不发布应用；禁止生产 namespace/context；日志不含秘密值。
- [x] 扩展凭据准备，创建 .env.nacos.local 与 xc-nacos-secrets，保持已有业务 Secret/PVC 和原 .env.local；只追加新的专用凭据，不旋转旧密码。
- [x] 实现 xc-nacos StatefulSet/PVC/Service/探针，端口 8848/9848、资源预算与设计一致。启用鉴权、初始化随机管理员，再创建应用只读角色/账号。实际 API 参数依候选版本门槛的验证结果固定到实现，不混用 3.x 管理 API。
- [x] 生成 5 份初始配置只使用本地 Secret 输入；规范键填入实际值，不继续依赖 DB_*/COS_* 占位。输出文件权限 600；模板无实际值。
- [x] ensure 只创建缺失项；已有项先校验格式、当前 DB 凭据/环境约束，不能覆盖控制台编辑。publish 必须使用服务端 CAS/预期 MD5，并先备份；不能用先读后无条件写假装原子发布。
- [x] 扩展镜像元数据和单平台导入，校验 Nacos 镜像在节点存在；按 data+nacos → auth/config → api → admin → web 顺序启动。Nacos 模式仅给应用注入 bootstrap/JWT/首次初始化/环境约束，移除已迁移 DB/Redis/COS 环境来源。
- [x] 扩展 stop/恢复/verify/本机控制台转发说明；nacos 模式的 K8s readiness 只依赖应用已初始化和原业务健康，不因为 Nacos 运行中短断就摘流量；实测而非仅配置注解。

## Task 5: 保持生产文件不变，补齐 Compose 兼容交付

**Files:** deploy/nacos/docker-compose.yml、compose-smoke.yml、.env.example、README.md、verify-compose.py；deploy/tests/test_nacos_compose.py；可扩展 deploy/tests/test_compose.py。原生产 Compose/发布脚本/工作流不改。

**Consumes:** 同一 API/admin 镜像、Task 4 的 Data ID/鉴权契约。
**Produces:** 独立的 Nacos Compose 和双模式本机验收；未来线上启用手册。

- [x] 写不改动原生产文件的契约检查：镜像/端口/JWT映射/网络/.env 渲染语义保持，仍可分别发布两个服务。额外文件不会自动进入现有发布 tar 或自动启动。
- [x] 新增独立 xiachen-nacos Compose：明确版本、持久卷、鉴权、有限内存、外部数据网络、xc-nacos 服务名；管理端口仅 loopback。不要向既有 app Compose 增加 depends_on/profiles 或强制 Nacos 环境要求。
- [x] 新增仅本机用的 compose-smoke 编排，项目名唯一、隔离 MySQL/Redis/Nacos/应用网络和数据卷，不使用生产网络；失败保留脱敏日志，清理只作用于该测试项目。
- [x] 实际以新镜像运行两轮：A 无 Nacos、原 prod 环境，验证原业务/鉴权/迁移；B prod + SPRING_PROFILES_INCLUDE=nacos + 连接变量，验证远端配置和动态 JSON。不能只跑 compose config 就声称应用兼容。
- [x] 生产手册写清：第一次合 main 仍默认旧方式；另外部署/备份 Nacos → 导入 prod → 校验只读账号 → 设置 include/NACOS_* → 先 api 后 admin。现有 CI 不增加 Nacos Secret、服务或新 job。
- [x] 说明 .env 仍保存部署摘要/端口/JVM/JWT/bootstrap；业务配置验证后逐项迁移，不能删整份 .env 或把本机 namespace/demo/mock 配置复制到线上。

## Task 6: 全链路验收、故障实验与交付

**Files:** 本地 verify 工具/操作说明、必要的专项测试与验证报告；更新本设计/计划的真实执行状态。

**Consumes:** 前五任务的本地应用、Nacos、Compose 验证环境。
**Produces:** 可审阅的本地证据和未来合 main 前的兼容报告；不执行真实线上迁移。

- [x] K8s 验证六 Pod、两个 PVC、两服务 Nacos 来源、控制台和非管理员读权限；登录/商品/门店/公开 API 保持。
- [x] 动态实验：API 首页 TTL 600→60，等待版本变化后仅在本地删除 CacheKeys.home(1L) 对应缓存、重新访问并检查新 Redis TTL 为 48–72 秒；不影响其他 key。admin token TTL 8→1，验证新 expiresIn 和 JWT exp 匹配，旧 token 不被追改；两个实验 Pod UID 不变，15秒内生效。
- [x] 非法 JSON/0/越界/未知字段发布后，快照及业务行为保持最后合法版本；修复配置后自动续接。恢复实验前的合法配置。
- [x] 运行中暂停仅本地 xc-nacos，已运行应用继续服务；重连后监听恢复；尝试冷启动实例应按严格启动策略失败。使用受控测试实例，不把故障实验变成生产操作。
- [x] Nacos Pod 重建后配置/账号持久；重复 ensure/deploy 不覆盖手工编辑；全停/恢复后 MySQL/Nacos PVC UID 和业务凭据不变。
- [x] 显式 config-mode=env 回退验证，再恢复 nacos，保持已有 DB/JWT/数据；说明不能用 SDK cache 或 optional 替代模式回退。
- [x] 运行现有部署 unittest + 专项测试、Java21 Maven verify、迁移唯一性、相关 Shell/Python 语法、git diff --check、秘密值扫描和原 CI 等价 prod 冒烟。没有配置的扫描工具不额外安装或宣称通过。
- [x] 做一次完整代码/配置审查，检查默认关闭与远端启动校验、非法动态更新、配置幂等、线上文件未改。只记录实际执行的检查和未完成事项。
- [x] 交付设计/计划/本地与Compose操作说明、版本/摘要、动态生效与故障验证记录、后续线上准备清单；保留原分支和改动，未经明确要求不提交/推送/合并。

## 用户已确认的重点

1. 线上第一次合 main 后自动发布保持旧配置方式；Nacos 能力随镜像到位，但不在无基础设施准备时自动开启。
2. 允许默认关闭、显式 profile 启用；初期只对缓存时长和新 token TTL 做动态刷新，连接类参数仍重启生效。
3. 本地单机 Nacos + 独立 PVC，未来独立 Compose；不是立即把服务器改为 K8s，也不把本地 Nacos 用作线上依赖。
4. 当前仅候选版本和实现路线，经确认后先验证 Boot3.4.1 兼容门槛；若不满足，不越界升级框架。
5. 在原项目 chore/local-k8s 直接实施，不新建 worktree；线上部署、推送和合并不属于本次实施。

计划自检：关闭模式、依赖门槛、启动校验、动态快照、Nacos 数据/权限/幂等、Compose 双模式、故障恢复与未来线上启用均有对应任务。两份文档本轮只新增，不改代码或集群；后续在原分支内执行。

## 执行历史与已批准变更（2026-11-26）

- 已运行：Maven verify、默认关闭自动配置测试、严格JSON/生产配置校验测试；现有部署测试加新增边界测试；原生产API/admin冒烟；同镜像Compose env与prod+nacos启动/业务；K8s Nacos启动、PVC、配置初始化、只读账号跨服务拒绝、Nacos模式业务验收。
- 历史失败（已由批准修订解决）：K8s和Compose的动态监听，均为Nacos2.5.5批量订阅按namespace授权造成403，详见设计第14节。
- 排查期间曾采用的安全状态：应用回退env模式，Nacos与两PVC保留；线上配置、工作流和发布脚本未改；未提交、推送或合并。
- 已确认：Task3的getConfig（每3秒固定延迟后台读取，不使用批量订阅；最终以带鉴权的HTTP读取避开SDK快照兜底）改为每3秒后台实时读取，Task6保持实际15秒TTL/UID验收。用户已明确批准，该修订现已实现。
- 待完成：修订后的实现/测试/镜像、动态与非法更新/断线冷启动/持久化/全停恢复验收、Compose完整双模式验收、最终审查与交付报告。本计划复选框尚未批量标记，避免将部分通过当作整项完成。

2026-11-26 用户明确批准第14节修订：runtime 每3秒后台实时读取，保留服务独立只读权限与原15秒验收标准；继续原仓库原分支实施。此修订替代前文批量监听相关要求。

最终状态：全部任务完成，按批准的3秒后台实时读取方案交付；独立审查5项问题均修复，37项Java测试/63项部署测试、Compose双模式、K8s动态/故障/冷启动/全停恢复和真实服务端CAS全部通过。实际代码未提交、推送或合并，原main、线上CI/CD和原生产Compose均保持不变。


2026-11-27：用户已明确授权将本轮 Nacos 改动提交到本地 chore/local-k8s，未授权推送或合并。本轮重新执行 Java21 Maven verify、63项部署测试、迁移和差异检查，全部通过。既有线上工作流、原 deploy/docker-compose.yml 与发布脚本保持不变；合并 main 后仅按原规则发布应用，Nacos 不会自动部署或自动启用。
