# Nacos 本地接入验收记录

日期：2026-11-26；原项目 chore/local-k8s；已完成独立代码审查、修复和最终验证。未提交、推送或合并，未连接生产实施部署。

## 方案与兼容范围

保留Spring Boot3.4.1/Java21；独立 spring-alibaba-nacos-config2023.0.3.2，解析出的SDK2.4.2。服务端nacos/nacos-server:v2.5.5，官方清单有ARM64/AMD64；本机实际执行linux/arm64，不声称执行了AMD64运行测试。

原prod/.env默认关闭Nacos；显式nacos profile才导入启动YAML。runtime按用户修订方案每3秒后台固定延迟getConfig，单线程不重叠，不使用批量监听，不扩大只读权限。JWT签名密钥/首次管理员密码仍在原部署输入；连接配置变更需要重启。

## 实际执行结果

| 检查 | 结果 |
| --- | --- |
| Java21 Maven verify | PASS；37项测试，0失败/错误 |
| 部署Python unittest | PASS；63项 |
| 原 CI prod smoke-test.sh API/admin | PASS；隔离MySQL/Redis，原脚本不改 |
| 相同镜像 Compose env模式 | PASS；健康/3门店/鉴权/登录，Nacos服务未启动 |
| 相同镜像 Compose prod + include=nacos | PASS；规范远端配置、健康/业务、动态新tokenTTL |
| 原生产Compose原文渲染 | PASS；prod仍由原environment设置，include和服务独立bootstrap来自共享env_file |
| K8s部署与业务 | PASS；6工作负载、两PVC、API/SPA/401/后台登录/读取 |
| K8s API TTL600→60 | PASS；后台版本生效0.43秒，新首页缓存TTL实测65秒，符合48–72秒jitter |
| K8s admin token8→1小时 | PASS；1.29秒生效，expiresIn与JWT exp差一致，原token仍可验证 |
| 非法JSON与越界值 | PASS；实际观察到拒绝消息，快照保持上次合法值；未知字段/小数/缺字段/重复字段等另有单元测试 |
| 动态变更Pod UID | PASS；API/admin均不重启 |
| 配置初始化/重复部署 | PASS；保留控制台改动，数据库配置和环境约束校验 |
| Nacos账号权限 | PASS；独立账号仅共享+自己的3份配置；不能读peer/写配置，角色与资源集合严格审核 |
| Nacos Pod重建 | PASS；5配置摘要/账号/两PVC UID保留 |
| Nacos停止期间运行态 | PASS；API/admin健康UP，业务读取/后台签发继续 |
| 带真实SDK磁盘快照的冷实例 | PASS；Nacos不可达时拒绝启动，未使用快照假装成功 |
| Nacos恢复 | PASS；后台检查继续，配置再次生效 |
| 显式env回退→全停6工作负载→Nacos恢复 | PASS；业务验证通过，两PVC UID/5配置MD5/业务和Nacos凭据文件未变 |
| 生产文件校验 | PASS；34份既有工作流/ci-plan/原Compose/发布脚本/SQL校验值不变 |
| 可纳入Git文件的实际凭据扫描 | PASS；0匹配；不把忽略的私有env/配置快照作为发布内容 |
| git diff --check | PASS |

## 镜像与持久卷

应用镜像标签：`cd1a8ea022e9-20261126125012-1c89`。业务镜像：

- `local/xc-api:cd1a8ea022e9-20261126125012-1c89`
- `local/xc-admin:cd1a8ea022e9-20261126125012-1c89`
- `local/xc-web:cd1a8ea022e9-20261126125012-1c89`

MySQL PVC UID `3c9838d8-bf0d-4926-837e-bd1afddacde5`；Nacos PVC UID `fdfd8e58-eb55-49d0-a309-0f42e0589974`。持久卷是本地保留手段，不替代备份。

## 限制与交付边界

