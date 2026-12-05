# 香港站自动部署

PR 运行 `Validate release`。合入 main 后，香港 ECS 每三分钟检查主仓库，验证同一 SHA 的 push 或手动运行已通过测试，再在 ECS 上构建公开版前后端。GitHub 的 `Verify Hong Kong release` 从公网读取回执，复核版本、健康状态和匿名后台权限。整个流程依赖公开仓库、ECS 到 GitHub 和镜像源的出站网络，以及当前可访问的 HTTPS 域名。

公网核验要求同一轮取得匹配本次 SHA 和 Run Attempt 的回执、健康接口 `ok`，以及匿名后台 HTTP `401` 且无 Basic 登录挑战。探针遇到临时网络故障时在总时限内重试整轮。匿名后台返回 `200` 或要求 Basic 登录时立即失败。

### PR 验证

每个 PR 先验证路径选择，再运行需要的检查。已知的说明文档只检查差异格式。前端变更运行前端、移动测试和构建，界面与入口变更另跑 Chrome。后端测试文件的变更只跑后端和数据库测试。部署脚本、容器配置和回滚相关变更运行相应集成验证。应用运行代码、数据库结构、工作流和无法识别的变更运行全量。

前端公开构建使用的 Vite 配置、npm 配置、包清单、锁文件或 `frontend/.dockerignore` 变更时，也运行 staging 镜像构建和冒烟测试。单改 `infra/staging/seed.py` 时，同时运行 staging 和使用该种子数据的 Chrome 验收。

Chrome 复用当前 CI 运行的前端构建产物，使用合成的模型与语音响应。真实供应商验证依照各自验收流程单独进行。在非 main 分支手动运行工作流会执行全量验证。main 发布仍要求后端、前端和部署检查通过。

`Validate release` 仅在所有已选任务通过、所有未选任务按预期跳过时放行。保留该 Job 名称和工作流路径，以满足宿主发布门禁以及将来同名的分支检查。

## 馆藏原创审核表的启动迁移

`deploy.sh` 在切换前用 SQLite 在线备份保存当前库，校验完整性与外键，并记录原镜像和数据库文件身份。新后端的 lifespan 使用当前挂载库，在开放 HTTP 服务前安装或校验馆藏审核表。新卷仍按首次安装步骤初始化。已有卷直接交给应用启动检查。

观察 Compose 健康检查和后端日志中的 `library_edition_reviews` 诊断。失败时，现有恢复流程按 `pending` 切回旧 API 与 Web 镜像，在同一文件上验证历史并按原规则恢复 receipt。新增审核表及已提交的审核记录随数据库保留。遇到 `history-hold` 时按本文的历史核对流程处理。[版本管理](../../docs/design/original-picture-book-versioning.md) · [隔离验收](../../docs/testing/original-edition-database-migration.md)

## 首次安装

在香港 ECS 上从经审查的 Git 检出目录执行。需要 Bash、Git、Python 3、jq、curl、flock、Docker Engine 和带 `up --wait` 的 Compose v2。先用 `docker compose ls` 和 `docker ps` 核对现有项目、前后端和网关，用 `docker inspect` 的 Mounts 核对 SQLite 命名卷与现有 Caddyfile。确认两份应用镜像带有一致的完整 Git 修订号，宿主机和数据卷有足够空间存放新镜像、临时构建目录及完整数据库备份。

```sh
install -d -m 0750 /opt/zhiya-release
install -m 0644 infra/hk/{gate.py,receipt.py,Web.Dockerfile,receipt.yaml} /opt/zhiya-release/
install -m 0644 infra/hk/zhiya-deploy.{service,timer} /etc/systemd/system/
# 首次安装使用已合并且核对过的版本，timer 和 service 均须 inactive。
systemctl daemon-reload
python3 infra/hk/install_storage.py
```

在 `/opt/zhiya-release/deploy.env` 写入经现场核对的参数，属主为 root，权限 0600。以下是本次香港站的项目和路径。

