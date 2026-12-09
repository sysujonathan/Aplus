# Windows 旧版升级验收：Git 输出编码

关联 [#212](https://github.com/sysujonathan/Aplus/issues/212)，基线 `c74c996`。本次只修测试辅助函数并加强该项验收，不改产品更新器、仓库工作流、冻结策略、安装包或用户数据。

## 故障证据

- [最初的 #205 Windows PR 检查](https://github.com/sysujonathan/Aplus/actions/runs/46781761294/job/143121479267)在 `test_real_a192_transition_and_followup_update` 的子进程读线程按 cp1252 解码时报错。该测试本身仍被记为通过；当轮失败的持仓报价断言不是同一问题。
- [#245 最后一次 PR 检查](https://github.com/sysujonathan/Aplus/actions/runs/48087282157/job/147551096278)也报 `UnicodeDecodeError`（0x8d），预检结果是 28 passed, 1 warning；[随后 main 的同一用例](https://github.com/sysujonathan/Aplus/actions/runs/48196009943/job/147935865570)没有该警告。不能只看作业绿灯。
- PR 检出的是临时合并提交。Git 切离失去引用的提交时，成功命令也会把包含中文标题的提示写入 stderr。旧辅助函数的 `text=True` 会让 Python 用机器默认编码解码 stdout 和 stderr。

## 变更与复验

测试辅助函数显式按 UTF-8 读取 Git 输出，保留非零返回码断言及 stderr 诊断，不用忽略错误的方式消除警告。新增测试在临时仓库创建一个带中文标题的 detached 提交，随后切回主分支并逐字核对其标题；未指定编码时在测试中模拟 Windows cp1252，其他调用仍使用真实 Git。该回归和原 Windows 升级用例均把未处理的线程异常视为失败。

Linux、Python 3.12.16、Git 2.56.1、pytest 8.4.2：

1. **修前**：仅加入回归、保留旧辅助函数，新用例在 `git switch` 成功命令读取 stderr 的环节报 cp1252 的 0x8d 解码错误（1 failed）。
2. **修后**：运行以下组合，26 passed、8 skipped；跳过的 8 项是 Windows 专属场景，包含原升级用例。检查 `git diff --check` 通过。
3. **远端验收**：由本 PR 的 Windows 必需检查运行真实旧版升级用例；不仅要看作业通过，还要确认该测试不再出现读线程异常。提交前未将本 PR 的 CI 或 Windows 真机验收记为通过。

```bash
python -m pytest -q tests/test_legacy_update_bridge.py \
  tests/test_version_update.py::test_git_reads_detached_checkout_advice_as_utf8 \
  tests/test_version_update.py::test_check_is_readonly_for_code_and_runtime \
  tests/test_version_update.py::test_auto_checks_once_per_shanghai_day_and_manual_bypasses \
  tests/test_version_update.py::test_main_ci_must_pass_for_exact_head
```
