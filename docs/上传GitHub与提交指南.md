# 上传 GitHub 与课程提交指南

## 一、上传到 GitHub（四选一）

### 方式 0：一键脚本（无需安装 git）

1. 打开 <https://github.com/settings/tokens> → **Generate new token (classic)**；
2. 勾选 **repo** 与 **workflow** 两个权限，有效期选 7 天；
3. 在项目目录执行：

```powershell
$env:GITHUB_TOKEN = "ghp_你的token"
python scripts/upload_github.py --repo hydrogreen-llm
```

脚本会创建仓库、逐个上传文件（走 REST API），最后打印仓库地址。
上传完成后建议立即到设置页 **Revoke** 该 token。

### 方式 1：网页拖拽（最简单，无需装软件）

1. 打开 <https://github.com/new>，仓库名填 `hydrogreen-llm`，选 **Public**（或 Private 均可，Render 需要授权访问）；
2. 创建后点 **Add file → Upload files**；
3. 解压 `dist/hydrogreen-llm-github.zip`，把里面的 **`hydrogreen-llm` 文件夹内的全部内容**（不是文件夹本身）拖进浏览器；
4. 填写提交信息，点 **Commit changes**。

> 浏览器上传会把 `.github/workflows/ci.yml` 一并带上，推送后自动跑测试。

### 方式 2：GitHub Desktop

1. 安装 GitHub Desktop，登录；
2. File → Add local repository → 选择解压后的 `hydrogreen-llm` 目录；
3. 若提示不是 Git 仓库，点 **create a repository**；
4. 点 **Publish repository**，取消勾选 "Keep this code private"（如需公开）。

### 方式 3：命令行（已装 Git 时）

```bash
cd hydrogreen-llm
git init
git add .
git commit -m "feat: HydroGreen-LLM 水利工程大模型算力与碳中和评估助手"
git branch -M main
git remote add origin https://github.com/<你的用户名>/hydrogreen-llm.git
git push -u origin main
```

---

## 二、部署到 Render（得到固定公网链接）

1. 登录 <https://render.com>，用 GitHub 账号授权；
2. **New → Web Service**，选择刚创建的仓库；
3. 按下表填写：

| 配置项 | 值 |
| --- | --- |
| Name | `hydrogreen-llm` |
| Language / Runtime | Python |
| Build Command | 留空 |
| Start Command | `python run.py --host 0.0.0.0 --port $PORT` |
| Plan | Free |

4. 点 **Create Web Service**，等待 1~2 分钟；
5. 顶部出现 `https://hydrogreen-llm-xxxx.onrender.com`，即固定链接。

> 也可以用 **New → Blueprint** 直接读取仓库里的 `render.yaml`，免手填。

免费实例 15 分钟无访问会休眠，老师第一次打开需等 30~60 秒唤醒，属正常现象。

---

## 三、验证（提交前必做）

```bash
curl -s https://<你的域名>/api/health
curl -s -X POST https://<你的域名>/api/chat \
  -H "Content-Type: application/json" \
  -d "{\"message\":\"70B 训练 15 万亿 token，30 天完成，需要多少张 H100？\"}"
```

- `/api/health` 返回 `"ok": true`；
- `/api/chat` 的 `data.estimate.compute.gpu_count` 为 `12406`；
- 浏览器打开首页，状态显示「内置规划器模式 · 无需密钥」，提问能出表格。

---

## 四、生成课程提交包

```bash
# 默认占位名（提交前务必改成真实信息）
python 打包提交.py

# 正确写法：组名 + 作品名 + 5 位成员 + 固定链接
python 打包提交.py --group "第3组" --name "水智绿算" \
  --members "张三,李四,王五,赵六,钱七" \
  --url "https://hydrogreen-llm-xxxx.onrender.com"
```

生成 `dist/第3组_水智绿算_张三_李四_王五_赵六_钱七.zip`，内部结构：

```
01_在线体验链接.txt
02_项目源码/            完整工程（hydrogreen、web、tests、data、部署配置）
03_智能体设计报告/      Word 或 PDF（未放报告时为占位说明）
04_README使用说明.md
05_示例数据/            示例提问、测试用例、知识库、数据表、界面截图
```

**放入设计报告**：把报告另存为 `docs/智能体设计报告.docx`（或 `.pdf`），重新运行脚本，会自动替换占位文件。

---

## 五、提交前检查清单

- [ ] 公网链接能打开，且**未登录状态**可正常提问
- [ ] 链接是 `https://`，不是 `127.0.0.1` 或 `localhost`
- [ ] 压缩包名称符合 `XX组_作品名称_成员1_..._成员5.zip`
- [ ] 报告已放入 `03_智能体设计报告/`
- [ ] `02_项目源码/` 内没有 `.env`、密钥、`.work` 等无关文件（脚本已自动排除）
- [ ] 邮件主题与压缩包名一致（去掉 `.zip`）
- [ ] 提前 1~2 天完成上传，避免平台排队或审核
