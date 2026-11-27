# Nacos 配置中心：Compose 兼容接入

状态：已采用用户批准的每3秒后台检查方案，保留严格Data ID读取权限。默认prod/.env、显式prod+nacos及动态刷新已通过本地验收；最终代码审查和完整验证记录见项目报告。

## 部署边界

既有 deploy/docker-compose.yml、GitHub Actions、CI 路径判断、生产发布与回滚脚本均不改。新镜像未开启 nacos profile 时继续使用既有环境配置；第一次合并 main 会按原规则触发发布，但不会自动启动 Nacos。

本目录的 docker-compose.yml 只部署独立的 Nacos，不替代生产应用 Compose。它加入既有外部数据网络；容器内应用连接 xc-nacos:8848，SDK 使用 xc-nacos:9848。主机管理端口仅绑定 loopback。

## 2026-11-27 生产部署状态

已将 `chore/local-k8s` 合并并推送到 main（应用源码 `580b61a`），原 API/后台 CI/CD 均发布成功。随后单独部署云端 Nacos，并显式启用两个服务的 Nacos 模式；后续原 CI/CD 继续发布应用镜像，保留服务器 `.env` 中的 Nacos bootstrap，不负责自动创建 Nacos。

云端 namespace 为 `xiachen-prod`，本地仍为 `xiachen-local`。生产部署验收记录见 `../../docs/superpowers/reports/2026-11-27-production-nacos-deployment.md`。

在已配置 SSH 别名的 Mac 上访问云端控制台：

```sh
ssh -N -L 28848:127.0.0.1:18848 xiachen
```

保持隧道运行，打开 `http://localhost:28848/nacos`，选择 `xiachen-prod`。管理员账号为 `nacos`，独立密码保存在服务器 `/home/ubuntu/xiachen-yishe/deploy/nacos/.env` 的 `NACOS_ADMIN_PASSWORD`，不提交、不公开。此端口与本地 K8s 控制台 18848 区分。

## 线上启用顺序

1. 备份原 .env、镜像摘要和数据库，另行建立独立的 Nacos 实例与数据备份。
2. 在本目录复制 .env.example 为 .env，生成独立的签名 token、server identity 与管理员密码。token 使用至少 32 个随机字节的 Base64；文件权限 600，不提交。
3. 明确 XC_DATA_NETWORK，运行 `docker compose --env-file .env -f docker-compose.yml up -d`。通过 SSH 转发访问控制台；不要直接暴露管理端口到公网。
4. 初次创建管理员：向 `/nacos/v1/auth/users/admin` POST password 表单，凭据通过本地文件/安全输入读取，不写到 shell 历史。保存密码，后续重启不得重新生成。
5. 创建 namespace **ID** `xiachen-prod`，Group `XIACHEN_YISHE`，导入经审核的 5 份生产配置。禁止复制本地 mock、demo 或 dev 上传目录。数据库连接、COS 等仍需重启应用后生效。
6. 建立服务账号及经验证的最小权限；每个账号仅允许读取 xc-shared.yaml、自己的启动YAML和runtime JSON，不能写入或读取另一服务配置；不需要批量监听权限，不要授予命名空间通配读取或管理员角色。权限resource格式为 `xiachen-prod:XIACHEN_YISHE:config/xc-api[.]yaml` 等，action=r。
7. 原生产应用 .env 中增加 `SPRING_PROFILES_INCLUDE=nacos`、`NACOS_SERVER_ADDR=xc-nacos:8848`、`NACOS_NAMESPACE=xiachen-prod`、`NACOS_GROUP=XIACHEN_YISHE`；账号分别使用 `XC_API_NACOS_USERNAME=xc-api` / `XC_API_NACOS_PASSWORD` 和 `XC_ADMIN_NACOS_USERNAME=xc-admin` / `XC_ADMIN_NACOS_PASSWORD`。两服务选择自己的配置键，优先于通用 NACOS_USERNAME/PASSWORD。既有 Compose 仍设置 SPRING_PROFILES_ACTIVE=prod，env_file继承include与服务配置，不改原生产Compose或发布脚本。
8. 先启用 API，验证启动来源、业务与动态刷新；再启用 admin，验证登录和 token 时长。原生产 Compose 使用同一个 .env，这个文件只能由受信任的部署管理员访问；其现有env_file机制会让环境变量同时进入两个容器。Nacos权限按各自账号校验；若未来要求连对方账号的bootstrap密码也不能进入容器，则另行拆分env_file/Secret，属于独立的生产编排调整。
9. 回退时移除 include 与 Nacos bootstrap 输入，恢复旧业务 env 并重建应用容器。不要删除 MySQL/Nacos 数据卷；不能把 SDK 磁盘快照当作配置模式回退。

