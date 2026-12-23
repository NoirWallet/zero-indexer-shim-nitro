# ZecBlock 收录材料草稿

Noir 于 2026-12-23 将 v1.1.0 部署至生产环境。以下材料供维护者复核，收录状态以[监控方公开列表](https://zecblock.com/network/attestations)为准。

| 项目 | 拟提交内容 |
| --- | --- |
| 主机与角色 | tee.zknoir.com，Zero Indexer Shim，broadcast-only |
| 网络 | 待运营方确认主网或测试网 |
| 接口 | `POST https://tee.zknoir.com/attestation`，HTTPS 443。固定观察器经公网 IPv4 验证了 TLS 绑定、Nitro 证明与正式基线中的三项 PCR |
| 协议 | 32 字节标准 Base64 nonce。响应仅 document。签名中 tls.mode 为 tls，tls.domain 为实际域名，tls.certfp 为叶 DER 的 SHA-256 |
| 上游 | [Shielded Labs v0.3.0](https://github.com/ShieldedLabs/zero-indexer/tree/15206e145c70f9e8ac7a57cd6a470ef6a037779e) |
| 部署源码与固定提交 | [`3d28e338b9babb861057f4e47e40efff0acf4e99`](https://github.com/NoirWallet/zero-indexer-shim-nitro/tree/3d28e338b9babb861057f4e47e40efff0acf4e99)，配置 `config/production.json`，StageX x86_64 |
| 测量与基线 | [v1.1.0](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/tag/v1.1.0)、[基线](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.1.0/release.json)、[构建记录](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.1.0/build-info.json)、[验签与复现](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.1.0/REPRODUCE.md)、[双机比对](https://github.com/NoirWallet/zero-indexer-shim-nitro/actions/runs/51339591511) |
| Hub 复核 | 原 EIF 和 v1.1.0 的静态配置均为 `100.22.84.100:443`，TLS 名 `hub.zcash.caution.co`。该 Hub 为现有交易目的地，证明由 Shim 内部 NSM 生成。核对配置、实际可达性和 Hub 自身证明时分别记录 |
| 验证记录 | [生产验收](RESULTS.md)记录了 2026-12-23 16:59:15 和 17:07:51 UTC 的两轮上线后公网复检。每轮两次独立工具校验和一次原版观察器校验均为 `verified`、`matched`、`published_match` |

观察器固定在 [Kenbak/zecblock cb8c4b9](https://github.com/Kenbak/zecblock/blob/cb8c4b9a3a525be1d5e435825b331660eefeda41/server/lib/attestation-verifier.mjs)，验证库标识为 `cipherscan-nitro-v1:ba0d0c57de673c8576c91a8730775a87575f5c10`。安装和基线参考 [ATTESTATIONS.md](https://github.com/Kenbak/zecblock/blob/cb8c4b9a3a525be1d5e435825b331660eefeda41/server/deploy/ATTESTATIONS.md)。

建议维护者从经审查提交检出代码，按 [操作手册](OPERATIONS.md) 在独立主机运行 `PROFILE=stagex scripts/reproduce.sh config/production.json out/independent`，核对三项 PCR 与已签名发布记录，再使用 `scripts/zecblock.sh https://tee.zknoir.com/attestation release.json` 检查线上应答。脚本仅以 published 身份传入基线。应将 referenceUrl 指向可长期访问、可审计的认证发布记录。

现有监控方的独立重建流程使用 Caution 工具链。本仓库采用自建 EIF，需要监控维护者接入或手工审查独立构建流程。published_match 表示匹配发布方基线。reproduced_match 要求监控方审核独立重建结果并设置对应权限。正式收录还需他们更新注册表。探测仅覆盖该次连接，不能外推到每次钱包调用。