```ini
DEPLOY_DIR=/opt/zhiya-g15-hk-49d1e64-20261120/deployment
COMPOSE_PROJECT_NAME=zhiya-hk-49d1e64-20261120
ZHIYA_PROVIDER_ENV_FILE=/opt/zhiya-g15-hk-49d1e64-20261120/production-provider/production.env
ZHIYA_DOMAIN=zhiyahuiben.xyz
ZHIYA_GATEWAY_PORT=18080
```

主机文件和单元均由 root 管理。供应商配置由现有 Compose 注入后端。部署脚本只重建 backend 和 web，沿用原项目、数据卷和公网网关。首次合入前准备好服务，或安装后在 Actions 对当前 main 运行一次 `workflow_dispatch`。以后修改主机端发布程序时，从经审查的提交重新安装相关文件，更新单元后执行 daemon-reload。

```sh
systemctl daemon-reload
systemctl enable --now zhiya-deploy.timer
systemctl start zhiya-deploy.service
journalctl -u zhiya-deploy.service -n 60
```

## 香港 ECS 镜像保留与构建空间

预览镜像按 `zhiya-pr<PR>/backend:<提交号>` 和 `zhiya-pr<PR>/web:<提交号>` 命名。在主机的 `preview-retention.json` 登记 PR 和需要复现的提交，例如 `{"163":["3a06175"]}`。开放 PR、未登记 PR、固定版本和被运行或停止容器引用的镜像均保留。在创建、改标签、启动或停用预览时持同一把 `/opt/zhiya-release/release.lock`；需要留作复现的版本先登记再停用。首次安装清单后保留主机已有固定项，后续安装不要覆盖它。

成功发布后的清理，以及构建前空间不足时的清理，都验证本地三份回执、实际运行容器、GitHub 发布检查和本机 Caddy 返回的 HTTPS 回执。回收脚本使用 `curl --resolve` 将 `ZHIYA_DOMAIN` 指向 `127.0.0.1`，保留 Host、TLS SNI 和证书校验，并比较完整回执。回环核验或 GitHub 查询失败时跳过本轮回收。GitHub Actions 的独立公网核验仍是前置条件。只有 PR 合并与本机首次见到该标签及镜像 ID **均已满七天**，镜像才进入回收；增加别名、固定提交、生产历史引用或无法核实远端状态都会保留镜像。同提交重复发布时从尝试记录寻找上一不同版本的前后端镜像。保留当前版和可回滚版、所有卷和备份。

只更新回执核验时，先暂停轮询并等发布服务空闲。在持有发布锁且没有 `pending` 或 `history-hold` 的情况下，备份现行 `release-storage.py`，核对获批 main 版本的 SHA-256 与 Python 语法，再以原权限原子替换脚本。用新脚本的 `read_local_receipt()` 只读比较 Caddy 回执与 `last-success.json`，同时核对 PR #163 固定项。检查成功后恢复轮询并观察下一轮日志。检查失败时，在持锁状态恢复旧脚本，再恢复轮询。本步骤不手动运行 `retire`。

冷构建在取得发布锁后、拉取源码前检查可用空间。发布目录、Docker 根目录和独立 containerd 存储所在文件系统均须留下 **4 GiB** 运行余量，另加最近五次成功冷构建和最近失败构建的采样峰值，初始构建预算至少 **4 GiB**。每 0.5 秒按文件系统采样，结果原子写入 `build-peaks.json`；失败构建的记录保留至下次成功。空间不足先尝试上述定向回收，再次不足则在创建备份、切换容器前退出。缓存命中和切换前只需满足运行余量。突发的其他磁盘写入和短于采样间隔的峰值仍可能超出预算。

升级这组主机文件时使用下文维护窗口。停止轮询、确认服务空闲后，备份现有脚本和 drop-in；从同一已合并提交提取下文列出的六个文件，在释放发布锁前完成语法、哈希及安装检查。已登记的预览固定项和现场峰值记录要保留。从旧策略升级时，若主机还没有预览清单才安装仓库样例；若有则先合并固定项。恢复 timer 前执行 `systemctl daemon-reload`，确认正式容器、回滚镜像和原卷，再按下文观察正常发布。需撤销时在同一维护窗口恢复配套脚本与单元。

