# Contributing to 光链 OLT Panel

欢迎 issue、文档改进、测试与代码贡献。提交前请阅读以下约定。

## 开发环境

- Python 3.12、Node 24、pnpm 11（`packageManager` 字段固定版本）。
- 后端 mock 模式启动（不访问真实 OLT）：

```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
python -m pip install -r requirements.lock -r requirements-dev.lock
python -m alembic upgrade head
python -m app.cli init-admin --username admin
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

- 前端：

```bash
cd frontend
pnpm install
pnpm dev
```

- 提交前检查：

```bash
cd backend && python -m ruff check app tests && python -m pytest -q -p no:cacheprovider
cd ../frontend && pnpm build
```

## 提交内容要求

- **不要提交真实凭据、community、OLT IP/序列号、客户信息或内部运维记录**。所有 issue、截图、测试夹具与 PR 描述都使用 mock/合成数据。
- 新增/修改写操作时，必须同时提供：白名单动作、预览/确认、权限与再验密码规则、幂等/单飞、读回/失败处理与审计、mock 测试；高风险功能默认关闭并在文档注明。
- 不提交 `.env`、`data/`、`*.db`、`secret.key`、生成的报表/备份、`node_modules/`、`dist/`。
- 遵循现有代码风格（ruff / TypeScript）；保持改动聚焦，一个 PR 解决一个主题。
- 新增数据库字段/表需提供 Alembic 迁移，且提供测试覆盖；不要修改已发布迁移。
- 新 OID/设备适配：请在 PR 描述中说明设备型号/固件、只读验证结果，不附真实设备标识。
- 截图请用 `PANEL_MODE=mock` 生成，或先对真实数据脱敏。

## Issue 模板建议

- **Bug**：版本、部署方式、复现步骤、预期/实际、日志（去除凭据/IP/SN）。
- **Feature**：使用场景、设备型号/固件、期望行为、风险与安全边界。
- **Security**：不要公开 issue；按 [SECURITY.md](SECURITY.md) 私下报告。

## Pull Request

1. 从 `main` 创建分支（如 `feat/xxx`、`fix/xxx`）；
2. 补充测试；如改 UI 附 mock 截图；如改文档同步 README/INSTALL；
3. 确保 CI/本地检查通过；
4. 描述中写清动机、变更点、验证方式与兼容性/风险。

## 许可

贡献即表示你同意以 [MIT](LICENSE) 许可发布你的贡献。
