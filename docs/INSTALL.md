# 安装、配置与运维

本文面向首次部署「光链 · MA5608T 光链路监控面板」的用户。默认路径是 **Docker Compose**；本地开发见文末。

> 安全提醒：面板为 **LAN 自托管** 设计，默认只监听 `127.0.0.1`，且 **ONU 写功能默认关闭**。不要将 8000 端口直接映射到公网。

## 1. 前置条件

- Docker Engine 24+ 与 Compose v2（`docker compose version` 可用）。
- 一台能通过 **UDP 161** 访问 OLT 的 Linux 主机（x86_64 或 arm64 均可构建；已在 arm64 上运行验证）。
- 华为 MA5608T（本项目在 `MA5600V800R018C00` 上验证）的 **SNMP v2c 只读 community**。
- 一个固定 LAN IP（建议 DHCP 保留）与防火墙规则：只允许管理网段访问面板端口。
- `git`（部署最新源码；也可直接下载 release tarball）。

## 2. 获取代码与配置

```bash
git clone https://github.com/GXIANXIAN/olt-panel.git
cd olt-panel
cp .env.example .env
chmod 600 .env
```

编辑 `.env`，至少确认：

```dotenv
PANEL_BIND_IP=127.0.0.1          # 仅本机访问；要给 LAN 用，改成部署机 LAN IP
PANEL_OLT_HOST=192.0.2.10        # 改成你的 OLT 管理地址
PANEL_OLT_NAME=MA5608T
PANEL_OLT_SNMP_PORT=161
PANEL_SNMP_COMMUNITY=replace-with-read-only-community
PANEL_ONU_WRITE_ENABLED=false    # 首次部署务必保持 false
PANEL_COOKIE_SECURE=false        # 上 HTTPS 后改 true
# PANEL_BASE_REGISTRY=docker.io/library   # 国内可换成可用镜像源
```

> **关于监听地址**：`PANEL_BIND_IP` 只影响 Docker 端口发布，不会修改 OLT 配置。把它改成 LAN IP 或 `0.0.0.0` 前，请确认主机防火墙只放行管理网段；`0.0.0.0` 意味着所有可达网卡都能访问，风险更高。

### 可选：使用镜像源

默认从 Docker Hub 拉取 `node:24-bookworm-slim` 与 `python:3.12-slim-bookworm`。国内网络可在 `.env` 设置：

```dotenv
PANEL_BASE_REGISTRY=your-mirror.example.com/library
```

或临时构建：`sudo docker compose build --build-arg BASE_REGISTRY=your-mirror.example.com/library`。请使用你信任的镜像源。

## 3. 启动

```bash
mkdir -p data
sudo chown -R 1000:1000 data       # 与 PANEL_UID/PANEL_GID 一致（默认 1000:1000）
sudo docker compose build
sudo docker compose up -d
sudo docker compose ps
```

首次启动会自动执行 Alembic 迁移（head `a1b2c3d4e5f6`），然后启动单进程 uvicorn。

### 3.1 创建管理员

```bash
sudo docker compose exec -T panel python -m app.cli init-admin --username admin --password-stdin
```

按提示输入密码（≥10 字符，必须含字母和数字；不会回显，也不会写入日志/数据库明文）。仓库 **没有默认密码**。

> 也可以省略 `--password-stdin` 进入交互输入（会要求输入两次）。

### 3.2 打开面板

- 若 `PANEL_BIND_IP=127.0.0.1`：仅部署机可访问 `http://127.0.0.1:8000`。远程访问推荐 SSH 隧道：`ssh -L 8000:127.0.0.1:8000 user@host`，再浏览器打开 `http://127.0.0.1:8000`。
- 若要 LAN 直接访问：将 `.env` 的 `PANEL_BIND_IP` 改为部署机 LAN IP，`sudo docker compose up -d` 重建容器；浏览器访问 `http://<LAN-IP>:8000`。
- 登录后可在「轮询设置」修改 OLT 地址/端口/只读 community（需要当前管理员密码再次确认）。管理地址与 OLT ACL 需保持一致。

检查健康状态：

```bash
curl http://127.0.0.1:8000/api/v1/health
# {"status":"ok","version":"0.3.0","database":"ok","poller_running":true}
```

## 4. 让轮询正常工作

