# 构建、验收与运维

**生产单机已部署 [v1.1.0](RESULTS.md)。** 保留 v1.0.0 的镜像和启动管理程序用于应急。v1.0.0 无法正确处理 NU8 分支，回退后即使健康检查暂时返回 200，也要单独评估业务兼容性。下方独立主机的激活和回滚命令不适用于该主机。[单机试运行记录](SINGLE_HOST.md)中的一次性命令已经失效。

## 迁移前的生产快照

运营方提供的输出显示，shim-production 以 CID 16、1 vCPU、2048 MiB 运行，Flags=NONE。镜像元数据为 Linux amd64、Nitro CLI 构建版本 1.5.3、内核 4.14.256，入口为 /app/start.sh。磁盘 EIF v4 的 CRC 校验成功，未签名。三个 PCR 与运行态一致，运行态 PCR0 也匹配启动器。运营方第二次检查确认原 EIF 文件的 SHA-256 与启动脚本固定值一致，内含 Shim 的 SHA-256 与上游 v0.2.0 发布值一致。原生产主机的 noir-gvproxy.service、noir-shim.service 和 noir-shim-health.timer 均处于 active。此快照只供迁移核对，不构成第三方证明或新版本基线。

在 Mac 项目目录运行下列命令，将 YOUR_HOST 替换为已配置的生产 SSH 别名。脚本经标准输入传递，只读现有镜像、启动器和 systemd 的状态，不会上传或执行 EIF 内的脚本。

```bash
ssh -T YOUR_HOST 'sudo -n python3 -I -B -' < scripts/inspect_routes.py
```

若已在 EC2 终端，可直接粘贴本地产物 out/read-only-inspection.txt 的完整内容。该工具仅支持当前启动器的哈希格式和双 ramdisk、未压缩 newc 的 AWS EIF v4。若文件与启动器哈希不同，停止解析。输出包含允许列出的地址、名称、开关和哈希。静态赋值可能受条件、其他文件或变量覆盖，遇到缺失、多个值或 unresolved 时先在主机本地核实。不得自动采用观测数据生成生产配置或发布基线。

## 先核实部署输入

1. 在有权限的主机本地运行 `scripts/inspect.sh`。脚本仅显示运行状态、资源、度量与文件哈希。另在受控终端核对 `systemctl cat noir-shim.service noir-shim-health.service noir-shim-health.timer`、原启动器、Hub/后端 TLS 名、分流方式和 gvproxy 映射。完整 unit 可能含敏感配置，不要发送原文。父机上的设备情况不能证明子环境中 NSM 可用。
2. 源码确认上游默认 Caution relay 为 true，历史记录为 false。候选保持 false，新增原生开关为 true。上游支持 `ZIS_REQUIRE_DIVERSION`，实测缺 Hub 时进程拒绝启动。未确认原部署仓库提交、当前证书、健康检查脚本、网络 ACL 和实际流量路径。
3. 核对 `config/production.json` 与旧 EIF 中 `/app/shim.env` 的配置，并将审核通过的文件纳入公开部署提交。用于独立环境的 `config/production.example.json` 仍为空模板。若生产使用 Nym、不同协议、其他架构或特殊隐私策略，停止使用当前直连构建模板，先按该配置适配并重新验证。补丁保留上游可选 Nym 源码和完整锁文件更新。直接构建由 `build/direct.py` 仅剔除未使用的可选 Nym 构建依赖，并使用独立锁文件。没有替换任何交易分流实现。
4. 实验 `lab` 固定 TEST-NET-1 和 .invalid。隔离验收使用 `stage=test`、独立真实测试域名以及隔离的模拟 Hub 和后端，正常签发公信 TLS 证书。可用 `stage=staging` 构建 ACME staging 调试镜像，正式部署脚本只接受 test 或 production 及完整基线。测试域名不能为生产域名。生产 `stage=production` 只接受 tee.zknoir.com。无需凭据、ACME 账户密钥或 TLS 私钥。不要给测试镜像真实钱包流量。

## 可复核的构建

