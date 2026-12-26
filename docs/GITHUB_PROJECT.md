# GitHub Project 看板简介（可粘贴）

> 用于 GXIANXIAN Project 看板 README 或仓库 About 描述。

## 项目名称

**光链 OLT Panel · MA5608T 光链路监控与受控 ONU 管理面板**

## 项目简介（短版，适合 About）

面向华为 MA5608T 的开源 OLT 监控与受控 ONU 管理面板：FastAPI + Vue 3 + SQLite。只读监控 SNMP v2c，提供趋势、告警、报表/备份、RBAC/审计与 4 项受控 ONU 写操作；优先 LAN/自托管，写功能默认关闭。阶段 3 快照（2026-12-25）。

**Topics（GitHub About 建议）**：`olt` `ma5608t` `huawei` `snmp` `gpon` `fastapi` `vue3` `sqlite` `network-monitoring` `self-hosted`

## 项目简介（长版）

光链 OLT Panel 是一个自托管的光链路监控面板，针对华为 MA5608T 做 SNMP v2c 只读采集，展示机框/单板/PON 口/ONU 在线状态与光功率，提供 15 秒轮询、历史趋势、8 类告警规则、Excel 报表、SQLite 自动备份、RBAC 与审计。在此之上仅开放 4 项经过真机验证的受控 ONU SNMP SET（修改描述、复位、去激活/激活、重新注册），带预览、确认、高危重验密码、单飞、幂等、读回与审计，Compose 默认关闭写功能。项目基于 2026-12-25 阶段 3 内部部署快照整理开源：移除内部记录、真实设备标识/内网地址与全部凭据；演示数据与截图来自 mock 模式。

## 安装 / 操作入口

- 安装：见仓库 [README 快速开始](https://github.com/GXIANXIAN/olt-panel#快速开始docker-compose) 与 [docs/INSTALL.md](https://github.com/GXIANXIAN/olt-panel/blob/main/docs/INSTALL.md)。
- 最小步骤：`cp .env.example .env` → 填 OLT 地址/只读 community（默认仅监听 127.0.0.1，写功能关闭）→ `docker compose build && docker compose up -d` → CLI 创建 admin → 浏览器打开 `http://127.0.0.1:8000`。

## 当前状态 / 范围

- ✅ 开源阶段 3 代码：只读监控 + 趋势 + 告警 + 报表/备份 + RBAC/审计 + 受控 ONU 管理（4 项 SET）。
- ⏸ 阶段 4+ 功能（VLAN/DBA/模板写、自动注册、TR-069/ACS、CLI）**不在本仓库**；后续是否开源另行决定。
- 仅验证 MA5608T / MA5600V800R018C00；单 OLT；SNMP v2c；无内置 TLS。
- 许可：MIT。安全报告：仓库 Security 私下报告，勿公开贴凭据/设备信息。

## Roadmap（可放入 Project 看板）

| 状态 | 事项 |
|---|---|
| Done | 阶段 1 只读面板 / 阶段 2 趋势告警报表 / 阶段 3 受控 ONU 管理 |
| Done | 开源整理：脱敏、README/INSTALL/架构/安全/贡献、mock 截图、35 tests |
| Planned | 文档与安装体验改进、依赖更新、可选 HTTPS 示例、社区反馈修复 |
| Out of scope (this release) | VLAN/DBA/模板写入、自动注册、TR-069/ACS、CLI 兜底、自动 save |
