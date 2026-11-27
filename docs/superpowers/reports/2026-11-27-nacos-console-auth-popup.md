# Nacos 控制台重复入口认证弹窗修复（2026-11-27）

## 根因与此前验收不足

用户在 Chrome 的历史版本页面反复收到浏览器入口认证弹窗。实际 Nacos 2.5.5 控制台全局 AJAX 逻辑会把 localStorage 中的 Nacos token JSON 写入 Authorization，覆盖浏览器 Basic 凭据。Caddy 因此发起新的 401 challenge。

此前自动化浏览器的 httpCredentials 会自动回答挑战；只统计 Playwright 最终 response 和登录/配置列表成功，无法发现中间认证重试。此前“未复现所以不修补”的判断不充分，本次改用 Chrome DevTools Network.responseReceivedExtraInfo 统计底层 401，另统计非 Basic 出站 Authorization，不记录任何请求头值或 token。

修复前实测：登录/配置列表最终成功，但历史版本、服务管理、命名空间分别额外产生一次底层 401，合计 3 次；非 Basic Authorization 为 3 次。用户的重复弹窗由此复现。

## 最小修复

保留 HTTPS、全站 Basic Auth 和独立 Nacos 登录。仅为固定 SHA256 的原始 2.5.5 main.js 生成一份兼容资源：删除唯一的 Authorization 赋值，保留 AccessToken 及其他代码。`prepare-console.py` 校验完整源包 SHA256 和赋值出现次数，未知版本直接拒绝生成。不会重写 Nacos 镜像或修改服务端配置。

兼容资源位于持久化 extra/assets/nacos-main.js，root 所有、权限 600、目录 700。仅 /nacos/js/main.js 使用该文件，仍经过同一 Basic Auth，并设置 Cache-Control: no-store；其他请求继续原有代理。Nacos 和入口密码均不变。通过 Caddy 热加载生效，网关、API、后台、Nacos 容器不重启；六个已有站点仍正常。

## 验证与升级

新增三项回归先失败后通过：执行实际 JS 测试片段，验证 AJAX 不覆写浏览器 Authorization、Nacos AccessToken 保留；缺失/重复赋值拒绝；未知源包拒绝。全套部署测试 66 项通过，独立审查未发现 Critical/Important。

隔离候选入口经真实浏览器检查历史版本、监听查询、服务管理和命名空间：额外底层 401 和非 Basic Authorization 均为 0。正式域名上线后再次执行相同浏览器检查，四个页面的额外底层 401 和非 Basic Authorization 均为 0，检查成功。

已缓存旧脚本的用户先取消当前弹窗，再 Command+Shift+R 强制刷新；入口认证若出现一次，使用原 nacos-console 凭据。正常会话不应因页面切换再次弹窗。

升级 Nacos 需要复核 bundle SHA256、赋值行为并重新生成文件，不能跳过版本检查。常规共享网关发布继续保留持久化 extra 目录及资源。回退时恢复服务器私有操作目录中的原 nacos.caddy 并 reload；保留原配置备份和 Nacos 数据卷。