依赖 Bash、Git、tar、Python 3.10+、jq、shasum、Go 1.26.2、Docker BuildKit、AWS Nitro CLI 1.5.4。推荐独立 Linux amd64 构建机。macOS 需要有 amd64 模拟能力的 Docker Desktop 和 bsdtar，可用 `scripts/get-cli.sh` 提取校验摘要固定的 CLI，在断网容器内执行 describe-eif。验证依赖见 README。

```bash
# StageX 默认构建，输出目录必须不存在
scripts/build.sh config/lab.json out/single
scripts/reproduce.sh config/lab.json out/review
scripts/check-candidate.sh out/review/a

# 本地 Apple Silicon 实验构建，另需 x86_64-linux-musl-gcc 9.2.0
rustup toolchain install 1.96.0 --profile minimal --target x86_64-unknown-linux-musl
PROFILE=mac-cross scripts/reproduce.sh config/lab.json out/mac-review

# 按现有生产路由离线构建，禁止作为测试服务直接启动
PROFILE=mac-cross scripts/reproduce.sh config/production.json out/production-review
# 如需与运营方检查结果对照，将 inspect_routes.py 输出的 JSON 保存在本地
python3 -B -m scripts.check_routes out/production-review/a --observed out/production-inspection.json
```

v1.1.0 使用 StageX。按[正式版本的复现步骤](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.1.0/REPRODUCE.md)和受信基线复核生产构建。两种工具链各自建立度量，禁止混用。mac-cross 在专用固定路径 `/private/tmp/noir-indexer-v030-musl` 下串行编译，每轮创建独立目录，退出时移回当前构建工作区。若中断后有残留，先确认没有另一轮构建在运行。每轮 Rust target、Go cache 和检出的源码独立。可通过 CARGO_HOME 指定预取并由锁文件校验的依赖缓存。临时输出在 .work 内。

