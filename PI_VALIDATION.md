# 代码迁入验证

2026-12-17，对 `v0.11.1` 基线上的 PI 开发快照执行以下检查。所有运行测试使用模拟数据或测试夹具；本次没有连接真实业务账户、切换运行服务或执行数据库迁移。

| 检查 | 结果 |
| --- | --- |
| PI Python 单元测试 | 6 项通过：甘特图、可见范围、任务详情、工作台与偏好隔离 |
| PI Python 语法 | 24 个 Python 文件解析通过 |
| Core 定向测试 | 26 项通过：密码 API、登录状态、导航顺序、路由解析 |
| Views 定向测试 | 286 项通过：登录、看板、导航、成员标签、培养入口、附件预览与 PPTX 分页 |
| Web 代理测试 | 66 项通过 |
| 脚本测试 | `pnpm test:scripts`，117 项通过 |
| Go 包测试 | `internal/auth`、`internal/documentpreview`、`cmd/migrate`、`internal/migrations` 通过；密码相关 CLI 测试通过 |
| ESLint | 57 个变更 TS/TSX 文件，0 错误；登录页存在 1 个原有的 Hook 依赖警告 |
| TypeScript | Core 已通过；Views 两次未完成，后一次返回 `SIGKILL`；Web 类型检查未执行 |
| 发布内容检查 | 对自定义增量检查文件类型、私钥与常见令牌格式、本机地址和内部工单标记；未发现这些模式的残留。未导入业务附件、凭据、提示词文件、内部交验报告或原私有提交历史 |

第一轮 Core 测试有 1 项在资源受限容器中超过默认 5 秒限制。降低并行度并将超时上限设为 20 秒后，26 项全部通过。组件测试仍有 React `act` 提示，测试通过。

完整 `cmd/multica` 套件中 684 个顶层测试通过，2 个顶层测试失败：`TestDaemonStopForceHandlesUnresponsiveHealthWithVerifiedProfilePID` 和 `TestDaemonStopForceRefusesUnverifiedPIDAndForeignProfile`。使用未修改的 `v0.11.1`，在同样的隔离 Go 容器中运行这两个测试，也复现相同失败；具体根因仍待查。不能将密码 CLI 定向测试通过理解为完整 CLI 验收通过。

Views 类型检查在 1800 MiB 内存限制的隔离容器中未完成，2700 MiB 限制下重试明确返回 `SIGKILL`。这不是通过结果，也未取得足以断言具体根因的内核证据。首次基线 CLI 对照的 Go handler 编译在 650 MiB 限制下也被信号终止；提高该对照容器限制到 1400 MiB 后完成编译并复现上述两个失败。没有为此重启共享 Docker 或修改运行服务。

未执行完整前端套件、完整 `make check`、生产构建、真实浏览器交互、真实成员多账户权限验收、数据库驱动的 handler 集成测试或线上服务回归。本次仅交付开发源码快照。
