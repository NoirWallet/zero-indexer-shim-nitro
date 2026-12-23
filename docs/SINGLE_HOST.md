# 单台 EC2、单个 Nitro Enclave 的历史试运行

本文仅记录早期 mac-cross 试运行。生产环境已于 2026-12-23 升级到 StageX v1.1.0，详见[生产验收记录](RESULTS.md)。下文的 `out/` 文件与当时的主机、回执和镜像绑定，不随源码分发。新部署请先阅读[操作手册](OPERATIONS.md)。

**本次维护已结束，旧版已恢复。** 本文中按本次回执生成的命令只供审计，不要再次执行。运营方主动提前回退，恢复时确认旧 PCR 匹配、健康定时器 active，开发机随后独立检查公网 /healthz 得到 HTTP/2 200。参见回滚记录（本地 `out/evidence/nitro-rollback.json`）。新的发布需要新的构建基线、维护安排和会话，旧会话不适用。

**每步核对后再继续。** 现有 `scripts/deploy.sh` 与 `scripts/rollback.sh` 用于另一台主机。它们不管理原有 `noir-shim.service`，不要在旧生产机上使用，也不要删除其保护条件。当前候选是 mac-cross 构建，尚无真实 Nitro 验收记录或来自公开部署提交的正式基线。

## 1　运行中只读检查

在 Mac 的项目目录运行 `pbcopy < out/single-host-step1.txt`。再进入已有的 EC2 SSH 终端，粘贴并执行整段命令。也可以直接打开这个文本文件复制。使用 Python 标准库，不安装软件。检查原文件和启动器的哈希、运行态三项 PCR、服务和 timer 状态、磁盘余量。仅在能识别 gvproxy 持有的本地 Unix 监听套接字时，对该套接字执行 GET /services/forwarder/all。没有外网请求，不会启停服务或读出完整的 unit 内容。

只回传 JSON。无论 review 是否为空，都在 STOP_AND_REVIEW 处暂停。若返回 unknown 或缺项，需要从当前配置补证，不能假定转发正确。healthHints 只提示待审查的动作，无法证明定时器不会重新拉起旧版。当前已知 Enclave 的 CID 为 16，1 vCPU，2048 MiB。候选预期父机 TCP 443 对应 192.168.127.2:8080。

## 2　确认第 1 步后再离线核对候选

仅在主机身份、原镜像和可用空间已复核后进行。此步只在 ec2-user 家目录创建独立文件。下面的 SSH 别名应与当前登录生产机的别名相同。使用已有密钥配置和已验证的主机指纹。不能通过 SSH 传文件时先暂停。

```bash
# Mac 端，替换为平常的 SSH 登录目标，需要时在目标前加 -i 和本地密钥路径
cd "$(git rev-parse --show-toplevel)"
bash scripts/upload_candidate.sh ec2-user@YOUR_HOST && pbcopy < out/single-host-step2.txt
```

脚本在本机先校验候选摘要。远端检查当前服务处于 active，使用 ec2-user 身份在家目录接收临时文件，校验摘要后以硬链接创建独立文件。同名文件只允许复用相同摘要，不覆盖。只在出现 UPLOAD_OK 后粘贴。若健康任务采样时处于 activating，离线核验后自动查询其结束状态，最多再查询 15 次，不触发任务。

在 EC2 端粘贴第 2 步命令。它只接受固定长度和 SHA-256 的文件，运行 `nitro-cli describe-eif` 比对 CRC、格式、签名状态、PCR0/1/2。它不运行 EIF。上传失败、已存在同名文件或任何摘要不一致都应暂停。第 2 步通过只说明文件完整，未验证运行态证明。

## 3　切换前准备，保持生产服务运行

第 2 步已收到运营方的检查结果。候选文件 CRC、SHA-256 和 PCR0/1/2 匹配，健康检查退出码为 0，timer 仍处于 active。此结果只覆盖离线文件和当前旧服务。

在 Mac 执行以下命令，然后在已登录的原 EC2 终端粘贴整段内容。命令包含旧环境的固定摘要和度量，不需要上传代码包。

```bash
cd "$(git rev-parse --show-toplevel)"
pbcopy < out/single-host-step3.txt
```