#### 只读盘点与安装

`preview-retention.json` 是仓库默认样例。上线前在实际主机记录登记的 PR、固定 SHA、预览标签、完整镜像 ID、OCI revision、别名、容器引用、发布历史引用和首次观察时间。保留开着的 PR、未登记项及证据不完整的镜像。旧镜像缺少 OCI revision 或 GitHub 不能证明该提交属于已合并 PR 时也会保留。首次观察按标签和不可变 ID 配对，Docker 的创建时间不能代替首次观察时间。

下面的主机命令只读，适用于合并前盘点。现场清单缺失时记录为「未登记」，首次观察记录缺失时记录为「未知」。对每个实际 PR 用 `gh pr view <PR> -R MumLauds/202610-zhiya --json number,state,mergedAt` 核对，逐行记录核查时间。发生并发发布时待发布结束再取一致快照。

```bash
cd /opt/zhiya-release
sudo flock -s -w 15 release.lock bash -eu -o pipefail <<'INVENTORY'
for f in preview-retention.json preview-first-seen.json build-peaks.json; do
  if test -f "$f"; then echo "$f"; jq . "$f"; else echo "$f: 未登记"; fi
done
docker image ls --no-trunc --format '{{.Repository}}:{{.Tag}} {{.ID}}' |
  awk '$1 ~ /^zhiya-pr[1-9][0-9]*\/(backend|web):/ {print $1, $2}' |
  while read -r tag id; do
    echo "$tag"
    docker image inspect -f '{{.Id}} {{json .RepoTags}} {{index .Config.Labels "org.opencontainers.image.revision"}}' "$id"
    docker ps -aq | xargs -r docker container inspect -f '{{.Name}} {{.State.Status}} {{.Image}}' | awk -v id="$id" '$3==id'
    find releases -type f \( -name images -o -name 'attempt-*' \) -exec grep -lFx -- "$id" {} + || test "$?" -eq 1
  done
df -hT . "$(docker info --format '{{.DockerRootDir}}')"
if test -d /var/lib/containerd; then df -hT /var/lib/containerd; fi
INVENTORY
sudo journalctl -u zhiya-deploy.service --no-pager -g 'storage|sampled peak|Retired image|backup'
```

备份前后各执行一次 `before-cutover`，每个不同文件系统均须保有 4 GiB。SQLite 在线副本通过完整性和外键检查后，部署入口重新核对 main 和对应的运行，再做最后一次空间检查。检查失败时保持当前容器、卷、镜像和既有备份。新备份目录独占绑定本次 SHA、run 和 attempt，只在原库身份、备份目录与文件的设备号和 inode、备份文件状态变更时间、路径及目录内容均匹配时移除本次副本。同路径文件被替换后保留现场供检查。路径异常时 journal 记录保留位置。写入 `pending` 后，原有恢复流程继续使用该副本。

`30-release-storage.conf` 的 `ExecStartPre` 失败会阻止启动部署。已有 `pending` 时先交给原恢复入口。清理用的 `ExecStartPost=-` 独立记录异常，发布结果以原有回执和校验为准。

## 已有主机：升级 Git 获取方式

### 维护窗口：先停轮询，再合并，最后恢复轮询

Actions 不会更新 ECS 上独立安装的 `/opt/zhiya-release/deploy.sh`。**不要先合并再停 timer**：旧脚本可能先接到新 main 的发布。PR 阶段只运行 `Validate release`；合并后的 main 会重新运行 `Validate release`，随后 `Verify Hong Kong release` 限时等待同一 SHA、同一 run/attempt 的公网回执。提前备好可信检出、权限、负责人和验收记录；窗口内协调其他人不再合并或手动启动 service；确认没有排队的手动作业，部署锁仍是安装时的最后一道保护。不要等 Verify 结束才恢复 timer，也不用为安装脚本启动 Docker、重启容器或重跑首次安装。

