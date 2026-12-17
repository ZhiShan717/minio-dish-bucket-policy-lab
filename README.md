# MinIO 对象存储与桶策略实验（dish-images / id-cards）

仓库：<https://github.com/ZhiShan717/minio-dish-bucket-policy-lab>

本实验用 Docker Compose 部署单节点 MinIO，登录 MinIO Console 创建桶并上传对象，实测：

- **`dish-images`**：上传两张菜品图片 `gongbao-chicken.jpg`、`mapo-tofu.jpg`，应用 `public` 桶策略，Console 显示 `Access: PUBLIC`；不携带任何 Cookie/签名，直接访问两个 URL 都返回 **HTTP 200 image/jpeg**，响应字节与本地原图 SHA-256 完全一致。
- **`id-cards`**：上传虚构演示文件 `sample-id-card.txt`，桶保持 **private**（没有 bucket policy），Console 显示 `Access: PRIVATE`；匿名直接访问 URL 返回 **HTTP 403 AccessDenied**，响应不泄露文件正文。
- 匿名 HTTP 验证脚本 `verify_lab.py`：**12 条断言全部 PASS、0 失败、6 条 HTTP 记录**。
- 9 张操作截图（控制台建桶/上传/策略状态、两张 public URL 浏览器直接访问、private URL 403）及逐图文字提取均在 [截图](截图) 与 [截图文字汇总.txt](截图文字汇总.txt)。

> 题目原文、提交栏文字提取与原始截图：[任务原文.txt](任务原文.txt)、[任务原文1.png](任务原文1.png)、[任务原文2.png](任务原文2.png)。

## 1. 环境与镜像来源说明

| 组件 | 本次版本 / 说明 |
| --- | --- |
| Windows / WSL | Windows 11 家庭版（10.0.26200）；WSL2 Ubuntu 26.04 LTS；内核 6.18.33.2-microsoft-standard-WSL2 |
| Docker / Compose | Docker 29.1.3；Docker Compose 2.40.3 |
| MinIO Server | `RELEASE.2026-12-14T00-10-59Z (go1.27.5 linux/amd64)`，commit `a268815dcb39a2c7961d74b5774c688471eb8f2e` |
| MinIO 镜像 | `cgr.dev/chainguard/minio@sha256:3614fc2e165a6ac257b6481a0ce244522e3caeff331dae97ce80620cf1720486` |
| Console / API | Console <http://localhost:9001>；S3 API <http://localhost:9000> |
| 浏览器 | Microsoft Edge 159.0.4402.55 |

**为什么镜像不是 `minio/minio`？** 截至 2026-12，MinIO 已停止在 Docker Hub/Quay 免费发布社区版官方镜像（`minio/minio` 已无法拉取），官方改为源码分发。因此本实验改用 Chainguard 公开构建的 MinIO 镜像（`cgr.dev/chainguard/minio`，实际版本 `RELEASE.2026-12-14T00-10-59Z`），并用本次实测拉取到的 digest 固定在 [docker-compose.yml](docker-compose.yml) 中。`docker logs` 的 `Version` 和 `docker image inspect` 的元数据见 [验证日志/runtime-environment.json](验证日志/runtime-environment.json)。

**Console 版本差异（重要）**：MinIO 2026 版社区 Console 只保留 Object Browser。建桶、上传对象、查看 `Access: PUBLIC/PRIVATE` 都在 Console UI 中完成；但此版本的 Console 已移除旧的 Access Policy 菜单，因此 `dish-images` 的 public 策略是用 MinIO S3 的 `PutBucketPolicy` 接口直接应用的（实际的 S3 `GetBucketPolicy` 与 Console 状态见 [验证日志/policy-and-console-state.json](验证日志/policy-and-console-state.json)）。应用的策略是 MinIO `minio-go` 的 `BucketPolicyReadWrite` / Console `PUBLIC` 等价预设，见 [config/dish-images-public-policy.json](config/dish-images-public-policy.json)。应用后刷新 Console，`dish-images` 页面变为 `Access: PUBLIC`（截图 04）。

> 安全提醒：这个 `PUBLIC` 预设是公开**读写**策略，包含匿名 `PutObject` / `DeleteObject` 等权限（MinIO Console 的 PUBLIC 原本就是如此，并非只读）。本实验为了贴合题目和 Console 的 PUBLIC 语义使用了它，容器只绑定 `127.0.0.1` 且验证后已删除。生产环境应改用自定义只读策略（只允许匿名 `s3:GetObject`），不要直接套用该 PUBLIC 预设。`id-cards` 没有任何 bucket policy，保持默认的 private。