没有改动线上，也没有验证服务器资源容量或执行生产Nacos切换。默认合main后的镜像发布仍用原配置方式，未来启用Nacos必须按deploy/nacos/README.md另行部署生产实例和配置。

原生产Compose共享env_file意味着两容器都收到该文件的环境变量；服务各自选择XC_API_NACOS_* / XC_ADMIN_NACOS_*并由Nacos按账号权限限制读取。如果未来需要容器间连bootstrap凭据也完全隔离，需要另行拆分env_file或Secret，不能仅靠配置中心解决。

私有原始证据在本地被Git忽略的.state/，本报告只记录非敏感结果。最后的审查结果及修复验证在末尾追加。


## 最终审查与补充验证

独立审查提出5项Important、无Critical/Minor或放弃判断事项；全部在一次修复流程中补回归测试、先观察失败再修复，未跳过发现项或扩大Nacos权限：

1. 完整比较导入YAML与实时YAML Map，包含被删除的可选属性，继续检查最终属性覆盖。removedOptionalRemoteKeyCannotSurviveInImportedSnapshot RED→GREEN。
2. 首次runtime复用实时验证文档，不通过可返回旧快照的SDK二次读取；后台也使用实时鉴权HTTP，不缓存配置响应，仅缓存有效期内的访问令牌。initialSnapshotUsesVerifiedLiveDocumentWithoutSecondSdkRead / verifiedLiveRuntimeIsHandedToLoader RED→GREEN；runtimeReaderUsesLiveSourceAndNeverFallsBackToItsPriorResponse为新增的实时读取/断线验证，执行通过。
3. 本地Nacos凭据与已存Secret不一致时，在apply之前拒绝，不覆盖有效Secret。complete_but_different_file_cannot_replace_existing_secret RED→GREEN；实际使用错误副本验证Secret不变。
4. env回退不依赖Nacos凭据或镜像，也不应用Nacos资源。env_rollback_does_not_require_nacos_file_or_touch_nacos_objects / env_rollback_does_not_require_nacos_image RED→GREEN；实际移走专用凭据文件后回退/业务检查通过，再恢复文件和Nacos模式。
5. CAS发布前验证COS必需字段、非空凭据和微信app字段，防止下一次启动失败。admin_prefix_alone_and_empty_api_app_cannot_be_published / blank_cos_credentials_cannot_replace_working_startup_config RED→GREEN。

最终真实CAS冲突测试还发现casMd5必须放在HTTP头（表单中的字段会被忽略），现已修正。expected_md5_is_sent_as_http_header_not_ignored_form_field RED→GREEN；在实际服务端创建临时配置、验证仅创建不能覆盖、正常CAS更新成功、旧摘要写入被拒绝，并删除测试配置。业务5份Data ID未留下测试值。

全部修复后重新构建镜像，并再次执行Compose env/prod+nacos、K8s全停恢复、动态/非法值/断线/真实SDK快照冷启动实验：均PASS。最终实际指标：API刷新0.43秒，配置60秒的首页缓存TTL65秒；admin刷新1.29秒。

实现取舍：runtime使用独立HTTP客户端实时读取，避开SDK快照兜底；代价是每服务一个客户端、约每3秒一笔读取请求。启动ConfigData仍使用原SDK。保持原外部schema、时间范围、只读隔离和线上默认关闭。

审查没有遗留Minor项，没有未处理Important项；修复后用覆盖测试和整套验收验证，未再派第二次审查。代码按用户要求留在原项目chore/local-k8s，未自动提交、推送或合并。


2026-11-27：用户已明确授权将本轮 Nacos 改动提交到本地 chore/local-k8s，未授权推送或合并。本轮重新执行 Java21 Maven verify、63项部署测试、迁移和差异检查，全部通过。既有线上工作流、原 deploy/docker-compose.yml 与发布脚本保持不变；合并 main 后仅按原规则发布应用，Nacos 不会自动部署或自动启用。