**1. 合并前：审查及 PR 校验通过，负责人准备立即合并时，才在 ECS 暂停 timer。** 只停 timer，不停 service。以下 Bash 检查只接受 service 已正常退出的 `inactive`；`Type=oneshot` 运行中常为 `activating`。

```bash
(
  set -eu
  sudo systemctl is-active --quiet zhiya-deploy.timer
  sudo systemctl stop zhiya-deploy.timer
  test "$(sudo systemctl show -p ActiveState --value zhiya-deploy.timer)" = inactive
  while :; do
    state=$(sudo systemctl show -p ActiveState --value zhiya-deploy.service)
    case "$state" in
      inactive) break ;;
      activating|active|deactivating|reloading) sleep 3 ;;
      *) echo "service 状态异常：$state；先查日志，不合并" >&2; exit 1 ;;
    esac
  done
)
```

不要强制终止正在发布的进程。此时记录下文的旧库 pack、keepalive 和临时目录基线，然后才合并。若决定取消、main 未变化且没有待处置的发布故障，立即恢复 timer 并确认 active；不要把暂停的 timer 留给无人负责的窗口。

**2. 合并后：从 GitHub 的本次 main push 记录取合并结果的完整 SHA**（不是 PR head）。在 ECS 的独立可信检出目录操作，先确认 `origin` 是主仓库，不要使用生产 `source.git`。设置 `APPROVED_SHA` 后执行下段；若 main 已又推进，停止并重新确认目标。首个验收版本应选无镜像记录的 SHA，恢复 timer 前记录是否命中缓存；已有镜像不阻碍安全升级宿主脚本，但该次复用不能算冷构建验收。

```bash
(
  set -eu
  : "${APPROVED_SHA:?请设置为本次合并到 main 的完整提交号}"
  git fetch --no-tags origin refs/heads/main
  test "$(git rev-parse --verify 'FETCH_HEAD^{commit}')" = "$APPROVED_SHA"
  root=/opt/zhiya-release
  if sudo test -s "$root/releases/$APPROVED_SHA/images"; then
    echo "镜像已缓存：正常复用，本次不计入冷构建验收"
  else
    echo "无非空镜像记录：发布后核对该 SHA 的真实构建与回执"
  fi
  stage=$(mktemp -d)
  trap 'rm -rf -- "$stage"' EXIT
  for file in deploy.sh backup.py release-storage.py preview-retention.json 30-release-storage.conf install_storage.py; do
    git show "${APPROVED_SHA}:infra/hk/$file" > "$stage/$file"
  done
  sudo python3 "$stage/install_storage.py"
  sudo systemctl start zhiya-deploy.timer
  sudo systemctl is-active --quiet zhiya-deploy.timer
)
```

安装器持有发布锁，检查两个 systemd 单元已停止和两个恢复标记，先保存现场原件及权限到打印出来的私有 .storage-install-* 目录，再合并默认与现场固定项。安装或 daemon-reload 失败会恢复改动过的文件，移除本次首次安装的文件，并重新加载旧单元。若恢复也失败，保持 timer 暂停并用该目录逐文件核对修复。日后主动回退也应在同一维护窗口持锁恢复已备份的 deploy.sh、backup.py、release-storage.py 和 drop-in，再 daemon-reload；保留后来登记的固定项和峰值记录。

临时文件与目标在同一目录；只在持锁、语法检查和内容比对通过后原子替换，不直接覆盖正在运行的脚本。锁超时就等待后重试，不抢锁、不删锁。若 SHA、安装或比对检查失败，不要继续下一步，不要删除镜像记录来强制冷构建。**合并后的故障不能用“无条件恢复 timer”掩盖**：不要让旧脚本抢先发布新 main；负责人保持值守或明确交接，修复或重新批准方案，验证通过后立即恢复。不得安装未合并的候选脚本。

**3. 现场确认：上段在比对、语法检查和单元重载成功后才恢复 timer。** 无需手工启动 service。main 的校验完成后由原有门禁放行；维护窗口过长会使公网验证超时。如果超时，先确认安装与 timer，再为当前 main 重跑全部作业或触发新的手动运行；不能只重跑 Verify、跳过 Validate 或伪造回执。