## 2. 目录结构

```text
.
├── docker-compose.yml
├── config/dish-images-public-policy.json     实际应用到 dish-images 的 public 策略
├── assets/
│   ├── dishes/gongbao-chicken.jpg           菜品图 1（1200×800，本实验自制演示插图）
│   ├── dishes/mapo-tofu.jpg                 菜品图 2（1200×800，本实验自制演示插图）
│   └── private/sample-id-card.txt           虚构演示证件文本（不是真实身份证件）
├── scripts/verify_lab.py                    匿名 HTTP 验证脚本（仅标准库）
├── requests/public_private.http             可直接执行的请求示例
├── 截图/                                    9 张 PNG，每张同目录有同名“-截图文字.txt”
├── 验证日志/                               真实验证 JSON、摘要、策略快照、环境信息
├── 截图文字汇总.txt                        题目截图 + 9 张操作截图的文字提取总表
├── 100字说明.txt                           为什么菜品图 public、身份证 private
├── 任务原文1.png / 任务原文2.png / 任务原文.txt
├── MinIO对象存储与桶策略实验报告.docx       整体 Word 报告（沿用以往报告风格）
├── 提交说明.txt
└── README.md
```

题目原图：任务原文1.png（892×241）和 任务原文2.png（846×415）。

## 3. 复现步骤

### 3.1 启动 MinIO

在可访问 Docker 的 WSL2 Ubuntu bash 中，进入项目目录：

```bash
docker compose up -d
docker compose ps
curl -fsS http://localhost:9000/minio/health/live
```

Compose 项目名 `minio-policy-lab-20261217`，容器名 `minio-policy-lab-20261217`，端口仅绑定 `127.0.0.1:9000`（API/public URL）与 `127.0.0.1:9001`（Console），数据存放在命名卷 `minio-policy-lab-20261217-data`。演示账号为 `minioadmin / minioadmin123`（可用环境变量 `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` 覆盖，仅本地实验，勿复用）。

### 3.2 控制台建桶、上传、设置 public

1. 浏览器打开 <http://localhost:9001>，用 `minioadmin / minioadmin123` 登录。
2. `Create Bucket` → 填 `dish-images` → `Create Bucket`（截图 02）。创建后默认 `Access: PRIVATE`。
3. 进入 `dish-images` → `Upload` → `Upload File`，多选 `assets/dishes/gongbao-chicken.jpg` 与 `assets/dishes/mapo-tofu.jpg` → 两个都到 `100%`（截图 03）。
4. 用 S3 `PutBucketPolicy` 把 [config/dish-images-public-policy.json](config/dish-images-public-policy.json) 应用到 `dish-images`。本实验实际通过 AWS SDK for JavaScript 的 `PutBucketPolicyCommand`（endpoint `http://localhost:9000`，`forcePathStyle: true`）完成；等价的 AWS CLI 命令是：

   ```bash
   AWS_ACCESS_KEY_ID=minioadmin AWS_SECRET_ACCESS_KEY=minioadmin123 \
   aws --endpoint-url http://localhost:9000 s3api put-bucket-policy \
     --bucket dish-images \
     --policy file://config/dish-images-public-policy.json
   ```

   应用后，Console 刷新 `dish-images` 页面：`Access: PUBLIC`、`227.9 KiB - 2 Objects`（截图 04）。
5. 浏览器直接打开 `http://localhost:9000/dish-images/gongbao-chicken.jpg` 与 `http://localhost:9000/dish-images/mapo-tofu.jpg`，两张图都由浏览器直接渲染（截图 05、06）。
6. 再在 Console `Create Bucket` → `id-cards`（截图 07）→ 进入桶 → `Upload File` 上传 `assets/private/sample-id-card.txt`；桶没有 policy，Console 显示 `Access: PRIVATE`（截图 08）。
7. 浏览器直接打开 `http://localhost:9000/id-cards/sample-id-card.txt` → 显示 `This XML file ... <Error><Code>AccessDenied</Code>...`（截图 09）。

### 3.3 自动验证

```bash
python3 scripts/verify_lab.py \
  --output 验证日志/verify-lab.json \
  --summary 验证日志/验证摘要.txt | tee 验证日志/verify-lab-console.txt
```

`verify_lab.py` 只使用标准库、不携带 Cookie/签名；检查存活、两张 public 图的 200 / `image/jpeg` / 字节 SHA-256、public 列表、private 文件与 private 根路径的 403 AccessDenied 以及无正文泄露。2026-12-17 实际结果：**PASSED，12 通过 / 0 失败 / 6 条 HTTP 请求记录**（[验证日志/verify-lab.json](验证日志/verify-lab.json)、[验证日志/验证摘要.txt](验证日志/验证摘要.txt)、[验证日志/verify-lab-console.txt](验证日志/verify-lab-console.txt)）。