.env 仍保留镜像引用、部署网络/端口、JVM、JWT 密钥和 Nacos bootstrap。JWT 签名密钥和首次管理员初始化密码不迁入 Nacos；不能删除整份 .env。

## 本机隔离验证

`python3 deploy/nacos/verify-compose.py` 使用 local.py 构建的同一批镜像，创建随机命名 Compose 项目和独立 MySQL/Redis/Nacos 卷，运行原 CI 冒烟及两种 profile 模式。端口为 23316、26386、28848、28091、28092；不占用现有应用端口，不使用生产网络。

默认退出时只清理本次测试项目的数据卷；`--keep` 仅用于定位问题，需按私有 `.state/report.json` 的确切项目名清理，不能执行全局 Docker 清理。凭据与脱敏日志只写到被 Git 忽略的 `.state/`。后台定时检查不依赖批量订阅，动态配置检查已实际通过。


## 启动配置和动态配置

启动YAML使用规范属性（spring.datasource.*、spring.data.redis.*、wechat.*、xc.upload.cos.*）；不要把DB_*/COS_*等部署变量原样复制成远端配置。生产禁止wechat.mock=true、demo数据库或dev上传前缀。JWT密钥和首次管理员密码仍保留原环境输入。

runtime JSON全量校验后原子替换，revision只允许1–64个字母、数字、点、下划线或短横线：

```json
{"revision":"prod-1","homeTtlSeconds":600,"productTtlSeconds":300,"listTtlSeconds":60}
```

```json
{"revision":"prod-1","adminTokenTtlHours":8}
```

API TTL范围1–86400秒，admin token范围1–168小时。修改仅影响后续缓存写入/签发；已有缓存与token不变。运行中Nacos失联保留上次合法值，恢复后继续检查；新实例启动仍要求远端实时可用，不能依赖SDK快照兜底。

生产Nacos控制台默认loopback18848→8848；应用容器直接用内部8848+9848，不需要暴露gRPC到主机。若IDE通过18848运行SDK，需要同时转发19848→9848，因为客户端使用主端口+1000。

## 云端固定域名入口

已于 2026-11-27 启用入口 `https://nacos.xiachen.xyz/nacos/`，通过共享 Caddy 的持久化扩展目录代理服务器 `127.0.0.1:18848`。源模板位于 `caddy/nacos.caddy.example`，真实片段在服务器 `/home/ubuntu/xiachen-public/extra/nacos.caddy`，不纳入 Git。既有 SSH 隧道仍可使用。

浏览器先使用独立入口账号 `nacos-console`，然后使用 Nacos 管理员账号 `nacos` 登录，选择 `xiachen-prod`。入口密码保存在服务器 `/home/ubuntu/xiachen-yishe/deploy/nacos/.console-access.env` 的 `NACOS_CONSOLE_PASSWORD`；Nacos 密码仍是 `.env` 的 `NACOS_ADMIN_PASSWORD`，两者不同。文件权限 600，不输出到聊天或提交。

DNSPod 在已有 `xiachen.xyz` 域名内添加主机 `nacos` 的 A 记录，指向生产服务器；不添加新的顶级域名。确认解析生效和 HTTPS 证书签发后才宣布入口可用。仅网关开放 HTTPS，Nacos 8848/9848 不开放到主机公网，应用内部地址和 CI/CD 不变。

只更新片段时先验证，再执行网关 reload。撤销入口时移除该片段再 reload，不删除 Nacos 数据卷。共享网关首次支持扩展目录需重建网关以增加挂载；之后的常规发布应沿用该挂载，退回未支持扩展目录的旧版本会丢失入口，需人工恢复扩展 import 和挂载。

### 重复认证弹窗修复（Nacos 2.5.5）

Nacos 部分页面会将 token JSON 写入 Authorization，覆盖浏览器 Basic 认证，导致重复弹窗。自动化浏览器自动回答认证挑战会掩盖此问题；验收必须统计底层 HTTP 401，并覆盖历史版本、监听查询、服务管理和命名空间页面。

`caddy/prepare-console.py` 仅接受当前 2.5.5 控制台包的固定 SHA256，仅删除那一处 Authorization 赋值，保留 Nacos AccessToken。生成文件存放在服务器 `/home/ubuntu/xiachen-public/extra/assets/nacos-main.js`，root 所有、权限 600，目录 700；网关在同样的 Basic Auth 保护内提供该资源，并设置 no-store。Nacos 容器与应用不修改、不重启。

服务器准备命令：`sudo python3 prepare-console.py /home/ubuntu/xiachen-public/extra/assets/nacos-main.js`（脚本来自本仓库）。升级 Nacos 前必须审核新的包摘要及请求头行为并重新生成资源，不能跳过版本校验。入口密码与 Nacos 密码都不变。上线后浏览器使用 Command+Shift+R 强制刷新以加载修复后的脚本。