- 确认 OLT 已开启 SNMP v2c 只读，并在 OLT ACL 中放行**面板主机的源 IP**。
- 先在部署机测试：

```bash
snmpget -v2c -c '<read-community>' <OLT-IP> 1.3.6.1.2.1.1.1.0
```

（`snmpget` 来自 `snmp-utils`/`net-snmp`，可选。没有该工具时也可直接看面板「总览」是否出现数据。）

- 首次轮询成功后，总览、机框、ONU、趋势和告警会出现数据。轮询失败 3 次后会逐级退避（单轮最大 120 秒）；保留上次快照并显示「数据过期」。
- 如 OLT 时间与面板不一致：本项目告警持续时长使用**面板 UTC 时钟**；ONU 状态事件使用 OLT 上报时间。可在「轮询设置」或宿主机调整时区（Compose 默认 `TZ=Asia/Shanghai`）。

## 5. 让 LAN / 远程访问更安全

1. 优先保留 `PANEL_BIND_IP=127.0.0.1`，通过 SSH 隧道或 VPN 访问。
2. 必须 LAN 访问时：绑定固定 LAN IP，防火墙只允许管理主机/网段。
3. 对外访问：在 Caddy/Nginx 等 HTTPS 反代后部署，配置可信证书；设置 `PANEL_COOKIE_SECURE=true` 并重建容器；限制访问源 IP；不要裸露 8000。
4. 不要在路由器上直接做 8000 端口映射。面板不提供公网加固承诺。

## 6. 启用受控 ONU 管理（可选）

**默认关闭**。只读监控不需要本节。写能力涉及真实设备变更，请先读完 [SECURITY.md](../SECURITY.md) 和本节并在可回退的设备上验证。

### 6.1 前置

1. OLT 上启用 SNMP v2c **读写**，但使用与只读**不同**的 community；
2. OLT ACL 仅允许面板主机源 IP；
3. 确认 SNMP v2c 在传输上不加密，因此必须限制在可信管理 LAN / VPN；
4. 接受：面板 **不会 `save`**，写操作只影响运行态；维护窗口之外修改是否保留由你自行决定；
5. 当前只支持 **4 项已验证 SET**：修改 ONU 描述、reset、激活/去激活、重新注册（reRegister）。其它写（删除、VLAN/模板绑定、reDiscovery 等）不支持。

### 6.2 配置读写 community（加密入库）

```bash
# 通过 stdin 传入独立读写 community；不会回显，不写入日志
printf '%s\n' '<read-write-community>' | sudo docker compose exec -T panel python -m app.cli set-rw-community --community-stdin
```

确认状态（仅管理员角色读取）：

```bash
# 登录后（或通过浏览器）GET /api/v1/onu-writes/status
# 期望：feature_enabled 视下一步而定；rw_community_configured=true
```

### 6.3 显式开启写功能

在 `.env` 设置：

```dotenv
PANEL_ONU_WRITE_ENABLED=true
```

然后：

```bash
sudo docker compose up -d        # 环境变量变更后需重建容器
```

登录后打开「ONU 管理」：

- 操作需 **operator 或 admin**；先预览影响，再确认；高危操作需重新输入当前管理员密码并输入目标 SN/ID。
- 同一设备单飞（一次只允许一个写任务）；超时/结果未知不自动重试；操作有 Job/步骤与审计。
- 「ONU 管理」页由 admin 输入密码可**暂停/恢复**写操作（应急开关）；`PANEL_ONU_WRITE_ENABLED=false` 是更强的总开关。
- 修改描述同样不持久化，需维护窗口人工 `save`。

### 6.4 关闭写功能

- 临时：ONU 管理页输入管理员密码「暂停写操作」；
- 彻底：`.env` 设 `PANEL_ONU_WRITE_ENABLED=false` 并 `docker compose up -d`；
- 清除读写 community：`sudo docker compose exec -T panel python -m app.cli clear-rw-community`；
- 若怀疑凭据泄露：在 OLT 上更换 community、清除面板存储的 RW community、检查审计日志。

## 7. 数据、备份与升级

### 数据目录 `./data`

