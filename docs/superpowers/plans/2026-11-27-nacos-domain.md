# Nacos 域名入口实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 增加 HTTPS 双层认证的 nacos.xiachen.xyz 固定入口。

**Architecture:** 复用共享 Caddy，通过持久化扩展目录保护域名入口不被后续网关发布覆盖。应用继续通过内部地址连接 Nacos。

**Tech Stack:** Caddy 2、Docker Compose、DNSPod、SSH。

**Spec:** ../specs/2026-11-27-nacos-domain-design.md

## Global Constraints

- 用户先确认设计和跨项目范围后实施，不建 worktree。
- 夏晨应用 Compose、API/后台 CI/CD、生产配置与内部连接保持原样。
- resume-do 仅允许网关导入、扩展目录挂载及必要运维说明；保留其他改动，不自动推送该项目。
- 入口凭据独立生成、哈希存储，密码和实际哈希不进入 Git、日志或聊天。

## Review Focus

- DNS 缺失或错误时不得声称入口可用。
- 后续共享网关发布不得丢失站点配置。
- 双重鉴权不得导致 Nacos 登录或配置 API 无法使用。
- 未鉴权不得读取控制台资源和配置。
- 网关变更失败必须恢复现有站点，不能操作应用或数据卷。

## Task 1: 模板、扩展目录和运维说明

Files: 夏晨 deploy/nacos/caddy/nacos.caddy.example、deploy/nacos/README.md；resume-do deploy/public/Caddyfile、deploy/public/compose.yaml。

- [x] 检查两仓库分支、未提交改动、AGENTS.md 和网关发布脚本；选用原仓库内的功能分支，不建 worktree，不在 main 直接实现。
- [x] 增加最小 import 与只读持久化挂载，编写私有片段模板和凭据读取说明。
- [x] 使用当前实际 Caddy 镜像验证空扩展目录和渲染后的站点配置；验证规则包含全站入口鉴权、loopback upstream、无明文密码。
- [x] 检查 Git diff 无凭据，仅包含批准范围。

## Task 2: DNS、发布及验收

- [x] 用户在 DNSPod 新增 nacos A -> 175.178.194.116；从服务器及权威 DNS 检查生效。
- [x] 取得共享网关部署锁，备份当前挂载配置并记录现有公共站点状态、应用容器 ID/启动时间。
- [x] 服务器生成独立密码及哈希，创建 700/600 持久化目录和私有配置，验证通过后切换网关挂载并启用。
- [x] 验证 HTTPS、HTTP 跳转、匿名/错误入口密码 401、正确入口密码后 Nacos 登录与生产配置读取；不得输出令牌或配置正文。
- [x] 检查其他公共站点及 API/后台；确认 Nacos loopback 和应用容器未变，故障则恢复旧网关。
- [x] 在夏晨项目写脱敏验收记录，说明访问地址、两组账号用途及密码文件位置。
- [x] 按用户明确授权的仓库和分支范围提交/推送；未授权部分只保留本地修改并汇报，不自动合并其他项目。

验收结果：详见 ../reports/2026-11-27-nacos-domain-deployment.md。源码仅保存在两个原仓库的 chore/nacos-domain 本地分支，不自动推送或合并 resume-do；下一次远程共享网关发布前须先纳入扩展机制，否则旧发布流程仍可能丢失扩展入口。
