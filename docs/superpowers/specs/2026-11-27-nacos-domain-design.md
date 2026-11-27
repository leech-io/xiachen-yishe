# 云端 Nacos 固定域名入口设计

状态：用户已于 2026-11-27 确认跨项目范围与云端发布，现已实施并通过 HTTPS/认证验收。

## 目标与已确认选择

使用 https://nacos.xiachen.xyz/nacos/ 访问云端 Nacos，无需 SSH 隧道。用户已选择 HTTPS + 独立入口密码 + Nacos 登录；不采用固定 IP 白名单，便于跨网络访问。Nacos 本身账号密码保持原值，两个应用的内部连接不变。

## 现状与方案比较

2026-11-27 检查：共享网关是 Caddy 2.11.7，host 网络，Nacos 仅监听服务器 127.0.0.1:18848。域名权威 DNS 在 DNSPod，服务器当前解析不到 nacos.xiachen.xyz；本机代理返回的 198.18.* 为虚拟地址，不能用于 DNS 配置。

方案一是直接修改当前服务器发布目录，改动少，但下一次共享网关发布可能覆盖它。方案二是由共享网关支持持久化扩展目录，夏晨项目维护 Nacos 专用模板，推荐采用。独立启动另一网关会争用现有 80/443，故不采用。

## 实施设计与范围

共享网关由 /Users/silent/Developer/personal/resume-do 的 deploy/public/Caddyfile 和 compose.yaml 发布，并非夏晨应用 Compose。需要对该项目作两处最小配置维护：Caddyfile 导入 /etc/caddy/extra/*.caddy，Compose 将服务器 /home/ubuntu/xiachen-public/extra 挂载至 /etc/caddy/extra，只读。后续网关发布和回滚继续保留入口。

夏晨项目新增 deploy/nacos/caddy/nacos.caddy.example 和域名运维说明。私有实际片段在服务器持久化扩展目录内生成，包含独立用户名 nacos-console 和 bcrypt 密码哈希，不提交真实哈希或密码。随机入口密码放在服务器 deploy/nacos 下的私有文件（目录 700、文件 600），与 Nacos 管理员密码分开。入口所有代理请求先经过 Basic Auth，再转发 127.0.0.1:18848；不开放主机 8848/9848，不暴露应用 actuator。需验证 Basic Authorization 与 Nacos accessToken 登录流程兼容，必要时代理移除入口 Authorization 头。根路径跳转 /nacos/ 同样在入口鉴权之后。

DNSPod 增加 A 记录：主机 nacos，值 175.178.194.116，默认线路；不添加不可达 AAAA。当前未发现可用 DNS 管理连接，用户可在 DNSPod 控制台完成，不提供 DNS 密钥到聊天。DNS 生效后由既有 Caddy 自动签发和续期 HTTPS，复用 80/443。

应用源码、Docker Compose、GitHub API/后台发布流程、Nacos 数据和服务账号只读权限保持原样。操作复用共享网关 deploy.lock，备份活跃 Caddyfile 和 Compose；先验证配置，再切换挂载并重建网关（首次新增挂载存在短暂入口切换窗口），此后片段更新使用 reload。部署前后检查所有现有公共站点，失败时恢复旧文件并重建原网关，Nacos 与应用容器不重启。

## 验收与回滚

DNS 指向正确服务器；TLS 证书可信、HTTP 跳转 HTTPS；无或错误入口密码返回 401，正确入口密码可进入 Nacos 登录；管理员可在 xiachen-prod 查看五份配置，跨服务读取和写入隔离保持；原有站点、API、后台健康且镜像和容器启动时间未改变。确认宿主机 Nacos 端口仍仅 loopback。

回滚删除新增私有站点片段并 reload；如挂载调整失败恢复原网关 Compose/Caddyfile。保留 Nacos 数据卷和原 SSH 隧道路径。不得自动提交、合并或推送 resume-do 的其他未提交内容；跨项目配置修改以及本次发布需在确认方案时明确授权。

## 参考

- https://caddyserver.com/docs/caddyfile/directives/basic_auth
- https://caddyserver.com/docs/automatic-https

## 实施记录

实际 Caddy 镜像以 root 运行且移除 DAC override，私有目录和片段需 root 所有、权限 700/600；公开的 release 目录与无凭据 Caddyfile/Compose 采用 755/644，供 CI SSH 用户校验和回滚。发布脚本不得 chmod 已有私有扩展目录。

当前线上追加的 xc-api/admin 站点块原样迁移到持久化 xiachen-apps.caddy；Nacos 独立 nacos.caddy。发布前后六个站点均检查正常。Nacos 原始控制台 JS 保持原样：真实 Chrome 浏览器已验证双层认证后登录并查看生产配置，未采用第三方 bundle 修改。
