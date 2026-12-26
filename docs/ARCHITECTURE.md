# 架构与数据流

## 1. 总览

```text
Browser (Vue 3 + Element Plus + ECharts)
        │  HTTP /api/v1 (session cookie + CSRF)
        ▼
FastAPI app (single uvicorn worker)
  ├─ auth / RBAC / audit
  ├─ polling loop (15s start-to-start)
  │    ├─ MockSource (deterministic fixture)
  │    └─ SnmpSource (v2c GET/GETNEXT; OID registry)
  ├─ metrics / trends / alerts / reports / backups / scheduler
  └─ controlled ONU writes (onu_writes) ── SNMP v2c SET (4 allowlisted ops)
        │
        ▼
SQLite  data/olt_panel.db  (WAL)   +   data/secret.key (Fernet, chmod 600)
```

- 单容器、单进程（`uvicorn --workers 1`）：轮询、调度（聚合/备份/日报）与 API 同进程；避免多 worker 重复轮询/重复调度。
- 数据库：SQLite（WAL）；迁移由 Alembic 管理（阶段 3 head `a1b2c3d4e5f6`）。
- 前端产物由 FastAPI 托管（`frontend/dist`）；SPA 路由回退到 `index.html`。
- 无外部 MQ/Redis 依赖，适合单机自托管。

## 2. 采集（poller）

- `poller/oid_registry.yaml`：按设备/对象整理的 OID 定义（对象名、OID、类型、解析）。
- `poller/snmp_source.py`：SNMP v2c 只读采集（GET/GETNEXT），pysnmp；
- `poller/mock.py`：6 单板 / 8 PON / 28 ONU 的确定性演示数据（`PANEL_MODE=mock`）；
- `poller/snmp_write.py`：仅受控 ONU 管理的 SET 与 GET 读回。
- 轮询：**启动到启动 15 秒**（可配）；单轮失败保留上次快照；连续失败 3 次后逐级退避，单轮最大 120 秒。`stale_after_seconds = max(poll_interval * 3, 30)`。
- 设备不可达/数据过期由告警规则覆盖；轮询失败不会清空上次有效数据。

### 采集内容（MA5608T / 当前已验证固件）

- 设备/单板：CPU、内存、温度、功耗、单板状态、版本、序列号等；
- PON 端口：状态、在线 ONU 数、发光等；
- ONU：状态、距离、三路光功率（Rx/Tx/OLT Rx）、在线率、状态事件；
- 具体 OID 与字段映射见 `backend/app/poller/oid_registry.yaml`；部分字段在特定固件上不可用（页面显示 `—`）。

> 其它型号/固件请先核对 OID；本项目仅验证过 MA5608T `MA5600V800R018C00`。

## 3. 数据与趋势

- 15 秒设备/端口采样；5 分钟 ONU 光功率/测距；1 分钟聚合保留 30 天；1 小时聚合保留 1 年；
- 缺失桶**不插值**（图表断点）；
- 保留策略由 `services/retention.py` 与调度器执行；每日 02:00 SQLite 在线备份（默认保留 14 天）、08:00 综合日报（xlsx + 站内通知）。
- 报表：四类 xlsx（ONU 在线率、光功率、离线清单、告警汇总）+ 综合日报；xlsx 字符串防公式注入（以 `'` 中和）。

## 4. 告警

- 8 条规则：设备不可达、数据过期、单板异常、PON Down、ONU 离线、光功率越限（可按型号覆盖）、CPU/内存/温度过高、在线 ONU 骤降；
- 规则参数（阈值/持续时长/次数/比例）可逐项调整；支持全局面板或逐规则弹窗；
- 状态机：`active` → `acknowledged` / `ignored` / `resolved`；条件恢复可自动 resolve；
- 去重：同一规则+对象+条件持续期间不重复产生；
- 时间基准：告警持续时间/时刻使用**面板 UTC 时钟**；ONU 事件采用 OLT 上报时间。

## 5. RBAC 与审计

