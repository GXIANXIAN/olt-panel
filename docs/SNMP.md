# SNMP 与受控写入说明

本项目使用 **SNMP v2c** 与华为 MA5608T 通信。当前只对 **MA5608T / MA5600V800R018C00（SPC220）** 做过真机验证；其它型号/固件请先核对 OID 与对象索引。

> 本项目不是华为官方软件，也不附带厂商 MIB 文件。OID 定义来自公开 MIB（HUAWEI-XPON-MIB、HUAWEI-DEVICE-MIB、IF-MIB、SNMPv2-MIB 等）与实测结果。

## 1. 配置

| 环境变量 / 设置 | 用途 |
|---|---|
| `PANEL_OLT_HOST` | OLT 管理 IP（首次启动写入设备表；之后可在面板「轮询设置」修改） |
| `PANEL_OLT_SNMP_PORT` | 默认 161/UDP |
| `PANEL_SNMP_COMMUNITY` | **只读** community；只存在 `.env`，首次启动写入 DB 后加密；不回显、不写日志 |
| `PANEL_ONU_WRITE_ENABLED` | 写功能总开关；Compose 默认 `false` |
| CLI `set-rw-community` | 写入**独立读写** community（Fernet 加密入库）；命令：`python -m app.cli set-rw-community --community-stdin` |
| CLI `clear-rw-community` | 清除读写 community，立即阻断写功能 |

- 只读与读写 community **必须不同**；只读 community 只用于采集，写操作只使用读写 community。
- OLT ACL 必须只允许面板主机源 IP；管理网段之外的访问需 VPN/防火墙。
- SNMP v2c **不加密**，community 在传输中为明文，因此不要把 SNMP 暴露到不可信网络。

## 2. 只读采集

`backend/app/poller/oid_registry.yaml` 是 OID 注册表（系统、机框/单板、PON 端口、ONU、光功率、设备/板卡资源、告警相关项等）；`poller/snmp_source.py` 使用 GET/GETNEXT 采集，`poller/mock.py` 提供 mock 演示数据。

采集范围（阶段 3）：
- 系统/机框：sysDescr、sysUpTime、槽位/单板类型、状态、版本、序列号、温度；
- 资源：单板 CPU/内存/功耗、机框功耗；
- PON：端口状态、在线 ONU 数、发光（可用字段随固件不同）；
- ONU：在线状态、距离、三路光功率（Rx、Tx、OLT Rx）、状态事件；
- 部分字段在该固件不可用/未发现时保持 `—`（不伪造数据）。

> 修改 OID 前请先只读验证；错误的 OID/索引可能读到错误对象。

## 3. 受控 ONU 写入（仅 4 项已验证 SET）

开启写功能前请阅读 [INSTALL.md](INSTALL.md#启用受控-onu-管理可选) 与 [SECURITY.md](../SECURITY.md)。

| 操作 key | 说明 | 风险 |
|---|---|---|
| `update_description` | 修改 ONU 描述（运行态；不自动 save） | 较低 |
| `reset` | 复位 ONT | 高（业务中断） |
| `deactivate` | 去激活 ONT | 高（业务中断） |
| `activate` | 激活 ONT | 高 |
| `reregister` | 重新注册 ONT | 高 |

> 上表 `update_description` 为 key；界面显示“修改描述”。高风险的 `reset/deactivate/activate/reregister` 需操作者重新输入当前管理员密码并输入目标 SN/ID（具体以预览 API 返回为准）。

### 写入流程

1. `POST /api/v1/onus/{id}/operations/preview` → 影响/确认文本/密码要求；
2. `POST /api/v1/onus/{id}/operations` → 校验：登录/角色（operator/admin）、CSRF、写总开关、admin 应急暂停、读写 community、确认文本、高风险密码、幂等键、设备单飞；
3. 发送白名单 SET → GET 读回 → 写 `onu_operations` 与审计；
4. 超时/未知状态标记 `unknown`，**不自动重试**；由运维读回确认；
5. 不执行 OLT `save`。

### 明确不支持

- `reDiscovery`（该固件 OLT 拒绝）、RowStatus 删除/解绑（拒绝）、模板绑定/新建授权、VLAN/DBA/业务模板写入、CLI 写入/兜底、自动 `save`；
- 阶段 4+ 的模板/自动注册/批量写也不在本开源包中。

## 4. 权限与开关

- `PANEL_ONU_WRITE_ENABLED=false`：完全禁止写（Compose 默认）。
- admin 在「ONU 管理」页可输入密码临时暂停/恢复写操作；运行时暂停也阻断写。
- 未配置读写 community：所有写被拒绝。
- 只读 community 与读写 community 独立；清除 RW 后立即阻断写。
- 所有写请求记录审计；`/api/v1/onu-operations` 查询操作记录与回读。

## 5. 真机变更检查清单

- [ ] 已获设备所有者授权，并在可回退/测试 ONU 上验证；
- [ ] 已备份当前 OLT 配置；确认维护窗口（若需 `save`，由运维在 OLT 侧人工执行）；
- [ ] 读写 community 独立、足够强、限制来源 IP；不在聊天/issue/日志暴露；
- [ ] 先预览、再确认；高危操作需重新输入当前 admin 密码；
- [ ] 操后读回 ONT 状态与业务；
- [ ] 记录审计/操作编号；如异常，停止并人工检查设备状态，不要盲目重试。