`验证日志/policy-and-console-state.json` 来自真实 MinIO：

```json
{
  "consoleState": {
    "dish-images": {"access": "PUBLIC", "objects": 2, "size": 233385},
    "id-cards": {"access": "PRIVATE", "objects": 1, "size": 230}
  },
  "bucketPolicies": {
    "dish-images": { "...": "见文件里的实际 GetBucketPolicy JSON" },
    "id-cards": {"error": "NoSuchBucketPolicy", "message": "The bucket policy does not exist"}
  }
}
```

在应用 public 策略前的同一次实验里，`dish-images/gongbao-chicken.jpg` 也实测返回 403 AccessDenied（[验证日志/before-public-policy-403.xml](验证日志/before-public-policy-403.xml)、[headers](验证日志/before-public-policy-403.headers.txt)），可作为“策略确实改变了访问结果”的对照。

## 4. 实测结果摘要

| 对象 / 检查 | 结果 |
| --- | --- |
| `GET http://localhost:9000/dish-images/gongbao-chicken.jpg`（匿名，无签名） | **200**，`Content-Type: image/jpeg`，`Content-Length: 124643`，`ETag: "2c5f2e241287b23d00249e70a6a6ba24"`，SHA-256 `0225a542...a7aa04b26` 与本地原图一致 |
| `GET http://localhost:9000/dish-images/mapo-tofu.jpg`（匿名） | **200**，`image/jpeg`，`Content-Length: 108742`，`ETag: "05c2414d5286c1267043f2f020d2c89f"`，SHA-256 `a8594b0f...1056f753` 与本地原图一致 |
| `GET http://localhost:9000/dish-images/`（匿名列桶） | **200** XML `ListBucketResult`，包含 `gongbao-chicken.jpg` 与 `mapo-tofu.jpg`（PUBLIC 预设含 `s3:ListBucket`） |
| `GET http://localhost:9000/id-cards/sample-id-card.txt`（匿名） | **403**，`application/xml`，`<Code>AccessDenied</Code>`，`Key=sample-id-card.txt`、`BucketName=id-cards`；响应不含文件正文 |
| `GET http://localhost:9000/id-cards/`（匿名列目录） | **403** AccessDenied |
| Console `dish-images` | `Access: PUBLIC`，2 Objects，227.9 KiB |
| Console `id-cards` | `Access: PRIVATE`，1 Object，230.0 B，`NoSuchBucketPolicy` |

## 5. 100 字说明（为什么菜品图 public、身份证 private）

正文见 [100字说明.txt](100字说明.txt)（105 个汉字，不含标点、策略名、桶名）：

> 菜品图片是展示用的非敏感内容，需要让未登录顾客也能通过 URL 直接浏览，因此 dish-images 使用 public 策略，方便菜单展示与缓存，泄露风险可控。身份证件属于敏感个人信息，匿名可读会带来泄露和滥用风险，因此 id-cards 使用 private 策略，只允许授权访问，符合最小权限原则和隐私保护要求。

补充：这里的 `sample-id-card.txt` 是虚构演示文本（文件内容明确写着“DEMO ONLY / 不是真实身份证件”），不是真实个人证件。生产环境除 private 外，还应对证件对象使用受控的预签名 URL / 鉴权访问、加密、审计和短有效期。

## 6. 截图与文字提取索引

全部 9 张 PNG 在 [截图](截图) 目录；每张 PNG 同目录有同名 `-截图文字.txt`；所有转录也在 [截图文字汇总.txt](截图文字汇总.txt) 中。

