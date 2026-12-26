# Security Policy（安全策略）

## Supported versions

| Version | Supported |
|---|---|
| `0.3.x`（当前开源快照） | ✅ |
| `< 0.3` | ❌ |

## Reporting a vulnerability

**请不要在公开 issue / PR 中提交凭据、真实 OLT 地址、SNMP community、设备序列号或可利用细节。**

请使用 GitHub 仓库的 **Security → Report a vulnerability**（Private vulnerability reporting）私下报告，内容建议包括：

- 受影响的版本 / 部署方式（Docker / 本地）、复现步骤、影响范围；
- 最小化的 PoC（使用 mock 模式/合成数据，不含真实凭据）；
- 你建议的修复方向（可选）。

维护者会在确认后评估修复与披露节奏；本仓库为个人/小团队开源项目，不承诺 SLA。

## 安全设计摘要

- **默认只读、写关闭**：Compose 中 `PANEL_ONU_WRITE_ENABLED=false`；4 项受控 ONU SET 需显式开启并配置独立 RW community。
- **最小网络暴露**：Compose 默认只监听 `127.0.0.1:8000`；无公网暴露设计。
- **认证**：Argon2 密码哈希；登录失败 5 次 / 5 分钟锁定；会话空闲 30 分钟 / 绝对 12 小时；cookie HttpOnly + SameSite=Lax；写请求 CSRF。
- **RBAC**：admin / operator / viewer；写操作仅 operator/admin；管理操作仅 admin。
- **敏感数据**：SNMP 只读/读写 community 分别处理；读写 community 使用 Fernet 加密保存；密钥 `data/secret.key`（600）；community 不回显、不写日志；审计不记明文。
- **写入防护**：白名单动作、预览/确认文本、高危重输当前密码、幂等键、设备单飞、读回校验、未知状态不重试、审计。
- **容器**：非 root（可配 UID），`read_only: true`、`cap_drop: ALL`、`no-new-privileges`、健康检查、`/tmp` tmpfs。
- **数据库**：SQLite 仅保存在 `data/`，应用只读根文件系统；默认不对外提供 DB 端口。
- **无默认管理员密码**：首次部署需通过 CLI 创建管理员；密码最少 10 字符且包含字母与数字。

## 部署者责任（重要）

1. **不要将面板直接暴露到互联网**；LAN 之外访问请使用 VPN 或 HTTPS 反向代理 + 强认证/限源。
2. 面板本身使用 HTTP；若跨不可信网络访问，必须在反向代理终止 TLS，并设置 `PANEL_COOKIE_SECURE=true`、重建容器。
3. SNMP v2c 明文传输 community；必须用 OLT ACL 限制来源 IP，并确保只读/读写 community 分离且足够强。
4. 妥善保护 `.env`、`data/secret.key`、`data/olt_panel.db` 与备份；不要提交到 Git 或发送给他人。
5. 部署前先验证 OLT 型号/固件与 OID；写入前做备份与维护窗口评估；本项目**不会自动 `save`**。
6. 多用户环境请按最小权限分配角色；离岗人员及时禁用/删除账户并轮换密码。
7. 如启用写功能：先小范围测试，优先使用非关键 ONU，确认预览与回读；如怀疑异常立即在页面暂停写或设 `PANEL_ONU_WRITE_ENABLED=false`，并检查 OLT 审计/状态。

## 已知限制与不在范围

- 未做独立第三方安全审计；按“LAN 自托管个人项目”定位提供，**不提供生产级 SLA/安全保证**。
- 无内置 TLS、无 2FA、无多租户隔离、无外部通知加密通道；依赖部署者网络/代理加固。
- SNMP v2c 无加密/认证（可被链路嗅探）；升级到 SNMPv3 尚未验证。
- 写功能仅 4 项已验证 SET；其它写操作（VLAN、模板、自动注册、CLI、save）不在本快照内。
- 前端依赖与基础镜像随供应链更新；请关注 Dependabot/安全公告并固定锁文件、重建镜像。
- 自动化测试 35 项；真机 OID/ACL/设备行为差异仍需部署者验证。

## 安全相关配置速查

| 设置 | 安全默认 | 说明 |
|---|---|---|
| `PANEL_BIND_IP` | `127.0.0.1` | 改为 LAN IP 前配置防火墙 |
| `PANEL_ONU_WRITE_ENABLED` | `false`（Compose） | 显式启用写；可随时改回 |
| `PANEL_COOKIE_SECURE` | `false` | HTTPS 后必须设 `true` |
| `PANEL_SNMP_COMMUNITY` | 占位符 | 仅放 `.env`；只读 |
| 读写 community | 未配置 | 通过 CLI 加密配置；可 `clear-rw-community` |
| OLT ACL | 未自动配置 | 仅允许面板主机源 IP |

> 本仓库不包含任何真实凭据/真实设备标识；若你在 issue 或截图中发现疑似泄露，请立即通过私下渠道报告。
