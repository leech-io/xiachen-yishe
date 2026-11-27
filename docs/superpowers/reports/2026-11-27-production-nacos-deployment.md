# 生产 Nacos 部署验收（2026-11-27）

应用源码：`580b61abef905f24f6b7a0a588482d7e6ec8f8df`。原项目合并、推送至 main，未创建 worktree；原生产 Compose、GitHub Actions 和发布脚本保持不变。

## CI/CD

- [xc-api：success](https://github.com/leech-io/xiachen-yishe/actions/runs/45932648275)
- [xc-admin：success](https://github.com/leech-io/xiachen-yishe/actions/runs/45932648305)
- scripts 检查成功。服务容器源码标签与上述应用提交一致。

## 云端配置中心

独立 Compose 项目 `xiachen-nacos`，Nacos 2.5.5、standalone、鉴权启用，持久化卷 `xiachen-nacos_nacos-data`。控制台仅绑定服务器 `127.0.0.1:18848`；应用通过既有数据网络访问 `xc-nacos:8848/9848`。

云端使用独立生成的管理员/服务账号与签名凭据；namespace `xiachen-prod`、Group `XIACHEN_YISHE`。导入 xc-shared.yaml、xc-api.yaml、xc-admin.yaml 以及两个 runtime JSON，均来自实际生产配置。未导入本地 mock、demo 或开发 COS 前缀。

两个服务账号分别只读 shared、自己的启动配置和自己的 runtime 配置。跨服务读取、写入、匿名访问均拒绝。既有共享 env_file 仍会向两个容器传递 bootstrap 环境变量，不声称具备容器间凭据隔离。

## 切换与验收

生产 `.env` 保留原业务字段、镜像引用、JWT 密钥及首次管理员配置；增加 `SPRING_PROFILES_INCLUDE=nacos` 和独立的 Nacos bootstrap。按 API、后台顺序重建，二者健康检查正常、配置来源均为 nacos。

- 公网 API 首页、门店读取成功；后台未鉴权请求为 401。
- 后台实际登录、鉴权读取成功；token 签发有效期与 8 小时配置一致，签名密钥保持原值。
- 两服务仅修改 runtime revision，验证无需重启即可刷新；验证后恢复 `prod-bootstrap-20261127`，容器 ID 和启动时间不变。
- API 缓存 TTL 保持 600/300/60 秒，后台 token 保持 8 小时，未用生产 TTL 做实验。
- COS 配置规范化为 `prod/`，存储实现去除尾斜杠后仍使用原 `prod` 对象前缀；未执行云端上传。
- Nacos healthy、数据卷挂载正确、控制台仅 loopback；最终恢复后的 runtime 与健康状态再次验证通过。

## 备份与恢复边界

服务器 `/home/ubuntu/xiachen-yishe/deploy/nacos/backups` 保留数据库 gzip 备份、初始五份 Nacos 配置、切换前环境文件，目录 700、配置文件 600。数据库备份已通过 gzip 完整性检查。临时完整容器环境快照和重复配置文件已删除。

配置模式回退需保留当时正确的镜像引用，移除 include/bootstrap 并以原业务环境重建应用；不要在后续发布后直接覆盖历史整份 `.env`，以免连带回退镜像。不要删除业务或 Nacos 数据卷。

云端 Nacos 为单实例配置中心，未启用服务注册；本地 K8s 继续独立运行，不参与云端发布。控制台 SSH 隧道与密码位置见 deploy/nacos/README.md。凭据和生产配置正文不纳入此报告。
