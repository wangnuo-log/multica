# PI 工作台更新与恢复

适用于已配好 PI 前后端、工作区和持久卷的站点。发布单位是一个 Git 提交、对应的工作台与单聊同步共用镜像、站点的其他镜像清单和本地配置备份。站点配置、内网地址、证书、数据库、文件与提示词均留在站点。上游二进制发布遵循仓库的独立发布流程。

## 1. 检查上游

新克隆先按 [README_PI](../README_PI.md) 设置 upstream。当前定制基线为 v0.11.1。以下命令只在独立工作树试合并，先将 TARGET 设置为评审选定的上游版本。

```sh
git fetch upstream --tags
git diff --stat v0.11.1 "${TARGET:?}" -- server apps packages
git diff --stat v0.11.1 pi/development -- server apps packages pi-platform
git worktree add -b "review/pi-$TARGET" "../review-$TARGET" pi/development
git -C "../review-$TARGET" merge --no-commit --no-ff "$TARGET"
```

核对密码迁移编号及现有数据库迁移历史，逐项检查密码登录、附件鉴权与预览、导航、工作台、任务恢复、私聊隔离和可读目录。冲突留在评审分支处理。涉及后端或客户端时分别执行 make test、pnpm typecheck、pnpm lint 和 pnpm test，重建对应镜像。先在隔离数据库副本演练迁移和恢复，独立评审通过后再纳入开发分支。保留原基线、镜像 ID 和站点覆盖配置，禁止强推和自动跟随 latest。

## 2. 封装与导入

在 fork 根目录运行。输出目录必须尚不存在。只打包 HEAD 中的工作台代码。默认基础镜像使用 Python 3.12 slim，离线时可指定已经核查、含 requirements.txt 所列依赖的 PI_PYTHON_BASE。换架构需在目标架构重新构建。使用受信任的私有制品渠道核对 SHA256SUMS 自身的摘要。

```sh
sh pi-platform/release.sh "$HOME/pi-$(git rev-parse --short=12 HEAD)"
# 进入经批准传至目标的制品目录
shasum -a 256 -c SHA256SUMS
docker load -i workbench.tar
. ./release.env
docker image inspect "$PI_CHAT_IMAGE" --format '{{.Id}} {{.Os}}/{{.Architecture}}' | diff - image.id
```

只传 source.tar、workbench.tar、release.env、image.id 和 SHA256SUMS。目标解包到新目录。普通测试会跳过数据库用例。完整验证时用临时空 PostgreSQL，给测试进程设置 CHAT_TEST_DSN，再执行 python3 -B -m unittest discover -s pi-platform/tests。禁止指向业务数据库。

## 3. 本地和云端切换

先保留旧制品和完整配置，停写后备份挂载目录（含隐藏索引、所有权和权限）、上传卷和数据库，检查 pg_restore -l 及文件哈希。归档同步每个根目录只运行一个实例。首次初始化站点还需配置 TLS、关闭自助注册、独立密钥、限工作区的只读数据库视图、上传卷与工作卷、项目范围和看板登录校验。不要把本地业务副本带到云端。旧站点先移除覆盖镜像程序的 /srv/*.py 和 HTML 文件挂载，保留所有数据挂载。站点文件应配置稳定的 Compose 项目名和原有网络。确认无活动写入后执行。

```sh
tar -xf source.tar
site_compose() {
  docker compose --env-file "${SITE_ENV:?}" --env-file ./release.env \
    -f "${SITE_COMPOSE:?}" -f pi-platform/compose.chat.yml "$@"
}
site_compose config -q
site_compose config --images
site_compose up -d --no-deps --pull never pi-invoice-dashboard pi-chat-sync
site_compose ps
sh pi-platform/verify.sh "${SITE_URL:?}"
```

SITE_ENV 和 SITE_COMPOSE 均用绝对路径，SITE_URL 为不带尾斜杠的 HTTPS 地址。先确认实际镜像与 image.id 相符。检查两轮同步、匿名访问拒绝、本人下载、跨账号拒绝、任务文件哈希、归档重复执行及重启后读取。未通过就停止扩大发布范围。

## 4. 迁移与回滚

本次从已使用可读目录的站点升级无需 SQL 或目录迁移。旧 UUID 单聊目录需停写，绑定旧目录只读，使用相同工作区和只读连接将数据复制到全新目录。仅对旧布局执行一次。

```sh
site_compose stop pi-invoice-dashboard pi-chat-sync
site_compose run --rm --no-deps -v "${STAGE_PARENT:?}:/stage" \
  -v "${OLD_ARCHIVE:?}:/data/chat-archive:ro" pi-chat-sync \
  python -B /srv/chat_archive_migrate.py /stage/new
```

比对隐藏索引、归属、会话数与每个文件摘要，再将站点 PI_CHAT_HOST_ROOT 指向新目录。失败保留原目录。回滚先停写，保留新数据并核对增量，回到上一版制品目录和配套配置，重复第 3 步。跨布局或 SQL 变更时先恢复到隔离的新目录或新库，验证增量后切换指向。禁止直接覆盖现库或让旧同步程序写新布局。

## 5. 整站离线镜像

在已验证的九服务站点上执行。用新版本号和新目录，Docker 经典镜像存储的未压缩层可逐层校验。工具只读取运行容器对应的镜像，逐个限速导出。若站点用代码挂载覆盖程序，需另外准备已核对版本的代码。每次变更后重新检查基础镜像层是否包含不应分发的文件。

```sh
python3 pi-platform/offline.py save "$OUT" --project "$COMPOSE_PROJECT_NAME" --version "$VERSION"
python3 pi-platform/offline.py verify "$OUT"
# 在目标主机核验可信清单后导入
(cd "$OUT" && shasum -a 256 -c SHA256SUMS)
python3 pi-platform/offline.py load "$OUT"
docker compose --env-file "$SITE_ENV" -f "$SITE_COMPOSE" -f "$OUT/images.json" config -q
```

导入不会切换服务。核对 CPU 架构、挂载、限制与数据库版本，先在隔离环境验证再用同一 Compose 文件组合更新。外部数据库卷、上传卷、运行卷、证书、只读角色、站点参数及内部 skill 由目标环境独立提供。回滚保留新数据，恢复上一版镜像清单和相应站点配置。