```bash
sudo systemctl is-active zhiya-deploy.timer
sudo systemctl is-active zhiya-deploy.service
df -h /
docker ps
sudo journalctl -u zhiya-deploy.service -n 80 --no-pager
```

timer 应为 `active`。service 空闲时 `inactive` 是一次性服务的正常状态；运行中等待其自然完成，若为 `failed` 查 journal。以实际公网回执和工作流结果验收，而不是以 timer 为 active 判定发布成功。若 main 被后续提交取代，Verify 的 superseded 成功退出不代表原 SHA 已发布。

**Git 生命周期。** 旧版每次对同一长期裸库做深度为 1 的 fetch；浅取限制提交历史深度，不保证历次 fetch 的重叠对象只占一份磁盘。新版只在需要构建时，于发布根目录 `git.zhiya-XXXXXXXX` 中初始化空库，不取标签，按授权的完整 SHA 浅取一层；验证 `FETCH_HEAD^{commit}` 相等，再从该 SHA 归档既有构建目录到 `build.zhiya-XXXXXXXX`。解包成功即删除 Git 库，才开始构建后端和前端；构建结束删除源码。代价是每个未缓存版本重新下载，需要为下载、解包、Docker 缓存及 SQLite 备份分别预留空间，不能把“无长期 pack”当成磁盘不会再满。

**清理与旧库退役。** 两种临时目录共用构建阶段的 EXIT 清理；断电或 SIGKILL 无法执行 trap。后续轮询先持有 `release.lock` 并处理 `pending` / `history-hold`，再回收超过 24 小时、位于根目录第一层且名称完全匹配上述两个模板的目录（八个随机英数字符）。不跟随符号链接，不清理其他命名的目录。这两个命名空间仅供发布程序使用，不要把它们用作挂载点或在其中挂入其他业务目录。旧 `source.git` 退役方式是停止使用、原地保留；本次不迁移、不删除、不 repack，不改 `refs/keepalive`。若以后需移出另行备份和审批。保留当前及上一版本真实镜像、`releases/<sha>/images`、尝试记录、私有回执和原卷备份；回滚通过镜像 ID，而不是从 Git 重新构建。不要清除镜像或 SQLite 卷。

### 现场验收：两次不同 SHA 的真实构建

1. 验收第一笔必须是沿新 Git 获取路径的真实冷构建。选择两次经正常审查合并的不同 SHA，在各自构建前确认 `releases/<sha>/images` 不存在；保存 SHA、run/attempt 和对应 journal 的构建记录，发布后确认镜像记录已生成。仅复用镜像或命中已有回执不算；不要为验收删除缓存、创建无业务意义的发布或故意在生产触发回滚。
2. 在第 1 步停 timer、旧运行退出后记录下面的基线；每次真实发布完成后，在无部署进行时重复并逐次比较。旧库的 pack 文件清单（名称、字节数、修改时间）及 keepalive 引用必须不变；原本无旧库就应继续不存在。检查本次没有遗留 `git.zhiya-*`、`build.zhiya-*`，若有，先核对运行状态、基线和 journal，不手工删除。

```bash
sudo bash -euo pipefail -c '
  cd /opt/zhiya-release
  if test -d source.git; then
    find source.git/objects/pack -maxdepth 1 -type f -printf "%f %s %T@\n" | LC_ALL=C sort
    git --git-dir=source.git for-each-ref --format="%(refname) %(objectname)" refs/keepalive
  else
    echo "source.git 不存在"
  fi
  find . -mindepth 1 -maxdepth 1 -type d \( -name "git.zhiya-*" -o -name "build.zhiya-*" \) -print
'
```

3. 每次完成后，用该次 main Actions 给出的完整 `SHA` 和 `RUN`（运行编号-尝试次数）校验私有记录与**实际公网**回执，不用主机上的公开文件代替网络读取。用该次切换前记录的两个镜像 ID 验证上一版本仍在；保留原备份、历史校验与失败回滚流程，不更改 pending/history-hold。

