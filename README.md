# 数据库实例管理系统

对应笔试题「方案 A：数据库实例管理」。Django + DRF + Celery 实现，覆盖题目要求的五个考点：

1. 多表模型：部门 → 集群 → 数据库实例
2. CRUD 接口 + 实例连通性探测 API（TCP 端口可达）
3. 每 12 小时随机轮换实例密码，加密记录
4. 每天 00:00 按部门 + 集群维度统计实例数量入库
5. 中间件统计每个请求耗时

## 技术栈

| 组件 | 版本 | 用途 |
|---|---|---|
| Django | 5.0.14 | Web 框架 |
| djangorestframework | 3.16.1 | REST 接口 |
| django-filter | 24.3 | 列表过滤 |
| Celery | 5.6.3 | 周期任务 |
| cryptography | 49.0.0 | 字段级加密（Fernet） |
| SQLite | 内置 | 默认存储，可切 PostgreSQL |

## 目录结构

```
db_instance_manager/
├── config/                 # 项目配置
│   ├── settings.py         # 环境变量驱动的配置
│   ├── celery.py           # Celery 应用与 beat 调度
│   └── urls.py
├── core/
│   ├── models.py           # Department / Cluster / DBInstance / 轮换日志 / 日统计
│   ├── fields.py           # EncryptedTextField：写入加密、读取解密
│   ├── crypto.py           # Fernet 封装
│   ├── services.py         # TCP 探测、密码生成
│   ├── serializers.py
│   ├── views.py            # CRUD + probe / rotate / aggregate
│   ├── tasks.py            # 两个周期任务
│   ├── middleware.py       # 请求耗时统计
│   ├── management/commands/seed_demo.py
│   └── tests/              # 26 个单元测试
├── requirements.txt
├── .env.example
└── README.md
```

## 快速开始

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# 生成并填入加密密钥
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

python manage.py migrate
python manage.py seed_demo          # 造 3 部门 / 4 集群 / 8 实例
python manage.py runserver
```

打开 http://127.0.0.1:8000/api/ 可浏览全部接口。

### 启动周期任务

```bash
redis-server                        # 或用已有 Redis
celery -A config worker -l info
celery -A config beat -l info
```

没有 Redis 也能验证任务逻辑：`.env` 里设 `CELERY_TASK_ALWAYS_EAGER=true`，任务会同步执行。

## 接口清单

| 方法 | 路径 | 说明 |
|---|---|---|
| GET/POST | `/api/departments/` | 部门列表 / 新建 |
| GET/PUT/PATCH/DELETE | `/api/departments/{id}/` | 部门详情 |
| GET/POST | `/api/clusters/` | 集群列表 / 新建 |
| GET/PUT/PATCH/DELETE | `/api/clusters/{id}/` | 集群详情 |
| GET/POST | `/api/instances/` | 实例列表 / 新建 |
| GET/PUT/PATCH/DELETE | `/api/instances/{id}/` | 实例详情 |
| POST | `/api/instances/{id}/probe/` | **探测连通性** |
| POST | `/api/instances/{id}/rotate-password/` | **手动轮换密码**（明文仅本次返回） |
| GET | `/api/instances/{id}/rotation-logs/` | 轮换历史 |
| GET | `/api/stats/daily/` | 每日统计查询（可按日期/部门/集群过滤） |
| POST | `/api/stats/daily/aggregate/` | 手动触发统计（可传 `{"stat_date": "2026-12-01"}`） |

列表接口统一支持 `?search=`、`?ordering=`、`?page_size=`，以及按外键过滤。

### 示例

```bash
# 探测
curl -X POST http://127.0.0.1:8000/api/instances/1/probe/
# {"instance_id":1,"host":"127.0.0.1","port":3306,"reachable":false,
#  "latency_ms":0.18,"error":"连接被拒绝，端口未监听","probed_at":"..."}

# 手动轮换
curl -X POST http://127.0.0.1:8000/api/instances/1/rotate-password/
# {"instance_id":1,"password":"*nhNg!3F&g1wauLb=L+Yzk9F","password_rotated_at":"...",
#  "notice":"明文仅本次返回，请立即保存到密码管理系统"}

