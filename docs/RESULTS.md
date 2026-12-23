# 构建和验收记录

以下记录区分开发机模拟、运营方回传的实机结果和外部独立复现。文中 `out/` 路径为本地审计材料，不随源码发布。

## v1.1.0 生产验收（2026-12-23）

[正式版本](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/tag/v1.1.0) 使用 [Shielded Labs v0.3.0](https://github.com/ShieldedLabs/zero-indexer/tree/15206e145c70f9e8ac7a57cd6a470ef6a037779e)。两台独立运行器在 [StageX 构建](https://github.com/NoirWallet/zero-indexer-shim-nitro/actions/runs/51339591511) 中生成逐字节相同的 EIF。项目方复算了两份镜像的 CRC、PCR 与 SHA-256，并用 Nitro CLI 交叉核验。与 v1.0.0 相比，应用文件中仅 `rootfs/shim` 变化，镜像版本字段也已更新。内核、启动器、网络组件和 `shim.env` 保持一致。

| 项目 | 核验值 |
| --- | --- |
| [部署提交](https://github.com/NoirWallet/zero-indexer-shim-nitro/tree/3d28e338b9babb861057f4e47e40efff0acf4e99) | `3d28e338b9babb861057f4e47e40efff0acf4e99` |
| [EIF SHA-256](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.1.0/EIF.SHA256) | `03bd360b856380c1840808f760536b6c2aa62e7c5d41bd0ca9b9f547d8b25754` |
| [release.json SHA-256](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.1.0/release.json) | `174cf6f71e87951b49b0fa5badc07a2ae82b18f591d998c7ed3e992a5cb59c8a` |
| PCR0 | `6684106582269dbf3332cf6e79114f4174a0e6e6bf8ac6c4b363c31513ccc851925d5eb1b284053ed72f8c2662deb51c` |
| PCR1 | `0d6cca16c29c40d47eb5611714ab9a296bf8610fe9b93b813c31270e9bddb5478d8b614a6e8365f70cdf86331a427e77` |
| PCR2 | `5c85f128fb0dca2d3b4174e3352bcb6a982066bc63a23dacff15348310478b5ebffa22452bf498b37315c1211458e8f9` |

[发布工作流](https://github.com/NoirWallet/zero-indexer-shim-nitro/actions/runs/51344890618) 在 [发布分支提交](https://github.com/NoirWallet/zero-indexer-shim-nitro/tree/2cff6e2495096b4fb8074fc6f5d602036461b5ec) 上签发了五份元数据的证明。下载[验签与复现说明](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.1.0/REPRODUCE.md)和[签名证明](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.1.0/provenance.json)核实来源。EIF 文件本身未签名。发布附件记录的是构建时的状态，实机验收随后完成。

| 检查 | 结果 |
| --- | --- |
| 本地回归 | Shim 与 wire 共 297 项通过、3 项按默认设置忽略。Python 49 项通过，固定版 ZecBlock 回环模拟测试 4 组通过 |
| NU8 模拟 | V5、V6、V7 样本按预期到达模拟 Hub。对相同的 NU8 V5、V6 查询样本，v1.0.0 返回 NOT_FOUND 和 HTTP 503，v1.1.0 返回预期交易和 HTTP 200 |
| 首次切换 | 旧服务停止任务完成，但其停止命令返回 1。控制器中止切换，自动恢复 v1.0.0，并重新核对恢复后的实例和文件 |
| 单机重试 | 运营方回传 `production_committed`。运行态 PCR 匹配，持久配置生效，健康任务成功，健康定时器恢复 |
| 确认前公网检查 | 16:57:16 和 16:58:16 UTC 两轮通过 |
| 确认后公网检查 | 16:59:15 UTC 和原 10 分钟保护窗口结束后的 17:07:51 UTC 均通过，HTTP/2 200。各轮叶证书指纹一致 |

每轮包含两个独立随机挑战及项目方运行的[固定版 ZecBlock 观察器](ZECBLOCK.md)。三次检查均返回 `verified`、`matched` 和 `published_match`。核对了各连接的叶证书一致性，使用第二个随机数验证首份证据时按预期拒绝了重放。

实机观测仅覆盖受测连接。本次维护没有发送真实钱包交易，未验证主机重启自启、完整 ACME 续签周期或 v1.1.0 正式提交后的实机回退。监控方独立重建和正式收录仍待确认。

## v1.0.0 正式发布记录（历史）

[正式版本](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/tag/v1.0.0) 对应 [StageX 源码](https://github.com/NoirWallet/zero-indexer-shim-nitro/tree/c6c382ad2b7aa48bd8ea9b4979af2c1e0fc83fcb)。核对 [GitHub 发布证明](https://github.com/NoirWallet/zero-indexer-shim-nitro/actions/runs/50655448943) 和[复现说明](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.0.0/REPRODUCE.md) 后使用 [release.json](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.0.0/release.json)。[元数据工作流源码](https://github.com/NoirWallet/zero-indexer-shim-nitro/tree/16738ea1b791109ed35c986a9b1eb07dd15bfd3c) 与被度量的部署提交分别记录，便于核对签署者和软件版本。

| 项目 | 记录 |
| --- | --- |
| 部署提交 | `c6c382ad2b7aa48bd8ea9b4979af2c1e0fc83fcb` |
| EIF SHA-256 | `44dbd651f1bba059a4d15c0ca39e381b0a126a86ae98a2d461bae354dee7c573` |
| PCR0 | `dd7310665b46f3a72ba92befb6687d156fb83bb370b513d50b7ce02b6dcced241e0cff3b6d6535588644078c369ac610` |
| PCR1 | `0d6cca16c29c40d47eb5611714ab9a296bf8610fe9b93b813c31270e9bddb5478d8b614a6e8365f70cdf86331a427e77` |
| PCR2 | `38cb90dd15ed5e338de655fd968c6f8d7817202129d49795f941972cef8396f79c1184c130be79ac57a3eec259be3fa3` |

[两台运行器的构建及对比](https://github.com/NoirWallet/zero-indexer-shim-nitro/actions/runs/50648951813) 与上游原版重建核验均已通过。运营方在 2026-12-20 的 StageX 限时试运行中确认运行态 PCR、两次新挑战、TLS 绑定、重放拒绝和 ZecBlock 观察器检查通过。该次试运行结束后先恢复了旧版。以下记录来自随后进行的正式部署。

## 2026-12-20 生产验收

生产入口为 `POST https://tee.zknoir.com/attestation`。验证器使用已发布的 `release.json`，其 SHA-256 为 `e0c36e175772e8576febe61d21e98e0dfb4e44b43e02e3902e0f311027b3e0bd`。

| 检查 | 结果 |
| --- | --- |
| 切换前模拟 | 39 项本地测试通过，含超时、证书变化、回滚和持久化流程。使用模拟 systemd、Nitro CLI 和网络应答 |
| 持久化前公网挑战 | 18:01:47 和 18:02:53 UTC 两轮均通过。每轮包括两次独立工具挑战和一次固定版 ZecBlock 观察器挑战 |
| EC2 运行态 | 运营方回传 `production_committed`。EIF 摘要与上表相同，运行态 PCR 匹配，持久化配置生效，健康检查定时器恢复，HTTP/2 200 |
| 持久化后公网复检 | 18:03:40 UTC 及原 10 分钟回滚窗口结束后的 18:12:29 UTC，每轮两次独立挑战及固定版 ZecBlock 观察器均返回 `verified`、`matched` 和 `published_match` |
| 公网健康检查 | 18:04:30 和 18:12:30 UTC 访问 `/healthz`，TLS 1.3、ALPN h2、HTTP 200，叶证书指纹与复检一致 |

检查使用[固定版本的 ZecBlock 观察器](ZECBLOCK.md)，由项目方运行。上述结果只覆盖采样的连接。独立方可以使用已验签的基线与[验证工具](../README.zh-CN.md#第三方验证)重新挑战端点。监控方独立重建及正式收录仍待确认。本次维护未发送钱包交易，未测试宿主机重启、完整证书续签周期或正式版本提交后的实机回滚。

## 早期 mac-cross 单机真实 Nitro 限时试运行

**运营方回传的实机和公网验证均通过。** 原始摘要见 EC2 与 Mac 输出（本地 `out/evidence/nitro-trial.json`）。候选使用下表的生产路由 EIF。运营方随后主动提前回退，恢复回执与开发机公网检查（本地 `out/evidence/nitro-rollback.json`） 均通过。维护结束时运行的是旧版 Shim，候选的原生证明能力未常驻生产。

| 检查 | 回传结果 |
| --- | --- |
| EC2 控制器 | trial_ready，非调试实例的三项运行态 PCR 与候选相符，HTTP/2 200，取得证明文档，回滚定时器已核验 |
| Mac 独立验证器 | 两次随机挑战均通过 AWS 证据验证、同连接 TLS 绑定和三项候选 PCR 检查 |
| 重放反例 | 使用第二个 nonce 校验首份文档被拒绝 |
| 固定版本 ZecBlock observeEndpoint | 证据 verified、TLS matched、候选 PCR 匹配。由运营方运行，未收到监控方收录确认 |
| 提前回滚 | 运营方提交 return 时倒计时尚余 382 秒。随后 original_restored、original_healthy，旧版 PCR 匹配、主机本地 HTTP/2 200、健康定时器已恢复 |
| 回滚后公网检查 | 2026-12-18 18:09:26 UTC 从开发机用 Node 发起 HTTPS GET /healthz，WebPKI 通过、TLS 1.3、ALPN h2、HTTP 200。系统 curl 不支持要求的选项，改用 Node 完成 |
| 版本信任 | release 为 unconfirmed。仅对照当时的本地构建结果，该版本没有正式发布 |

回执未包含签名文档、挑战时刻或证书指纹，不能用摘要重新验签。控制器中的 remainingSeconds 为采样值。命令仅测试健康与证明接口，未覆盖钱包业务、Hub 端到端行为、证书续签或完整故障恢复。

## 历史 mac-cross 生产路由候选（未发布）

根据运营方回传的两次只读检查，现有 EIF 的文件 SHA-256 与启动器固定值一致，镜像中原版 Shim 和 ShieldedLabs v0.2.0 的 EXPECTED_SHA256 相同。旧文件 PCR0/1/2 与旧运行实例相同。旧镜像由运营方本地检查，本轮未直接访问 AWS 账户。

| 项目 | 新候选 A、B |
| --- | --- |
| EIF SHA-256 | `96abdd1e9d7cebc73abb3c6799118bfec363b8b057b53126354c132af58594e1` |
| Shim SHA-256 | `64267a945f74d3d5c24bb79d6c263013e6d4d8b898ef802f0effabc2cf7d0c99` |
| PCR0 | `ed00bd0b3b3f27416a66885d11ed916941c9355e678bd0128a78d380b7395af730917a8e99fb1c84b2be74819e3f1b04` |
| PCR1 | `0d6cca16c29c40d47eb5611714ab9a296bf8610fe9b93b813c31270e9bddb5478d8b614a6e8365f70cdf86331a427e77` |
| PCR2 | `d39ade54f0548ec69e915d3499310be17002f1feeaa5a17855588286f3bf7ba3193a1883cab6ee5a647420e1eca17643` |

1. 通过。运行 `PROFILE=mac-cross CARGO_HOME="$PWD/.work/cargo" CARGO_NET_OFFLINE=true scripts/reproduce.sh config/production.json out/production-candidate`。同一台 Mac，两次独立源码目录、Go 缓存和 Rust target。两份未签名 EIF 逐字节相同，Nitro CLI 1.5.4 返回 CRC 通过、PCR 一致。详见 A（本地 `out/production-candidate/a/describe.json`）、B（本地 `out/production-candidate/b/describe.json`）、对照（本地 `out/production-candidate/comparison.json`）。
2. 通过。对 a、b 分别运行 `python3 -B -m scripts.check_routes out/production-candidate/a --observed out/production-inspection.json`。从 EIF 读取的环境文件与配方生成的内容逐字节哈希匹配。旧 /app/shim.env 的 11 项已知设置全部保留，仅增加 ZIS_NITRO_ATTESTATION=true。见 配置对比（本地 `out/production-candidate/routes-a.json`）。Shim 与上一轮实验构建为同一二进制。新镜像仍使用 Go 启动器和新打包规则，和旧生产镜像的其他组件存在差异。
3. 通过。断网只读 Linux amd64 容器加载新设置，检查 /proc/net/tcp，确认 0.0.0.0:8080 监听，443 与 49502 未监听。未建立生产连接或申请证书。该项覆盖 Linux 进程启动，不覆盖 Nitro 内核、NSM 和实际 TLS 签发。
4. 通过。`python3 -B -m unittest discover -s tests -v` 共 11 项。模拟宿主程序验证 vsock、443 到 8080 的转发参数、CID 16、1 vCPU 和 2048 MiB 参数以及按实例 ID 退出。部署脚本 plan 正确拒绝未发布的 mac-cross 候选。Rust 与 ZecBlock 用例见前轮记录，本轮未修改 Shim 或验证器代码。
5. 运营方已完成上述单机试运行。已核实旧服务恢复。未实测定时到期自动回退、完整 ACME 生命周期、跨机构重建、正式发布和 ZecBlock 收录。没有将观测结果提升为可信 release.json。

## 原隔离实验镜像

在同一台 Apple Silicon Mac 上，使用 Rust 1.96.0、musl-cross GCC 9.2.0 和 Go 1.26.2 交叉编译 Linux amd64。下表来自最终两次干净构建，各自使用新源码树、新 Rust target 和新 Go 缓存，共享已经下载的锁定依赖包。读取工具为从 Amazon Linux 2023 已验签 RPM 提取的 AWS Nitro CLI 1.5.4，运行于无网络的容器内。两次均为 EIF v4、CRC 正确、未签名。无真实设备参与。

| 项目 | A 值 | B 对照 |
| --- | --- | --- |
| 原版 EXPECTED_SHA256 | `ce5eca65d4146cf3fb5fa021c1826d4320e22a26d624f18b97f14a7a5419dadd` | 仅核对固定上游文件，未复算成功 |
| 补丁 SHA-256 | `a679e0bc37536e876afed9da34fdc756c20e1efa4d6db37562798d93997f3717` | 相同，新模块单列在 inputs.json |
| 实验 Shim SHA-256 | `64267a945f74d3d5c24bb79d6c263013e6d4d8b898ef802f0effabc2cf7d0c99` | 相同 |
| EIF SHA-256 | `15275944a7fcd626011ac1a39a0051c67c856c94f085f2b73df10e419b400ed2` | 相同，另用 cmp 逐字节比对 |
| PCR0 | `ada04e33fd260190aa2684c2d4c7da2a69cf61323ccdf4da014ccac7261ce7d54dbd16186fd1c9666adfe6be3fb093ae` | 相同 |
| PCR1 | `0d6cca16c29c40d47eb5611714ab9a296bf8610fe9b93b813c31270e9bddb5478d8b614a6e8365f70cdf86331a427e77` | 相同 |
| PCR2 | `827bdee3d6e2c2efa34783cba8569ae1d2dda0c6fe2ee62e8fd1daeb4227d5c86f78440351066c0c5d3cb3cff1dab37a` | 相同 |

查看 A（本地 `out/candidate/a/describe.json`）、B（本地 `out/candidate/b/describe.json`）、构建输入（本地 `out/candidate/a/inputs.json`）、组件摘要（本地 `out/candidate/a/measurements.json`）、比对结果（本地 `out/candidate/comparison.json`） 和 单项变更（本地 `out/changed-hub.describe.json`）。本地输出由 .gitignore 排除，源码仓库另行发布时请附认证的构建记录。无公开部署 commit，deploymentCommit 为 null，版本为 unconfirmed。

## 命令和结果

| 状态 | 命令或场景 | 结果 |
| --- | --- | --- |
| 通过 | `CARGO_NET_OFFLINE=true scripts/test-shim.sh` | 284 项通过、0 项失败、3 项忽略。含 TLS 1.3、混合密钥交换、原代理和旧 relay、Get/SendTransaction、分流、gRPC-Web、healthz、broadcast-only 下 gRPC 12。两个写测试向量用例和一个需真实链的用例未运行 |
| 通过，模拟 | 上述 Rust 进程内测试 + `tests/loopback.cjs` | 真实回环 rustls，临时自签证书，NSM 测试替身返回 nonce 和绑定数据。h2 优先、HTTP/1.1、无 ALPN、旧连接与轮换后新连接、ACME 挑战关闭、NSM 失败后健康请求、Hub 和后端零连接。非法输入、超限、缺设备、超时和并发许可单测通过 |
| 通过，模拟 | `scripts/zecblock.sh --offline-tests` | 4 组。真实固定 observeEndpoint 代码不变，回环 TLS 和临时测试根、模拟的 P-384 签名 COSE。未改信任根的观察器和独立工具均拒绝模拟链。签名、错误根、时间、重放、PCR、域名、指纹、重定向、响应超限等反例通过。此测试的签名服务与上一行的 Rust 服务分别运行 |
| 通过，模拟 | `python3 -m unittest discover -s tests -v` | 11 项。原生产设置逐项对比、错误端口与覆盖配置拒绝、模拟转发及 CID、只读镜像检查与输出过滤、配置拒绝、确定性打包、变更和篡改、部署计划、模拟升级回滚、旧主机和生产域名保护、临时 Git 发布基线检查 |
| 通过 | `PROFILE=mac-cross CARGO_HOME="$PWD/.work/cargo" CARGO_NET_OFFLINE=true scripts/reproduce.sh config/lab.json out/candidate` | 两次全量编译，CLI 与独立计算相符。脚本最终版与修复编译路径后上一轮 out/validated 镜像一致 |
| 通过 | `scripts/check-candidate.sh out/validated/a` | 只将 192.0.2.10 改成 192.0.2.99。CLI 确认 PCR0 和 PCR2 改变，PCR1 一致，旧基线无法匹配 |
| 通过，容器 | `docker run --rm --network none --platform linux/amd64` 挂载实验目录 | gvproxy v0.9.1、Shim CLI、冲突开关拒绝、require-diversion 无 Hub 拒绝、导入实验配置后进程运行至 3 秒超时。Shim Cargo 包自身的 --version 为 0.1.0，上游仓库 tag 为 v0.2.0 |
| 通过 | `bash -n`、`node --check`、`rustfmt --check`、`gofmt -l`、`shasum -a 256 -c` | 脚本语法、Rust 和 Go 格式、构建输入文件摘要 |
| 失败，未完成 | 上游 `sh shim/deploy/assemble.sh` 后 `docker build --platform linux/amd64 --target export` | 构建在 cargo fetch 的 Nym 阶段停滞，Docker 虚拟磁盘可用空间为 0，已取消该构建。没有清理其他镜像、缓存、容器。原版实际二进制未核验 |
| 未执行 | `scripts/release.sh`、跨机器独立 StageX 重建、真实生产基线签发 | 需有空间与网络的构建机和认证公开源码提交。未生成可发布的 release.json |
| 未执行 | `scripts/inspect.sh`、真实部署、回滚、ACME 生产签发和续签、`scripts/accept.sh` 公网成功路径、ZecBlock 正式收录 | 无授权的独立测试域名和 Nitro 测试主机。此行仅指原实验配置。后续生产路由候选的实机结果见文首 |

初测发现并处理的问题包括 Cargo 默认镜像 404、沙箱禁止监听回环、临时证书同名、两个构建绝对路径导致本地 proto crate 哈希不同、Bash 3.2 在复合判断失败后未退出。首轮域名拒绝测试在 DNS 解析时被沙箱拦截，未建立连接。现已显式退出并用替身防止保护测试联网。首轮差异产物已排除。实测日志保留在 out/evidence（本地 `out/evidence/`）。


## 单机检查补充

`python3 -B -m unittest discover -s tests -v` 已通过 21 项，包含模拟 SSH 上传与重复上传保护、健康任务执行中及结束状态、旧镜像身份变化、端口转发冲突、候选摘要和 CRC、PCR 不一致反例。两段可粘贴命令经过模拟 systemd 和 Nitro CLI 的本地演练，候选文件使用本地实际字节。未在生产机执行。见[单机顺序](SINGLE_HOST.md)。

第 2 步由运营方在 EC2 完成，候选离线哈希、CRC、PCR 以及旧服务最近一次健康任务均通过。第 3 步仅在本地临时目录进行备份还原演练，副本内容和还原模式通过检查。异常路径覆盖摘要不一致、运行态异常、符号链接、CRC 不符及实例 ID 改变。见 本地测试记录（本地 `out/evidence/single-host-backup-tests.log`）。

第 3 步已由运营方在 EC2 完成，7 份文件、4 个 unit、旧 EIF 和实例连续性均通过。新增第 4 步模拟演练后，Python 测试共 26 项通过。另用真实候选文件、模拟旧实例及已记录的 CLI 输出，在 Mac 临时目录演练准备流程。模拟过程中把非 root 临时目录误配为 root 身份时被权限检查拦截，使用实际目录属主演练后通过。未在生产机执行第 4 步，未测试真实停机和恢复。本地记录（本地 `out/evidence/single-host-rehearsal-tests.log`）

第 4 步收到运营方的准备回执，计划摘要与本地重建一致。已授权维护窗口中的停机试运行。第 5.1 步本地测试采用模拟 systemd、CLI 和健康应答，Python 测试共 33 项通过，覆盖未激活时保护、错误会话及多实例拒绝、回滚后健康检查与定时器恢复顺序。本轮仅是本地模拟，后续实机结果见文首。本轮记录（本地 `out/evidence/single-host-guard-tests.log`）。预期 guard.py SHA-256 为 `59d04a7776e547f3d55684ea69549f8b80665e570de0afc71664f289459d3b63`。

## 单机试运行控制器

运营方回传第 5.1 步探测通过。控制器使用的恢复程序 SHA-256 与第 5.1 步回执一致。第 5.2 步回传结果见文首。Python 测试（本地 `out/evidence/single-host-trial-tests.log`） 44 项通过，包含模拟计时器验证失败、停机中断、启动失败和空槽恢复、身份冲突、非重复执行和提前回退。验证器测试（本地 `out/evidence/trial-verifier-tests.log`） 4 组通过，使用回环 TLS 和临时签名根。已执行本地 --trial-preflight。没有从开发机启动 EC2 维护、发送生产挑战或广播交易。