| 序号 | PNG | 内容 | 文字提取 |
| --- | --- | --- | --- |
| 01 | [01_MinIO控制台登录页.png](截图/题一_Public菜品图/01_MinIO控制台登录页.png) | MinIO Console 登录页 | [txt](截图/题一_Public菜品图/01_MinIO控制台登录页-截图文字.txt) |
| 02 | [02_创建dish-images桶.png](截图/题一_Public菜品图/02_创建dish-images桶.png) | Create Bucket 弹窗填 `dish-images` | [txt](截图/题一_Public菜品图/02_创建dish-images桶-截图文字.txt) |
| 03 | [03_上传两张菜品图片.png](截图/题一_Public菜品图/03_上传两张菜品图片.png) | Upload File 后两张图各 100% | [txt](截图/题一_Public菜品图/03_上传两张菜品图片-截图文字.txt) |
| 04 | [04_dish-images桶_PUBLIC与对象.png](截图/题一_Public菜品图/04_dish-images桶_PUBLIC与对象.png) | Access: PUBLIC；两个菜品对象；侧栏两个桶 | [txt](截图/题一_Public菜品图/04_dish-images桶_PUBLIC与对象-截图文字.txt) |
| 05 | [05_Public_URL_宫保鸡丁.png](截图/题一_Public菜品图/05_Public_URL_宫保鸡丁.png) | Edge 地址栏 `localhost:9000/dish-images/gongbao-chicken.jpg`，直接显示宫保鸡丁图片 | [txt](截图/题一_Public菜品图/05_Public_URL_宫保鸡丁-截图文字.txt) |
| 06 | [06_Public_URL_麻婆豆腐.png](截图/题一_Public菜品图/06_Public_URL_麻婆豆腐.png) | Edge 地址栏 `localhost:9000/dish-images/mapo-tofu.jpg`，直接显示麻婆豆腐图片 | [txt](截图/题一_Public菜品图/06_Public_URL_麻婆豆腐-截图文字.txt) |
| 07 | [07_创建id-cards桶.png](截图/题二_Private证件文件/07_创建id-cards桶.png) | Create Bucket 弹窗填 `id-cards` | [txt](截图/题二_Private证件文件/07_创建id-cards桶-截图文字.txt) |
| 08 | [08_id-cards桶_PRIVATE与对象.png](截图/题二_Private证件文件/08_id-cards桶_PRIVATE与对象.png) | Access: PRIVATE；对象 `sample-id-card.txt` | [txt](截图/题二_Private证件文件/08_id-cards桶_PRIVATE与对象-截图文字.txt) |
| 09 | [09_Private_URL_403.png](截图/题二_Private证件文件/09_Private_URL_403.png) | Edge 直接访问 private URL，XML `<Code>AccessDenied</Code>`（403） | [txt](截图/题二_Private证件文件/09_Private_URL_403-截图文字.txt) |

- 01–04、07、08 是 MinIO Console 页面内容截图（Playwright 无头 Edge，1600×900）。
- 05、06、09 是实际显示在桌面上的 lab-only Edge 窗口截图（1638×1034，含标签页与地址栏；地址栏按 Edge 默认把 `http://` 省略，实际 URL 为 `http://localhost:...`）。三个窗口都使用独立临时 user-data-dir，不触碰其他 Edge 窗口；截图后已关闭。
- 题目截图和上述全部截图里的可见文字都已提取为纯文本：题目在 [任务原文.txt](任务原文.txt)，逐图在 `*-截图文字.txt`，全部汇总在 [截图文字汇总.txt](截图文字汇总.txt)。

## 7. 安全边界与清理

- 这是本地课程实验：默认 demo 口令、单节点、localhost 绑定；不要把 demo 配置用于真实环境。
- `dish-images` 的 PUBLIC 预设是公开**读写**策略（见上），在真实环境应改为**只读自定义策略**，例如仅 `s3:GetObject` 作用于 `arn:aws:s3:::dish-images/*`，或者通过 CDN 分发。
- `id-cards` 保持默认 private；真实证件绝不应放入公开桶。演示文件内容是虚构文本，不含真实个人信息。
- 验证完成后已清理：`docker compose down` 删除本次 MinIO 容器、网络与数据卷；`docker image rm` 删除本次拉取的镜像；删除临时浏览器 profile、Playwright/AWS SDK 安装目录 `.runtime`、生成的素材脚本与残留临时文件。保留源码、compose、策略 JSON、验证日志、9 张截图、逐图文字、README 与 Word 报告。
- 原有其他作业的 RocketMQ 等服务、镜像和卷未修改。

## 8. 官方参考

- [MinIO 官方文档](https://docs.min.io/)
- [MinIO S3 Bucket Policy API](https://docs.min.io/community/minio-object-store/administration/identity-access-management/policy-based-access-control.html)
- [MinIO Console](https://github.com/minio/console)
- [minio-go Bucket Policy 类型与 GetPolicy 判定（本实验用来验证 Console 的 PUBLIC 分类）](https://pkg.go.dev/github.com/minio/minio-go/v7/pkg/policy)
- [Chainguard MinIO 镜像说明](https://www.chainguard.dev/docs/chainguard/containers/getting-started/web-and-data-services/minio)
- [Docker Compose 文件参考](https://docs.docker.com/reference/compose-file/)
