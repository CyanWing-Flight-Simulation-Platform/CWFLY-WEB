# CWFLY-WEB · 青翼模拟飞行连飞平台

[![Frontend CI](https://github.com/CyanWing-Flight-Simulation-Platform/CWFLY-WEB/actions/workflows/frontend-ci.yml/badge.svg)](https://github.com/CyanWing-Flight-Simulation-Platform/CWFLY-WEB/actions/workflows/frontend-ci.yml)
[![License: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue.svg)](LICENSE)
[![Website](https://img.shields.io/badge/website-cwflysim.cn-0b7285)](https://www.cwflysim.cn)

[![Vue 3](https://img.shields.io/badge/Vue-3-42b883?logo=vuedotjs&logoColor=white)](https://vuejs.org/)
[![Vite](https://img.shields.io/badge/Vite-5-646CFF?logo=vite&logoColor=white)](https://vitejs.dev/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![MySQL](https://img.shields.io/badge/MySQL-8-4479A1?logo=mysql&logoColor=white)](https://www.mysql.com/)
[![Redis](https://img.shields.io/badge/Redis-5-DC382D?logo=redis&logoColor=white)](https://redis.io/)

CWFLY（青翼模拟飞行连飞平台）的社区门户与连飞平台，包含对外站点、登录后工作台、管理后台，以及配套的 Python API 服务。

本仓库是独立部署仓，包含：

- `frontend/`：Vue 3 + Vite 单页应用
- `backend-py/`：FastAPI + SQLAlchemy async + MySQL + Redis 后端
- `docs/`：前端架构与测试文档

> 线上站点：<https://www.cwflysim.cn>
>
> 关联项目：FSD 连飞服务器、管制中心、QQ 机器人、文档站（均为独立仓库）。

## 快速开始

### 环境要求

- Node.js 18+（推荐 20 / 22 LTS）
- Python 3.12
- MySQL 8.x
- Git LFS（背景图、飞机模型等资源使用 LFS）

```bash
git lfs install
git clone https://github.com/CyanWing-Flight-Simulation-Platform/CWFLY-WEB.git
cd CWFLY-WEB
```

### 前端

```bash
cd frontend
npm ci
npm run dev
```

访问 <http://localhost:5173>。

生产构建与本地预览：

```bash
npm run build     # 输出 frontend/dist/
npm run preview   # 默认 http://localhost:4173
```

### 后端（本地联调）

```bash
cd backend-py
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

在 `.env` 中至少配置：

- `DATABASE_URL`：MySQL 连接串
- `JWT_SECRET`：至少 32 字符的随机密钥
- `SMTP_*`：邮箱验证码 / 通知所需
- `CORS_ORIGIN`：本地开发的前端地址

启动：

```bash
uvicorn app.main:app --host 127.0.0.1 --port 3001 --reload
```

### 端口说明

前端开发代理当前指向 `http://localhost:3000`，后端示例配置默认端口为 `3001`。联调时任选一种方式：

1. 后端改到 `3000`：`uvicorn app.main:app --port 3000`，或修改 `.env` 的 `PORT`；
2. 或把 `frontend/vite.config.js` 中的代理目标改为 `3001`。

前端代理覆盖 `/api`、`/uploads`、`/socket.io`，修改后重启 `npm run dev`。

## 功能

| 模块 | 能力 |
|---|---|
| 门户 / 仪表盘 | 首页展示、公告、活动报名、连飞状态、个人统计、签到 |
| 在线地图 | 高德 2D + Mapbox GL 3D 地球 + three.js 飞机模型；实时机组/管制、航迹、管制边界、气象雷达、航迹回放 |
| 航图与机场 | 机场详情、跑道与频率、METAR/TAF 多源查询、航图 PDF 预览 |
| 飞行计划 | 官网提交/编辑、FSD 同步、计划锁定、呼号校验、共享链接 |
| 培训与社区 | 培训考试、课程题库、知识库、通知、积分/成就/排行榜 |
| 申请与工单 | 管制员/职员申请、工单中心、投诉反馈 |
| 管理后台 | 用户与权限、审批、内容审核、审计/登录/网络日志、系统配置、IP/设备封禁 |
| 账户 QQ 绑定 | 新注册用户强制进 QQ 群并提交验证码绑定；老用户门禁可选；后台用户管理查看脱敏 QQ 状态并解绑（写审计） |

访问层级：公开页 → 登录后工作台（`AppLayout`）→ 管理后台（`/admin/*`，按 rating 与细分权限控制）。

## 技术栈

| 层 | 技术 |
|---|---|
| 前端 | Vue 3、Vite、Vue Router、Pinia、Axios、Socket.IO Client |
| 地图 / 可视化 | 高德 JSAPI、Mapbox GL JS、three.js、pdf.js、Chart.js |
| 后端 | Python 3.12、FastAPI、SQLAlchemy 2 async、asyncmy、Alembic、MySQL |
| 实时 / 任务 | Socket.IO、Redis、后台定时任务 |
| 部署 | Nginx、PM2、静态资源直出 |

前端为纯 JavaScript 项目，没有 TypeScript 构建步骤。

## 项目架构

本节说明系统组成、运行时边界与关键数据流，不展开目录树（目录结构见下一节）。

### 系统总览

```mermaid
flowchart LR
  subgraph Client["浏览器"]
    SPA["Vue 3 SPA<br/>Router / Pinia / Axios / Socket.IO"]
    MAP["地图与可视化<br/>高德 / Mapbox / three.js"]
  end

  subgraph Edge["接入层"]
    NGINX["Nginx<br/>TLS / 静态资源 / 反向代理"]
  end

  subgraph App["应用层"]
    API["FastAPI API<br/>cwfly-api-py :3001"]
    SOCK["Socket.IO<br/>同进程 ASGI"]
    WORKER["后台 Worker<br/>cwfly-worker-py"]
    RELAY["UDP 语音中继<br/>独立进程"]
  end

  subgraph Data["数据层"]
    MYSQL[("MySQL 8<br/>主数据")]
    REDIS[("Redis<br/>可选共享状态")]
    FILES["本地磁盘<br/>uploads / 备份"]
  end

  subgraph External["关联系统"]
    FSD["FSD 连飞服务器<br/>独立仓库"]
    EXT["SMTP / 地图 / 气象 / OAuth"]
  end

  SPA -->|HTTPS| NGINX
  MAP -->|瓦片 / 气象| EXT
  NGINX -->|静态 dist| SPA
  NGINX -->|/api /uploads| API
  NGINX -->|/socket.io| SOCK
  API --> MYSQL
  API --> REDIS
  API --> FILES
  API -->|FSD Token / whazzup| FSD
  API -->|语音控制面| RELAY
  API --> EXT
  WORKER --> MYSQL
  WORKER --> REDIS
  WORKER --> FILES
  WORKER -->|轮询 / 备份| FSD
```

### 分层职责

| 层 | 职责 | 关键边界 |
|---|---|---|
| 浏览器 SPA | 公开门户、登录后工作台、管理后台；路由守卫、Pinia 状态、Axios 业务请求、Socket.IO 实时通道、地图/航图/3D 可视化 | 不直接访问 MySQL/Redis；所有业务写入经 `/api`，实时事件经 `/socket.io` |
| Nginx 接入 | TLS 终止、静态站点与 `dist/assets` 直出、`/api` 与 `/uploads` 反代、`/socket.io` WebSocket 升级、限流/安全头 | 静态资源与 API 同源；前端不需要跨域访问 API |
| FastAPI API | 认证与权限（JWT、角色/评级、二次验证）、业务路由、服务层规则、审计、上传校验、限流/WAF/CSRF、Socket.IO 事件 | 服务端是身份与业务状态的唯一权威；客户端提交的 cid/username 不直接采信 |
| 后台 Worker | 定时 whazzup 生成、FSD 状态轮询、在线/登录/安全事件清理、数据库与指纹备份、缓存预热 | 生产环境 API 进程设置 `BACKGROUND_JOBS=0`，定时任务由独立 worker 承载，避免多 worker 重复执行 |
| 数据层 | MySQL 8 保存用户、权限、飞行计划、内容、审计与业务数据；Redis 用于可选的跨进程共享状态；本地磁盘保存上传与备份 | Redis 未配置时相关能力回退到进程内实现，适合单实例/本地开发；多 worker 部署建议启用 |
| 关联系统 | FSD 连飞服务器、UDP 语音中继、ATC 中心、QQ 机器人、文档站、邮件与地图/气象/第三方认证 | 均为独立仓库或进程，通过 API、whazzup、短时 Token 与受控端口集成；本仓库只负责平台 API 与前端 |

### 关键数据流

1. **HTTP 业务请求**：浏览器 → Nginx → FastAPI 中间件链 → 路由 → 服务层 → MySQL/Redis → 统一 JSON 响应。登录态使用 JWT 会话（滑动续签，可能通过 `X-Renewed-Token` 返回新 token）；写操作经过 CSRF、限流、WAF 与业务权限校验。
2. **实时通道**：Socket.IO 握手经 Nginx 升级到 API 同进程的 ASGI Socket.IO；服务端校验 token 后把身份写入 socket session，在线状态与 `fsd:update`、活动房间消息写入/广播。多 worker 时配置 `SOCKETIO_REDIS_URL` 使用 Redis manager 共享状态。
3. **飞行计划与 FSD**：前端经 `/api/flightplans` 创建/修改计划，API 写入 MySQL 并与 FSD 管理接口同步；FSD 侧生成 whazzup 快照，worker 定时轮询并广播在线状态。FSD 登录使用短时 `/api/auth/fsd-token` 凭据，不在客户端保存长期 FSD 口令。
4. **语音**：API 的 `/api/voice` 控制面负责鉴权、频道与 UDP 中继地址/Token 下发；实际音频由客户端直连独立 UDP 语音中继进程，不经过 HTTP API，避免语音流量挤占业务请求。
5. **上传与文件**：头像、海报等上传经 API 扩展名/MIME/大小校验后落本地磁盘，仅安全子目录由 API 静态暴露；会议文档解析入库，不作为可直接访问的静态页面，降低同源存储型 XSS 风险。
6. **后台任务**：worker 周期生成 whazzup、轮询 FSD、清理过期在线/安全/登录记录并执行备份；API 只读取结果，不在每个请求中重复计算。

### 部署拓扑

- 生产环境由 Nginx + PM2 编排：Nginx 直出 `dist/`，`/api`、`/socket.io`、`/uploads` 转发到本机 `127.0.0.1:3001` 的 FastAPI ASGI 服务。
- `cwfly-api-py` 承载 HTTP 与 Socket.IO；`cwfly-worker-py` 承载定时任务；FSD、UDP 语音中继、ATC 中心、BOT、文档站作为独立进程/仓库运行。
- 更新包与客户端下载文件作为 `/update` 静态资源发布；主站与 ATC/文档站共用一台边缘 Nginx，按域名与路径隔离。

## 目录结构

```text
CWFLY-WEB/
├── frontend/                 # Vue 3 前端
│   ├── src/
│   │   ├── api/              # Axios 实例与业务 API
│   │   ├── components/       # 基础组件、布局、地图组件
│   │   ├── composables/      # 组合式业务逻辑
│   │   ├── router/           # 路由与权限守卫
│   │   ├── store/            # Pinia 状态
│   │   ├── styles/           # tokens/base/dark/mobile 等分层样式
│   │   ├── utils/            # JWT、Socket、主题、PoW 等工具
│   │   └── views/            # 业务页面
│   ├── public/               # 不打包的静态资源（背景、模型、vendor）
│   ├── vite.config.js        # 别名、代理、分包
│   └── package.json
├── backend-py/               # FastAPI 后端
│   ├── app/                  # 路由、服务、中间件、Socket、任务
│   ├── alembic/              # 数据库迁移（baseline）
│   ├── deploy/               # 后端部署脚本
│   └── .env.example
├── docs/                     # 架构与测试文档
├── .github/workflows/        # 前端 CI
├── CONTRIBUTING.md
├── CHANGELOG.md
├── CLA.md
└── LICENSE
```

## 开发与质量

```bash
cd frontend

npm run test        # Vitest 单元测试
npm run test:watch  # 单元测试 watch
npm run lint        # ESLint（0 warning）
npm run build       # 生产构建
```

- `npm run dev` 已为大型地图页面设置 4 GB Node 堆；内存不足时可提高 `NODE_OPTIONS`。
- CI 在 `frontend/` 变更时执行 `npm ci → test → lint → build`，Node 22/24 双版本。
- 提交前建议至少跑一遍 `npm run lint` 和 `npm run build`。

## 环境变量

前端使用 Vite 构建期变量，模板见 `frontend/.env.example`：

```bash
# 复制为 .env.local（本地）或 .env.production（生产），不要提交真实值
VITE_MAPBOX_TOKEN=
VITE_OWM_KEY=
```

| 变量 | 说明 | 缺失时 |
|---|---|---|
| `VITE_MAPBOX_TOKEN` | Mapbox GL 3D 地球 / 卫星底图 | 3D 地图不可用，可切高德 2D |
| `VITE_OWM_KEY` | OpenWeatherMap 气象雷达图层 | 雷达图层加载失败 |

注意：

- `.env`、`.env.*` 已被忽略；环境变量修改后必须重新构建才会生效。
- 高德 JSAPI Key 目前在源码中配置，需在高德控制台配置域名白名单。
- 后端环境变量与迁移说明见 [`backend-py/README.md`](backend-py/README.md)。

## 构建与部署

### 构建

```bash
cd frontend
npm ci
npm run build
```

产物位于 `frontend/dist/`，其中 `index.html` 和带 hash 的 `assets/` 可直接由 Nginx 静态返回。

### 部署流程

生产拓扑：`dist/` 上传到服务器 `/opt/cwfly/frontend/dist`，Nginx 静态直出；`/api`、`/socket.io`、`/uploads` 反代到本机后端。

```bash
# 1. 本地构建并打包
cd frontend
npm ci
npm run build
tar -czf /tmp/cwfly-frontend-dist.tgz -C dist .

# 2. 上传（<server> 按运维登记填写）
scp /tmp/cwfly-frontend-dist.tgz root@<server>:/tmp/

# 3. 服务器：备份后增量覆盖
ssh root@<server> '
  cd /opt/cwfly/frontend &&
  cp -a dist "dist.bak-$(date +%Y%m%d-%H%M%S)" &&
  tar -xzf /tmp/cwfly-frontend-dist.tgz -C dist &&
  nginx -t && nginx -s reload
'

# 4. 验证
curl -sI https://www.cwflysim.cn/ | head -n 3
```

**部署纪律：**

1. `dist/` 必须增量覆盖，不要 `rm -rf dist`：旧页面仍可能请求旧 hash 资源。
2. 前端发布不需要重启后端；后端变更只重启 `cwfly-api-py`，禁止 `pm2 restart all`。
3. 静态资源有长缓存，替换图片请换文件名。
4. 先 `nginx -t` 再 `reload`；回滚时恢复上一份 `dist.bak-*`。

## 安全设计

- JWT 登录态 + 活跃滑动续签；登出/改密后旧 token 可失效。
- 设备指纹、登录失败锁定、IP/设备封禁与限流。
- 新 IP 登录触发邮箱二次验证；邮箱验证码与登录挑战均一次性使用。
- 登录挑战绑定 CID + IP，防止仅凭 CID + 验证码直接换取 token。
- 邮箱验证码按 `register` / `login` / `reset` / `bind` 用途隔离，数据库不可用时返回 503。
- 管理操作、登录与网络访问保留审计日志。
- 新注册账号可被标记为必须完成 QQ 群验证码绑定；未绑定时业务 API 返回 `403 bind_required`（管理员豁免），管理后台只展示脱敏 QQ 并记录解绑审计。

## 常见问题

**Q：发布后用户白屏 / 控制台 404？**

A：通常是整体替换了 `dist/`，旧 hash 资源被删除。按增量覆盖重新发布，用户强刷即可恢复。

**Q：新用户注册后为什么不能直接进入站内？**

A：当 `QQ_BIND_REQUIRE_NEW_USERS=true` 时，新注册账号带有 `qqBindRequired=1`，需要先进入 QQ 群并通过机器人发送验证码完成绑定；绑定前访问业务页面会被引导至 `/register/success`，业务 API 返回 `403 bind_required`。管理员关闭该开关并刷新/重新登录后可按原流程进入。

**Q：本地接口 404 / 登录失败？**

A：检查后端是否启动，以及前端代理 `3000` 与后端端口 `3001` 是否一致（见「端口说明」）。

**Q：在线地图空白或缺少 3D？**

A：检查 `VITE_MAPBOX_TOKEN`、高德 Key 域名白名单；3D 不可用时可切高德 2D。

**Q：登录后很快被踢回登录页？**

A：检查 `/api/auth/refresh`、`localStorage.cw_last_active` 以及服务器时间；超过活跃窗口会要求重新登录。

**Q：`npm ci` 很慢或内存不足？**

A：可临时使用 `npm ci --registry=https://registry.npmmirror.com`；OOM 时提高 `NODE_OPTIONS=--max-old-space-size=8192`。

**Q：`public/` 下为什么有大文件？**

A：背景图、`.glb` 飞机模型和地图 vendor 文件均为运行期按需加载；部分资源使用 Git LFS。

## 文档

| 文档 | 内容 |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | 前端架构、路由守卫、布局、状态、实时 Socket、关键文件索引 |
| [`docs/TESTING.md`](docs/TESTING.md) | 测试 / lint / 构建命令与覆盖范围 |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | 分支策略、提交规范、PR 检查清单、代码约定 |
| [`CHANGELOG.md`](CHANGELOG.md) | 变更记录 |
| [`frontend/docs/performance.md`](frontend/docs/performance.md) | 前端性能与分包记录 |
| [`backend-py/README.md`](backend-py/README.md) | 后端接口、迁移与本地运行 |

## 许可

本项目以 **GNU General Public License v3.0（GPL-3.0）** 开源，详见 [`LICENSE`](LICENSE)。

贡献前请阅读 [`CONTRIBUTING.md`](CONTRIBUTING.md) 与 [`CLA.md`](CLA.md)。

© CWFLY 模拟飞行社区 · <https://www.cwflysim.cn>
