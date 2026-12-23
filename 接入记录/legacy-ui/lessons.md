# 教训（SD 原版完整操作界面）

1. 「SD 原版完整操作界面」是不复刻完整桌面工作台的范围特性：先盘点清楚哪些由宿主 shell/插件面板承接、哪些不纳入、哪些缺宿主接口，再写验证。
2. 宿主 WebUI allowlist 与 manifest 必须逐项核对：4 个 contribution 的槽位/实例键/渲染器可直接用测试固定，避免静默不渲染。
3. 插件 reader 由原版 apps/desktop/src 构建，但 `--define:localStorage=undefined` 且宿主拒绝 fullscreen API；原版字号持久化/全屏控件不能照搬，应记为宿主接口需求并用阅读器内放大替代。
4. 多会话渲染验证不能只看最后一个 frames 字典（host_client 按 slot/instance/package 存，不含 session_id）；要从 webui.render 事件按 target.session_id 过滤取证。
5. 离线阅读器检查需要 `PATH` 指向可用的 Chromium（/tmp/pwbin/chromium），并给 check_molstar 传 CIF 可验证晶胞展开。
