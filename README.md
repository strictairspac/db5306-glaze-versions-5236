# 瓷汀工场·釉料版次留存

以活跃快照低水位计算可见版本和可安全清理的历史版本。面向演示数据和本地复现，场景、操作剧本和业务边界见 [BUSINESS.md](BUSINESS.md)。

## 业务模块

- 配方版本
- 读快照
- 回收预检
- 留存批单
- 旧库备份恢复（误删档案找回）

## 旧库备份恢复

质检从旧库备份找回误删的釉料档案，恢复过程与新库在用业务物理隔离：

- 恢复数据只写入 `restore_*` 表，不触碰在用档案与执行队列；恢复期间新库照常收单。
- 撞号的在用档案与恢复件各按原号查：在用件仍在原模块，恢复件经「按旧库编号追溯」并列展示。
- 按备份 `scope` 记载的范围核对四类记录：恢复档案、预检、已签证据、签署记录。
- 每条记录按与证据相同的口径（UTF-8、键排序、无多余空格的 JSON 取 SHA-256）现场复算校验码，并校验证据→档案、签署→证据、预检→档案关系。
- 范围、校验码、关系全部相符才整批写入开放查阅目录，可按旧库编号追溯；缺件或对不上则置「待补齐」，不开放任何条目。
- 原始备份包随批次暂存：核对中断后仅凭已收到的备份即可续跑；同一份备份（备份号或整包摘要相同）重复提交返回原批次，重试核对不重复入库。
- 旧库未完成的预检写入 `restore_prechecks` 仅作历史，标记 `finished=no`，不进入新库执行队列、不出现在开放目录。

恢复接口（均需登录；接收与核对限经办员）：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/restore/sample` | 取一份可直接录入的演示备份 |
| GET | `/restore/batches` | 恢复批次列表 |
| POST | `/restore/batches` | 接收备份（结构非法 422，重复幂等） |
| POST | `/restore/batches/{id}/verify` | 发起/续跑核对，可安全重试 |
| GET | `/restore/batches/{id}` | 批次与逐记录核对明细 |
| GET | `/restore/catalog` | 仅已开放批次的查阅目录 |
| POST | `/restore/lookup` | 按旧库编号追溯（含撞号并列） |

## 本地运行

```sh
cp -n .env.example .env
docker compose up -d --build --wait
```

- 工作台 `http://127.0.0.1:18295`
- FastAPI 文档 `http://127.0.0.1:19295/docs`
- MySQL 8.0 端口 `127.0.0.1:17795`，账号 `app`，演示库 `workflow`
- `docker compose exec -T backend python -m scripts.seed_demo` 手动重跑演示数据
- `docker compose logs -f backend worker` 查看运行情况
- `docker compose down` 停容器并保留演示卷

### 演示账号

统一密码 `Demo-Walkthrough-2026`。

| 账号 | 角色 | 能执行的操作 |
|---|---|---|
| `operator` | 经办员 | 读取档案、创建实验输入、提交执行、导出结果 |
| `reviewer` | 复核员 | 读取、导出和签署结果 |
| `viewer` | 观察员 | 读取、导出已有结果 |

`SEED_DEMO=true` 启动时生成账号与一个业务样例。工作台新建档案会预填样例。可编辑表单中的数值、文本和结构化 JSON 后提交。业务说明中的原始文件是上游示例，演示数据通过表单录入。角色枚举位于后端 `src/constants/workflow.py` 与前端 `src/constants/workflow.js`。执行状态枚举也位于这两个文件，使用于队列、列表和执行详情。证据校验码是报告 JSON 按 UTF-8、键排序且省略多余空格序列化后的 SHA-256。

## 工程结构

| 服务 | 实现 |
|---|---|
| frontend | Nginx 与原生 HTML、CSS、JavaScript |
| backend | Python 3.11、FastAPI、SQLAlchemy |
| worker | Python 持久队列执行与 Redis 唤醒信号 |
| db | MySQL 8.0，持久卷保存档案、执行、证据及审计 |
| redis | Redis 7，追加日志卷保存队列唤醒信号 |

编辑 `backend/src/services/domain.py` 可修改试算方法与业务表单说明。API 路由、数据定义和页面位于 `backend/src/routes/`、`backend/src/models/` 与 `frontend/src/pages/`。开发时更新源文件后重新构建对应服务。

### 本地验证（无需 Docker）

`devtest/` 下提供两套独立验证脚本，使用系统临时目录的 SQLite 库，以 `python -I` 隔离运行：

```sh
python3 -I devtest/verify_restore.py        # 领域与持久化：开放/待补齐/幂等/中断续跑/撞号
python3 -I devtest/verify_restore_http.py   # HTTP 端到端：权限、路由、审计与完整恢复流程
```

`.env.example` 提供 `FRONTEND_PORT`、`BACKEND_PORT`、`DB_PORT`、`DB_PASSWORD`、`AUTH_KEY` 、`SEED_DEMO` 与 `NETWORK_SUBNET`。修改 `NETWORK_SUBNET` 可避开本机现有容器网段。所有发布的端口绑定本机回环地址。接入独立部署前需配置自己的凭据并按业务范围做独立验收。

[MIT License](LICENSE)
