# Windows 测试安全约定

- 运行所有自动化测试时设置 `LANDESK_TEST_MODE=1`。
- 测试进程（`unittest` / `pytest`）以及 `LANDESK_TEST_MODE=1` 下，`PowerController` 的 `lock/shutdown/reboot/logoff/sleep` 与 `send_magic_packet` 只返回成功，不执行真实系统命令或网络唤醒包；除非显式设置 `LANDESK_ALLOW_REAL_POWER=1`。
- 任何测试都不得触发真实关机、重启、注销、睡眠、锁定、WOL、真实键盘/鼠标注入或修改系统设置。需要验证这些行为时，请 mock 对应方法或使用带回调的 fake HostServer。
- `tests/test_real_input.py` 会向当前桌面发送真实 SendInput，仅在手动验证时设置 `LANDESK_ALLOW_REAL_INPUT=1` 运行，自动化测试默认跳过。
- GUI 测试中调用 `app._exit_app()` 退出，不要调用 `app._on_close()`（可能触发关闭行为弹窗或最小化到托盘）。
- 新增电源/系统相关用例请优先 mock，并同时确保在 `LANDESK_TEST_MODE=1` 下通过。