脚本在 /opt 下新建权限 0700 的 noir-rollback-时间-随机串 目录。每次执行都会另建一份。保存旧 EIF、原启动器、四个 systemd 单元的 FragmentPath 及 DropInPaths、单元直接引用的 /usr/local/bin 或 /usr/local/sbin 下匹配 noir-*.sh 的脚本。files/ 内保留路径结构，副本仅 root 可访问。manifest.json 记录原路径、属主、权限、时间、摘要、运行度量、unit 启用状态和先前观察到的转发目标。检查只用 systemctl show、nitro-cli describe-enclaves 和 describe-eif，不操作生产服务或生产文件。不会启动候选，不会备份运行时内存和无盘 ACME 私钥。

脚本回读备份、核对旧文件摘要和 PCR，并在结束时检查实例 ID 是否保持一致。仅在全部通过后写入 VERIFIED。请单独保存输出中的 backupDir 和 manifestSha256，以备将来独立核对清单。只反馈 JSON，禁止发送备份内容。若返回 backup_incomplete 或 review 不是空数组，应保留现状并核查原因。外部环境文件、额外脚本依赖与动态转发规则需要逐一审查，不能假定已备齐。此为同机文件级备份，不包含 ACL、SELinux 标签或异机灾备。切换前需要复核还原权限和系统安全上下文。

## 4　离线准备与回滚判断演练

运营方已完成第 3 步，确认旧 EIF 的 SHA-256、CRC、PCR、7 份文件、4 个 unit 和原实例连续性。收据保存在本地 out/production-backup-receipt.json，只用于校验此次备份。新的备份需要使用对应的收据重新生成命令。

在 Mac 端执行以下命令，然后粘贴到同一台 EC2 的终端执行。

```bash
cd "$(git rev-parse --show-toplevel)"
pbcopy < out/single-host-step4.txt
```

仅新建 /opt/noir-prepared-随机串 目录。脚本用第 3 步返回的独立摘要校验 manifest.json，比较每个副本与当前源文件的内容、权限、属主和时间信息，验证服务定义、旧实例、旧 EIF 及其启动器。仅复制已校验的候选字节，不从上传目录执行代码。目录权限为 0700，里面的 candidate.eif 和 plan.json 权限为 0400。每次运行会另建一份，失败目录不能用于后续操作。

plan.json 是不可执行的维护计划。五个模拟分支分别为槽位空闲时恢复旧服务，旧实例运行时保留旧实例，确认试运行 ID 和 PCR 后才允许按 ID 回退，ID 不符或多个实例时停止并人工核实。这里只模拟判断，不会运行或终止 Enclave，不调用 systemctl stop/start 或 daemon-reload，也不设置定时器。脚本仅查询 systemctl show、nitro-cli describe-enclaves 和 describe-eif。成功时应看到 activationAuthorized=false 和 STOP_AND_REVIEW。记录 preparedDir、planSha256 并反馈 JSON。不得发送备份文件或计划内容。

## 5　已授权的单机维护测试

运营方已授权停机测试。原生产 EIF 和服务文件保持原样。计划中的临时试运行与正式发布分别验收。此次候选使用真实路由和域名。运行时可能立即接收钱包连接，禁止用真实交易做测试。

### 5.1　安装恢复程序，先执行一次无停机探测

在 Mac 项目目录运行 `pbcopy < out/single-host-step5a.txt`，在同一台 EC2 的 SSH 终端粘贴整段命令。不要修改第四步目录、plan.json 或备份。此命令在之前的准备目录内新建仅 root 可访问的 guard-* 子目录，保存恢复程序。它核对第四步计划、备份清单、旧安装、候选摘要和旧实例的 PCR，使用 systemd-run 设置一次性探测，约 5 秒后由系统管理器独立执行。探测以主机名 tee.zknoir.com 验证证书，指定 127.0.0.1:443，要求 TLS 1.3、HTTP/2 和 /healthz 返回 200，不调用钱包或证明接口。

本阶段只会调度 probe。预期 timerProbePassed 为 true、rollbackArmed 和 trialStarted 均为 false。回传 JSON 中的 guardDir 和 guardSha256 用于下一步校验。失败时保持服务现状并反馈错误。探测通过说明这台主机能独立调度和运行检查，无法证明真实恢复一定成功。

