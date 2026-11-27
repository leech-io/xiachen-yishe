# Nacos 域名分支 main 集成与发布验收（2026-11-27）

用户明确授权：两个原仓库 chore/nacos-domain 合并各自 main 并推送，跟进 CI/CD，保留 Nacos 入口及现有服务。全程使用原仓库，未建立 worktree。

## 合并与 CI/CD

- 夏晨应用入口代码提交 dd3f7cf610330e1fcc870c3ff7e09295b4d6ecb6，main 已推送。[scripts CI 成功](https://github.com/leech-io/xiachen-yishe/actions/runs/45936784067)。此次无 API/后台业务变更，未触发它们重新发布。
- resume-do 提交 49c025f12811d191ea5a6fe9adb9fdd827371d26，main 已推送。[共享 HTTPS 网关发布成功](https://github.com/leech-io/resume-do/actions/runs/45936808975)。服务器 current 已指向该 SHA 对应的网关发布目录。
- [Resume Do CI/CD 成功](https://github.com/leech-io/resume-do/actions/runs/45936808946)：变更判断、部署安全、API、网页、PDF worker、迁移/PDF 集成、最终汇总全部成功；Build release images and deploy 按范围判断 skipped。

## 合并前补充的发布保护

真实空目录网关验证发现，原后台页面只存在于上一版共享网关的站点目录，新发布会丢失它。服务器增加 /home/ubuntu/xiachen-public/xiachen-admin 稳定别名，指向原后台静态根目录，保留既有 Web CI 的上传路径。共享 Compose 单独只读挂载至 /srv/xiachen-admin；发布脚本提前建立只读父目录内的挂载点。隔离测试从原始 404/挂载点错误变为返回与原页面相同的 SHA256，正式 CI 重新发布后页面及两个资源文件均正常。

独立网关路径在应用 requires_deployment 中设为 false；affected 服务检查选择与历史指纹保持不变，避免破坏既有部署基线。新测试以真实 Git 历史验证纯网关推送及累积未发布业务变更都不会触发应用部署，混合业务代码变更仍会发布。新增两项测试先失败后通过，部署测试最终为夏晨 63、resume-do 37，均成功；合并前独立审查未发现 Critical/Important 问题。

## 网关 CI 实际发布后的验收

- nacos.xiachen.xyz TLS 与双层登录正常。真实原版 Chrome 登录后可切换 xiachen-prod 并查看配置列表，无 Nacos API 401。
- 两份私有扩展 nacos.caddy、xiachen-apps.caddy 的 SHA256 与发布前完全一致，均未被覆盖；扩展目录与后台静态目录只读挂载存在。
- 管理员读取五份生产配置成功，后台 token 仍为 8 小时；匿名/错误入口密码为 401，通过入口但未登录 Nacos 的配置读取仍为 403。
- xiachen.xyz、api.xiachen.xyz、cost.xiachen.xyz、resume.xiachen.xyz、xc-api.xiachen.xyz、admin.xiachen.xyz 六站点 HTTPS 检查成功。
- 夏晨 API、后台、Nacos、简历 API/worker/web、成本 API 共 7 个容器 ID、启动时间、镜像均未变化。只更新了共享网关。
- 夏晨 API/后台健康为 UP、配置来源仍为 nacos；Nacos healthy，8848 仍仅 loopback。API actuator 对外为 404；后台原有 SPA 路径返回的是与首页完全相同的静态 HTML，没有暴露 actuator JSON。

验收脱敏记录另存在服务器 /home/ubuntu/xiachen-public/operations/nacos-domain-merge-20261127/report.json，包含源 SHA 和检查结果，不包含凭据。

## 后续发布边界

常规共享网关发布已从 main 导入并只读挂载持久化 extra 配置，实际本次 CI 已验证入口保留。保留稳定后台别名及其目标，不能在清理历史网关目录时删除仍被该别名使用的后台静态数据。回滚到尚未支持扩展挂载的更早版本需要保留/恢复新挂载；正常代码发布不覆盖私有 Nacos 配置。密码与凭据没有提交、输出或修改。

后续纠正：用户发现重复原生认证弹窗后，底层网络验证发现此前自动化浏览器自动回答 401 challenge，最终成功响应不能证明没有重复认证。已通过固定版本控制台资源兼容修复，保持双层登录；见 2026-11-27-nacos-console-auth-popup.md。
