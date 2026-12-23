# 文件清单

下表列出仓库中的源文件和配套工具。本地构建产物、维护会话和运行日志由 Git 排除。

| 目录 | 文件 | 用途 |
| --- | --- | --- |
| .github/workflows | `verify.yml` | 自动测试、原版核验、双机 StageX 构建和对比 |
| 根目录 | `.gitattributes`、`.gitignore`、`README.md`、`README.zh-CN.md` | 排除缓存产物，使用与设计说明 |
| patches | `noir.patch` | 相对上游固定提交的修改，涉及 shim/Cargo.toml、shim/Cargo.lock、shim/src/lib.rs、config.rs、main.rs、proxy.rs、tls.rs 和 shim/tests/divert.rs 的 NU8 回环测试 |
| shim/src | `attestation.rs`、`attestation_tls_test.rs` | 原生证明、输入和设备边界测试、TLS 集成测试 |
| build | `Cargo.lock`、`direct.py` | 直连配置的固定依赖树与临时 manifest 处理 |
| build | `eif.py`、`launch.go`、`musl.sh`、`network.sh`、`provenance.py`、`report.py` | 测量配置、EIF、启动器、跨平台编译和构建报告 |
| config | `lab.json`、`production.example.json`、`production.json` | 隔离配置、空模板和核对后的生产路由 |
| deploy | `host.sh`、`noir-nitro.service` | 独立主机上的网络、Enclave 管理和监控 |
| scripts | `sources.sh`、`build.sh`、`check-upstream.sh`、`get-cli.sh`、`describe.sh`、`compare.py`、`ci_compare.py`、`reproduce.sh`、`release.sh` | 固定来源、重建、对照、基线 |
| scripts | `single_host_preflight.py`、`single_host_backup.py`、`single_host_rehearsal.py`、`single_host_guard.py`、`single_host_trial.py`、`upload_candidate.sh`、`inspect.sh`、`inspect_routes.py`、`check_routes.py`、`deploy.sh`、`rollback.sh` | 只读检查、计划、激活与回滚 |
| scripts | `test-shim.sh`、`check-candidate.sh`、`verify.sh`、`zecblock.sh`、`accept.sh` | 本地回归、测量反例、第三方验证和实机验收 |
| tests | `loopback.cjs`、`verifier.test.mjs`、`live.mjs` | 三种协商方式、模拟签名和真实挑战 |
| tests | `test_build.py`、`test_ci_compare.py`、`test_inspect_routes.py`、`test_deploy.py`、`test_release.py`、`test_production.py`、`test_single_host.py`、`test_single_host_backup.py`、`test_single_host_rehearsal.py`、`test_single_host_guard.py`、`test_single_host_trial.py` | 模拟打包、升级、回滚和发布 |
| verifier | `package.json`、`cli.mjs`、`verify.mjs`、`zecblock.mjs` | 独立工具与固定监控观察器入口 |
| verifier/vendor/tee-attestation-js/src | `lib/cbor.js`、`lib/x509.js`、`tee/nitro.js` | MIT 版解码、证书和 Nitro 验签源码，原样保留 |
| notices | `AWS-NOTICE`、`Apache-2.0`、`ShieldedLabs-MIT` | 依赖声明和许可 |
| docs | `CI.md`、`FILES.md`、`OPERATIONS.md`、`SINGLE_HOST.md`、`RESULTS.md`、`ZECBLOCK.md` | 文件、构建运维、实测记录及收录材料 |

## 本地产物

- `out/v1.1.0/` 归档正式发布附件，`out/public-ci-3d28e33/` 保存两台运行器的镜像、离线测量和比对结果。
- `out/production-v1.1.0/` 及其 `followup/` 目录保存单机控制器、备份与回滚回执、重试记录和公网复检摘要。操作材料仅留本机，一次性切换命令不可复用。

- `out/v1.0.0/` 保存 GitHub 正式发布的基线、构建说明、校验文件和发布证明。`out/public-ci-c6c382a/` 保存 StageX 双机构建、离线核验和限时实机试运行记录。
- `out/production-v1.0.0/` 保存主机专用的部署及回滚工具、模拟测试、运营方回执和外部挑战结果。请保留在受控环境。下方早期候选与单机命令只用于追溯历史。

- `out/production-candidate/` 保存两份按生产路由构建的候选及 `comparison.json`、`routes-a.json`、`routes-b.json`。不包含发布基线。
- `out/production-inspection.json` 是运营方提供的静态配置与哈希检查结果。它与 `out/production-observation.json` 仅用于本地核对，不打包到公开源码。

- `out/candidate/a/` 与 `out/candidate/b/` 各有 `candidate.eif`、`config.json`、`describe.json`、`gvproxy`、`inputs.json`、`measurements.json`、`shim`、`shim.env`，另有 `out/candidate/comparison.json`。
- `out/validated/` 保存修复编译路径后的前一对同字节镜像及相同结构的记录。最终版增加了在嵌套 Git 工作目录应用补丁的校验。
- `out/changed-hub.describe.json` 为单项变更的 CLI 对照。另将该文件与 `last-tests.log`、`zec.log`、`final.log`、`pristine.log` 一同保存在 `out/evidence/`。原始本地日志可能含开发机路径，公开前应脱敏。
- `out/noir-shim-source.tar.gz` 为交付源码包，`out/SHA256SUMS` 为本地摘要，均未签名。未包含实验镜像和缓存。
- `.work/` 为可再生成的本地依赖、源码检出、原版观察器和工具缓存，未列入源码包。无需发布。

- `out/production-observation.json` 保存脱敏后的主机观测结果，不作为发布基线。`out/read-only-inspection.txt` 是可粘贴到 EC2 的只读检查命令。

- `out/single-host-step1.txt` 和 `out/single-host-step2.txt` 是当前单机只读预检与候选离线检查命令。第 2 步依赖单独上传的候选。

- `out/single-host-step3.txt` 是现有 EC2 生产主机的备份命令。可通过 `python3 -B scripts/single_host_backup.py > out/single-host-step3.txt` 从本次旧主机快照重新生成。

- `out/production-backup-receipt.json` 保存运营方的第 3 步回执。用 `python3 -B scripts/single_host_rehearsal.py > out/single-host-step4.txt` 生成单机离线准备命令，回执和生成的命令只留本地。

- `out/production-preparation-receipt.json` 是第四步的离线准备回执。`python3 -B scripts/single_host_guard.py > out/single-host-step5a.txt` 生成当前主机的恢复程序安装与一次性调度探测命令。命令和回执只保存在本机。


- `out/production-guard-receipt.json` 保存第 5.1 步回执。`python3 -B scripts/single_host_trial.py` 生成 `out/single-host-step5b.txt`、`out/single-host-status.txt`、`out/single-host-return.txt`，依次用于本次限时试运行、状态查询、请求提前回退。上述内容不进入公开源码包。
- `scripts/check_trial.mjs` 与 `verifier/trial.mjs` 提供维护窗口内的外部诊断。`scripts/zecblock.sh` 校验观察器并分派检查模式。`tests/verifier.test.mjs` 包含本地候选和 PCR 差异测试。

- `out/evidence/nitro-trial.json` 为运营方回传的 EC2 和 Mac 实机试运行摘要。

- `out/evidence/nitro-rollback.json` 记录运营方主动回退结果及恢复后公网 HTTPS 健康检查。
