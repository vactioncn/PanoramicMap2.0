# 任务全景图 · 自托管版

一个可视化的任务管理全景图。**纯 Python 标准库 + SQLite**，零第三方依赖，适合在公司内网服务器上跑给小团队自用。

## 包含什么

| 文件 | 作用 |
|---|---|
| `server.py` | 后端服务（HTTP 接口 + 登录鉴权 + 账户管理 + 数据读写），纯标准库 |
| `index.html` | 全景图主页面（前端） |
| `login.html` | 登录页 |
| `data.json` | **初始种子数据**：首次启动时灌入数据库，之后不再读取 |
| `data.db` | 运行时自动生成的 SQLite 数据库（账户 + 全景图数据），**已加入 .gitignore** |

## 一、本地 / 服务器上运行

只要机器上有 **Python 3**（基本都自带），不用装任何东西：

```bash
cd 项目目录
python3 server.py            # 默认端口 8000
# 或指定端口：
python3 server.py 8080
# 或用环境变量：
PORT=8080 python3 server.py
```

启动后访问 `http://服务器IP:端口/`，会跳转到登录页。

**首次启动**会自动：
1. 创建默认管理员账号 **`admin` / `admin`**（控制台会打印提示）——请登录后第一时间在「设置 ⚙ → 账户管理」里改密码或新建账号；
2. 把 `data.json` 的内容作为初始数据写入数据库。

## 二、账户管理

- 登录后点右上角 **齿轮 ⚙ → 账户管理**（仅管理员可见）。
- 可以：新增账号、删除账号、重置密码、设置/取消管理员。
- 安全限制：不能删除当前登录账号、必须至少保留一名管理员。

## 三、数据存储与备份

- 所有数据都在 **一个文件 `data.db`** 里（SQLite）。
- **备份 = 拷贝这个文件**。例如每天定时：
  ```bash
  cp data.db backup/data-$(date +%F).db
  ```
- 想换机器迁移：把整个目录（含 `data.db`）拷过去即可。
- 页面里仍保留 **导出 / 导入 JSON** 按钮，可随时手动导出一份数据快照。

> 全景图数据每次编辑后会**自动保存到服务器**（防抖约 0.7 秒），无需手动点保存。

## 四、让它常驻后台（开机自启）

### 方式 A：systemd（Linux 服务器，推荐）

新建 `/etc/systemd/system/task-landscape.service`：

```ini
[Unit]
Description=Task Landscape
After=network.target

[Service]
WorkingDirectory=/opt/task-landscape          # 改成你的项目路径
ExecStart=/usr/bin/python3 server.py 8000
Restart=always
User=www-data                                  # 改成合适的用户

[Install]
WantedBy=multi-user.target
```

然后：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now task-landscape
sudo systemctl status task-landscape
```

### 方式 B：nohup（最简单，临时用）

```bash
nohup python3 server.py 8000 > server.log 2>&1 &
```

## 五、（可选）配 HTTPS

如果要从外网访问，建议在前面挂一层反代自动配证书。最省心的是 **Caddy**，一个 `Caddyfile`：

```
你的域名 {
    reverse_proxy 127.0.0.1:8000
}
```

然后 `caddy run`，证书会自动申请和续期。
此时建议给 `server.py` 设环境变量 `FORCE_SECURE_COOKIE=1`，让会话 Cookie 仅走 HTTPS。

## 接口一览（前端已对接，了解即可）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/login` | 登录 `{username, password}` |
| POST | `/api/logout` | 退出 |
| GET | `/api/me` | 当前登录用户 |
| GET | `/api/state` | 读取全景图数据 |
| POST | `/api/state` | 保存全景图数据 |
| GET | `/api/users` | 账户列表（管理员） |
| POST | `/api/users` | 新增账户（管理员） |
| POST | `/api/users/<id>/update` | 改密码 / 设管理员 |
| POST | `/api/users/<id>/delete` | 删除账户（管理员） |