```bash
(
  set -euo pipefail
  : "${SHA:?请设置本次 main 完整提交号}" "${RUN:?请设置本次 runID-attempt}"
  root=/opt/zhiya-release
  check='.revision == $sha and .run == $run'
  sudo jq -e --arg sha "$SHA" --arg run "$RUN" "$check" "$root/last-success.json"
  curl -fsS --max-time 10 "https://zhiyahuiben.xyz/_deployment/current.json?v=$RUN-$(date +%s)" |
    jq -e --arg sha "$SHA" --arg run "$RUN" "$check"
  sudo test -s "$root/releases/$SHA/images"
  attempt="$root/releases/$SHA/attempt-$RUN"
  old_api=$(sudo sed -n '2p' "$attempt")
  old_web=$(sudo sed -n '3p' "$attempt")
  sudo docker image inspect --format '{{.Id}}' "$old_api" "$old_web"
)
```

## 验收与恢复

ECS 将最近成功的回执保存在发布目录的私有文件 `last-success.json`。Docker 暂时不可读或运行镜像发生偏差时撤下公网副本；后续轮询确认两个容器均在运行、镜像 ID 和修订号均吻合后，原子恢复同一份公网回执。Actions 只接受匹配本次运行编号、尝试次数和提交号的回执。开始构建和切换前，ECS 均要求同一次主线工作流仍在运行且测试已通过。

备份前会在主机登记本次尝试。备份校验失败会清理本次副本；修复原因后可重跑全部作业或重新手动触发。切换后核对原有账号、档案、会话、互动事件和小结。已保存的问答、反馈、已完成小结正文和亲子活动均参与校验，备份时尚在生成的小结可以正常完成。

**历史数据核验失败时**，发布脚本回退应用镜像，撤下公网回执，并在 `/opt/zhiya-release/history-hold` 保留失败提交号、前一对镜像 ID 和运行标识。后续任何提交或重试都会暂停。中断恢复时也会用该次切换前的备份复核历史。先检查 journal；若仍有 `pending`，先完成应用回退。按 `history-hold` 的第一、四列定位 `releases/<sha>/attempt-<run>`，首行是原始备份在数据卷中的路径。由负责人对照此备份核对缺失记录及期间新增写入，修复数据并用 `backup.py verify <原始备份路径>` 在后端容器中复验。若差异来自已确认的用户主动删除或批准迁移，则记录具体差异及确认依据。处理完成后，在定时服务停用且当前发布进程已退出时，将 `history-hold` 移至私有事故记录目录留档，再启用定时器并发起新运行。

- 访问 `https://zhiyahuiben.xyz/_deployment/current.json`，将 revision 与 Actions 的 main SHA 核对。backend、web 是运行容器的本地镜像 ID。previous 为上一版本，run 为 GitHub 运行编号和尝试次数。切换到其他域名时同时更新主机配置与工作流中的 SITE。
- 技术检查覆盖桌面和移动入口内容、健康接口、匿名书架和后台访问。首次业务验收另用家长账号登录，逐页核对 20 本原创，打开原档案、历史和小结，再用管理员账号验证后台。记录「还没懂」的实际引导、语音及小结服务模式。
- 每次切换前，在线 SQLite backup 会在原卷内创建权限受限的独立备份并检查完整性和外键。每次尝试的备份路径、前一对镜像 ID 和修订号保存在主机 `/opt/zhiya-release/releases/<sha>/attempt-<run>-<attempt>`。保留这些文件、相关镜像和独立的异机备份，定期按团队保留策略核对剩余空间。
- 切换失败会恢复上一对镜像并检查健康状态；进程中断则在下次启动时读取 pending 完成恢复。检查 journal 后可重新运行同一 SHA 的**全部作业**或手动触发新运行。同一 SHA 复用已记录的镜像 ID。应先在隔离副本上演练切换失败和服务中断，核对上一版本恢复且备份后新增的记录仍在。
- 数据库迁移必须兼容上一应用版本。若回退健康检查失败，应停止定时器，保存 pending 和当前数据库，由后端与部署负责人核对迁移和备份后的写入。整库恢复或重新导入种子须单独评估。