### 5.2　限时单机试运行

第 5.1 步已收到 EC2 回执，探测成功、旧服务正常，尚未启用正式回滚定时器。维护授权只覆盖本次停机测试。试运行会暂停健康定时器、停止旧服务并释放唯一槽位。公网 443 和真实交易路由保持不变，新镜像可能立即收到钱包流量。切入和回退各有一次中断，两个版本均可能重新签发证书。不要覆盖生产 EIF、启动器或现有 systemd 单元。不要停止 gvproxy。

保留第二个 SSH 或带外管理终端。Mac 进入项目目录，先核对外部验证依赖和两份本地构建。以下第一行不访问生产服务。看到 LOCAL_CHECK_OK 后再将剪贴板内容粘贴到已批准维护的 EC2。**粘贴执行即可能停机，只执行一次。**

```bash
cd "$(git rev-parse --show-toplevel)"
bash scripts/zecblock.sh --trial-preflight && pbcopy < out/single-host-step5b.txt
```

脚本按回执锁定 guard.py、计划、备份、旧文件和候选摘要。控制器运行在独立的 systemd 临时服务中，启用 RemainAfterExit，避免 SSH 退出影响控制任务。控制器先登记 600 秒后触发的恢复服务，核对计时器为 active、目标服务与程序正确，记录本次启动 ID 和恢复会话，再暂停健康定时器并等待当前任务结束。在旧实例身份未变且恢复定时器仍有效时停止旧服务。只允许在空槽位启动一次候选，沿用名称、CID 16、1 CPU、2048 MiB。仅按此次 CLI 回执保存的 ID 和匹配的三项 PCR 回收候选。禁止按名称猜测或使用 --all。候选未按时启动、TLS 或本地证明接口异常时会尝试提前回退。

- preparing / starting_trial 表示正在处理。允许约 180 秒等待候选 HTTPS 健康，期间不重启。
- trial_ready 表示运行态 PCR、健康和本地文档响应已检查。此时立即执行第 6 步，不能仅凭此结果确认签名。剩余时间以 remainingSeconds 为准。
- return_requested / restoring_original / check_recovery 表示应检查旧版恢复进度。不要再次执行切换。
- manual_review / check_status_do_not_repeat 或其他异常时保留现场，先查询状态。若计时器失效或外部检查失败，立即请求提前恢复。身份不明、文件偏离、主机或 systemd 故障、ACME 签发失败均可能需要人工干预。

### 查询和提前结束

分别在 Mac 上复制以下文件之一，粘贴到原 EC2 执行。两条命令会先检查已安装控制器的 SHA-256。SSH 断开后只查状态，不重试启动。

```bash
# 只查状态
pbcopy < out/single-host-status.txt

# 请求提前恢复旧版，异步执行，随后用上面的方式再查状态
pbcopy < out/single-host-return.txt
```

正式回滚计时从启用定时器时开始，包含切换和证书签发时间。即使外部验签成功也会在到期后尝试回退。10 分钟是触发时间，不保证服务届时已恢复。仅当 original_restored、oldPcrsMatch=true、oldHealth=HTTP/2 200、timerActive=true 均已报告时，才记录旧版已经通过恢复检查。真正的公网访问仍需运营方独立确认。恢复程序不会修改原版启动校验、重启 gvproxy 或终止身份不匹配的实例。

## 6　维护窗口内的外部诊断

只在 trial_ready 并确认计时器有效后，于 Mac 运行以下命令。不提交交易。

```bash
bash scripts/zecblock.sh --trial
```

该命令固定连接 tee.zknoir.com，用两次新挑战独立校验 AWS 根、签名、时效、TLS 和本地候选三项 PCR，并测试首份证据对第二次 nonce 的拒绝。再运行真实固定版 observeEndpoint 作第三次独立挑战。trialPassed=true 只是当前候选的诊断结果。无可信公开基线时 release 保持 unconfirmed。无论结果如何均可提前恢复原版，建议完成采样即回退。没有永久保留候选或取消保护的命令。正式上线还需审查独立构建、认证基线和发布方案。
