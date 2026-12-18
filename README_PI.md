# PI 科研工作台开发分支

本分支在 Multica `v0.11.1`（`e1fe10d6694848e35dd1aa00e08cd11d93e545ac`）基础上维护科研工作台定制程序。上游为 [multica-ai/multica](https://github.com/multica-ai/multica)，开发分支为 [wangnuo-log/multica:pi/development](https://github.com/wangnuo-log/multica/tree/pi/development)。上游的许可证和 NOTICE 原样保留。

这是既有开发成果的代码快照，不是完成全部业务验收的发行版。导入日期为 2026-12-17；分支保留上游历史，仅新增经过整理的代码提交，不包含原私有项目的开发历史、部署记录、提示词、业务数据或凭据。

## 已纳入程序

| 位置 | 内容 |
| --- | --- |
| `apps/`、`packages/`、`server/` | 邮箱密码登录、账户密码设置、PPTX 静态翻页预览、看板与日历导航、知识图谱入口、成员能力标签和培养规划入口及相关测试 |
| `pi-platform/scripts/` | 报销看板、知识库、Zotero 接入、成员目录与培养、个人待办、工作台、项目甘特图、任务详情与附件归档 |
| `pi-platform/skills/invoice-ledger/scripts/` | 发票识别、台账、任务与自定义属性程序 |
| `pi-platform/skills/member-directory/scripts/` | 成员目录查询程序 |
| `pi-platform/skills/task-workspace/scripts/` | 任务交接、记忆快照、产物保存、归档同步和 Finder 可读实体目录程序 |
| `pi-platform/tests/` | 甘特图、任务详情、工作台、目录同步与隔离等测试及离线探针；均使用模拟数据 |

中文工作台入口整合个人待办和项目进度，历史项目进度路由继续保留。导航从源码构建，不依赖修改已编译资源的本机补丁。

任务工作目录同步所需的 `task_archive_sync.py` 及其模拟测试已一并迁入；Kimi ACP 包装器需要 runtime 外部提供已批准的 `/opt/task-workspace/SKILL.md`，该内部提示词不在公开仓库内。探针 `workspace_acp_probe.py` 只能在隔离、无网络的临时容器中运行，会在容器内创建模拟工作目录和命令，不能直接在宿主机运行。

未纳入其他实验分支、会议与绘图技能、外部调用方技能、静态演示文件和未确认的其他变更。内部资料继续本地保留。

## 多人报销台账

在私有报销项目的任务模式下，打开 `/docs/finance`，在逐条明细中点击任务编号旁的发票状态，选择新状态后点「保存」。发票状态对应台账原有的「开票状态」字段。有项目访问权的工作区成员也可通过「编辑」修改报销内容。拥有相同项目访问权的工作区所有者和管理员还可单独选择「改金额」。新登记支出的流程保持原样。只读 Excel 看板和离线个人资料库不使用这套账号权限。

启用 `PI_FINANCE_PERSONAL_WORKFLOW_ID` 时，填写当前工作区的报销工作流 ID。首次进入时，已有项目成员沿用原台账。没有原项目权限的工作区成员可点击「启用个人台账」，以当前账号创建仅本人加入的私有项目。浏览页面不会创建项目。个人项目绑定保存在报销目录下的 `.personal/<工作区 ID>/<用户 ID>/project`，请连同个人归档目录一并备份。切换登录账号后请重新打开台账，旧页面的写入会被拒绝。

普通成员可按「待开票 → 已开票 → 提交报销 → 已报销」逐步推进，也可从「待开票」转为「无法开票」。终态如需更正，由具备该项目访问权的管理员处理。管理员身份本身不会授予其他私有项目的访问权。

搜索支持报销内容、发票号、销售方和课题，可与发票状态组合使用。「更多筛选」包含日期、金额、批次、申请人、课题和报销类型。「清空」恢复全部筛选条件的默认值。若按状态筛选后修改了单据状态，筛选会跟随新状态，方便核对结果。

票面金额以任务属性为准，任务描述中的金额是历史快照。修改金额会同时更新报销和不可报销金额，沿用原单据的可报销标记。「无法开票」在看板与导出中按全额不可报销统计。状态变更不会写入金额属性。过期页面请刷新后重试。

请配套更新 Multica 后端和看板服务。后端对带有 `pi-finance-v1` 的已有任务限制直接修改属性、描述中的受保护字段和项目归属。批量操作会跳过无权修改的记录，调用方需检查返回的更新数量。

## 开发和验证

主程序环境和通用命令见 [CONTRIBUTING.md](CONTRIBUTING.md)。安装依赖、测试和构建时使用锁文件。Web、Desktop 共享的行为在 `packages/` 维护。

独立的 Python 测试不需要业务数据或第三方包：

```sh
PYTHONPATH=pi-platform/scripts python3 -m unittest discover -s pi-platform/tests -v
```

看板服务的基础依赖和构建入口：

```sh
python3 -m venv pi-platform/.venv
pi-platform/.venv/bin/python -m pip install -r pi-platform/requirements.txt
docker build -f pi-platform/Dockerfile -t pi-dashboard:development pi-platform
```

发票 PDF 解析、图片 OCR 和知识库附件提取依赖可选的 Python 包；基础看板镜像不包含这些工具。根据所用子命令在独立环境中安装 `pdfplumber`、`pypdfium2` 等依赖。镜像不带业务数据、用户账号或预配置的 agent。

运行参数通过环境变量和命令行传入。`DOCS_URL` 指向看板服务；看板必须通过 `--auth-check-url` 校验真实 Multica 登录态。根据启用模块配置 `PI_GRAPH_CHAT_WORKSPACE_ID`、`PI_CALENDAR_WORKSPACE_ID`、`PI_TASK_ARCHIVE_ROOT` 等变量，数据目录以外部挂载提供。请勿将 `.env`、个人令牌、密钥或挂载目录提交到 Git。

密码登录由 `MULTICA_PASSWORD_LOGIN` 控制。初始账户引导使用指定账户自己的个人令牌和受保护的标准输入，不把初始密码放进命令参数。PPTX 预览依赖本地 Gotenberg 服务与 `MULTICA_DOCUMENT_RENDERER_URL`。这些功能的源码和构建辅助文件已导入；本次迁入没有启动或切换任何运行服务。

匿名登录页面检查脚本使用 `MULTICA_PREVIEW_URL` 指定目标、`CHROMIUM_PATH` 指定浏览器、`MULTICA_PREVIEW_SCREENSHOT` 指定截图文件；仅在显式设置 `MULTICA_PREVIEW_ALLOW_SELF_SIGNED=1` 时允许自签证书。该脚本不会登录账户。

本次迁入的具体检查结果见 [PI_VALIDATION.md](PI_VALIDATION.md)。

## 后续提交

新克隆建议将自己的 fork 命名为 `origin`，原始仓库命名为 `upstream`：

```sh
git clone --branch pi/development https://github.com/wangnuo-log/multica.git
cd multica
git remote add upstream https://github.com/multica-ai/multica.git
```

以后修改直接在该分支或从它建立的功能分支进行，验证后提交并推送到 fork。旧 GitHub 资料仓库不再作为更新目标，内部资料只在本地保留，不把其完整历史推入此公开 fork。复制程序到旧部署目录不改变这里作为后续公开程序维护入口的约定。

`main` 保留上游内容，不自动把上游最新版合入开发分支。升级上游时单独评估依赖、迁移编号和定制补丁；当前密码迁移编号沿用固定的 `v0.11.1` 开发基线，不能直接套用到其他版本的数据库。禁止强推或用整体目录同步覆盖已有开发。
