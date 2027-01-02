# 运维手册（账户 QQ 绑定与强制进群）

本文覆盖 `CWFLY-PLN-QQF-1.0` 的配置、发布、验证与回滚。适用于生产环境 `/opt/cwfly/backend-py`（PM2 进程 `cwfly-api-py`）与 `/opt/cwfly/frontend/dist`；**不要执行 `pm2 restart all`**。

## 1. 新增配置

| 配置键 | 代码默认 | `.env.example` | 作用 |
|---|---|---|---|
| `QQ_BIND_REQUIRE_NEW_USERS` | `true` | `false` | 新用户强制进群绑定总开关。开启后注册写入 `qqBindRequired=1`，该用户在绑定前会被门禁拦截。改回 `false` 立即停止对新用户强制（已打标用户不再强制）。 |
| `QQ_BIND_ENFORCE` | `false` | `false` | 老用户门禁：仅对未打标（`qqBindRequired=0`）的历史用户生效；与 `QQ_BIND_REQUIRE_NEW_USERS` 独立。 |
| `QQ_BIND_ENABLED` | `false` | `false` | 绑定功能总开关。关闭后发码/绑定/内部接口返回 `503`；门禁同时失效。 |

生产发布建议：先保持 `QQ_BIND_REQUIRE_NEW_USERS=false` 部署并验证，再加回 `true`；不要仅依赖 `.env.example` 的默认值。

## 2. 发布顺序

1. **备份**
   ```bash
   mkdir -p /opt/cwfly/_backups/qqforce-$(date +%Y%m%d-%H%M%S)
   cp -a /opt/cwfly/backend-py /opt/cwfly/_backups/qqforce-* 2>/dev/null || true
   cp -a /opt/cwfly/frontend/dist /opt/cwfly/_backups/qqforce-*/dist 2>/dev/null || true
   ```
   按现有备份流程导出数据库；至少备份 `User` 表结构。
2. **执行迁移**（MySQL 8.0+，幂等）
   ```bash
   mysql -h "$DB_HOST" -u "$DB_USER" -p"$DB_PASS" "$DB_NAME" \
     < /opt/cwfly/backend-py/migrations/20270102_qq_force_bind.sql
   ```
   验收：`SELECT COUNT(*) FROM User WHERE qqBindRequired=1;` 发布前应为 0。
3. **部署后端**：更新 `/opt/cwfly/backend-py/app`、`migrations`、`config.py` 等；确认 `.env` 中 `QQ_BIND_ENABLED=true`、`QQ_BIND_ENFORCE=false`、`QQ_BIND_REQUIRE_NEW_USERS=false`，然后：
   ```bash
   cd /opt/cwfly/backend-py
   .venv/bin/python -m compileall -q app
   pm2 restart cwfly-api-py --update-env
   ```
4. **部署前端**：`npm run build` 后以新目录原子替换，保留上一份备份（不要 `rm -rf dist` 后直接覆盖，旧 hash 资源会导致白屏）：
   ```bash
   mv /opt/cwfly/frontend/dist /opt/cwfly/frontend/dist.prev-qqforce
   mv /opt/cwfly/frontend/dist.new /opt/cwfly/frontend/dist
   ```
   无需重启 Nginx；如改了 Nginx 配置，先 `nginx -t` 再 `nginx -s reload`。
5. **灰度验证**：以普通用户/新注册测试账号验证登录、注册、个人中心、管理后台均正常；此时新用户不应被强制。
6. **打开业务开关**：在 `/opt/cwfly/backend-py/.env` 设置 `QQ_BIND_REQUIRE_NEW_USERS=true`，执行 `pm2 restart cwfly-api-py --update-env`。用全新注册账号验证：注册后进入 `/register/success`，业务 API 在未绑定时返回 `403 {"detail":"bind_required","code":"BIND_REQUIRED"}`；绑定后自动放行。

## 3. 验证清单

- 后端 `pytest -q` 全量通过（重点：`test_qq_bind*`、`test_admin_users_qq.py`）。
- 前端 `npm run test -- --run` 与 `npm run build` 通过。
- 管理后台“用户管理”：`QQ 绑定` 列显示“已绑定 / 未绑定 / 待绑定 / 历史未验证”；筛选与详情脱敏（如 `503***17`），不出现完整 QQ。
- 管理员解绑：原因 2–200 字，成功后审计表 `qq_bind_audit` 新增记录，且不能解绑自己。
- 新用户绑定前访问 `/dashboard` 或其他业务页 → `/register/success`；老用户仅在 `QQ_BIND_ENFORCE=true` 时被送往 `/bind`。

## 4. 回滚

- **停止新用户强制（秒级）**：`.env` 改 `QQ_BIND_REQUIRE_NEW_USERS=false` → `pm2 restart cwfly-api-py --update-env`；不删列、不影响已绑定数据。
- **整体关闭绑定**：`QQ_BIND_ENABLED=false` → 重启；发码与门禁失效，已绑定数据保留。
- **回退代码**：恢复上一份 `app` 与 `dist.prev-qqforce`，再重启 `cwfly-api-py`。
- **切勿直接删列**：`User.qqBindRequired` 数据可用于审计/回溯；必须回退表结构时先确认没有依赖它的版本在运行，并先备份。

## 5. 常见问题

- **新用户注册后没有强制**：确认 `QQ_BIND_ENABLED=true` 且 `QQ_BIND_REQUIRE_NEW_USERS=true` 并已 `--update-env`；检查注册响应 `user.qqBindRequired === true`。
- **老用户也被要求绑定**：检查是否开启了 `QQ_BIND_ENFORCE=true`；该开关与“新用户强制”相互独立。
- **管理员被拦截**：管理员（`rating>=8` 且具备权限）在门禁中豁免；若仍被拦截，检查 token 权限字段与 `binding_gate` 的管理员判定。
- **解绑后仍显示已绑定**：前端刷新页面/store 状态；核对 `qq_bindings` 是否已删除及 `User.qq` 是否被镜像清空。
- **绑定接口 403/503**：`/api/internal/qq/bind` 仅允许本机且需 `X-API-Key`；`QQ_BIND_ENABLED=false` 时发码/绑定接口返回 503。

## 6. 相关文件

- 迁移：`backend-py/migrations/20270102_qq_force_bind.sql`
- 后端：`backend-py/app/routers/admin.py`、`backend-py/app/services/qq_binding.py`、`backend-py/app/core/binding_gate.py`、`backend-py/app/services/users.py`、`backend-py/app/routers/auth.py`
- 前端：`frontend/src/views/admin/Users.vue`、`frontend/src/views/admin/utils/qqStatus.js`、`frontend/src/views/auth/RegisterSuccess.vue`、`frontend/src/views/auth/BindRequired.vue`、`frontend/src/router/index.js`
- 测试：`backend-py/tests/test_qq_force_bind.py`、`backend-py/tests/test_admin_users_qq.py`、`frontend/src/views/admin/__tests__/qqStatus.test.js`、`frontend/src/views/admin/__tests__/UsersQq.test.js`