- 使用 git archive 检出三个明确提交，核对提交及原版 EXPECTED_SHA256。补丁中的 Cargo.lock 变化只增加 SDK、half、serde_cbor 和直接依赖。可用 `bash -c 'source scripts/sources.sh; prepare "$work/review-tree" full'` 查看含原版可选特性的完整补丁树。
- 默认 StageX 使用上游 Containerfile 的 export 阶段、pallet-rust 1.96.0 digest `sha256:abe9b95c93a5afa271f69fcd5eb18c8cd405fe5df6491a63c9418e3a170573dc`、固定 frontend、静态 musl、SOURCE_DATE_EPOCH=1、禁用编译缓存。原版对照保留默认 mixnet-driver，候选直连版本仅选默认 Rust 特性。原版重新构建需要 Nym 的 Git 依赖和较多磁盘。
- AWS CLI v1.5.4 的 x86_64 内核、cmdline、init、nsm.ko 组成启动输入。第二个 ramdisk 包含无 shell 的 Go launcher、gvforwarder、Shim、DNS 和固定配置。网络组件使用固定仓库的 vendor、CGO_ENABLED=0、trimpath 和空 Go build ID。按 [AWS EIF v4](https://github.com/aws/aws-nitro-enclaves-image-format) 固定大端头、CRC、无压缩 newc、文件排序、权限、属主 0、时间戳 1 和静态元数据。此流程生成未签名 EIF，使用 PCR0/1/2，不要求 PCR8。
- 输出 `candidate.eif`、`shim`、`gvproxy`、`config.json`、`shim.env`、`inputs.json`、`measurements.json` 和 CLI 的 `describe.json`。复现脚本额外生成 comparison.json。CLI CRC、三项 PCR、本地重算值及二进制摘要必须一致。若不同，分别对比 inputs、shim、文件顺序和元数据，禁止沿用旧基线。
- 发布在干净、已认证的公开部署仓库提交上运行。先将审查后的配置纳入同一提交，确认公开 URL 可获取该 commit，校验最终改动并设置下方变量。脚本不提交、不推送。它先实际重建原版并核哈希，再构建两次 StageX。任何一步失败即停止生成基线。release.json 只包含 sourceUrl、commit 和 pcrs，位于镜像外。应签名发布该文件、源码提交、EIF 摘要、gvproxy 摘要和配置审核记录。部署端要独立核实签名与摘要。

```bash
scripts/release.sh "$TRACKED_CONFIG" "$PUBLIC_REPO" out/release
scripts/deploy.sh plan out/release/a
```

## 隔离主机与切换

以下命令均由运维在批准窗口执行。仅用于另一台空闲的自有 Linux x86_64 Nitro 主机。保留原 EC2、原域名记录、原 EIF、基线、服务和健康定时器。提前准备 Nitro 驱动、allocator、nitro-cli 1.5.4、systemd、Python、jq、curl、openssl、flock 和校验工具。确认 CPU 拓扑及预留内存，使用该主机实际可用的合法 CPU 数和 MiB。安全组按原策略限制 TCP 443 和必要出站。入口只做 TCP 透传，Cloudflare DNS-only。拒绝 TLS 卸载。gvproxy 的 vsock 监听仅用于专用单 Enclave 主机，管理 Unix socket 在 0700 运行目录中。保留原有出口限制并核对路由，防止额外暴露宿主机服务。

```bash
# 从已认证发布记录读取 EXPECTED_EIF_SHA256，禁止从不可信候选文件自动赋值
sudo scripts/deploy.sh activate out/release/a --apply "$EXPECTED_EIF_SHA256" "$CPUS" "$MIB"
systemctl status noir-nitro.service
nitro-cli describe-enclaves
```

脚本拒绝已知旧生产主机，使用独立 `noir-nitro.service`、`/opt/noir-nitro/releases/<EIF SHA256>` 和 current/previous 链接。首次安装还要求没有运行中的 Enclave。部署前从 EIF 回读并校验 Shim 和完整环境文件，启动前校验文件集合。新主机的候选 Enclave 固定使用 CID 16，沿用访客连接 vsock://3:1024/connect 和父机监听 vsock://:1024。父机将 TCP 443 透传至 192.168.127.2:8080，由内部 Shim 提供 TLS。192.168.127.2 是新启动器配置，旧主机具体 tap 地址和端口映射需现场核实。仅跟踪并终止本实例 ID。旧主机的启动器固定了原文件哈希及 PCR0，禁止原地替换镜像或绕过检查。服务无自动重启。若出现非预期失败，先检查状态和日志，再决定回滚。任何外部切流都单独人工批准。

隔离测试先让新测试域名通过公网 IPv4 指到该测试主机，允许 ACME TCP 443 挑战。确认非 DEBUG、运行态三项 PCR 与本次基线相同。核对真实 NSM、时间、TLS 链、域名和 DNS。确认 healthz 在 h2 返回 200。测试用 curl 需支持 HTTP/2。

```bash
SHIM_TEST_HOST="$TEST_DOMAIN" scripts/accept.sh out/release/release.json
curl -q --http2 --fail --max-time 15 --write-out '%{http_version} %{response_code}\n' "https://$TEST_DOMAIN/healthz"
```

accept 会核对两个实际 HTTP 版本、两个新挑战、错误 nonce、逐个 PCR 反例、独立验证以及 ZecBlock 原版观察器。实机还应在测试端断开 NSM、施加并发和慢请求并同步检查钱包 RPC、Hub 和后端访问计数，在模拟路由上完成真实钱包客户端回归。任何实机故障注入均应限定测试机。切回正式域名或修改任何配置必须重建并生成新基线。正式证书签发依赖该域名的 443 已能到达新 Enclave，切换前安排维护窗口和 DNS 回退，避免同时向旧新两端随机分流挑战。

## 监控、轮换和回滚

独立监控机定期运行 `scripts/verify.sh --url https://tee.zknoir.com/attestation --baseline release.json --json`，对非零退出、证据不新鲜、版本变动、健康失败和证书临期报警。维护时记录公开摘要、状态和时间即可。轮换由 rustls-acme 驱动，无盘密钥，正常续签无需重启。保留旧 h2 连接并与新连接分别核对指纹。避免重启循环导致 ACME 额度耗尽。

若异常，先将 DNS 或外部 TCP 流量恢复至保留的旧主机，确认旧健康检查和对应基线，再在新主机运行 `sudo scripts/rollback.sh --apply`。有 previous 时恢复该目录并启动，首次安装则停用候选服务。回滚后再检查真实证书、服务、PCR、健康和钱包，核对监控基线。旧版若未支持证明应显示未确认。脚本不改变 DNS、旧镜像或旧主机。
