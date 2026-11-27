# 云端 Nacos 固定域名验收（2026-11-27）

结果：PASS。入口 https://nacos.xiachen.xyz/nacos/ 已上线，证书可信，无需 SSH 隧道。用户在 DNSPod 添加 A 记录后，服务器解析和权威 daikon.dnspod.net 查询均指向生产 IPv4；权威 AAAA 查询无记录。

## 访问与凭据

第一层浏览器 Basic Auth：账号 nacos-console，独立随机密码由服务器生成，保存在 `/home/ubuntu/xiachen-yishe/deploy/nacos/.console-access.env` 的 NACOS_CONSOLE_PASSWORD。第二层 Nacos 登录账号 nacos，原密码仍在同目录 `.env` 的 NACOS_ADMIN_PASSWORD；进入 xiachen-prod。两个密码不同，文件 600，不纳入 Git/聊天。

## 实际发布

原共享网关镜像保持不变，只重建网关以增加持久化扩展目录只读挂载。新发布目录 `/home/ubuntu/xiachen-public/releases/nacos-domain-20261127`；原站点文件目录继续使用原有内容。xc-api/admin 站点块原样迁移到扩展目录 xiachen-apps.caddy，Nacos 使用独立 nacos.caddy。私有扩展目录/文件 root 所有、权限 700/600；不包含密钥的公开 release 目录、Caddyfile、Compose 分别 755/644，CI SSH 用户可读取并回滚。

## 验收证据

- Caddy 验证空扩展目录、完整扩展目录均成功；真实 CI SSH 用户经 Docker 校验 root 私有片段成功。
- 正式域名 TLS 证书可信；外部直连匿名 HTTPS 返回 401，HTTP 返回 308。
- 根路径、控制台和配置 API 在匿名/错误入口密码下均为 401；正确入口密码后，未登录 Nacos 的配置读取仍为 403。
- Nacos 管理员登录、五份生产配置读取正常；后台 token TTL 仍为 8 小时。
- 原始 Nacos 2.5.5 控制台的真实 Chrome 登录及点击 xiachen-prod、查看 xc-admin-runtime.json 通过。浏览器 API 401 次数为 0。未修改/替换 Nacos JS bundle。
- xiachen.xyz、api.xiachen.xyz、cost.xiachen.xyz、resume.xiachen.xyz、xc-api.xiachen.xyz、admin.xiachen.xyz 六个站点发布前后均通过 HTTPS 检查。
- API、后台、Nacos 的容器 ID、启动时间、镜像均保持原样；Nacos healthy，8848 仍仅 loopback。
- 发布前注入候选配置校验失败，确认自动清理扩展文件与候选发布目录，current 和原网关/应用未变，原六个站点仍正常。
- 两仓库部署相关既有 Python 测试：夏晨 63，通过；resume-do 35，通过。

## 审查与实施判断

审查要求增加发布事务回滚、锁内配置漂移校验、实际 CI 用户权限检查，均已落实。权限检查发现 umask 077 会把新 release 目录变为 700，已明确 chmod 755，再以实际 SSH 用户验证通过。私有目录仍为 700。

审查从源码预测 Nacos 控制台 Authorization 与 Basic Auth 冲突；实际原版浏览器测试在隔离入口和正式域名均成功。因此不采用第三方 bundle 修补，保留上游控制台，避免额外升级维护成本。若其他浏览器出现问题，应复现后再处理。

## 源码集成边界

首次上线时，两个原仓库的 chore/nacos-domain 仅保存在本地。用户随后明确授权将两个分支合并 main 并推送，现已完成，且共享网关 CI/CD 已实际重新发布并验证扩展入口保留。完整跟进见 2026-11-27-nacos-domain-main-release.md；此前待集成的限制已解除。全程未建 worktree，夏晨 API/后台原有 CI/CD 无改动。

## 回滚

备份位于服务器 `/home/ubuntu/xiachen-public/operations/nacos-domain-20261127`，包含原 Caddyfile/Compose、容器状态。只撤销 Nacos 域名时移除私有 nacos.caddy 并校验/reload，保留 xiachen-apps.caddy。若回滚整个网关挂载版本，恢复旧 Compose 与 current，并验证原六站点；原 SSH 隧道可继续访问 Nacos，不删除任何数据卷。

后续纠正：用户发现重复原生认证弹窗后，底层网络验证发现此前自动化浏览器自动回答 401 challenge，最终成功响应不能证明没有重复认证。已通过固定版本控制台资源兼容修复，保持双层登录；见 2026-11-27-nacos-console-auth-popup.md。