| 角色 | 能力 |
|---|---|
| `viewer` | 只读页面（总览/机框/ONU/趋势/告警只读等） |
| `operator` | viewer + 告警确认/忽略/关闭 + 报表生成/下载 + 受控 ONU 管理写（预览/确认/再验密码） |
| `admin` | 全部；规则修改、用户管理、轮询设置、备份、暂停/恢复写功能等 |

- 密码：Argon2（pwdlib）；登录失败 5 次 / 5 分钟锁定；会话空闲 30 分钟 / 绝对 12 小时（可配）；cookie HttpOnly + SameSite=Lax；写请求 CSRF 校验。
- 审计：登录、配置修改、告警处置、写操作预览/执行/回滚/结果、用户与权限变更、备份等；`GET /api/v1/audit` 查询，CSV 导出。
- 敏感值：community 不回显、不写日志；读写 community 用 Fernet 加密保存；密钥为 `data/secret.key`（本地生成，600）。

## 6. 受控 ONU 管理（阶段 3）

> 本项目只开放 4 项经过真机验证的 SNMP SET；Compose 中 `PANEL_ONU_WRITE_ENABLED` 默认 `false`。

1. `POST /onus/{id}/operations/preview`：生成影响预览、确认文本、风险与密码要求；
2. `POST /onus/{id}/operations`：校验角色 / 写总开关 / admin 应急暂停 / 读写 community / 确认文本 / 高危重输当前密码 / 幂等键 / 设备级单飞；
3. 执行受控 SET（**仅**：描述、reset、deactivate、activate、reRegister）；GET 回读；
4. 结果写入 `onu_operations` 与审计；超时/未知状态**不自动重试**，保留 unknown 标记供人工确认；
5. 失败/未知可读回；是否恢复由操作者决定，避免“自动重试写”。

关键约束：
- 读写 community 独立于只读 community，必须通过 CLI 显式配置；清除后即阻断所有写。
- admin 可在页面输入当前密码后「暂停/恢复写操作」（运行时保险）；
- 修改描述等运行态操作**不执行 OLT `save`**；是否在维护窗口持久化由运维决定；
- 不支持 reDiscovery、RowStatus 删除/解绑、模板绑定/新建授权、CLI 写、save。

入口：`backend/app/services/onu_writes.py`、`backend/app/api/v1/onu_writes.py`、`backend/app/poller/snmp_write.py`。

## 7. 安全基线

- 容器：`read_only: true`、`cap_drop: ALL`、`no-new-privileges`、`/tmp` tmpfs、`./data` 持久化、非 root UID/GID、`restart: unless-stopped`、健康检查；
- 端口默认绑定 `127.0.0.1`；Compose 中写开关默认关闭；
- 反向代理 + HTTPS 时设 `PANEL_COOKIE_SECURE=true`；
- 安全响应头（`X-Content-Type-Options`、`X-Frame-Options`、`Referrer-Policy` 等，见 `main.py`）；
- 生产部署请阅读 [SECURITY.md](../SECURITY.md)。

## 8. 目录与测试

```text
backend/app/
  api/v1/       auth, monitoring, alerts, notifications, reports, backups, users, audit, trends, onu_writes
  core/         config, database, crypto, security, timeutils
  models/       SQLAlchemy 模型
  poller/       oid_registry.yaml, snmp_source, mock, snmp_write
  services/     polling, metrics, trends, alerts, alert_rules, reports, backups, retention, scheduler, onu_writes…
backend/tests/  35 个后端测试（mock SNMP / 内存 SQLite；不访问真实 OLT）
frontend/src/   views（总览/机框/ONU/ONU 管理/趋势/告警/报表/设置/用户/审计）
```

- 测试重点：认证/CSRF/锁、只读轮询与趋势聚合、告警状态机、报表公式注入、备份恢复、写操作预览/确认/幂等/并发/回滚/审计；
- 测试不会访问真实设备；真机部署前请在独立/可回退环境验证 OID 与 ACL。

## 9. 演进说明

本仓库是阶段 3 快照（2026-12-25）。后续实验性的 **VLAN 写入、模板中心、自动注册** 等阶段 4+ 代码不在范围内；请勿把它们与本项目混淆。若需要扩展新写操作：必须新增白名单动作、真机验证、预检/读回/补偿与审计，并默认关闭。
