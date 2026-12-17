# 测试执行器（Test Executor）

测试执行器：管理测试脚本（pytest / CANoe 工程）、编排测试计划、执行并收集结果、发送飞书通知。

## 运行应用

### uv

以桌面应用运行：

```bash
uv run flet run -r
```

以 Web 应用运行：

```bash
uv run flet run --web -r
```

更多运行方式参见 [Flet 入门指南](https://flet.dev/docs/)。

## 台架环境（CANoe）

CANoe 任务需要安装了 Vector CANoe 的 Windows 台架。

### 打包部署（推荐）

```powershell
flet pack src/main.py --name TestExecutor --product-name "Test Executor" --uac-admin -y `
  --hidden-import py_canoe --hidden-import win32com --hidden-import win32com.client --hidden-import win32com.client.dynamic `
  --hidden-import pythoncom --hidden-import pywintypes --hidden-import win32crypt --hidden-import win32api `
  --hidden-import win32process --hidden-import win32event --hidden-import winerror --hidden-import win32timezone `
  --pyinstaller-build-args=--paths=src/_vendor --pyinstaller-build-args=--clean `
  --pyinstaller-build-args=--collect-data=flet_shadcn_ui
```

打包为**单个完整 exe**：`dist\TestExecutor.exe`（自包含，台架无需安装 Python 或 uv），拷贝这一个文件即可部署。

- **`--uac-admin`** 内嵌 UAC 清单：exe 带盾牌图标，Windows 在**进程创建前**就请求管理员权限——之后所有 python 测试脚本自动以管理员身份执行，无人值守测试全程不再弹出任何授权框。
- hidden-import 用于收集内置的 py-canoe（`src/_vendor`，经 `--paths` 指定）以及运行时懒加载的 pywin32 模块（CANoe COM、DPAPI、进程探测等）。
- `--collect-data=flet_shadcn_ui` 用于收集该包内的 `lucide_icons.json` 图标数据；漏掉它时单文件 exe 在其它机器启动会报 `FileNotFoundError: ... flet_shadcn_ui\lucide_icons.json`。
- 单文件模式运行时自动解包到系统临时目录（首次启动略慢），**不产生 `_internal` 等目录**。
- 运行数据（`data\`——日志、运行记录、设置、加密后的 webhook 配置）生成在 **exe 同目录**下，跨运行持久保留。

### 源码运行

需要 uv，任意 Python `>=3.10` 即可，台架无需指定版本：

```bash
uv sync --locked
uv run python scripts/canoe_selfcheck.py
```

自检脚本会校验 Python、pywin32、内置 py-canoe（`src/_vendor/py_canoe`）以及 CANoe COM 注册情况。

### CANoe 会话安全

- **"CANoe 是否在运行"的检测绝不启动 CANoe**（查运行对象表 + 进程名扫描）。py-canoe 的 COM 探测可能会悄悄*拉起* CANoe（并自动恢复上次的工程），因此永远不用它作为"是否在运行"的判据。
- **解析 `.cfg` 绝不修改工程文件**：以 `auto_save=False` 打开，退出时清除修改标志但不保存——磁盘上的 `.cfg` 不会被写回。
- **解析结束（无论成败）都会关闭 CANoe**，不残留被打开的工程——包括附着到已打开目标工程的 CANoe 实例。CANoe 未运行时，解析会自行打开工程、读取后关闭。
- CANoe 正在运行且打开的是**其它**工程时，解析直接中止并提示（请先关闭 CANoe，或先在 CANoe 中打开目标工程），绝不用 `open()` 抢占替换用户打开的工程。
- CANoe **任务**在 CANoe 正在运行时拒绝启动（执行需要独占控制权）：请先关闭 CANoe。程序只会强制关闭自己打开的 CANoe 会话。
- 退出 CANoe 后，程序**等待 CANoe 进程真正退出**才交给下一个任务，后续 pytest 任务（自带 CANoe 控制）不会撞上垂死的 COM 实例。

## 运行行为

- **pytest 自定义选项**（脚本 `conftest.py` 中 `pytest_addoption` 声明）在导入脚本时即解析并随脚本保存——编辑任务时直接选用，无需单独“发现选项”；未解析出选项时打开任务编辑会自动重试。conftest 加载失败（如所选 Python 缺少脚本依赖）不再静默显示为空选项，任务编辑页会直接给出失败原因（pytest 9 对 conftest 加载失败仅告警、返回码仍为 0，需显式识别）。重新导入脚本会刷新选项。
- **脚本页支持“重新解析”与“更新路径”**（更新路径后自动重新解析）：更新路径只允许同类型脚本（pytest 文件夹 / CANoe `.cfg`），且不能与其它脚本路径重复；解析成功后才写入新路径与用例，失败时保持原数据不变。解析后若用例减少且测试任务勾选了缺少的用例，会弹出汇总窗口逐个任务确认“保留任务并移除缺少用例”或“删除任务”，也可取消本次更新；删除任务会同步从引用它的计划中移除（计划保留），涉及“指定用例判定”的无效用例会同步清理。
- **任务用例范围**分为“执行全部用例（动态跟随脚本，新增用例自动包含）”与“筛选用例”：筛选用例为空的任务可以保存，但会被视为无有效用例，禁止加入测试计划；无有效用例（包括脚本当前没有用例）的任务在计划编辑、计划保存与计划执行三个入口均会被拦截；计划中已有引用无效任务的保存/执行也会被阻止。CANoe 的“全部用例”模式在执行时按脚本当前全部用例展开。
- **任务编辑页搜索/筛选**：统一搜索框默认同时匹配用例全路径、用例名、测试集合、描述与标签，空格分隔多个条件为“且”，`-词` 表示排除，支持 `*`/`?` 通配符，并保留 `name:`、`set:`、`desc:`、`tag:`/`@` 前缀；配合标签/测试集合下拉筛选、命中数量和“重置筛选”。选择操作提供“查看已选”弹窗（可一键查看全部已选用例并在已选范围内搜索）、“追加全选筛选结果”“清除筛选结果”和“清空已选”。
- **测试页实时刷新**：执行期间通过运行状态订阅实时刷新任务状态、用例统计、执行进度与日志，无需切换页面；离开测试页时自动取消订阅。页面级内容统一由页面滚动容器承载，任务表与日志预览不再嵌套纵向滚动容器，任务选择面板仅在内容溢出时启用内部滚动，避免鼠标滚轮在局部区域被吞掉；完整日志可通过“查看完整日志”弹窗查看。
- **pytest 常用内置选项**已在任务参数区单独提供下拉框（如 `--html`、`--self-contained-html`、`-v`、`-q`、`--tb`、`--capture`、`--maxfail` 等），与**脚本自定义选项**（conftest 中 `pytest_addoption` 声明）分开两栏列出、各自选择；同名选项以脚本声明为准。
- pytest 参数值支持时间变量：可使用 `{date}`（`YYYYMMDD`）、`{time}`（`HHMMSS`）、`{datetime}` / `{timestamp}`（`YYYYMMDD_HHMMSS`）、`{task_name}`、`{key}`，也支持 Python `strftime` 格式（如 `Reports\Key_%Y%m%d_%H%M%S.html`）。示例：`Reports\{key}_{datetime}.html` 会在任务名为 `Key` 时生成 `Reports\Key_20261210_102011.html`。变量解析发生在每次 pytest 执行开始前，任务内的多个参数共享同一次运行时刻。
- 测试计划的执行参数分两层：**批量值参数**（用户选择的共享参数，同名只填一次、计划内共享，可随时添加/移出）与**单任务参数**（批量值参数默认沿用批量值、可单独覆盖；不在批量值中的参数视为已单独设置，直接填入本任务的值，默认填入任务默认值）。各任务默认值一致（含均为空）的参数默认加入批量值并**预填该共同值**（含开关：共同 true → 勾选、共同 false → 不勾选）；默认值不一致（含空值 vs 有值）的默认不共享、由各任务单独设置。**编辑计划时增删勾选任务会同步刷新参数配置**：原来自动共享的参数若因任务变化导致默认值不一致，会自动退出批量值并由各任务单独设置；用户显式填写过的值保持不变。开关在批量值中为**两态**（勾选=传递、不勾选=不传递），需要各任务默认值时把该参数移出批量值即可；**移出后的参数不会被自动加回批量值**（重新加入需手动添加）。已保存的批量值清空后保持留空（沿用任务默认值），不会被重新预填。取值优先级：单任务覆盖 > 批量值（值类参数留空沿用默认值） > 任务默认值。
- 测试计划中的任务可拖拽排序，也可使用卡片上的上下箭头调整；只有后面还有任务的中间任务需要配置失败处理策略，单任务或末任务不显示该配置。失败处理策略支持三种：
  - **失败不影响后续任务**（默认）：无论该任务成功或失败都继续执行后续任务；新加入计划的中间任务默认采用此策略，除非用户手动修改；
  - **必须全部通过才继续**：任务有任一用例失败（或全部跳过/未执行）即停止，剩余任务标记为跳过；
  - **指定用例满足条件才继续**：任务卡片显示判定摘要与“配置判定用例”按钮，点击后在弹窗中选择“所选用例全部通过”或“所选用例任一通过”，并从该任务已勾选的用例中勾选判定用例；满足条件则继续后续任务，否则停止（被跳过、未执行或未出现在结果中的用例均视为未通过）。
- 通知模板已迁移到测试计划配置：通知模式支持组合勾选“测试开始前发送通知”“每个测试任务结束后发送通知”“测试计划结束后发送汇总通知”。计划页的通知模式右侧可打开通知模板配置弹窗，只显示已勾选模式对应的模板；默认模板包含计划 ID、计划与任务名称、执行进度、用例统计与通过率、前五条/前十条失败用例名及日志文件路径等关键信息。
- **单实例**：同一时间只允许一个执行器实例在线（再次启动会被提示拒绝）；同一实例内同一时间只允许一个计划在执行（服务层互斥拒绝重复发起）。单实例锁优先使用 Windows 命名互斥量（pywin32 可用时），否则退化为锁文件；锁机制自身出错也不会阻塞启动。
- 任务名必须唯一。计划通过稳定的内部 ID 引用任务与通知渠道，因此改名不会破坏引用；删除任务会先确认并在引用它的计划中移除该任务；删除或停用通知渠道会同步从引用它的计划中移除该通知渠道配置（计划保留）；脚本改名/删除会同步更新引用它的任务。
- 每个任务可设置执行超时（任务页按任务配置，留空 = 不限制）。pytest 用例挂起时到时强制终止，不再永久卡住整个计划。
- pytest 任务**只有至少一条用例实际通过才算通过**：全部跳过/未执行（如用例因权限不足自我跳过）判为**失败**并注明跳过原因，绝不静默报绿。
- **管理员权限来自打包 exe 的 UAC 清单**（`flet pack --uac-admin`）：Windows 在启动时（进程创建前）请求一次授权，之后一切（包括所有 python 测试脚本）以管理员身份运行，无人值守测试全程无弹窗。源码运行（`python src\main.py` / `flet run`）不带提权：测试脚本需要管理员时请以管理员身份启动终端（否则需要管理员的用例会被跳过，且全跳过的任务判为失败）。
- 测试页在计划执行期间提供**停止执行**按钮：当前任务被终止，剩余任务标记为已取消。
- 飞书 webhook 地址以加密形式（Windows DPAPI，当前用户）存储于 `data\notifications.json`。
- `data\` 下的数据文件（源码运行为 `src\data\`，打包后为 exe 同目录的 `data\`）均为原子写入（临时文件 + 替换）：写入中途崩溃也不会留下半截存档。

## 构建应用（多平台）

### Android

```bash
flet build apk -v
```

`.apk` / `.aab` 的构建与签名详见 [Android 打包指南](https://flet.dev/docs/publish/android/)。

### iOS

```bash
flet build ipa -v
```

`.ipa` 的构建与签名详见 [iOS 打包指南](https://flet.dev/docs/publish/ios/)。

### macOS

```bash
flet build macos -v
```

macOS 打包详见 [macOS 打包指南](https://flet.dev/docs/publish/macos/)。

### Linux

```bash
flet build linux -v
```

Linux 打包详见 [Linux 打包指南](https://flet.dev/docs/publish/linux/)。

### Windows

```bash
flet build windows -v
```

Windows 打包详见 [Windows 打包指南](https://flet.dev/docs/publish/windows/)。（注意：Windows 台架部署请使用上文的 `flet pack` 方案——`flet build` 没有 UAC/清单相关选项。）

### Web

```bash
flet build web -v
```

Web 打包详见 [Web 打包指南](https://flet.dev/docs/publish/web/)。
