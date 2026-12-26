# 光链 · MA5608T 光链路监控面板

面向 **华为 MA5608T** 的轻量级 OLT 监控与**受控 ONU 管理**面板：**FastAPI + Vue 3 + SQLite + SNMP v2c**，单容器自托管，适合家庭/小型企业自建光纤网络的日常运维。

> **Open-source scope:** this repository is the **phase-3 snapshot** (2026-12-25) of the panel — read-only monitoring, trends, alerting, reports/backups, RBAC/audit, and a narrowly scoped controlled ONU management module. Later experimental VLAN/template write executors are **not** included. See [Scope & limitations](#scope--limitations).

![总览（mock 演示数据）](docs/screenshots/02-overview.png)

<p align="center">
  <img alt="license" src="https://img.shields.io/badge/license-MIT-green.svg">
  <img alt="python" src="https://img.shields.io/badge/python-3.12-blue.svg">
  <img alt="vue" src="https://img.shields.io/badge/vue-3.5-42b883.svg">
  <img alt="tests" src="https://img.shields.io/badge/backend%20tests-35%20passed-brightgreen.svg">
</p>

## 项目简介

**光链 LINE DESK** 是一个自托管的 OLT 运维面板。它通过 SNMP v2c 采集 MA5608T 的机框、单板、PON 口、ONU 状态与光功率，提供历史趋势、告警规则与处置、Excel 报表、自动备份、RBAC 与审计；在此之上提供一组**严格受限的 ONU 写操作**（描述、复位、启停、重新注册）。

- **面向谁**：家里/园区/小型 ISP 自建 GPON 网络、希望有一个比命令行更直观、可留痕的 OLT 面板的运维人员。
- **设计取向**：默认最小权限、只读优先、写入需显式开启并逐次确认；所有配置意图与结果留痕。
- **不做什么**：不是厂商 EMS/网管，不做自动开通、不替代 OLT 维护窗口，也不会替你执行 `save`。详见 [Scope & limitations](#scope--limitations)。

## 功能特性

| 模块 | 说明 |
|---|---|
| **登录与会话** | Argon2 密码哈希、HttpOnly/SameSite 会话 cookie、CSRF、登录失败限流、会话过期 |
| **总览** | 机框 6 槽位图、ONU 在线率、PON 在线数、单板健康、轮询耗时、需关注列表 |
| **机框与端口** | 单板类型/状态/温度/版本；8 个 PON 端口状态与在线 ONU 数 |
| **ONU 列表** | 按状态/PON 口/关键字筛选与排序、分页；详情抽屉（光功率、距离、状态事件） |
| **只读轮询** | SNMP GET/GETNEXT；默认 15 秒启动到启动；失败保留上次快照；连续失败 3 次逐级退避 |
| **历史趋势** | 15 秒设备/端口、5 分钟 ONU 光功率/测距、1 分钟聚合 30 天、1 小时聚合 1 年；缺失区间不插值 |
| **告警中心** | 8 类规则、逐项阈值、按 ONU 型号覆盖；去重、确认、忽略、关闭、自动恢复 |
| **报表与备份** | 4 类 xlsx + 每日综合日报；每日 02:00 SQLite 在线备份（保留 14 天）与手动备份 |
| **RBAC / 审计** | `admin` / `operator` / `viewer`；用户管理、审计查询与 CSV 导出 |
| **受控 ONU 管理（可选）** | 仅 4 项已验证 SNMP SET：修改描述、复位、激活/去激活、重新注册；预览 → 确认 → 高风险再验密码 → 读回校验 → 审计；admin 可应急暂停；**Compose 默认关闭** |
| **Mock 模式** | `PANEL_MODE=mock` 提供确定性演示数据（6 单板 / 8 PON / 28 ONU），无需真实 OLT |

### 截图（均为 mock 演示数据）

| 总览 | 机框与端口 |
|---|---|
| ![](docs/screenshots/02-overview.png) | ![](docs/screenshots/03-boards.png) |
| **ONU 列表** | **ONU 管理（写操作受控）** |
| ![](docs/screenshots/04-onus.png) | ![](docs/screenshots/08-onu-management.png) |
| **趋势** | **告警中心** |
| ![](docs/screenshots/05-trends.png) | ![](docs/screenshots/06-alerts.png) |
| **报表与备份** | **审计** |
| ![](docs/screenshots/07-reports.png) | ![](docs/screenshots/11-audit.png) |

更多截图（设置、用户、登录、移动端）见 [docs/screenshots](docs/screenshots/)。

## 技术栈

| 层 | 选型 |
|---|---|
| API | Python 3.12 · FastAPI · SQLAlchemy 2 · Alembic · pysnmp · pwdlib[argon2] |
| 数据 | SQLite（WAL），数据目录 `data/`；SNMP 只读/读写 community 分别 Fernet 加密入库 |
| Web | Vue 3 · Pinia · Vue Router 4 · Element Plus · ECharts · Vite 8 · TypeScript |
| 部署 | Docker 多阶段构建（Node 24 → Python 3.12），单服务 `olt-panel`，非 root/只读根文件系统 |

## 快速开始（Docker Compose）

> 完整步骤、参数、HTTPS 与故障排查见 **[docs/INSTALL.md](docs/INSTALL.md)**。

前置：Docker Engine + Compose v2；面板主机能访问 OLT 的 SNMP v2c（UDP 161）；一个只读 SNMP community。

```bash
git clone https://github.com/GXIANXIAN/olt-panel.git
cd olt-panel

cp .env.example .env
# 编辑 .env：至少设置 PANEL_OLT_HOST 与 PANEL_SNMP_COMMUNITY
# PANEL_BIND_IP 默认 127.0.0.1（仅本机）；如需 LAN 访问改成部署机 LAN IP
chmod 600 .env

mkdir -p data
sudo chown -R 1000:1000 data       # 与 PANEL_UID/PANEL_GID 一致（默认 1000:1000）

sudo docker compose build
sudo docker compose up -d

# 首次创建管理员（密码 ≥10 字符，含字母与数字；不会回显/写日志）
sudo docker compose exec -T panel python -m app.cli init-admin --username admin --password-stdin
```

打开 `http://<PANEL_BIND_IP>:8000`，使用刚创建的管理员登录。**不要把面板直接暴露到公网**；LAN 以外访问请放在 HTTPS 反向代理/VPN 后面。

默认情况下 **ONU 写功能关闭**（Compose 的 `PANEL_ONU_WRITE_ENABLED=false`）。只读监控开箱即用。需要启用受控 ONU 管理时，请阅读 [docs/INSTALL.md](docs/INSTALL.md#启用受控-onu-管理可选) 与 [SECURITY.md](SECURITY.md)。

### 本地开发

前置：Python 3.12、Node 24、pnpm 11（与 `frontend/package.json` 的 `packageManager` 一致）。

```bash
# 后端（默认 mock 模式，数据目录 ./data）
cd backend
python -m pip install -r requirements.lock -r requirements-dev.lock
python -m alembic upgrade head
python -m app.cli init-admin --username admin
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# 前端（另开终端）
cd frontend
pnpm install
pnpm dev              # http://127.0.0.1:5173，/api 代理到 127.0.0.1:8000
pnpm build            # 产物 frontend/dist，由后端自动托管
```

测试与检查：

```bash
cd backend
python -m ruff check app tests
python -m pytest -q -p no:cacheprovider    # 35 passed（阶段 3 快照）
```

> 前端 `.npmrc` 固定 `node-linker=hoisted`；Vite 8 / Rolldown 下若依赖校验干扰，可用 `pnpm --config.verifyDepsBeforeRun=false build`。

## 目录结构

```text
backend/
  app/
    api/v1/        auth / monitoring / alerts / notifications / reports / backups /
                   users / audit / trends / onu_writes
    core/          配置、SQLite、Fernet 密钥、密码/会话安全
    models/         SQLAlchemy 模型（device/board/port/onu/alert/report/backup/user/audit…）
    poller/        OID 注册表、mock 数据源、SNMP 只读源、受控 SNMP SET
    services/      轮询、指标聚合、趋势、告警引擎、报表、备份、保留、调度、ONU 写入
    cli.py         init-admin / set-password / list-users / set-rw-community 等
    main.py        FastAPI、错误处理、安全响应头、SPA 静态托管
  alembic/         迁移（head: a1b2c3d4e5f6）
  tests/           35 个后端测试
frontend/src/      Vue 页面、Pinia store、API 封装与样式
docs/              INSTALL / ARCHITECTURE / SNMP / SECURITY / 截图
Dockerfile · docker-compose.yml · .env.example
```

## 配置（常用项）

所有环境变量以 `PANEL_` 为前缀，完整字段见 `backend/app/core/config.py`。

| 变量 | 默认（Compose） | 说明 |
|---|---|---|
| `PANEL_MODE` | `snmp` | `snmp` 生产；`mock` 演示/开发（不访问 OLT） |
| `PANEL_BIND_IP` | `127.0.0.1` | 宿主机监听地址；改为 LAN IP 才可从其他机器访问 |
| `PANEL_OLT_HOST` | `192.0.2.10` | OLT 管理地址（文档示例 IP）；首次启动写入设备表 |
| `PANEL_OLT_NAME` | `MA5608T` | 面板显示名称 |
| `PANEL_SNMP_COMMUNITY` | — | **只读** SNMP community；仅放 `.env`，不回显/不写日志 |
| `PANEL_ONU_WRITE_ENABLED` | `false`（Compose） | ONU 写功能总开关；需显式设为 `true` 才可写 |
| `PANEL_COOKIE_SECURE` | `false` | HTTPS 部署时改为 `true` |
| `PANEL_BASE_REGISTRY` | `docker.io/library` | 基础镜像前缀；国内可改为可用镜像源 |
| `PANEL_POLL_INTERVAL_SECONDS` | `15` | 轮询周期 |
| `PANEL_UID` / `PANEL_GID` | `1000` / `1000` | 容器运行 UID/GID；需与 `./data` 属主一致 |

## 安全提示（请先读）

- 本项目针对 **LAN 自托管**设计。默认只监听 `127.0.0.1`；如需 LAN 访问，请绑定固定 LAN IP 并配置防火墙/ACL。**不要直接暴露公网**。
- 面板使用 HTTP。对外或跨网访问请置于 HTTPS 反向代理 + 认证/VPN 后，并将 `PANEL_COOKIE_SECURE=true`。
- SNMP v2c 本身不加密（community 明文传输）；请在 OLT/ACL 上限制来源，仅允许面板主机访问。
- 只读与读写 community 分离；读写 community 通过 CLI 加密存入本地数据库，需要显式配置。**写功能在 Compose 中默认关闭**；启用前请完整阅读 [docs/INSTALL.md](docs/INSTALL.md) 与 [SECURITY.md](SECURITY.md)。
- 仓库不包含任何真实 OLT 地址、community、口令、设备序列号或崩溃转储；示例数据均为 mock 夹具。
- 发现漏洞请按 [SECURITY.md](SECURITY.md) 私下报告，不要在公开 issue 贴出凭据或设备信息。

## Scope & limitations

- **单 OLT**，仅对 **华为 MA5608T / MA5600V800R018C00** 的 OID 做过真机验证；其它型号/固件的 OID 可能不同，需自行按 `poller/oid_registry.yaml` 调整。
- **阶段 4 及之后的功能不包含**：没有 VLAN/DBA/线路/业务模板写执行器、没有 CLI 兜底、没有模板绑定/自动注册、没有 TR-069/ACS v2。仅保留上述 4 项受控 ONU SNMP SET。
- 写操作只对运行态生效，**不自动 `save`**；重启 OLT 后是否保留取决于设备配置与维护窗口，需人工确认。
- 已知限制：输入 ONU/port 规模为小规模优化（GETNEXT 逐列遍历）；外部通知渠道（企业微信/钉钉/SMTP/Webhook）仅预留数据模型，未接入发送；无内置 TLS；不支持多租户。
- 本项目与华为/Huawei 无关联；MA5608T 等为其权利人商标。使用本项目产生的任何设备变更风险由操作者承担。

## 文档

- [安装与配置](docs/INSTALL.md)
- [架构与数据流](docs/ARCHITECTURE.md)
- [SNMP / 受控写入说明](docs/SNMP.md)
- [安全策略](SECURITY.md)
- [贡献指南](CONTRIBUTING.md)
- [更新日志](CHANGELOG.md)
- [截图](docs/screenshots/)

## License

[MIT](LICENSE) © 2026 GXIANXIAN

> 本仓库基于内部阶段 3 部署快照（2026-12-25，tag `phase3-2026-12-25`）整理开源：移除了内部运维/验收记录、真实设备标识、内网地址与任何凭据；截图均来自 `PANEL_MODE=mock` 演示数据。
