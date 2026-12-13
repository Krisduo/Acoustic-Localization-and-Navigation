# Git 工作流

## 分支与提交

`main` 保存可复核基线；按工作主题建立短分支：

- `hw/exp1-uart-tuning`：硬件实验与参数调整
- `feat/stage-c-ps-pl`：固件/PL 功能开发
- `paper/mst-manuscript`：论文分析与图表

```bash
git switch main
git switch -c hw/exp1-uart-tuning
git status --short
git diff -- path/to/file
git add -- path/to/file
git diff --cached --stat
git commit -m "feat: describe the change"
```

每项实验记录设备、固件和配置版本，session 原始数据位置及 SHA256。原始实测流和批量结果需放独立冷备份，Git 只保留轻量指标、校验和索引。根 `WORKSPACE_HASH_MANIFEST.json` 因体积（47.608 MB）不入库；其 `.sha256` sidecar 入库。清单本体及原始实测数据必须在独立冷备份保存并定期校验。

## 里程碑与远端

```bash
git tag -a v1.1-exp1 -m "Experiment milestone and evidence"
git show v1.1-exp1
git remote add origin <approved-private-repository-url>
git push -u origin main
git push origin hw/exp1-uart-tuning
git push origin v1.1-exp1
```

先检查远端为私有仓库并审阅待推送文件和大文件。冷备份与 Git 远端分开维护；不要用强推覆盖共享历史。

## 恢复误操作

```bash
# 取消暂存，保留工作树
git restore --staged -- path/to/file
# 丢弃单个未提交文件前先检查差异
git diff -- path/to/file
git restore -- path/to/file
# 撤销已提交变更，生成可审查的新提交
git revert <commit>
# 找回提交并建立救援分支
git reflog
git branch rescue/recovered <commit>
```

不要对冻结目录运行 `git clean`、`git reset --hard` 或批量 restore。冻结配置和快照只读；需要改变时先新增版本并记录摘要。

## 跨平台与字节保护

仓库局部设置 `core.autocrlf=false`、`core.ignorecase=false`、`core.quotepath=false`。`.gitattributes` 只为二进制扩展关闭文本 diff，不设置 `text`、`eol` 或内容过滤。

合成 fixture 中存在 `SYNTHETIC_E2_FINAL` 与 `SYNTHETIC_E2_final` 两个目录冲突，其 `p03_logs` 子目录也冲突。Windows 默认文件系统通常不区分大小写；优先在 Linux/WSL 的 Linux 文件系统检出和构建，避免直接放在普通 Windows 目录或 `/mnt/c`。不得通过改名、合并或覆盖解决；如 Windows 必须访问，先验证大小写敏感目录以及 Git、IDE 和构建工具的行为。

首次标签说明记录冻结配置 SHA256 `017f229e03793beec4693190a08e6d90c47dbd5ac213175ddacb88acdba606fe` 和既有软件状态 Gen4 655/655 + 整理工具 26/26；本次未重跑测试，该状态不代表硬件验收。
