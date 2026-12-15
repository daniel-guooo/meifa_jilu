# 部署指南：把美发记账系统放到云服务器上

这份指南面向**第一次部署服务器**的人，所有命令都可以直接复制粘贴。默认你用的是 **Mac**。

最终效果：

- 国内店里的前台用浏览器打开一个网址（例如 `https://salon.example.com`，或者先用 `http://服务器IP`）就能记账；
- 你在美国用同一个网址也能随时查看；
- 数据每天自动备份，保留 30 天。

---

## 目录

- [方案概览](#方案概览)
- [第 1 步 买服务器](#第-1-步-买服务器)
- [第 2 步 登录服务器](#第-2-步-登录服务器)
- [第 3 步 一键部署](#第-3-步-一键部署)
- [第 4 步 创建登录账号](#第-4-步-创建登录账号)
- [第 5 步 域名和 HTTPS（可选，但强烈推荐）](#第-5-步-域名和-https可选但强烈推荐)
- [第 6 步 日常维护：更新、备份、恢复、日志](#第-6-步-日常维护更新备份恢复日志)
- [常见问题](#常见问题)
- [附录：部署后服务器上的文件](#附录部署后服务器上的文件)
- [参考来源](#参考来源)

---

## 方案概览

### 架构

```
前台浏览器（中国大陆） ─┐
                         ├──>  香港云服务器
你的浏览器（美国）   ────┘      ├─ Caddy（80/443 端口，自动 HTTPS）
                                 │     └─ 转发到 127.0.0.1:8000
                                 ├─ waitress + Flask 应用（systemd 服务 salon，开机自启、崩溃自动重启）
                                 └─ SQLite 数据库 /opt/meifa_jilu/data/salon.db（每天自动备份）
```

### 为什么选「香港」的「轻量应用服务器」？

| 考虑点 | 说明 |
| --- | --- |
| **不用备案** | 服务器放在中国大陆，网站必须先做 ICP 备案（需要大陆身份和材料，耗时数周）。香港机房不属于大陆，**不需要备案**。 |
| **大陆访问快** | 香港离大陆近，前台访问延迟通常比美国机房低得多。美国访问香港也没有问题。 |
| **你在美国也能买** | 用腾讯云/阿里云的**国际站**，邮箱注册 + 美国信用卡即可，购买香港服务器**不需要实名认证**。 |
| **轻量服务器最省心** | 价格固定按月付、控制台简单、自带网页登录终端和防火墙面板，适合小应用。 |
| **够用** | 这个应用很小（一个 Python 进程 + SQLite），最小的套餐就绰绰有余。 |

### 每月大概多少钱？

（价格会变动，以下单页面为准；以下是写作时查到的官方价格页。）

| 平台 | 推荐套餐（香港） | 价格 |
| --- | --- | --- |
| **腾讯云 Lighthouse（推荐）** | Starter：2 核 CPU / 2 GB 内存 / 40 GB SSD / 20 Mbps / 每月 512 GB 流量 | **约 6 美元/月**（Linux） |
| 阿里云 Simple Application Server | 最小 Linux 套餐 1 核 / 0.5 GB 内存 / 20 GB SSD / 4 Mbps / 每月 1 TB 流量 | 约 3.5 美元/月起（官方价格页未单独列出香港价格，以购买页为准） |

> 建议：选 **腾讯云香港 2核2G 那档（约 6 美元/月）**。阿里云 0.5 GB 内存的最便宜套餐装依赖时可能偏紧，如果用阿里云，建议选 **1 GB 内存或以上**的套餐（价格以购买页为准）。
>
> 另外，如果买域名（第 5 步，可选），每年还有一笔域名费用，以注册商页面为准。

本指南以**腾讯云国际站**为例，阿里云的步骤几乎一样，差异处会单独说明。

---

## 第 1 步 买服务器

### 1.1 注册国际站账号

> ⚠ 一定要用**国际站**，不要用中国站（cloud.tencent.com / aliyun.com）。中国站需要大陆实名认证。

**腾讯云国际站：** <https://www.tencentcloud.com>

1. 点右上角 **Sign Up**，选择**邮箱注册**，账号类型选 **Individual（个人）**，地区选 **United States**。
2. 填邮箱、密码，输入邮件里的验证码，完成注册。
3. 进入 **Billing Center（费用中心）→ Payment Method → Add Payment Method**，添加信用卡（Visa / Mastercard / AMEX 等均可）。
   - 绑卡时会有一笔约 1 美元的预授权，之后会退回。
   - 不支持虚拟卡/礼品卡；卡需要开通境外（国际）交易。
4. 国际站个人账号**一般不需要身份认证**即可购买香港服务器。

**阿里云国际站：** <https://www.alibabacloud.com>

1. **Sign In → Register**，账号类型选 **Individual**，国家选 **United States**（注册后不能改）。
2. 按提示补全「Complete sign-up」：绑定安全手机/邮箱、**添加付款方式（信用卡或 PayPal）**。不补全的话无法下单。
3. 身份认证只有买**中国大陆地域**的服务时才需要，买香港服务器不需要。

### 1.2 购买服务器（腾讯云 Lighthouse）

1. 登录后打开控制台，搜索 **Lighthouse**（轻量应用服务器），点 **Create（新建）**。
2. 按下表选择：

   | 选项 | 选什么 |
   | --- | --- |
   | Region（地域） | **Hong Kong, China（中国香港）** |
   | Image（镜像） | **System Image（系统镜像）→ Ubuntu Server 24.04 LTS 64bit**（没有就选 22.04 LTS；更新的 LTS 版本如 26.04 也可以）。**不要**选「应用镜像」（如 WordPress、Docker 等）。 |
   | Bundle（套餐） | **Starter 2核 2GB**（最便宜的 Linux 套餐即可） |
   | Login / 密码 | 选「自定义密码」并设置一个强密码，或者先跳过，之后在控制台「重置密码」 |
   | 实例名 | 随便，例如 `salon` |
   | 时长 | 先买 **1 个月**试用，确认国内访问没问题后再续费/买年付 |
   | 自动续费 | 建议勾选，避免忘记续费导致服务器被回收（**数据会丢！**） |

3. 付款，等 1～2 分钟实例状态变为 **Running（运行中）**。
4. 在实例详情页记下 **公网 IP（Public IP）**，例如 `43.1.2.3`。下文都用 `你的服务器IP` 表示。

> 阿里云：控制台搜索 **Simple Application Server**，地域选 **China (Hong Kong)**，镜像选 **系统镜像 → Ubuntu 24.04/22.04**，套餐选 1 GB 内存或以上，其余同上。

### 1.3 打开防火墙端口

轻量服务器的防火墙在**控制台**里，不在服务器系统里。

1. 进入实例详情 → **Firewall（防火墙）** 标签页。
2. 确认有以下规则（没有就点 **Add Rule** 添加），来源都是 `0.0.0.0/0`（所有 IP）、协议 TCP、策略 **允许**：

   | 端口 | 用途 |
   | --- | --- |
   | **22** | SSH 远程登录 |
   | **80** | HTTP 网页（以及 HTTPS 证书申请） |
   | **443** | HTTPS 网页 |

3. **不要**开放 8000 端口（应用只监听本机 127.0.0.1:8000，由 Caddy 对外转发）。

---

## 第 2 步 登录服务器

两种方式任选其一。

### 方式 A：网页终端（最简单，不用装任何东西）

在控制台实例页面点 **Login（登录）**（腾讯云是 OrcaTerm，阿里云是「远程连接」），浏览器里会打开一个黑色终端窗口，直接就能输入命令。

### 方式 B：Mac 终端用 SSH 登录

1. 打开 Mac 上的 **终端（Terminal）**（按 `⌘ + 空格`，输入 `Terminal` 回车）。
2. 输入（把 IP 换成你的）：

   ```bash
   # 腾讯云 Ubuntu 镜像的默认用户名通常是 ubuntu
   ssh ubuntu@你的服务器IP

   # 阿里云 Ubuntu 镜像通常是 root
   ssh root@你的服务器IP
   ```

   > 默认用户名以控制台显示为准。忘记密码可以在控制台「重置密码」。

3. 第一次连接会问 `Are you sure you want to continue connecting (yes/no)?`，输入 `yes` 回车，然后输入密码（输入时屏幕不显示，正常现象）。
4. 看到类似 `ubuntu@VM-xxx:~$` 的提示符就说明登录成功了。

**（可选）以后免密码登录：** 在 **Mac 终端**（不是服务器上）执行：

```bash
# 如果还没有密钥，先生成一个（一路回车即可）
ls ~/.ssh/id_ed25519.pub || ssh-keygen -t ed25519
# 把公钥复制到服务器
ssh-copy-id ubuntu@你的服务器IP
```

**（可选）给服务器起个短名字：** 在 Mac 上编辑 `~/.ssh/config`，加上：

```
Host salon
    HostName 你的服务器IP
    User ubuntu
```

之后 `ssh salon` 就能登录，`scp` 也可以用 `salon:` 代替 `ubuntu@IP:`。

> 下文所有命令，**如果没有特别说明，都是在服务器上执行**。

---

## 第 3 步 一键部署

### 3.1 运行部署脚本

登录服务器后，复制下面**一整行**粘贴执行：

```bash
curl -fsSL https://raw.githubusercontent.com/daniel-guooo/meifa_jilu/main/deploy/setup.sh | sudo bash
```

如果你更习惯先把代码下载下来再运行，也可以这样（效果一样）：

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/daniel-guooo/meifa_jilu.git ~/meifa_jilu
sudo bash ~/meifa_jilu/deploy/setup.sh
```

> 💡 如果你**已经有域名**并且已经设置好了 A 记录（见第 5 步），可以直接带上域名，一步到位开启 HTTPS：
>
> ```bash
> curl -fsSL https://raw.githubusercontent.com/daniel-guooo/meifa_jilu/main/deploy/setup.sh | sudo DOMAIN=salon.example.com bash
> ```

脚本大约运行 2～5 分钟，它会自动完成：

1. 安装 `python3-venv`、`git`、`sqlite3` 等系统软件；
2. 把服务器时区设为 **Asia/Shanghai（北京时间）**，这样「今天」的日期和店里一致；
3. 从官方源安装 **Caddy**（网页服务器，负责 HTTPS）；
4. 创建一个专门运行应用的系统用户 `salon`（不用 root 跑应用，更安全）；
5. 把代码克隆到 `/opt/meifa_jilu`；
6. 创建 Python 虚拟环境并安装依赖（香港服务器可以直接访问 PyPI，不需要换国内镜像源）；
7. 生成配置文件 `/etc/salon.env`，里面有随机生成的 `SALON_SECRET_KEY`；
8. 安装 systemd 服务 `salon`，初始化数据库，设置开机自启并启动；
9. 配置 Caddy：没有域名时监听 80 端口（HTTP），有域名时自动 HTTPS；
10. 安装每日自动备份（每天凌晨 3:30，北京时间）。

看到绿色的 **「部署完成！」** 就成功了。

> 这个脚本可以**重复运行**：它不会覆盖已有的密钥和数据库。出了问题修好后再跑一遍即可。

### 3.2 验证

```bash
systemctl status salon --no-pager     # 应显示 active (running)
curl -I http://127.0.0.1:8000         # 应返回 HTTP/1.1 200 或 302
```

然后在你自己电脑的浏览器打开 `http://你的服务器IP`，应该能看到登录页面。

**请让国内前台也打开这个地址试一下**，确认大陆访问速度可以接受，再决定是否续费/买年付。

---

## 第 4 步 创建登录账号

应用没有公开注册功能，账号需要在服务器上用命令创建：

```bash
sudo bash /opt/meifa_jilu/deploy/salon-flask.sh create-user boss
```

- `boss` 是用户名，可以换成任意名字；
- 回车后会提示输入密码（输入时不显示），请输入**足够长的密码**；
- 可以给前台单独建一个账号，例如：

  ```bash
  sudo bash /opt/meifa_jilu/deploy/salon-flask.sh create-user qiantai
  ```

> `salon-flask.sh` 只是一个小包装：它会以 `salon` 用户身份、带上 `/etc/salon.env` 中的配置去运行 `flask --app wsgi <命令>`。
> 等价的完整命令是：
>
> ```bash
> sudo -u salon bash -c 'set -a; . /etc/salon.env; set +a; cd /opt/meifa_jilu && .venv/bin/flask --app wsgi create-user boss'
> ```

现在用浏览器打开 `http://你的服务器IP`，用刚建的账号登录即可。

---

## 第 5 步 域名和 HTTPS（可选，但强烈推荐）

### 为什么要 HTTPS？

只用 IP 访问时是 **HTTP**，**不加密**：登录密码和账目数据在网络上明文传输，在公共 Wi-Fi 等环境下可能被截获，浏览器也会提示「不安全」。用一个域名 + Caddy，可以**全自动**获得免费 HTTPS 证书，并且会自动续期，不需要你做任何维护。

### 5.1 买一个域名

在 **Cloudflare Registrar**（<https://www.cloudflare.com/products/registrar/>）或 **Namecheap**（<https://www.namecheap.com>）买一个 `.com` 之类的域名，价格以注册商页面为准。

> ⚠ **不要买 `.cn` 域名**：`.cn` 需要中国大陆实名认证。
> ⚠ 服务器在**大陆**的话，域名还必须 ICP 备案；我们用**香港服务器 + 非 .cn 域名**，两个都不需要。

### 5.2 添加 A 记录

在域名的 DNS 管理页面添加一条记录：

| 类型 | 名称 (Name) | 值 (IPv4 / Content) | TTL |
| --- | --- | --- | --- |
| A | `salon`（即 `salon.你的域名.com`；想用根域名就填 `@`） | `你的服务器IP` | 自动 |

> ⚠ **用 Cloudflare 的话，一定要把这条记录设为「DNS only」（灰色云朵），不要开「Proxied」（橙色云朵）**。Cloudflare 代理在中国大陆访问可能很慢或不稳定，而且会干扰 Caddy 自动申请证书。

等几分钟，在 **Mac 终端**检查是否生效：

```bash
dig +short salon.你的域名.com
# 应输出你的服务器IP
```

### 5.3 开启 HTTPS

确认 A 记录生效、防火墙已开放 80 和 443 后，在**服务器上**执行（把域名换成你的）：

```bash
sudo DOMAIN=salon.你的域名.com bash /opt/meifa_jilu/deploy/setup.sh
```

脚本会改写 `/etc/caddy/Caddyfile`（旧文件自动备份为 `Caddyfile.bak.时间`）并重新加载 Caddy。Caddy 会在几十秒内自动申请证书。之后打开：

```
https://salon.你的域名.com
```

看到地址栏有小锁就成功了。访问 `http://` 也会自动跳转到 `https://`。

**手动修改方式：** 如果你想自己编辑配置，参考仓库里的 [`deploy/Caddyfile.example`](../deploy/Caddyfile.example)，修改 `/etc/caddy/Caddyfile` 后执行：

```bash
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
sudo systemctl reload caddy
```

证书申请失败时查看 Caddy 日志：

```bash
journalctl -u caddy -n 50 --no-pager
```

---

## 第 6 步 日常维护：更新、备份、恢复、日志

### 6.1 更新代码（有新版本时）

在你的 Mac 上把代码推送（`git push`）到 GitHub 的 `main` 分支后，登录服务器执行：

```bash
sudo bash /opt/meifa_jilu/deploy/update.sh
```

它会：先备份一次数据库 → `git pull` 最新代码 → 安装新依赖 → 重启服务。如果新版本启动失败，脚本会打印回退到旧版本的命令。

### 6.2 备份

**自动备份**：部署脚本已经安装了定时任务 `/etc/cron.d/salon-backup`，内容就是这一行：

```
30 3 * * * root /bin/bash /opt/meifa_jilu/deploy/backup.sh >> /var/log/salon-backup.log 2>&1
```

即每天北京时间凌晨 3:30 备份一次，备份文件放在 `/opt/meifa_jilu/backups/`，文件名形如 `salon-20250101-033000.db`，**自动删除 30 天以前的备份**。备份使用 SQLite 的在线备份功能（`sqlite3 .backup`），不需要停服务。

**手动备份一次：**

```bash
sudo bash /opt/meifa_jilu/deploy/backup.sh
```

**查看已有备份和备份日志：**

```bash
sudo ls -lh /opt/meifa_jilu/backups/
sudo tail -n 20 /var/log/salon-backup.log
```

### 6.3 把备份下载到 Mac（强烈建议定期做）

服务器上的备份和数据在同一台机器上，**万一服务器出问题会一起丢**。建议每周或每月把备份下载到自己电脑上一份。

备份目录只有 root/salon 能读，所以先在**服务器上**复制一份到登录用户的家目录：

```bash
sudo cp /opt/meifa_jilu/backups/$(sudo ls /opt/meifa_jilu/backups | tail -n 1) ~/latest-salon.db
sudo chown "$USER" ~/latest-salon.db
```

然后在 **Mac 终端**（不是服务器上）执行：

```bash
mkdir -p ~/salon-backups
scp ubuntu@你的服务器IP:~/latest-salon.db ~/salon-backups/salon-$(date +%Y%m%d).db
```

（阿里云把 `ubuntu@` 换成 `root@`；如果你登录用的就是 root，可以直接 `scp root@你的服务器IP:/opt/meifa_jilu/backups/salon-XXXX.db ~/salon-backups/`。）

下载回来的 `.db` 文件可以用免费的 [DB Browser for SQLite](https://sqlitebrowser.org/) 打开查看。

### 6.4 恢复备份

> ⚠ 恢复会**用备份覆盖当前数据**。下面第 3 步会先把当前数据库再备份一份，以防万一。

```bash
# 1. 看看有哪些备份，选一个
sudo ls -lh /opt/meifa_jilu/backups/

# 2. 设置要恢复的文件名（换成你选的）
BACKUP=/opt/meifa_jilu/backups/salon-20250101-033000.db

# 3. 先备份一下当前数据库（万一恢复错了还能回来）
sudo bash /opt/meifa_jilu/deploy/backup.sh

# 4. 停服务 → 覆盖数据库 → 删除旧的日志文件 → 修正权限 → 启动服务
sudo systemctl stop salon
sudo cp "$BACKUP" /opt/meifa_jilu/data/salon.db
sudo rm -f /opt/meifa_jilu/data/salon.db-wal /opt/meifa_jilu/data/salon.db-shm /opt/meifa_jilu/data/salon.db-journal
sudo chown salon:salon /opt/meifa_jilu/data/salon.db
sudo systemctl start salon
systemctl status salon --no-pager
```

**从 Mac 上传备份再恢复**：在 Mac 终端执行

```bash
scp ~/salon-backups/salon-20250101.db ubuntu@你的服务器IP:~/restore.db
```

然后在服务器上执行上面第 3、4 步，把 `BACKUP` 设为 `~/restore.db`（即 `BACKUP=$HOME/restore.db`）。

> 如果你在 `/etc/salon.env` 里改过 `SALON_DB_PATH`，请把上面的 `/opt/meifa_jilu/data/salon.db` 换成你设置的路径。

### 6.5 查看日志和服务状态

```bash
# 应用状态
systemctl status salon --no-pager

# 应用最近 100 行日志
journalctl -u salon -n 100 --no-pager

# 实时跟踪日志（按 Ctrl+C 退出）
journalctl -u salon -f

# 今天的日志
journalctl -u salon --since today

# Caddy（网页服务器 / HTTPS 证书）日志
journalctl -u caddy -n 100 --no-pager

# 重启应用 / 重启 Caddy
sudo systemctl restart salon
sudo systemctl restart caddy
```

### 6.6 系统安全更新（每月一次即可）

```bash
sudo apt-get update && sudo apt-get upgrade -y
# 如果提示需要重启（/var/run/reboot-required 存在），在店里不营业的时间执行：
sudo reboot
```

重启后应用和 Caddy 会自动启动，不需要手动操作。

---

## 常见问题

**Q：浏览器打不开 `http://服务器IP`？**

按顺序检查：

1. 控制台防火墙是否放行了 **80**（HTTPS 还要 **443**）端口；
2. 应用是否在运行：`systemctl status salon --no-pager`，如果不是 `active (running)`，看日志 `journalctl -u salon -n 50 --no-pager`；
3. 应用本身是否正常：`curl -I http://127.0.0.1:8000`；
4. Caddy 是否在运行：`systemctl status caddy --no-pager`；
5. 不要在网址里加 `:8000`，直接用 `http://服务器IP`。

**Q：部署脚本在 `git clone` 那步报错 / 要求输入用户名密码？**

说明 GitHub 仓库是**私有**的。最简单的办法是把仓库设为 Public（代码里没有密码等敏感信息，密钥只保存在服务器的 `/etc/salon.env` 里）。如果必须保持私有，可以在 GitHub 创建一个只读的 Fine-grained Personal Access Token，然后：

```bash
sudo REPO_URL=https://<你的TOKEN>@github.com/daniel-guooo/meifa_jilu.git bash ~/meifa_jilu/deploy/setup.sh
```

（注意 token 会保存在服务器的 `/opt/meifa_jilu/.git/config` 里。）

**Q：脚本报错「仓库里没有 requirements.txt / wsgi.py」？**

代码还没有推送完整到 `main` 分支。推送后重新运行 `setup.sh` 即可。

**Q：`pip install` 很慢或失败？**

香港服务器访问 PyPI 通常没有问题。如果偶尔网络波动，重新运行 `setup.sh` 即可（可重复运行）。

**Q：忘记了账号密码怎么办？**

可以用 `create-user` 再建一个新账号登录。（是否支持修改密码取决于应用本身提供的命令，可执行 `sudo bash /opt/meifa_jilu/deploy/salon-flask.sh --help` 查看。）

**Q：所有人都突然被退出登录了？**

如果修改过 `/etc/salon.env` 里的 `SALON_SECRET_KEY`，所有登录状态都会失效，重新登录即可。平时**不要改**这个值，也不要泄露它。

**Q：HTTPS 证书申请失败？**

- 确认 `dig +short 你的域名` 返回的是服务器 IP；
- Cloudflare 的记录必须是「DNS only」（灰色云朵）；
- 控制台防火墙必须放行 80 **和** 443；
- 查看 `journalctl -u caddy -n 50 --no-pager` 里的具体错误。

**Q：国内访问偶尔慢？**

香港到大陆的网络总体不错，但不同地区、不同运营商（电信/联通/移动）的效果会有差别。可以先用 1 个月实测。如果某个运营商特别慢，可以考虑换另一家云服务商的香港服务器（部署方法完全相同：新服务器跑 `setup.sh`，再把备份恢复过去）。

**Q：怎么搬到一台新服务器？**

1. 在旧服务器手动备份并下载到 Mac（第 6.2、6.3 节）；
2. 新服务器按第 1～3 步部署；
3. 按第 6.4 节把备份上传并恢复（账号也在数据库里，不用重新创建）；
4. 如果有域名，把 A 记录改成新 IP，等生效后在新服务器运行 `sudo DOMAIN=你的域名 bash /opt/meifa_jilu/deploy/setup.sh`。

**Q：服务器到期了会怎样？**

到期不续费，服务器和数据会在一段时间后被**删除且无法恢复**。请开启自动续费，并定期把备份下载到自己电脑上。

**Q：时间/日期不对？**

部署脚本已把服务器时区设为北京时间。检查：`timedatectl`。如需手动设置：`sudo timedatectl set-timezone Asia/Shanghai && sudo systemctl restart salon`。

---

## 附录：部署后服务器上的文件

| 路径 | 说明 |
| --- | --- |
| `/opt/meifa_jilu/` | 代码（git 仓库），属于 `salon` 用户 |
| `/opt/meifa_jilu/.venv/` | Python 虚拟环境 |
| `/opt/meifa_jilu/data/salon.db` | **数据库（最重要！）** |
| `/opt/meifa_jilu/backups/` | 每日备份，保留 30 天 |
| `/etc/salon.env` | 配置：`SALON_SECRET_KEY`、`SALON_DB_PATH`（权限 640，不要泄露） |
| `/etc/systemd/system/salon.service` | systemd 服务（来自 `deploy/salon.service`） |
| `/etc/caddy/Caddyfile` | Caddy 配置（示例见 `deploy/Caddyfile.example`） |
| `/etc/cron.d/salon-backup` | 每日备份定时任务 |
| `/var/log/salon-backup.log` | 备份日志 |

仓库 `deploy/` 目录下的脚本：

| 脚本 | 用途 |
| --- | --- |
| `setup.sh` | 一键部署（可重复运行） |
| `update.sh` | 更新代码并重启 |
| `backup.sh` | 备份数据库（cron 每天调用） |
| `salon-flask.sh` | 运行 flask 管理命令（如 `create-user`） |
| `salon.service` | systemd 服务定义 |
| `Caddyfile.example` | Caddy 配置示例（域名版 / 仅 IP 版） |

---

## 参考来源

以下是写作本指南时查阅的页面（价格、选项可能已变化，以官网为准）：

- 腾讯云 Lighthouse 套餐价格（各地域，含中国香港 Starter 2核2G 约 6 美元/月）：<https://www.tencentcloud.com/document/product/1103/47794>
- 腾讯云 Lighthouse 产品页：<https://www.tencentcloud.com/products/lighthouse>
- 腾讯云 Lighthouse 镜像列表（Ubuntu 系统镜像）：<https://www.tencentcloud.com/document/product/1103/47005>
- 腾讯云国际站注册与绑卡流程（第三方教程，含 1 美元预授权、支持 Visa/Mastercard 等）：<https://cloudinsight.cc/en/blog/tencent-cloud-international-registration>
- 阿里云 Simple Application Server 价格页：<https://www.alibabacloud.com/product/swas/pricing>
- 阿里云 Simple Application Server 套餐价格说明：<https://www.alibabacloud.com/help/en/simple-application-server/product-overview/pricing-of-resource-plans>
- 阿里云国际站注册（个人账号、付款方式、实名仅大陆地域需要）：<https://www.alibabacloud.com/help/en/account/step-1-register-an-alibaba-cloud-account>
- Caddy 官方安装文档（Debian/Ubuntu apt 源）：<https://caddyserver.com/docs/install>
- Caddy 在 Ubuntu 上的 apt 源命令（与官方一致）：<https://linuxize.com/post/how-to-install-caddy-on-ubuntu-26-04/>