# 触发统计
curl -X POST http://127.0.0.1:8000/api/stats/daily/aggregate/ -H 'Content-Type: application/json' -d '{}'
# {"stat_date":"2026-12-11","rows_written":4,"rows_replaced":0}
```

## 五个考点怎么实现的

### 1. 多表模型

```
Department 1 ── n Cluster 1 ── n DBInstance
```

- `Cluster.department` 用 `PROTECT`：部门下还有集群时禁止删除，接口返回 409 而不是 500
- `DBInstance` 对 `(host, port)` 加唯一约束，避免同一实例重复登记
- 实例还记录 `role`（master/slave）、`status`、`last_probe_at`、`last_probe_ok`、`password_rotated_at`

### 2. CRUD + 探测 API

`services.probe_tcp()` 用 `socket.create_connection` 做三次握手，超时 3 秒，返回可达性、耗时、失败原因：

- `ConnectionRefusedError` → 「连接被拒绝，端口未监听」
- `socket.timeout` → 「连接超时」
- `gaierror` → 「域名解析失败」
- 其他 `OSError` → 原始错误信息

探测结果会回写实例的 `last_probe_at` / `last_probe_ok`，列表页能直接看到实例当前是否可达。

### 3. 密码轮换 + 加密记录

- Celery beat `crontab(minute=0, hour="*/12")`，每 12 小时全量轮换
- 新密码用 `secrets.choice` 生成 24 位（字母 + 数字 + 符号），不是 `random`
- 落库走 `EncryptedTextField`：`get_prep_value` 加密、`from_db_value` 解密，业务代码拿到的始终是明文
- 每次轮换写一条 `PasswordRotationLog`，**只记录时间、触发方式、结果，不记录密码本身**
- 直接查库看到的是 `fernet:v1:gAAAAA...` 密文，这一点在测试里用原生 SQL 断言过

### 4. 每日统计

`crontab(minute=0, hour=0)` 触发 `aggregate_daily_instance_stats()`：

- 按 `cluster__department` + `cluster` 聚合 `Count("id")`
- **幂等**：同一日期先删后插，重跑不会产生重复行；表上还有 `(stat_date, department, cluster)` 唯一约束兜底
- 支持传 `stat_date` 补跑历史某天，日期格式非法会抛 `ValueError`

### 5. 请求耗时中间件

```python
class RequestTimingMiddleware:
    def __call__(self, request):
        start = time.perf_counter()
        try:
            response = self.get_response(request)
        finally:
            duration_ms = (time.perf_counter() - start) * 1000
            # 日志 + 慢请求告警 + 可选落库
        response["X-Request-Duration-Ms"] = f"{duration_ms:.2f}"
        return response
```

- 每个响应带 `X-Request-Duration-Ms` 头
- 超过 `REQUEST_TIMING_SLOW_MS`（默认 500ms）打 WARNING 日志
- 异常请求也会记录，`finally` 保证不丢
- `REQUEST_TIMING_PERSIST=true` 时额外落 `RequestTimingLog` 表，默认关闭——高频写库会拖慢主链路，这个开关是故意的

## 设计取舍

| 问题 | 选择 | 原因 |
|---|---|---|
| 加密字段能否查询 | 不能 | Fernet 是随机 IV，同一明文每次密文不同，等值查询无意义。需要按密码检索应改用哈希 |
| 明文密码怎么交付 | 只在手动轮换接口返回一次 | 定时任务不返回、日志不打印、序列化器 `write_only` |
| 统计任务重跑 | 先删后插 | 幂等优先，统计量小，删除成本可忽略 |
| 中间件是否落库 | 默认关闭，可开关 | 观测性不该拖累主链路 |
| 数据库 | 默认 SQLite | 零依赖开箱即跑；`.env` 切 `DB_ENGINE=postgres` 即用 PostgreSQL |

## 测试

```bash
python manage.py test core.tests -v 2
```

26 个用例，覆盖：

- 加密往返（含原生 SQL 断言密文）、`repr` 不泄露密码
- TCP 探测可达 / 不可达
- 部门 / 集群 / 实例 CRUD、重复 `(host, port)` 拒绝、`PROTECT` 删除返回 409
- 接口响应不含明文密码
- 轮换任务全量生效、日志不含明文
- 统计任务按部门+集群聚合、幂等、反映实例变化、指定日期、非法日期
- 中间件响应头、慢请求告警、落库开关、异常路径

## 生产环境还需补的

1. `FIELD_ENCRYPTION_KEY` 必须放 KMS / Vault，不能和数据库同机
2. 接口目前无鉴权，生产需接 SSO 或 JWT，并按部门做数据隔离
3. 探测任务应改为异步批量执行，避免接口阻塞
4. 轮换后要通知下游应用，实际系统需要配置中心联动