| 文件/目录 | 说明 |
|---|---|
| `olt_panel.db` | SQLite（WAL）主库：设备、指标、告警、用户、审计、操作记录 |
| `secret.key` | 用于加密 community 的本地 Fernet 密钥；**不要丢失/提交** |
| `backups/` | 每日 02:00 与手动 SQLite 备份（默认保留 14 天） |
| `exports/` | 生成的 xlsx 报表 |

`data/` 已被 `.gitignore` 排除。`.env`、`secret.key`、数据库均需按 600/700 保护，并纳入你的主机备份策略。

### 备份

- 面板内「报表与备份」可立即创建 SQLite 备份与下载报表；
- 宿主机冷备（推荐同时备份 `data/` 与 `.env`，注意加密）：

```bash
sudo docker compose stop panel
sudo tar -czf /secure/olt-panel-backup-$(date +%F).tgz data .env docker-compose.yml
sudo docker compose start panel
```

- 恢复：停止容器 → 恢复 `data/`（`olt_panel.db` 与 `secret.key` 必须成对）→ 启动；**恢复后检查审计与告警**。

### 升级

```bash
# 1) 先备份 data/ 与 .env
git pull
sudo docker compose build
sudo docker compose up -d         # 启动时自动 alembic upgrade head
curl http://127.0.0.1:8000/api/v1/health
```

- 新镜像建议先打 tag 便于回退：`sudo docker tag olt-panel:1.0.0 olt-panel:rollback-<date>`；
- 回退涉及数据库迁移时，请使用升级前备份恢复（不回滚 SQLite 文件可能导致 schema 不兼容）。

## 8. 常见问题

| 现象 | 排查 |
|---|---|
| 浏览器打不开 | 默认只绑定 `127.0.0.1`；确认 `PANEL_BIND_IP`、`docker compose ps`、`docker compose logs panel`，或使用 SSH 隧道 |
| 登录失败 | 确认管理员已创建：`docker compose exec panel python -m app.cli list-users`；忘记密码：`set-password --username admin` |
| 总览一直是数据过期/无数据 | 检查 `PANEL_OLT_HOST`、只读 community、OLT ACL、UDP 161 可达、`PANEL_MODE=snmp` |
| 容器起不来/无权限写 db | `./data` 属主与 `PANEL_UID/PANEL_GID` 不一致；`sudo chown -R 1000:1000 data`；查看日志 |
| 启用写后仍不能写 | `PANEL_ONU_WRITE_ENABLED=true` 是否生效（重建容器）；读写 community 是否配置（`/api/v1/onu-writes/status`）；是否被 admin 暂停；操作者角色是否 operator/admin |
| 报表/备份 0 点不生成 | 时区；面板进程内调度；查看日志与「审计」；先确认轮询正常 |
| 修改模板/本机 8000 端口 | 全部由 `.env` 和 Docker 控制：`PANEL_BIND_IP`、`PANEL_OLT_HOST`、`PANEL_SNMP_COMMUNITY` |

更多排障：`sudo docker compose logs --tail=200 panel`。

## 9. 本地开发（不使用 Docker）

前置：Python 3.12、Node 24、pnpm 11。

```bash
# 后端：默认 mock 数据，数据目录 ./data（可用 PANEL_DATA_DIR 覆盖）
cd backend
python -m venv .venv
# Linux/macOS: source .venv/bin/activate ; Windows: .venv\Scripts\activate
python -m pip install -r requirements.lock -r requirements-dev.lock
python -m alembic upgrade head
python -m app.cli init-admin --username admin
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

```bash
# 前端：另开终端
cd frontend
pnpm install
pnpm dev                    # http://127.0.0.1:5173，代理 /api → 127.0.0.1:8000
pnpm build                  # 产物 frontend/dist，由后端托管
```

测试：

```bash
cd backend
python -m ruff check app tests
python -m pytest -q -p no:cacheprovider         # 35 passed
```

Mock 模式不需要 OLT，可用于 UI 开发/演示：`PANEL_MODE=mock`（默认）。若在本地以 `PANEL_MODE=snmp` 指向测试 OLT，请确保已获授权并做好备份。

## 10. 卸载

```bash
sudo docker compose down
# 数据保留在 ./data（自行决定是否删除）；.env 与 secret.key 请妥善处置
```

> 不做自动 `save`、不自动删除 OLT 配置；卸载面板不会改变 OLT 状态。若曾执行过未保存的 ONU 写操作，请在卸载前确认设备运行状态。
