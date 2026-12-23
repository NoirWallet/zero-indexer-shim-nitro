# Noir Zero Indexer Shim 独立证明

[English](README.md)

目标入口为 `https://tee.zknoir.com/attestation`。当前源码使用 [Shielded Labs v0.3.0](https://github.com/ShieldedLabs/zero-indexer/tree/15206e145c70f9e8ac7a57cd6a470ef6a037779e) 的固定提交、[补丁](patches/noir.patch)和 [Rust 模块](shim/src/attestation.rs)。无需 Caution 账户、bootproofd、第二个 TLS 端点或付费 API。

**生产版本**　Noir 于 2026-12-23 将 [v1.1.0](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/tag/v1.1.0) 部署到 `tee.zknoir.com`。公网复检验证了 Nitro 证据、TLS 证书绑定和 PCR0/1/2。项目方运行固定版本的 ZecBlock 观察器，结果为 `published_match`。详见[生产验收记录](docs/RESULTS.md)。ZecBlock 维护者独立复现和正式收录仍待确认。

**NU8 支持**　新版支持解析 NU8 分支的 V5、V6、V7 交易。按[上游规则](https://github.com/ShieldedLabs/zero-indexer/blob/v0.3.0/CHANGELOG.md)，配置 Hub 后，Shim 会在本地拒绝无法解析的交易，并将超过 Hub 帧上限的纯透明花费转发至后端。

**验签与复现**　先按[操作说明](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.1.0/REPRODUCE.md)验签 [v1.1.0 发布基线](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.1.0/release.json)。[两台 StageX 运行器](https://github.com/NoirWallet/zero-indexer-shim-nitro/actions/runs/51339591511)产出的 EIF 逐字节一致。[签发工作流](https://github.com/NoirWallet/zero-indexer-shim-nitro/actions/runs/51344890618)为发布元数据生成了证明。复现时使用[部署提交 `3d28e338b9babb861057f4e47e40efff0acf4e99`](https://github.com/NoirWallet/zero-indexer-shim-nitro/tree/3d28e338b9babb861057f4e47e40efff0acf4e99)。

[config/production.json](config/production.json) 沿用运营方从原 EIF 提取的 Hub、后端、域名和 8080 监听端口。公网 443 由 gvproxy 透传到 Enclave 内的 rustls。Shim 通过 Nitro NSM 生成证明，需要经 Hub 处理的交易发往 hub.zcash.caution.co。

历史目录 `out/production-candidate/` 保存早期 mac-cross 候选，启动后具备访问真实业务端点和生产 ACME 的能力。单次维护命令不可重复执行，不要用该镜像模拟钱包交易。实验专用的 `config/lab.json` 使用保留地址和 `.invalid`，原实验产物在 `out/candidate/`。隔离实机验证应另用测试域名和测试路由构建。

- [实测结果和哈希](docs/RESULTS.md) · [文件清单](docs/FILES.md)
- [构建、发布、实机验收和回滚](docs/OPERATIONS.md) · [ZecBlock 对接草稿](docs/ZECBLOCK.md)

## 第三方验证

使用 Node.js 22.23.4+ 或 24 和 OpenSSL 3。独立工具无 npm 依赖，无需 AWS、钱包、服务器权限或上传凭据。按上面的验签说明取得可信的 `release.json` 后，在仓库根目录运行以下命令。每次运行都会向生产端点发起新挑战。

```bash
scripts/verify.sh --url https://tee.zknoir.com/attestation --baseline release.json --json
```

省略 `--baseline` 可诊断证据和 TLS，缺少版本基线时仍退出非零。接受小写 DNS 名的标准 HTTPS 443 路径。每次从系统随机源读取 32 字节，使用新的 TLS 1.3 连接，正常验证域名和证书。15 秒网络截止时间包含 DNS、握手和读取。响应最多 64 KiB，拒绝重定向。在同一响应 socket 读取服务端叶证书 DER。解析器来自固定 ZecBlock 提交的 MIT 版 tee-attestation-js，校验 COSE_Sign1 的原始受签字节和 nonce。另用 OpenSSL 3 仅以固定 Nitro G1 商用区根验证路径、CA 约束和时间。根的 DER SHA-256 已与 [AWS 公布的指纹](https://docs.aws.amazon.com/enclaves/latest/user/verify-root.html) 核对。

| 输出 | 通过条件 |
| --- | --- |
| evidence | verified。证书链、签名、nonce、SHA384 和三个非零 48 字节 PCR 合格，时间位于当前时刻前 300 秒至后 30 秒之间 |
| tlsBinding | matched。签名内 mode、domain、certfp 与 tls、请求域名、本次 socket 证书 SHA-256 一致 |
| release | published_match。PCR0、1、2 与同一份本地基线一致。缺基线为 unconfirmed，有差异为 mismatch |
| reason | 通过时为空。任一检查失败或缺基线均退出非零 |

不采信在线 PCR、manifest 或其链接。工具不会自行把 published_match 改成 reproduced_match。证书绑定证明的是该次被挑战连接使用的证书与所测代码的关系。它无法证明其他客户端连接、Hub 运行状态或某笔交易实际路径。

## 实现边界

1. 保留 rustls 1.3、aws-lc-rs 混合密钥交换偏好、rustls-acme 的内存密钥、自动续签和独立 TLS-ALPN-01 分支。原生开关默认关闭，启用须设置有效 TLS 域名并关闭默认开启的旧 relay。旧 relay 代码保留供上游配置使用。
2. 真实 ACME resolver 在 ClientHello 阶段只选一次。握手使用固定的同一 CertifiedKey，禁止该入口会话恢复和票据，连接持有叶证书摘要。续签后旧连接仍绑定旧证书。挑战握手立即结束，不进入 HTTP。私钥不进入构建输入、文件、宿主机或证明。
3. 原生入口优先协商 h2。在 CORS、gRPC-Web、broadcast-only 和拨号之前处理证明。HTTP/1.1 和无 ALPN 分支只服务证明，其他路径本地拒绝。钱包仍走原来的 HTTP/2 层。未改 classify、intercept、wire、hub、客户端或上游健康检查。
4. 严格 JSON 对象仅含 nonce，标准 Base64 解码恰好 32 字节，校验 Host 或 :authority。限制 1 KiB、3 秒读取、全局 16 个许可、3 秒 NSM 等待。阻塞任务持有许可到 ioctl 实际退出。超时不能取消内核调用，持续卡死时拒绝新的证明。模拟器只在 Rust cfg(test) 或测试私有临时目录中生效。
5. 每个请求调用 [AWS NSM API 0.5.2](https://crates.io/crates/aws-nitro-enclaves-nsm-api/0.5.2)，原样返回签名文档。无 NSM 时返回 503。成功响应禁用缓存，省略未确认的 manifest。测量配置直接写入 EIF 的第二个 ramdisk。启动器只向 Shim 提供该文件中的环境值，不读宿主机注入配置。
6. 输入检查失败使用 400、405、413、415，路径不符 404，忙时 429，设备或签名失败 503。证明不记录客户端地址、nonce、文档或交易。候选禁用诊断并关闭上游请求日志。

## 自动构建和复核

[GitHub Actions 工作流](docs/CI.md) 在私有仓库中只接受手动启动，普通推送和 PR 不分配运行器。手动选择 main 后会先执行回归测试，再单独核对上游原版摘要，并在两台独立运行器上分别构建 StageX 候选。对比任务会从镜像重新计算 PCR，核对输入文件和提交，逐字节比较两份 EIF。产物为未签名的审核材料，工作流不发布版本、不访问生产域名，也不部署到 EC2。

## 本地复核

```bash
scripts/test-shim.sh
scripts/zecblock.sh --offline-tests
python3 -m unittest discover -s tests -v
```

初次需要访问固定源码和依赖。ZecBlock 脚本首次下载原版观察器并校验四份源码摘要。模拟测试只连接回环地址。依赖已准备时可用 `CARGO_NET_OFFLINE=true`。真实设备命令、构建配置及前提见[操作手册](docs/OPERATIONS.md)。

## 组件与许可

Shielded Labs 补丁基于 MIT/Apache-2.0 双许可上游，保留 [MIT 声明](notices/ShieldedLabs-MIT)。AWS CLI 的 init、nsm.ko、内核和配置来自 [官方版本](https://github.com/aws/aws-nitro-enclaves-cli/tree/3e87565ead9fe3485aab39ef480d5e6f0635352e)，宿主 gvproxy 和内部 gvforwarder 使用 [containers/gvisor-tap-vsock](https://github.com/containers/gvisor-tap-vsock/tree/e161590892af8049457a588201bead5788f604fc) 的 vendored 依赖。保留 [Apache 2.0](notices/Apache-2.0) 和 [AWS NOTICE](notices/AWS-NOTICE)。内核及各依赖沿用各自许可，正式分发镜像前按对应版本一并整理第三方许可证及所需内核源码。验证库三个文件保留 Distrust LLC MIT 声明。ZecBlock 观察器按需获取，无须引入其服务端平台。
