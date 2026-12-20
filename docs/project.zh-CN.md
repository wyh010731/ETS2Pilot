# ETS2Pilot 项目说明

本项目用于 ETS2 自动驾驶地图研究：离线解码本地 europe 主地图，使用 Python/PySide6 桌面程序浏览地图并显示实时 Ego。日常入口是根目录的 **启动地图查看器.cmd**，不需要安装 C++ Qt。

当前交付范围：地图浏览、要素查询、已有有向连接浏览、自车位置/方向/速度与尾迹。已实现三轴控车执行接口；记录回放、地图匹配、规划、PID/MPC 和端到端模型尚未实现。源 Road/Prefab 记录覆盖完整，但车道、边界与通行语义仍有缺口，真实游戏对齐待验证。

## 内容

- [地图查看器](#viewer)
- [Ego 遥测](#ego)
- [控车接口](#control)
- [地图数据库与重建](#database)
- [完整性与缺口](#quality)
- [边界与 Line 方法](#boundaries)
- [DLC 资源范围](#dlc)
- [验证、输出与清理](#maintenance)


<a id="viewer"></a>

## 地图查看器

双击项目根目录的 **启动地图查看器.cmd**。界面使用 PySide6，Python 包自带 Qt 运行库，不需要安装 C++ Qt、Qt Creator 或 C++ 编译器。

项目内已经准备好 `.runtime/python/`（Python 3.13）和 PySide6 Essentials 6.12.0。运行时与依赖被 `.gitignore` 排除，不写入系统 Python 环境。官方安装说明：[Qt for Python](https://doc.qt.io/qtforpython-6/gettingstarted.html)。

### 使用

- 默认打开研究区域。拖动平移，滚轮围绕鼠标位置缩放。
- 勾选导航、白色边界候选、蓝色路面边缘、紫色 Line 或参考线，切换图层。
- “显示行驶方向箭头”默认开启，只在导航轨迹上按点序显示。箭头保持屏幕大小并随缩放调节密度；全图参考路网不显示方向，短到无法辨识的轨迹放大后才显示。边界、Line 和无方向的参考线不画箭头。
- 点击线段，查看 ID、源 Road/Prefab、模型与质量信息。
- 输入游戏坐标，例如 `-2000,-3100`，或要素完整 ID，点击“定位”。
- “示例有向路径”沿已有连接浏览轨迹，不是起终点寻径，也不推断变道。
- “全图”显示按当前视野重绘的矢量参考路网概览；放大到约 6.5 千米以内才加载完整图层。概览不包含全部细节，不用于测量车道边界。
- 状态栏区分“按层级暂不显示”“分块加载中”“当前视野已加载”。概览下详细图层开关置灰，放大后恢复；“已加载”表示当前查询结束，不等于地图提取没有缺口。完整性检查见 [地图完整性结论](#quality)。
- “定位自车”和“跟随自车”使用同一窗口中的 Ego 实时信息，插件安装与状态含义见 [Ego 说明](#ego)。
- “保存当前图片”导出地图画布和自车叠加，不含侧栏。

全图概览中灰蓝色是已有导航候选的道路参考线，红色是尚无候选的源道路。局部详细视图包含同样的来源参考线图层。底层坐标为游戏 XYZ 米制，显示使用 X/Z 鸟瞰，仍保留 Y 在原数据库中。

### 相比网页的实现变化

不读取 103 MB 的 overview.js，不在启动时创建 78.8 万个 JavaScript 对象，不预加载全部有向连接。直接只读访问 `map/map.sqlite`，用 lane_index 与 element_index 查询当前视野的 2 千米分块。

两个后台工作线程读取 SQLite、解析几何并批量构造路径。后台将可见路径栅格化成视野图像，界面平移/缩放复用上一次的图像，等新图像完成再替换；不会在每次鼠标移动时遍历全部线段。最多缓存 48 个矢量分块，待处理分块任务上限 18 个；快速平移后未开始的过期任务跳过。

已修复缩小后马赛克的问题：全图概览不再使用固定 2400×2400 位图，改为缓存参考路网矢量，并按每次视野重新投影。概览和局部都按窗口逻辑尺寸乘屏幕 devicePixelRatio 分配实际像素，始终抗锯齿；鼠标操作期间的旧缓存启用平滑缩放，操作停止后后台替换为原生分辨率的新图。跨 DPI 屏幕移动或调整窗口大小也会触发重绘。

原数据库没有道路参考线的独立 RTree，程序首次在 `output/desktop-map/` 生成辅助索引。缓存文件名包含源数据库路径、大小和修改时间的指纹，避免换库后使用旧索引。原地图数据库不被修改。

进入新区域时可能短暂显示上一张图像或空白背景，随后后台填充。后台结果需要读取磁盘和绘制；平滑交互不等于数据瞬间加载完成。高密度分块超过上限会明确报错，不静默截断数据。

### 验证

```powershell
powershell -ExecutionPolicy Bypass -File tools/verify.ps1 -UI
```

13 项测试包括 7 项数据库测试、3 项方向测试和 3 项分辨率/抗锯齿测试。实际全量数据库的离屏界面检查覆盖后台加载、全部图层、参考缺口、缓存重绘、箭头/图层切换、坐标定位、路径浏览、鼠标平移缩放、多个缩放级别的原生分辨率重绘和数据库修改时间不变。另以 QT_SCALE_FACTOR=2 验证 200% DPI 下的实际像素大小，结果在 `output/desktop-map/dpi-2/`。

检查结果和截图在 `output/desktop-map/viewer-check.json`、`desktop-detail.png`、`desktop-overview.png`。一次离屏测试初始后台加载约 2.2 秒，缓存绘制中位耗时约 0.4 毫秒；这些是测试条件下的画布绘制时间，不代表真实显示器帧率或跨区域加载耗时。跨区域读取还取决于分块密度与磁盘性能。

### 环境重建与开发入口

```powershell
powershell -ExecutionPolicy Bypass -File apps/desktop_map/setup.ps1
.\.runtime\python\python.exe -m apps.desktop_map.viewer
```

指定其他同结构数据库：

```powershell
.\.runtime\python\python.exe -m apps.desktop_map.viewer --db "D:\path\map.sqlite"
```

代码：`ets2pilot/mapdata/database.py` 为无界面依赖的只读查询、选取与示例路径层；`viewer.py` 为界面、后台任务与缓存绘制层；`requirements.txt` 固定 Python 界面依赖。

此查看器没有改变地图质量：车道、边界、Line 仍是研究候选；路口边界未闭合，标线纹理透明部分与虚实线语义未解码，尚未游戏内对齐验证。


<a id="ego"></a>

## Ego 遥测

当前交付：官方 SDK 桥接 DLL、Python 只读接收器，以及统一地图查看器中的自车显示。遥测模块保持只读；新增独立控车 DLL，见下方控车接口。记录回放和地图匹配尚未实现。

### 使用

本机已将 `ets2pilot_telemetry.dll` 安装到游戏的 `bin/win_x64/plugins/`。原有 `telemetry_mem.dll` 保持原样，不依赖它的内存格式。

1. 完全退出并重新启动 ETS2。更新后的 DLL 需要重启游戏加载。
2. 如果游戏提示使用高级 SDK/插件，确认后进入存档的驾驶场景。
3. 双击项目根目录 `启动地图查看器.cmd`，点击“定位自车”。勾选“跟随自车”可持续定位，拖动地图取消跟随。
4. 查看左侧 Ego 面板：位置、朝向、速度和帧序号。未接入时不会把 `(0,0)` 当作有效车辆位置。

绿色箭头为实时 Ego，黄色为暂停/菜单，灰色为陈旧或断开的最后已知位置。尾迹最多 2000 点，仅在实时且位置有效时增加；新插件会话、仿真计时器重置或相邻位置跳跃超过 500 m 时清空。尾迹不是磁盘录制。

没有新快照超过 1 秒判定断流。暂停时速度显示不可用，不把最后的速度当成当前速度。显示的“观测跳帧”是消费者未取得的发布帧数；共享内存只存最新快照，不保证逐帧采集。

### Python 使用

在项目根目录运行：

```powershell
.\.runtime\python\python.exe -m tools.telemetry.monitor
## 自动结束，适合检查连接
.\.runtime\python\python.exe -m tools.telemetry.monitor --seconds 10
```

算法也可直接使用 `EgoReceiver.poll()`，或使用 `EgoReceiverService` 独立线程取得最新不可变状态：

```python
from tools.telemetry.receiver import EgoReceiver

receiver = EgoReceiver()
try:
    state = receiver.poll()
    if state.usable:
        print(state.x, state.y, state.z, state.forward, state.speed_mps)
finally:
    receiver.close()
```

`usable` 需要运行状态、有效位置、足够新的字段和快照同时满足。每次规划迭代重新 poll，调用间隔自行控制；不要在绘制回调里读取共享内存。

### 坐标和协议

- XYZ 为游戏世界米制坐标：X 东、Y 上、Z 南；与地图直接叠加，不乘 19。
- heading 原始单位为转，0 北、0.25 西、0.5 南、0.75 东。`forward` 是 X/Z 前向单位向量，pitch/roll 转换为弧度。
- `speed_mps` 保留 SDK 的 m/s；UI 乘 3.6 显示 km/h。`local_velocity` 保留车辆局部坐标，不称为世界速度。
- 仿真时间为微秒，接收时间是主机单调时钟；`time_epoch` 标记仿真计时器重置。
- 位置是 SDK 的车辆本体参考点，尚未标定到后轴中心。没有实施强制吸附，也未证明地图和实际车道完全对齐。

共享内存名称 `Local\ETS2Pilot.Ego.v1`，固定 192 字节、小端、8 字节对齐。结构布局在 `protocol.py`，C++ 有大小/偏移静态断言。序号写入前变奇数、完成后变偶数；Python 对比前后序号及快照内序号。通道回调更新局部状态，帧末发布快照。字段带 supported/valid 及更新帧，避免用默认 0 冒充测量。只读消费者检查生产进程存活，支持断开重连。

游戏回调中不执行文件读写、网络、Python 或等待消费者。接收线程约 60 Hz，UI 约 20 Hz，自车叠加与地图后台栅格缓存分离。

### 构建和安装

不需要 C++ Qt。项目内便携 Zig 0.14.1 是编译器，官方 SDK 保持原样，编译产物不依赖 Python 或 Qt。编译器来源及下载哈希记录在 `.runtime/toolchains/zig-source.json`。

```powershell
powershell -ExecutionPolicy Bypass -File tools/telemetry/plugin/build.ps1
powershell -ExecutionPolicy Bypass -File tools/telemetry/deploy.ps1
```

DLL 输出到 `output/telemetry/ets2pilot_telemetry.dll`；安装记录为 `output/telemetry/deployment.json`。部署脚本只新增同名 DLL，同哈希可重复运行，遇到不同哈希的已有 DLL 默认停止；`-UpdateOwned` 仅允许在关闭游戏、且部署记录与现有文件匹配时更新。运行中的游戏需重启后加载。编译器在受限沙箱内可能异常退出，此环境已在沙箱外成功构建。

卸载：关闭游戏后删除对应的 `ets2pilot_telemetry.dll` 或 `ets2pilot_control.dll`；移除遥测插件后控车接口因缺少 Ego 不会输出有效动作。其他插件不受影响。

### 验证与边界

```powershell
.\.runtime\python\python.exe -m unittest tests.telemetry.test_telemetry -v
.\.runtime\python\python.exe -m tests.desktop_map.check_ego
.\.runtime\python\python.exe -m tests.desktop_map.check_viewer
```

本轮通过 7 项遥测测试，其中原生测试加载实际构建 DLL，模拟 SDK 事件和通道回调，经真实 Windows 共享内存读取；覆盖位置/单位/四向转换、暂停、空字段、计时重置、断流、会话重连与关闭。另通过 13 项原有 Python 单测、完整地图查看器检查和 Ego UI 离线检查。Ego 检查截图名称含 `synthetic`，是合成输入，不是游戏实测。

游戏运行中的真实通道接入、位置叠加误差、车头方向和暂停/继续行为，仍需重启游戏进入驾驶后核验。若等待无数据，检查游戏 `game.log.txt` 中是否出现 `ETS2Pilot Ego telemetry v1 initialized (read-only)`；若没有，先检查插件加载提示和 DLL 路径。不要把离线模拟测试视为游戏内验收。

### 代码边界与后续范围

- `plugin/telemetry.cpp`：SDK 回调与快照发布，构建/部署脚本不参与日常查看器运行。
- `protocol.py`：二进制布局、有效性与单位规范化；`receiver.py`：Windows 内存读取、断流和接收线程。
- `apps/desktop_map/ego.py`：自车显示状态、限长尾迹与绘制，不读取共享内存或地图数据库。
- `viewer.py`：统一窗口、定时消费最新 Ego、地图交互与后台任务协调。

原实现计划已合并到本说明。下一步先完成真实游戏接入与地图对齐验收，再按研究需要增加记录回放、距离/航向/高度联合地图匹配；加速度、控制输入、车辆配置和后轴参考点标定另行扩展。当前不增加占位实现。

日常统一使用 `tools/verify.ps1`；需要 UI 和原生 DLL 检查时加 `-UI -Native`。原生测试遇到已运行的遥测生产者会跳过，避免与游戏争用共享内存。不要把跳过视为原生链路通过。


<a id="control"></a>

## 控车接口：Python → 共享内存 → Input SDK

参考 [ETS2LA 控制插件](https://github.com/ETS2LA/scs-sdk-controller/blob/main/scs_sdk_controller.cpp) 的架构，依据本地官方 SDK 独立实现，未复制第三方源码。游戏注册 semantical 输入设备，映射 `steering`、`aforward` 和 `abackward`。当前存档的 controls.sii 已包含这三个语义输入项；本轮未修改存档配置。

控车模块独立于遥测与地图窗口，不会随查看器启动自动启用。它是供未来模型或控制器调用的执行接口，目前没有 PID/MPC、端到端模型、动作回读或自动驾驶功能。

### 安装与检查

同一个 build.ps1 生成 `ets2pilot_telemetry.dll` 与 `ets2pilot_control.dll`，使用后者提供 Input API。部署默认只新增选定文件；更新自己部署的版本时，关闭游戏后加 `-UpdateOwned`，脚本会核对安装路径和旧文件哈希，拒绝覆盖来源不明或被修改的 DLL。

```powershell
powershell -ExecutionPolicy Bypass -File tools/telemetry/plugin/build.ps1
powershell -ExecutionPolicy Bypass -File tools/telemetry/deploy.ps1 -Component control
# 默认只查看连接，绝不发送轴命令
.\.runtime\python\python.exe -m tools.telemetry.control
```

本轮已安装独立控车 DLL。完全重启游戏后，日志应包含 `ETS2Pilot Control v1 initialized (inactive until commanded)`。第一次连接要先观察到新的 Ego 帧，再发送有效命令。

### 查看器内操作

双击根目录的“启动地图查看器.cmd”，左侧切换到“车辆控制”页签即可在同一窗口操作。连接状态会自动更新；实时 Ego 和控车插件可用后，“执行定时控制”按钮才启用。

设置转向、油门或制动及执行时长（0.1～10 秒），点击执行。三轴参数在执行期间锁定，油门与制动互斥。到时自动结束并归零；“停止并归零”按钮或查看器有焦点时按 Esc 可提前停止。窗口关闭也会释放写入者。暂停、断流、计时重置或存档会话变化后停止，不自动恢复。

UI 以约 30 Hz 发布命令，复用相同的 150 ms 有效期接口；即使地图窗口暂时阻塞，DLL 仍独立检查命令有效期。页面显示的是已发送命令，不代表已经核实车辆执行。当前是手动定时控车面板，尚未包含路径跟踪算法。

### 手动短时测试

下例显式发送 1 秒的小幅转向，油门与制动均为零；需要在游戏驾驶状态执行。`--enable` 才发送动作，默认 30 Hz，每条命令默认有效 150 ms。`--seconds` 限定 0.1～10 秒。Ctrl+C 或正常结束时发送三轴中性值。

```powershell
.\.runtime\python\python.exe -m tools.telemetry.control --enable --steering 0.05 --seconds 1
```

转向保留游戏语义轴符号，范围 [-1,1]；油门、制动范围 [0,1]，不允许同时为正。当前 controls.sii 的 steering 表达式会减去 semantical.steering，因此不可将该值直接当作车轮角或未经标定就命名为左右车轮角。先实际核验方向、线性度与延迟。

模型执行可复用：

```python
from tools.telemetry.control import ControlCommand, ControlWriter
from tools.telemetry.receiver import EgoReceiver
import time

receiver = EgoReceiver()
try:
    with ControlWriter() as writer:
        # 示意：每次循环由模型或控制器生成动作，此处仅示范中性动作。
        # 实际算法应循环读取 Ego，并在命令到期前显式发送下一条。
        ego = receiver.poll()
        if ego.usable:
            writer.send(ControlCommand(steering=0., throttle=0., brake=0.), ego)
            time.sleep(0.03)
finally:
    receiver.close()
```

### 一致性与退出行为

命令共享内存为 `Local\ETS2Pilot.Control.v1`，96 字节、版本 1；包含序号、写入者会话、Ego 会话、仿真时间 epoch、系统单调毫秒到期时间和三轴数值。Python 只打开已存在的映射，不创建伪连接。

- 单写入者租约避免多个控制器争用；ControlWriter 必须在创建它的线程上发送和关闭。
- 整包通过命名互斥锁发布。游戏回调只尝试获取锁、不等待，每帧首次回调采样一次，三个轴使用同一快照。
- 命令最长有效 250 ms。数值越界、NaN、油门/制动冲突、会话错误、暂停、设备停用或 Ego 停止更新时输出三轴 0。
- 设备重新激活、暂停恢复与仿真计时重置后，旧命令不会自动恢复，需要新的有效命令。
- close 主动发布禁用命令；进程崩溃来不及 close 时由命令有效期兜底。锁竞争可能导致一次发送失败，调用者应在下一次迭代重试；游戏侧当帧输出中性值。

中性值表示撤销插件输入，不是制动停车。游戏人工输入仍按原 mix 与插件输入合成，没有实现系统级紧急接管热键（查看器内提供 Esc 停止）；其他进程占用写入者时 `--release` 也不会抢占它。需要由当前控制进程停止，或等待命令过期。实际手动接管和 mix 行为仍需游戏内验收。

### 验证边界

`tools/telemetry/test_control.py` 加入了实际 DLL 测试：模拟遥测与 Input API，Python 写共享内存，检查游戏回调三轴输出、同帧一致性、有效期、暂停/激活、旧会话、非法数值和关闭释放。已纳入 `tools/verify.ps1 -Native`。测试不会向实际游戏发送非零控制。

当前通过的是离线协议和原生回调验证，以及存档输入映射的只读核对。尚未实测游戏中的车辆运动、输入延迟、转向符号、车轮角映射与人工输入混合；不能把插件加载或写入成功当成车辆已执行命令。

<a id="database"></a>

## 地图数据库与重建

主文件为 `map/map.sqlite`（约 2.14 GB）。用根目录的 **启动地图查看器.cmd** 浏览，不再维护网页交付。[查看器说明](#viewer)。

### 范围与数量

当前本地 europe 主地图：74694 条源道路、20593 个源 Prefab、247124 个基础节点；315706 条导航轨迹、340272 条有向连接。边界/Line 几何包括 109130 条路面边缘、41688 条标线边界候选、104969 条道路 Line 支持位置、141860 条 Prefab 标线网格轮廓。

全量是源记录纳入与处理范围；46134 条 Road 至少有一条导航候选，28560 条尚未生成。路口边界未闭合，标线虚实线和通行语义未解码，也没有变道边。全部候选尚未游戏内验证。详见 [完整性检查](#quality)。

### 数据库接口

坐标为游戏 XYZ 米制，X 东、Y 上、Z 南，不是经纬度。

| 表/视图 | 用途 |
|---|---|
| lanes、edges、lane_index | 导航轨迹、有向连接与 RTree |
| map_elements、element_index | 边界/Line 几何、属性与 RTree |
| boundaries、lines、map_features | 分类及统一查询视图 |
| road_references、road_status | 全部源参考线和导航缺口 |
| boundary_status | 每条 Road 的边界/Line 产出与拒绝原因 |
| road_sources、road_looks | 原始道路属性和定义 |
| source_nodes、prefab_instances | 节点和全部预制件实例 |
| lane_road_sources | 跨多个 Road 的导航轨迹来源与点范围 |
| boundary_lines | 同源边界候选与标线支持位置的关联 |
| metadata | 坐标和审计元数据 |

geometry_json 是原始 XYZ 点数组。properties_json 保留来源与质量。模板边界使用 `(localX + roadOffset) * mirror` 放置，不从黄线偏移生成。Line 可能与边界引用同一标线，应利用 boundary_lines 关联，避免当成两个独立障碍物。

普通 Road 的 Line 是从标线网格识别的纵向支持位置，不是逐段可见虚线；Prefab 的 line_outline 是标线网格周界，不是车道中心线。pattern=unknown_texture_alpha、role=unclassified 均需保持为未知。

例如查询附近边界和 Line：

```sql
SELECT e.id,e.kind,e.source_uid,e.geometry_json,e.properties_json
FROM element_index i JOIN map_elements e ON e.rowid=i.rowid
WHERE i.min_x<=-1950 AND i.max_x>=-2050
  AND i.min_z<=-3050 AND i.max_z>=-3150;
```

### 重建

```powershell
node map/pipeline/decode.mjs
node map/pipeline/lanes.mjs
node --max-old-space-size=8192 map/pipeline/build-map.mjs
node map/pipeline/audit-final-map.mjs
```

最终目录仅需数据库、report.json、audit.json、delivery.json、spatial-grid.json、prefab-line-status.json 和 boundary-report/report.json。spatial-grid.json 是审计所需的占用分块清单，不是浏览器数据。

构建使用 data/extracted/ 和前两阶段中间数据，不修改游戏。完整性、探索进度、DLC 范围均以 [检查结论](#quality) 为准。


<a id="quality"></a>

## 地图完整性与缺口

结论：**当前本地基础主地图的 Road/Prefab 源记录覆盖完整；自动驾驶所需的车道、边界、标线及通行语义仍不完整。** 不能将完整源记录台账解释为完整高精地图。

### 本次检查依据

从本机游戏目录的 base_map.scs 使用官方工具重新解包到 output/completeness-audit/source-base-map，独立顺序解析 map/europe 的 282 个 .base 与 282 个 .aux 文件，严格校验结束位置，不读取学院和活动地图。

所有 .base 扇区的 SHA-256 与当前解码来源一致，按 UID 集合对比最终数据库：

| 对象 | 新解包源记录 | 最终数据库 | 遗漏 / 多余 |
|---|---:|---:|---:|
| Road | 74694 | 74694 | 0 / 0 |
| 道路参考线 | 74694 | 74694 | 0 / 0 |
| Prefab | 20593 | 20593 | 0 / 0 |
| 基础扇区节点 UID | 247124 | 247124 | 0 / 0 |

这里的源记录完整性专指上述数据，不代表把所有 Model/Terrain/Curve/Trajectory 等场景要素都转成了可通行道路。主地图中可能以其他场景要素构成的路面没有因此得到语义完整性保证。范围也不包括缺失的地图 DLC、独立 MOD 或其他地图名称。

### 图层提取缺口

Road 记录包含公路、铁路、混合与未分类。明确分类为公路的 55990 条记录中：

| 内容 | 有产出的公路记录 | 尚无产出的公路记录 |
|---|---:|---:|
| 导航候选轨迹 | 42184 | 13806 |
| 主体模板路面边缘 | 48761 | 7229 |
| 车行道标线边界候选 | 18414 | 37576 |
| 普通道路 Line 候选 | 40603 | 15387 |

“有产出”只表示至少存在某些候选，不保证每条物理车道、双侧边界、全部方向和全部标线均完整。没有标线可能是源道路本来无相应标线，也可能是当前提取规则尚不支持，不能全部计成已确认的缺失几何。

全部 Road 中 28560 条无导航候选，其中包括铁路和未分类；最大原因是道路链缺少两端有效预制件端口。边界主要缺口为无法识别稳定的成对窄标线、传统道路没有模板、材质证据不足或原始道路长度校验失败。

20593 个 Prefab 中，8516 个输出了标线网格轮廓，12077 个没有产出；其中两个是放置校验失败，其余不应自动认定为本来有标线。路口车行道边界仍未闭合连接。未解码的标线透明纹理与通行规则也限制了车道级地图完整性。

### 显示与查询检查

- 核对 315706 条导航轨迹与 397647 条新增几何，共 20721816 个点，全部为有限 XYZ；逐点确认对应 RTree 范围覆盖实际几何，没有因索引边界错误漏查询。
- 检查全部 1079 个已占用的 2 km 分块，最大导航数量 2929、最大边界/Line 数量 3502、最大道路参考线数量 559，均远低于每类查询 30000 的上限，没有发现因查询限额导致的截断。
- 单独检查桌面辅助参考线索引：全部源 UID、候选/未解析状态及空间范围与数据库一致。该辅助缓存不修改权威数据库。
- 缩小到概览时，主动只显示参考路网；导航、边界和 Line 被层级隐藏。放大到视野最大跨度约 6.5 km 内，再加载详细图层。这是显示策略，不是源数据丢失。
- 桌面界面已增加“分块已加载/加载中”和概览提示；概览下详细图层开关置灰，放大后恢复，避免已勾选却未显示造成误解。加载中的空白不能立即判断为提取缺口。
- 本项目没有按游戏探索进度筛选道路，也没有读取存档探索状态；隐藏道路记录仍包含在源台账中。

### 重现

```powershell
New-Item -ItemType Directory -Force output/completeness-audit/source-base-map
.\scs_packer.exe extract "D:\software\Steam\steamapps\common\Euro Truck Simulator 2\base_map.scs" -root "D:\CodeStudio\ETS2Pilot\output\completeness-audit\source-base-map"
node map/pipeline/check-completeness.mjs
.\.runtime\python\python.exe -m tests.desktop_map.check_viewer
.\.runtime\python\python.exe -m tests.map.check_coverage
```

详细计数和逐类原因在 output/completeness-audit/report.json，扇区列表在 sectors.json，桌面辅助索引检查在 desktop-reference.json。该结论确认本地指定资源范围的源记录覆盖，**不确认车道级地图完整、不确认游戏内几何对齐、不确认所有候选都能通行**。


<a id="boundaries"></a>

## 道路边界与 Line 方法

提取实现：`map/pipeline/road-boundaries.mjs`；共享坐标变换：`geometry.mjs`。结果合并至 map/map.sqlite，通过 Python 查看器显示，不再维护局部网页。

### 方法

读取 Road 的 road_look、左右模板、variant、look、road_offset 和道路高度。严格匹配模型选择；路面要求明确的 substance=road，并排除路缘、人行道、贴花与标线材质。

沿模板纵向取 19 个截面，对真实三角形求交并合并区间；保留分离路面的间隙。拓扑变化或横向边界变化超过 5 厘米时，拒绝当前恒定截面方法。

标线从独立标线网格提取窄条带，宽 2.5～40 厘米、横向匹配容差 8 厘米。至少覆盖 16 个截面的条带视为稳定候选；每个路面区间取最外侧一对，间距需超过 1.5 米。Line 图层另保留不稳定条带的支持位置，不补猜虚实线。

局部 X 必须先加 road_offset，再做左右镜像，沿道路参考线扫掠。曾遗漏这个偏移，造成 24 条边界靠近导航中心；修复后同源抽样冲突从 24 降为 0，候选没有删减。回归数据在 output/road-boundaries/overlap-audit.json，脚本 audit-boundary-overlap.mjs 可复核。

### 限制

- 稳定外侧条带仍可能是内部标线，不能直接当作确认的道路边界。
- 路面模板边缘可能包括铺装路肩；车行道边界和路面边缘不是同一个概念。
- Road 扫掠及横断面高度仍有近似，Prefab 路口边界未接通。
- 传统非模板道路、材质缺失、变宽模板和无标线路段可能没有对应产出；缺口保留原因。
- 标线纹理透明部分、颜色、虚实线及通行规则未知，不据此推断变道。

原始局部数值诊断可用 `node map/pipeline/road-boundaries.mjs` 重新生成 JSON；全量通过 build-map.mjs 的流式接口导入数据库。原实验路缘石和三维演示代码已移除，不能用它们代替车行道边界。


<a id="dlc"></a>

## DLC 资源范围

本次只读检查游戏目录和当前已提取资源，未修改游戏、挂载归档或推断账户所有权。原始结果：`output/dlc-analysis/report.json`。

### 本机证据

- 游戏根目录有 105 个 .scs 归档。存在大量涂装、车辆、货物等 DLC 包；归档存在不能用来确认账户授权状态。
- 未找到检查列表中的 dlc_east.scs、dlc_north.scs、dlc_fr.scs、dlc_it.scs、dlc_balt.scs、dlc_balkan_e.scs、dlc_iberia.scs、dlc_balkan_w.scs、dlc_greece.scs。该列表不是全部地图 DLC 版本和别名的穷举，也没有扫描全部其他归档的内部文件。
- def 中有 country/greece.sui、country/norway.sui 等共享国家配置，country.sii 包含多个扩展国家。国家名、坐标、车牌和交通配置不能替代道路扇区、节点和预制件实例。
- dlc_greek_paintjobs.scs 是已发现的涂装包名称，不应将它作为希腊地图归档。
- 当前输出来源固定为 base_map.scs 内的 map/europe，282 个 .base 扇区中，272 个含 Road 记录；总 Road 数为 74694。
- 按现有格式 907 结构定义读取 Road 的 DLC guard 原始字节，64580 条为 0、10114 条非零。未核实 guard ID 到实际 DLC 条件的映射，因此非零值不等于已确认该道路需要某个具体 DLC，也不能据此判断可通行或账户所有权。

### 能解码什么

本地存在且格式可解析的扇区、节点、道路定义、PPD/PMG/PMD 可用于离线解码。共享资源可能包含地区样式、国家配置、连接区域或条件性内容；它们应按实际来源和资源依赖记录，不能把资源命名中的国家/DLC 标签当成地图覆盖证明。

如果完整扩展路网的扇区文件及其依赖不在本地，就无法从国家配置或基础地图反推精确的全部路网。截图/小地图也不能恢复当前研究需要的精确 XYZ、车道连接和标线几何。

是否购买、文件是否存在、解析器是否支持格式、游戏是否允许进入，是不同问题。本次只回答文件与解析层面，不检查或改变游戏的授权/进入条件。

### 当前项目与后续

当前“全量主地图”表示现有 base_map/map/europe 中的全部源记录，不是官方所有地图 DLC 的全量欧洲。红色参考线表示导航候选缺口，不等于 DLC 未购买区域。

现有 extract.ps1 只提取 version、base_map、def、base、base_share。以后安装对应地图 DLC 后，需要增加归档发现、DLC 资源根目录、实际挂载优先级、同名扇区覆盖、UID/节点合并和依赖检查；不能把 DLC 扇区不加区分地追加到当前输出。主地图范围仍为 europe，继续排除 academy/events。

参考：[SCS 官方 Mod manager 文档](https://modding.scssoft.com/wiki/Documentation/Engine/Mod_manager) 明确使用 DLC 包名，并以 dlc_north.scs 对应 dlc_north 为例。共享国家配置及本次道路计数均来自本机读取，而非根据网站地图估计。


<a id="maintenance"></a>

## 验证、输出与清理

统一离线验证：

```powershell
powershell -ExecutionPolicy Bypass -File tools/verify.ps1
powershell -ExecutionPolicy Bypass -File tools/verify.ps1 -UI -Native
```

默认运行地图、桌面和遥测协议单测；`-UI` 增加全量地图与自车界面检查，`-Native` 增加实际 DLL 的模拟 SDK 链路。真实生产者存在时原生测试会跳过，不能将跳过视为通过。游戏内对齐需独立实测。

运行数据与工具产物分目录存放。

| 路径 | 内容 |
|---|---|
| map/ | 权威地图数据库、交付清单及来源/质量报告 |
| log/control/ | 横向循迹与 MPC 运行日志 |
| log/telemetry/ | 控车回执、诊断日志和车辆录制 |
| output/telemetry/ | 遥测/控车 DLL 与各自部署记录 |
| output/desktop-map/reference-index-*.sqlite | 查看器自动生成的参考线空间索引缓存 |
| output/completeness-audit/ | 完整性检查的报告和扇区证据 |
| output/dlc-analysis/ | 本机 DLC 资源检查报告 |
| output/cleanup-summary.json | 最近一次清理清单 |

`output/map/`、`output/lanes-full/` 是可重建的流水线中间数据。完整重建依次运行 decode、lanes、build-map。`output/road-boundaries/` 的旧局部实验、历史维护备份、测试截图与调试符号也已清理。前文中的实验输出路径是再生成位置，不表示文件仍然保留。完整源资源缓存 `data/extracted/`、最终数据库、官方 SDK 和 `.runtime/` 均保留。

```powershell
# 默认清理截图、临时诊断、Python 缓存及旧实验/维护输出
powershell -ExecutionPolicy Bypass -File tools/cleanup.ps1 -WhatIf
powershell -ExecutionPolicy Bypass -File tools/cleanup.ps1
# 同时删除解码/车道阶段中间数据
powershell -ExecutionPolicy Bypass -File tools/cleanup.ps1 -IncludeIntermediateOutput
```

运行检查会重新生成截图、缓存和临时输出，按需再次清理。清理前关闭查看器，避免缓存文件被占用。清理脚本仅允许 output 内产物及 tools 下的 __pycache__，检查绝对路径和符号链接，保留最终地图及其审计材料，不修改游戏安装目录。

地图生产流水线位于 `map/pipeline/`，地图查询、感知、遥测和控制运行模块位于 `ets2pilot/`。桌面应用位于 `apps/desktop_map/`，构建、部署和诊断工具位于 `tools/`，回归检查位于 `tests/`。官方 SDK、游戏资源与工具遵循各自许可。

### 车辆控制操作与后台模式

“车辆控制”页显示发动机、供电、驻车制动、档位、RPM 和实际输入。缺失或过时字段显示“未获取”；状态未知时禁用相应按钮。进入驾驶场景后，按需通电启动、释放驻车制动、选择前进档，再执行定时三轴命令。启动最长 3 秒，遥测确认运行后提前释放；其他按钮发送短脉冲。命令发布、SDK 接受和车辆实际响应是三个不同环节，以回执和遥测共同判断结果。

保留两种模式：普通模式在明确执行时切回游戏，失去前台焦点后停止；勾选“后台控车（不切换前台）”后，查看器或其他程序可保持前台。后台模式默认关闭，勾选本身不发送动作。旧的“置顶、不抢游戏焦点”方案及其窗口事件处理已移除。

后台输入通过官方 Input SDK 和命令共享内存执行。开始时向游戏主窗口发送 WM_SETFOCUS 通知，恢复内部输入处理；不调用 SetFocus/SetForegroundWindow，不使用查询钩子、虚拟摇杆或驱动。先发送中性准备命令，等待匹配写入者的新鲜回执，成功后才开始动作计时。停止先发布禁用命令，确认游戏消费中性状态后，在游戏处于后台时发送 WM_KILLFOCUS。暂停、陈旧 Ego、会话变化及命令有效期约束继续生效。

用户已确认后台控车可用。保留的 `output/telemetry/background-verification.json` 是自动中性链路验收证据：真实前台进程与游戏不同，SDK 回调连续消费匹配命令。它不覆盖所有非零动作；最小化、独占全屏和不同游戏版本仍需分别验证。

### 回执与诊断

回执共享内存为 `Local\ETS2Pilot.Control.Status.v1`，96 字节、版本 1，包含输入帧、命令序号、写入者、已提交轴和动作、拒绝原因。输入回调陈旧时检查是否处于驾驶场景；Ego 未就绪时检查暂停和遥测；回执接受油门但车不走时检查发动机、档位、驻车状态。

查看器保存最近一次执行的 `log/telemetry/viewer-control-trace.jsonl`。只读诊断与中性复核入口保留供维护使用：

```powershell
.\.runtime\python\python.exe -m tools.telemetry.diagnose --seconds 120
.\.runtime\python\python.exe -m tools.telemetry.verify_background --notify --wait 60
```

后者要求进入驾驶场景、其他程序在前台、没有正在执行的控制操作，仅发送中性命令。参考 [WM_SETFOCUS](https://learn.microsoft.com/en-us/windows/win32/inputdev/wm-setfocus)、[WM_KILLFOCUS](https://learn.microsoft.com/en-us/windows/win32/inputdev/wm-killfocus)。

### 插件维护

```powershell
# 关闭游戏后更新本项目已有插件；校验部署记录，拒绝覆盖未知文件
powershell -ExecutionPolicy Bypass -File tools/telemetry/deploy.ps1 -Component control -UpdateOwned
# 也可等待游戏自然退出再更新，不会关闭游戏
powershell -ExecutionPolicy Bypass -File tools/telemetry/deploy.ps1 -Component control -UpdateOwned -WaitForExit
# 游戏运行期间使用独立共享内存验证 DLL，不接触真实控车命令
powershell -ExecutionPolicy Bypass -File tools/telemetry/plugin/build.ps1 -IsolatedTests
.\.runtime\python\python.exe -m tools.telemetry.check_control_isolated
```

部署脚本使用 .NET SHA256 计算哈希，不依赖 Get-FileHash 模块自动加载。隔离测试产物位于 `.runtime/toolchains/control-test-dlls/`，只替换共享对象名称前缀；离线通过不能替代游戏实测。日常只需地图查看器入口，诊断、构建与审计脚本供维护使用。

## 下一阶段计划：横向车道保持与局部交通信息

状态：设计计划，尚未实现自动横向闭环。目标是沿当前车道黄线行驶，仅发送转向；油门、制动、档位和车辆按钮保持零插件输入，由用户控制速度。当前存档 aforward/abackward 的 mix 为人工输入加插件输入，steering 的 mix 减去插件输入，需实测转向符号及人工接管；零插件纵向输入不等于把实际踏板归零。

1. **地图匹配与观察模式**：复用 SQLite RTree 检索局部导航，按距离、方向、高度、上一帧 lane_id 和有向连接匹配；锁定当前车道，防止跳到相邻车道、对向车道或桥下。初始匹配歧义时允许手工选黄线。黄线包含 road_candidate 与 prefab_navigation，前者是推算候选，均未全量游戏验证；道路参考线不可当车道中心。展示投影点、车道、横向/航向误差、前方轨迹及置信度，先不开启转向。
2. **局部参考轨迹**：沿确认的同车道唯一连续后继延伸，按弧长重采样、检查接缝距离/方向/高度，保留原始拓扑。现有 example_route 任取排序后继只适合浏览，不用于控车。分叉不明确、地图断口或无足够预瞄距离时请求接管，不跨缺口造线、不自动变道。
3. **车辆及输入标定**：核对 Ego 本体参考点与轴中心偏移，必要时扩展官方轮位/转向轮角通道；标定归一化转向的符号、增益、死区、延迟和回正。先低速小幅试验；不得将 [-1,1] 输入当真实前轮角。
4. **控制闭环**：Python 后台控制任务约 30 Hz，GUI 仅显示和配置。首版用 Pure Pursuit，预瞄长度随实际速度调整、上下限可配置；轴距与输入转换经标定后使用。加入转向幅值/变化率约束。后续以相同接口比较 Stanley 或曲率前馈加误差反馈，无需首版引入 MPC。每周期所有非转向字段恒为零，单写入者与手动面板互斥。
5. **状态与退出**：待机、匹配、观察、控制、请求接管分开显示；Ego/匹配/回执过时、暂停、倒车、会话变化、分叉/断口、偏差过大或超出已验证速度/曲率范围时退出并释放输入，明确提示用户接管。用户负责速度；系统不主动刹车。人工转向介入检测需要补充 raw input 通道并实测混合输入，不能仅凭 effective steering 判定。
6. **验收与记录**：先观察模式验证地图对齐，再直道、缓弯、连续弯、Road/Prefab 连接、相邻车道和立交场景。记录车道ID、投影/目标点、误差、速度、转向命令/实际输入、回执和退出原因。统计横向误差 RMS/P95/最大值、错误换道次数、转向抖动和退出延迟。中心线误差通过不等于车身不压线；有可靠边界和车辆宽度时再检查车身包络，挂车另验。

局部 OD 此处指周围交通参与者，而非出行起终点矩阵。已检查本地官方 SDK 1.14：其 truck/trailer 通道面向自车及挂车，没有周围 AI 车辆列表。ETS2LA 扩展插件的 README 和 traffic.cpp 提供可行证据：通过游戏内部交通对象读取并共享邻近车辆、停放车辆和信号灯，不是官方遥测通道。

建议单独只读接入交通数据：先固定与本机游戏 1.61.1.9 兼容的插件版本和内存布局，再读取 Local\ETS2LATraffic、Local\ETS2LAParkedVehicles、Local\ETS2LASemaphore；上游文档为各最近40个对象，车辆含位置、四元数、尺寸、速度/加速度、ID和挂车信息。不能假定覆盖全部行人、全地图或任意半径。统一适配为带时间、来源、有效性的对象列表，在现有地图画有朝向的包围框；校验距离、高度、速度、ID生命周期、挂车关联、暂停/重载及数据新鲜度。上游布局不应未经版本核对直接硬编码；缺少生产时间戳或帧序号时明确标记同步质量，消费者接收时间不能证明生产者仍更新。当前尚未安装或实机验证此扩展。

实施顺序：观察模式 → 转向标定 → 低速横向闭环 → 场景验收；交通读取作为独立只读支线，不阻塞首版车道保持。后续端到端模型复用 Ego/对象/控制接口，并用此控制器作基线。

来源：[官方 SDK 范围](https://eurotrucksimulator2.com/mod_tools_archived.php)、[ETS2LA 插件接口](https://github.com/ETS2LA/plugin)、[交通读取实现](https://github.com/ETS2LA/plugin/blob/main/src/processing/traffic.cpp)、[原始扩展项目](https://github.com/dariowouters/ts-extra-utilities)。内部结构接口随版本变化，是否兼容本机仍待验证。

## 周围交通感知（ETS2LA 接口）

已实现只读感知提供端和地图叠加。源码保留在 `third_party/ets2la-plugin/`，固定上游提交 `3b01d90b5be2469c0d94fcfdee4b354184ddeb02`（面向 1.61.x），fmt 子模块同样固定；来源和许可证索引为 `third_party/ets2la-plugin.lock.json`，原始 MIT 及依赖许可证保留。第三方源码不直接修改，构建适配生成在 `.runtime/perception-build/`。

### 使用

1. 安装或更新 DLL 后重新启动游戏，进入有交通的驾驶场景。
2. 重开根目录地图查看器，点击“定位自车”，放大到局部。
3. 切换“周围交通”页：橙色车辆与挂车、灰蓝色停放车辆、按状态着色的信号灯、紫色道闸。车辆按真实尺寸与四元数朝向绘制包围框和前向线，标签显示 ID、速度或状态。列表双击目标可定位，图层可独立关闭。
4. 面板显示连接状态、目标数、源帧号、心跳年龄和异常条目数。暂停、源心跳超过 1 秒、进程退出、协议不兼容或帧读取冲突时隐藏目标，避免把旧数据显示为当前目标。

这是游戏对象状态读取，不是视觉目标检测；每个上游列表最多40项，附属挂车另计，不承诺覆盖行人或全地图。上游 ID 是会话内标识，不能当跨存档稳定身份。速度按源值作 m/s 展示；世界位置/尺寸/朝向仍需游戏内核对。信号灯/道闸使用 `world_x=cell_x*512+local_x` 和同样的 Z 转换。

### 结构与构建

`ets2pilot/perception/receiver.py` 只打开现有映射，使用上游 `ETS2LATraffic`（6960 字节）、`ETS2LAParkedVehicles`（1720）和 `ETS2LASemaphore`（1920），同时核对插件状态版本1610。未使用 README 中有歧义的示例字节数，而是按固定提交的 C++ packed 结构实现。不打开或写入上游控制命令映射。

为确认数据生产新鲜度，本地 DLL 增加 `Local\ETS2Pilot.Perception.v1`（48字节）：magic8、version/size(u32)、sequence/tick/frame(u64)、pid/live(u32)。帧末回调写上游输出前令 sequence 为奇数，全部写完后更新心跳并令其为偶数；Python读取前后核验同一偶数帧，并要求生产进程与实时 Ego 一致。心跳只证明此提供端的帧新鲜度，不证明与 Ego 完全同时采样。

构建明确移除上游 `override_inputs` 的函数及调用，现有 ETS2Pilot 控车链路继续工作。构建还初始化清理指针、复用构造器的 memory_manager，适配一处 Clang 指针返回错误；原始第三方文件保持不变。不要同时加载另一份原版 ETS2LA 感知插件，因为它们使用相同输出映射名称。

```powershell
# 源码首次获取（已完成）；后续遵循 lock 文件，不盲目升级
# git clone https://github.com/ETS2LA/plugin.git third_party/ets2la-plugin
# git -C third_party/ets2la-plugin checkout 3b01d90b5be2469c0d94fcfdee4b354184ddeb02
# git -C third_party/ets2la-plugin submodule update --init --recursive
.\.runtime\python\python.exe tools/perception/build.py
powershell -ExecutionPolicy Bypass -File tools/telemetry/deploy.ps1 -Component perception
# 已有本项目部署的更新，关闭游戏后：
powershell -ExecutionPolicy Bypass -File tools/telemetry/deploy.ps1 -Component perception -UpdateOwned
.\.runtime\python\python.exe -m unittest tests.perception.test_receiver -v
```

产物与构建/部署记录在 `output/perception/`。已通过 DLL 加载/导出检查、协议解析/边界条件、心跳陈旧/暂停/会话进程隔离和图层绘制检查。2026-10-28 在本机1.61.1.9实机读取连续20个不同源帧，最多83个目标（40车辆、10附属挂车、25停放车辆、7信号灯、1道闸），该采样异常条目0；证明提供端已加载且能输出交通数据。后续独立采样82个目标并叠加地图，见 output/perception/live-map.png（真实采样快照，不是持续直播）。目标位置精度、对象覆盖率与所有设施状态尚未逐项验收。

只读实机复核：`.\.runtime\python\python.exe -m tools.perception.monitor --seconds 10`，报告为 `output/perception/live-check.json`，仅验证帧更新及对象存在，不代替位置精度验收。受限沙箱可能无法访问游戏命名映射；桌面查看器正常运行于当前用户会话。

## 前视图预览与相机参数

已在研究器中实现窗口级图像预览：左侧“前视图”页点击“开始预览”，地图下方显示游戏画面；拖动中间分隔条可调整预览高度。点击“停止预览”释放捕获，预览默认关闭。进入驾驶舱、回正视线后，画面即为驾驶前视；游戏切换到车外、侧视或菜单时预览也会跟随，不会自动操作游戏切换视角，不是独立离屏相机传感器。当前捕获保留游戏窗口标题栏、后视镜、仪表和 HUD。

图像由 Windows Graphics Capture 获取，按 Ego 生产进程 PID 和 prism3d 窗口句柄选中 ETS2，避免误捕获整个桌面或同名窗口。只保存最新帧，工作线程复制 BGRA 数据；GUI 定时获取最新帧并按原始宽高比显示，目标约15FPS。开始捕获不调用前台激活或控车接口，停止/关闭研究器时释放捕获线程。1秒无新图像时隐藏旧图并禁用保存；最小化或停止渲染可能导致出帧停止。

“保存当前图像与参数”输出原始捕获分辨率的 PNG 和同名 JSON，包含捕获时间字段、分辨率、游戏 PID、最近相机参数、Ego。图像到达时间使用主机单调时钟，capture_timespan 为 WGC 源时间字段，不与游戏仿真时间直接等同。图像、相机参数和 Ego 独立采样，尚未严格帧同步，不应直接当成训练集的同步标注。

相机参数通过 `ets2pilot/perception/camera.py` 只读读取 `Local\ETS2LACameraProps`，固定128字节、`<4f2h27f`，并在本地感知提供端帧心跳/seqlock 前后校验。包含 FOV、网格化相机位置、四元数、4×4投影矩阵及上游插值自车位姿。界面显示原始 FOV、世界位置及参数帧号；上游没有相机专用有效位和时间戳，心跳不能证明相机字段每帧都刷新。相机参数不可用时窗口图像仍可预览。

依赖固定在 `apps/desktop_map/requirements.txt`，可运行原 setup.ps1 安装：windows-capture 2.0.1、NumPy、OpenCV 使用项目内便携Python，不需要 C++ Qt或系统Python。实现为 `ets2pilot/perception/capture.py` 和 `apps/desktop_map/camera_panel.py`。参考 [Windows Capture Python 项目](https://github.com/NiiightmareXD/windows-capture/tree/main/windows-capture-python)。

实机验收（2026-10-28）：本机游戏1.61.1.9驾驶舱前视，捕获1922×1091画面，4秒59帧，逐次采样的前台进程始终不是游戏。完整研究器实时预览约13.5FPS，地图后台任务无错误。证据为 `output/camera/capture-check.json`、`live-front.png`、`researcher-preview.png`。最小化、独占全屏、HDR等其他显示配置未逐项验证。

## 独立前视可行性试验：固定多视口配置

用户希望在主游戏切换视角时，研究器始终显示固定的车辆前视图。2026-10-28 已实际测试官方 r_multimon_mode=4：同一游戏窗口左右各渲染一路，左侧保留驾驶舱，右侧关闭驾驶舱模型，两边固定70度水平FOV、零位置与旋转偏移。双视口均成功渲染。

保持车辆静止，切换主相机后，左右两路画面一起变化；相机参数的位置变化约2.346米，自车位置仅变化约0.000004米。因此关闭驾驶舱模型并不等于创建独立相机，固定偏移的多视口配置不能满足需求。此试验不排除通过原生插件动态更新第二视口位姿或新增渲染通道实现，但这些尚未实现和验证。只从后缓冲取图同样不能产生不存在的额外视图。

试验脚本：`tools/perception/multiview_experiment.ps1`（Prepare/Install/Restore）；只读取证：`python -m tools.perception.probe_multiview --label cockpit|exterior`。证据、原配置备份及结果在 `output/camera/multiview-experiment/`。用户正常退出后已执行恢复：r_multimon_mode恢复原值0，本轮新增multimon_config.sii已移除，其他当前设置保留。未改动现有插件、控车接口或游戏可执行文件。

参考：[官方多视口参数](https://modding.scssoft.com/wiki/Documentation/Engine/Multi_monitor_configuration)。heading/pitch/roll与位置均为相对于基础相机的偏移，不是独立相机选择。当前研究器的前视图功能仍是游戏当前窗口预览，不应标称独立前视传感器。

## 隐藏前视输出探查（2026-10-29）

目标：游戏仅显示驾驶舱，训练图像为独立车外前视，额外视图不出现在游戏窗口。本轮下载 SPF-Framework 至 .runtime/research/SPF-Framework 并固定研究提交 c3394c78753b08a1bfe4255ae6d6b08d653c4831，未安装或改动游戏。检查发现 GameCameraDebug.hpp 中 PiP/GPS/镜像纹理 SRV 访问声明全部注释，现有 D3D11/12 Renderer 用于插件 UI 和交换链集成，没有可直接复用的独立游戏场景渲染 API。创建空纹理或复制主后缓冲不会产生第二相机图像。

此轮仅完成源码可行性筛查，未完成隐藏渲染或实机验证；结果在 output/camera/offscreen-research/assessment.json。继续实现的前提是定位本机1.61场景渲染/视图提交入口，验证独立相机和渲染目标状态隔离，再提供图像与同帧相机参数。当前查看器仍为游戏窗口捕获。来源：https://github.com/TrackAndTruckDevs/SPF-Framework 。

### 当前版本只读渲染探查

实机进程验证了旧SPF渲染图/纹理池布局失效，关键指针为0，未据此解引用资源。新增按PE可执行节扫描特征并比对当前进程代码：相机管理器签名与纹理队列处理器签名均唯一匹配，live_bytes_match为true。报告在 output/camera/offscreen-research/texture-probe.json。纹理队列匹配仅定位候选代码位置，不代表找到场景渲染入口或独立前视纹理；尚未安装钩子、导出GPU图像或修改游戏内存。后续需要在渲染线程验证纹理名称、资源描述和相机归属。参考源码缓存为 .runtime/research/PrismTextureStreamer。

### 纹理入口性质核对

进一步核对当前版本 RVA 0x1e9940 的函数与直接调用点。它读取队列节点、文件路径并处理纹理资产加载，对应 PrismTextureStreamer 的文件路径替换逻辑，不是相机场景渲染入口。先前“纹理队列签名唯一匹配”不能推导为独立渲染可用。反汇编证据保留在 output/camera/offscreen-research/texture-entry-disassembly.txt，结论在 entry-analysis.json。尚未建立 GPU 资源访问；需要另行实现进程内 D3D11 渲染目标绑定诊断并核对相机归属，本轮未安装钩子或修改游戏内存。

## 双视口显示前分离原型

2026-10-29 新增 tools/render_bridge/split_probe.cpp 和 check.ps1。独立D3D11程序以左右两色模拟游戏双视口，通过计算着色器将左视图扩大到显示纹理、右视图复制至独立训练纹理，GPU回读逐像素验证隔离。本机硬件D3D11测试通过，记录在 output/camera/offscreen-research/split-probe-result.txt。它验证GPU分离思路，不是游戏相机或场景渲染验收；未安装游戏钩子。

后续ETS2接入需要Present前取得双视图源纹理、正确处理BGRA/HDR/MSAA、保存恢复渲染状态、先导出训练图再覆盖显示输出，并在ResizeBuffers/设备丢失时释放重建资源。训练相机位姿仍受多视口基础相机影响，需要独立标定或补偿；此外要修正游戏UI和鼠标坐标，不能仅将现有左半画面放大就认定最终可用。

验证命令：powershell -ExecutionPolicy Bypass -File tools/render_bridge/check.ps1；不需要启动游戏，也不访问游戏进程。

## ETS2 显示前分离接入（实验）

2026-10-29 已安装 `ets2pilot_render.dll`，并将双视口的第二路图像接入查看器。使用方法：启动已配置双视口的游戏，进入驾驶舱；重开查看器，在“前视图”勾选“实验：第二视口独立输出”，点击“开始预览”。游戏显示左侧驾驶舱视口铺满窗口，查看器直接接收右侧无驾驶舱模型的原始GPU图像，不经过窗口抓屏。停止或关闭查看器后，500ms租约过期，游戏恢复内部双视口布局；这不是永久隐藏第二视口的最终体验。

实机5秒观察55个不同原生帧，960×1080；分别保存的 native-front.png 无驾驶舱与HUD，game-display.png 仅显示驾驶舱。完整研究器显示960×1080独立图像、地图无错误，截图为 output/render/researcher-preview.png。证据与构建/部署记录均在 output/render/。

限制：当前左右等宽配置使游戏左半画面铺满后有横向拉伸，UI/鼠标坐标未修正，训练图像为竖向960×1080；并非最终驾驶体验。第二视口只关闭驾驶舱模型，相机物理位置尚未移至指定车外安装点，仍继承主相机运动；禁止将主相机投影参数当成第二视口的标注，保存原生图像时 camera 字段留空。动态头部转动、任意切换主视角后的固定传感器姿态、严格采样同步尚未实现。当前原生路径仅接受单采样RGBA8/BGRA8且宽为偶数、半宽≤1920、高≤2160；HDR/MSAA等不支持时报告错误。

实现：Present钩子只处理prism3d游戏窗口，复制双视口源纹理，异步暂存并导出右半像素，再以全屏三角形显示左半；通过ID3D11DeviceContext1切换并恢复渲染状态，临时状态在恢复前ClearState释放后缓冲引用。分辨率/格式变化重建内部资源；原生关闭时禁用钩子，禁用的跳板与已固定的DLL保留至进程退出以避免在途回调卸载竞态。实际窗口缩放及其他插件组合仍待逐项验证。

共享内存 Local\ETS2Pilot.Render.v1：64字节头+容量1920×2160×4。头为 `<8sIIQQ6IQ`，包含magic、version、header_size、sequence、tick、pid、width、height、stride、DXGI格式、状态、lease_deadline。奇偶sequence保护图像发布；客户端只续期500ms租约，不发送车辆命令，单接收进程互斥。默认租约0，加载DLL不会自动改变画面。此路径包含图形钩子，不再属于先前的纯只读进程探查。

构建：`powershell -ExecutionPolicy Bypass -File tools/render_bridge/build.ps1`；部署：关闭游戏后 `powershell -ExecutionPolicy Bypass -File tools/telemetry/deploy.ps1 -Component render -UpdateOwned`。MinHook源码v1.3.4保留于 third_party/minhook，许可证随源码保留。短时实机复核：静止驾驶场景运行 `python -m tools.render_bridge.check_live`，会启用约5秒图像分离后停止，不发控车命令。

退出实验、恢复普通单视图：正常退出游戏后运行 `powershell -ExecutionPolicy Bypass -File tools/perception/multiview_experiment.ps1 -Action Restore`。恢复后不要启用独立视口开关，接收器会拒绝未安装双视口配置的情况。若要卸载，游戏关闭后移除本项目的 ets2pilot_render.dll，保留其他插件。

### 修正停止预览后暴露左右分屏

渲染插件现将显示处理和图像传输分开：启动时使用Windows文档目录查找ETS2配置，仅在r_multimon_mode=4且含pilot_main/pilot_probe的本项目配置存在时持续显示左视口，关闭查看器、停止预览或租约过期不再回到双视口。500ms租约仅决定第二视口的GPU回读/共享内存发布。无本项目配置时仍不自动裁剪普通游戏画面。状态6表示仅保持驾驶舱显示、状态2表示同时导出训练帧。本次已构建安装，待无接收端实机验证；驾驶舱横向拉伸和UI坐标修正仍待完成。前文“停止恢复双视口”为旧原型行为，已被本节修正替代。

### 原生单视图恢复（2026-10-29）

用户因双视口影响驾驶画质选择恢复原生体验。已恢复 r_multimon_mode=0、保持1920×1080，移除本次新增 multimon_config.sii；所有权和项目备份哈希核验后已卸载游戏目录内 ets2pilot_render.dll。项目源码和DLL备份保留，查看器独立视口开关在无活动实验配置时禁用。普通窗口预览、地图、Ego、感知和控车不受影响。此前修正版已实机确认无接收端时状态6、租约0并保持驾驶舱输出，但它依旧将960×1080铺宽，不能保持原始水平清晰度，因此不作为最终驾驶方案。

## 导航跟随与车辆建模（当前实现）

启动游戏进入驾驶，设置导航目的地，打开查看器。“游戏导航”显示匹配后的紫色黄色道路/蓝色路口轨迹；“横向循迹”开启观察后，绿色为当前控制参考，明确启动才发送动作。仅转向模式保留人工纵向操作；“启动导航跟随”同时启用速度PID。需发动机开启、挂前进档、释放驻车。后台模式复用原有输入通知机制，不使用虚拟摇杆。

### 控制链路

导航节点由已适配的ETS2LA插件读取，每帧刷新、取消清空，使用独立ETS2Pilot.Route.v1及感知心跳校验。后台通过source_nodes、road_sources和prefab_instances关联同向道路与路口，有向拓扑求解至导航末端。完整显示可跨断口分段，绝不把显示跳段加入控制后继；存在断口或当前车道歧义时不启动全程跟随。控制中导航变化需重新确认，禁止静默换轨。

横向统一为ets2pilot/control/mpc.py的OSQP MPC，移除旧横向混合反馈和无效增益界面。预测50步×0.1秒，等效曲率增益0.1436×1.10，转向响应时间常数3.5秒（短日志初估），输入幅度±0.35、变化率0.15/s。使用实际有效转向的负值作为等效执行器状态；基于当前存档插件方向转换，不是通用车辆配置。每次求解包含误差、航向、执行器响应和未来参考曲率，约束进入QP。数值缩放不改变目标；仅接受满足残差与显式约束检查的解，失败释放，不自动回退旧算法。

纵向速度PID位于SpeedController，P=0.16、I=0.025、D=0.04，微分滤波0.5秒，油门上限0.35、制动上限0.4，互斥。用户目标速度不等于弯道可行速度；尚无弯道速度规划、跟车、避障、红灯处理或终点停车。

用户已反馈当前车辆约60km/h可以跟随。尚未验收全路线、全速度或0.2m精度，模型内仿真不等于实车证明。保留手动停止/Esc（查看器获焦）、控制所有权、Ego/地图/回执新鲜度和会话检查；不恢复按速度或普通偏差自动退控。停止释放输入，不保证停车。

### 车辆数据与录制

官方遥测新增Local\ETS2Pilot.Vehicle.v1（1096字节），原Ego协议保持192字节。读取轮位、半径、可转向/物理标记、实际轮角、局部角速度，圈转换弧度。车辆参数页支持保存快照与30秒只读录制；不会发送动作。

当前实测车辆为四轴、前两轴转向，不能使用单前轴固定3.8m模型。ets2pilot/telemetry/vehicle.py按全部物理轮滚动约束拟合等效曲率，报告残差；轮胎侧滑、后轴擦滑及不同车辆仍需标定。三批输入到几何曲率增益约0.141、0.14285、0.14360。第三批274样本，最高55.35km/h，输入-0.141～0.343；留出预测误差改善约26.8%，数据归档vehicle-recordings/314f870415bb。另有一批最高102km/h但仅小转角，不可外推急弯。实际有效输入不是原始指令，不能凭这些样本认定执行延迟。

最新MPC实机日志提示0.2秒模型响应过快，短日志拟合约3.54秒，当前改用3.5秒，并扩展预测、降低变化率。不同配置或控制设置可能改变响应。

只读录制：python -m tools.telemetry.record_vehicle --seconds 30；离线分析：python -m tools.telemetry.analyze_vehicle。录制和分析结果在 log/telemetry，分析不自动激活参数。

### 文件与验证

- ets2pilot/control/tracking.py：匹配线程和轨迹几何。速度 PID 在 ets2pilot/control/longitudinal.py。
- ets2pilot/control/navigation.py：导航道路关联、有向后继和全程显示链。
- ets2pilot/control/mpc.py：当前横向MPC及配置。
- apps/desktop_map/lateral_panel.py：界面、观察和控车会话生命周期。单周期控制及起步逻辑在 ets2pilot/control/follow.py。
- log/control/latest.jsonl：MPC求解状态、耗时、实际限幅、误差与指令。
- log/telemetry/viewer-control-trace.jsonl：指令、游戏回执及实际响应。

Python变更重开查看器生效，无需重启游戏。DLL变更需游戏退出后由deploy.ps1更新本项目插件；不修改原telemetry_mem.dll。运行tools/verify.ps1，UI检查加-UI，原生桥测试使用隔离映射。录制数据与地图数据库应保留，不能把研究样本当临时文件删除。

### 自车接入与蓝线补选
修复初始路线仅包含GPS直接命中prefab的筛选，沿edges补入相连蓝色中间prefab。build_plan可接收自车状态，从全地图局部同向/同高度当前车道出发，在真实edges中有界搜索至导航道路（1000m/3000节点）；不跨几何断口，不将显示跳段作为连接。界面增加从自车位置重新规划与接入原因，显示优先自车接入起点。路线变更仍需重新确认控制。已有103节点历史快照候选384增至437，但终点反向可达仍仅4条、6处断口未消失，说明仅定位问题无法解释全程不连续，仍有拓扑/路线关联缺口，不能宣称已修复全部地图。11项相关测试通过。

## 道路0528d24a34b50019定点修复（2026-11-02）
原参考长度8段采样107.503m，高密度收敛107.892m，仍不等于缓存112.159m，因此不能仅以提高采样消除问题。对这一UID采用端点/方向固定、公共切线尺度在1～2内二分、以缓存长度约束的Hermite候选曲线；不放宽全图3%阈值。这是约束重建候选，不声称已证明引擎曲线公式，长度拟合后不再是独立验证。roadFrame与sampleRoad共用切线尺度保证边界和车道一致；标记lengthCheckIndependent=false及repairedSourceUids，供后续实机核对。
重建主地图后已替换map/map.sqlite：该路状态candidate，新增1条同向车道、2条连接边，分别接蓝线0528d24af3c50035:3与0528d24a19350004:0，连接距离约0.0010m/0.00087m；道路表面边界2条、Line2条。全图315707条轨迹、340274条边，44项地图测试、完整性/索引/无悬空边审计及UI检查通过。旧版数据库和报告保存在output/map-repair-backup-0528d24a34b50019。查看器需重开并重新规划，游戏不需重启；曲线与游戏的实地对齐仍待验收。

## 全量长度类缺口修复（当前地图）
已取消单UID特判：长度误差先用256段细化采样，仍不符时尝试1～2范围公共切线尺度的缓存长度约束候选；119条使用约束重建，尺度最大约1.298，保留非独立长度校验标记。允许同一共享节点多个有效prefab端口按实际几何合并，再执行原端口方向/接缝约束，不靠全图放宽阈值。全部74694个道路记录重新处理，新增恢复221个记录、91条车道、182条连接，无原candidate回退。当前315798条轨迹、340456条边，边界/Line一并重建，44项地图测试、数据库/索引/无悬空边全量审计及UI检查通过；旧版保存output/map-backup-before-full-repair。
新UID0528d24a90250040已candidate；051e2e52ec110040也已candidate，关联051e2e5211f10020:forward:0，其细化采样误差2.812%，不需要长度拟合。旧窗口会持有旧数据库/图块，必须关闭后重开。界面选择ref仍代表参考对象，应看status及实际车道。
不能声称全部道路可通行：仍有28337个全部类别记录未生成，其中road类13626；剩余主要是端口不足、车道数量冲突、闭环无锚点、接缝和航向不连续。清单output/full-map-unresolved.jsonl，差异output/full-map-repair-check.json。曲线是候选重建而非已实机对齐；几何约束不能替代真实道路验证。

## B样条断口候选连接
新增ets2pilot/control/connector.py：夹持三次B样条（4控制点），端点与切线约束，按弧长近似每米采样并检验曲率<=0.02/m。候选要求前向0.3～80m、横向<=5.5m、纵向不足15m时不允许大于0.5m横移、高差<=1m、端点方向余弦>=0.97；多个近等价候选拒绝。搜索限定导航后续道路序号，不任意最近点跨接。生成spline:虚拟轨迹和真实规划后继，Matcher直接读取plan几何，MPC可跟随，显示跳段仍不等于控车连接。原地图数据库不改。
注意：这是研究用几何候选，尚无道路边界包络、实线换道权限、动态交通间隙验证，也不保证车辆在任意速度下可通过。不覆盖近90度路口、反向/跨层或复杂大缺口。历史103节点快照生成15个候选连接，仍不能据此宣称全程已连通。重开查看器并从自车重新规划。13项相关回归通过。

### 当前导航实机连通性核查
新增只读python -m tools.perception.audit_navigation，报告output/perception/current-navigation-audit.json，列出实际显示断口的位置、距离、前向/横向间距和方向余弦，不发送控车。首次148节点发现42m/1965m/42m三处跳段，完整地图graph可找到1965m中间的真实路径，说明候选筛选遗漏而非地图全缺失。修正道路链按lane_road_sources/sourceRanges关联方向，并在当前显示断点间沿全图真实edges有界搜索（5km/10000节点），逐接缝验证后补回参考几何和控制后继。
复查146节点（游戏路线已变化）显示122段、剩2处40.2m/41.7m断口，横向错位10.8m/15.4m，无法通过现有样条限制；自车当前存在匹配歧义。仍未全程连通，不声明自动导航已修复全部。13项相关回归通过。

### 跨多车道断口补接
按用户明确要求允许连接区跨车道。仅在导航断点之间、真实地图图路径搜索失败时，尝试multilane B样条候选：横向范围18m、方向余弦>=0.92，公共高度差<=1m，前向0.3～80m且横移>0.5m时纵向>=15m，采样曲率<=0.06/m且沿入方向单调前进。通过10×10端点控制柄长度组合优化最大曲率与曲率平方，位置和端点切线固定。生成独立spline:multilane虚拟车道及控制后继，MPC沿实际曲线行驶；不是直接跳参考点。
当前游戏只读复查146节点，110段显示链、8条样条候选、229条终点可达车道，gaps=[]，自车接入成功，显示已连接至导航末端；报告output/perception/current-navigation-audit.json。14项相关测试通过，未发送实车控制。几何连通并不证明车辆可按任意速度通过；目前尚无道路可行驶区域/实线规则/动态碰撞检验、也无弯道自动降速，需实车验收。

### 样条与标线轮廓冲突排除
按用户指出的line_outline冲突，所有新生成普通/跨车道样条在优化中检查局部line_outline的线段相交及共线重叠，高差>=0.8m不视为同层冲突；冲突候选不进入规划/控制后继。继续搜索其他控制柄组合，全部冲突则拒绝补接。line_outline是标线网格外轮廓，不是实线像素或完整可行驶区域，该保守约束可能拒绝实际允许的路径；旧地图原生轨迹未作为此修正目标，不能声称完整碰撞避免。12项相关测试通过。当前实机146节点，约束后仅4条样条、3处断口，无法全程接入，报告current-navigation-audit.json；不把此前跨轮廓的连通性当成有效导航。

### 导航与轮廓检查性能优化
全程高亮按plan对象缓存选中轨迹和QPainterPath，停止每100ms在界面线程重复全程选线和绘图路径构建；轮廓相交检测将所有轮廓独立线段批量化，先按候选曲线包围盒筛除不可能相交段，再保留相同高度/共线/交叉精确检查，未删除约束。当前146节点只读规划约4.72秒，结果仍4条样条、3处断口，与优化前一致。缓存复用及轮廓测试通过，实际交互流畅度需用户复测，MPC参数未改变。

## 地图语义与几何候选区分
新增data/map-semantics.json显式语义观察层，不篡改原始几何和quality。用户确认06dd08e12c630030:marking-outline:0为有碰撞的匝道分界，角色physical_boundary、collision=true、crossable=false，橙色显示；06dd08e1a2e30093:right_template:2:line:45000为可跨车道线，角色lane_marking、collision=false、crossable=true，浅白显示。来源user_game_observation，不误称自动解析出的碰撞属性。选择要素在properties.semantics显示语义。
同材质可对应不同语义，不能将所有line_outline都认定实线/路沿，也不能将所有line自动认为允许换道。未确认记录保持紫色未知候选；当前轮廓补接仍对未知line_outline采取保守避让，已确认物理边界参与约束、可跨标线不作为硬碰撞障碍。全量物理碰撞提取/实线纹理解码尚未完成，路沿/边界/标线不得仅按相对导航线位置自动确定。33项桌面与4项轮廓测试通过。重开查看器生效，无需重建数据库；源码几何证据及原始记录均保留。

### 道路line语义规则与提前接入
按用户要求，所有道路模板line统一通过语义规则显示crossable_marking，collision=false/crossable=true，evidence=user_road_template_line_rule，不误称已从碰撞模型解析。精确physical_boundary观察优先；未知line_outline仍为候选，不再全部作为硬碰撞障碍，硬约束只取已确认physical_boundary。这不等于未知几何已验证安全。
补接尝试上游20～120m提前接出、下游20～40m延后接回，优化端点控制柄并检查物理轮廓；计划内原轨迹截取与虚拟段保持一致，Matcher使用计划几何而非继续读取未截取数据库曲线。多车道连接前向上限180m、高差限min(4m,0.05*前向距离)，不直接跨层。15项相关回归通过。实机路线先146节点剩1处匝道断口，随后路线变为21节点仍有该断口；未宣称全连通，报告current-navigation-audit.json。

### 地图语义层收敛
语义优先于几何类型：line为用户规则指定的可跨lane_marking；paint_edge_candidate为paint_boundary_candidate而非物理路沿；road_surface_edge为road_surface_boundary，碰撞未知；line_outline为unknown_mesh_outline，不依据网格外轮廓自动声明实线或碰撞。精确实机观察覆盖默认规则，已确认匝道分界physical_boundary不可跨。两示例缓存有PMD/PMG，未发现对应PMC，不能凭同材质或显示网格认定碰撞形状。查看车道属性增加同源boundaryCandidates与证据，尚未完成左右配对及车辆包络验证，leftBoundary/rightBoundary仍未伪填。全量语义统计output/map-semantic-report.json，33项桌面测试通过。规划硬约束使用确认physical_boundary，未知不会自动变成障碍或安全承诺；当前地图语义仍不等于完成碰撞地图。

### 定位与车道匹配核验
当前静止只读样本Ego(-30857.6668,9.55665,-3514.2423)，最近同向车道06dd08e1a2e30093:forward:2投影距离0.0227m、高差约-0.001m、航向差3.81度；相邻forward:1/0距离4.52m/9.02m。证明当前遥测/地图投影一致，不证明实际游戏车道绝对精度，也不将导航选错车道等同定位漂移。报告output/telemetry/localization-check.json，工具python -m tools.telemetry.check_localization。
Ego图标新增原始位置十字（箭头尖端不是坐标），细节图按同会话车辆局部轮位绘制青色轮位标记，采用平面航向转换仅用于可视核对；不改原始坐标、不吸附到车道、不把显示偏移应用控制。33项桌面测试通过；坡度/侧倾、车辆参考点和运动延迟仍需进一步标定。

### 从自车车道提前换道接入
新增ets2pilot/control/lane_change.py：自车当前车道不能到终点时，检查同source_uid且已连通导航末端的同向相邻车道，在自车前方5m接出、目标车道前方40/60/80/100m接回，夹持样条优化并检查已确认物理边界。计划内截取原轨迹与目标轨迹，共享严格端点，Matcher使用同一plan几何，避免显示与控车不一致。空间不足或目标车道仍不通终点时不横向跳接、不伪造可达性。此版同源车道范围内工作，未具备跨路段多次换道及动态交通间隙检查。16项相关回归通过，新增提前换道成功、无空间拒绝两项。当前游戏只读检查无导航目的地（nodes=0），未完成当前路线实车验收；没有发送控车动作。

### MPC求解可靠性修正
保留当前车辆模型/幅度/变化率不变，OSQP改为固定完整上三角稀疏结构并复用workspace，每周期只更新P/q/约束；热启动的移位序列先投影到当前previous和dt对应的幅度/变化率约束，避免初值明显违约。最大迭代4000增至6000，仍保留20ms求解预算、残差及显式约束检查，未放行不合格解，也不在失败时持续旧动作。求解器异常清理workspace并由原控制生命周期释放。失败日志新增controller_failure事件，保存状态、曲率序列、输入周期、求解器原始/对偶残差便于精确复现；以前日志仅成功帧，未能确定用户所述失败的实际触发原因。
6项MPC/面板测试通过（含多速度/正反曲率闭环及workspace复用）。359条现有记录按局部常曲率近似回放零失败，中位3.0ms、P95约6.55ms，output/lateral/mpc-replay-check.json；历史没有未来曲率与实际执行器全状态，因此不是原失败精确复现，仍需实机复测。

### MPC solved误报失败修复
捕获真实controller_failure：OSQP状态solved，primal_residual=1.8717e-7，dual_residual=1.09214e-4。旧额外固定1e-4对偶阈值比OSQP相对容差严格，导致可接受解被误拒绝。改为eps_abs+eps_rel*max(||Px||inf,||q||inf,||A^T y||inf)，状态solved使用1.1数值裕量、solved inaccurate使用10倍（仍独立检查primal<=1e-4与全部输入约束）。日志增加dual_tolerance/dual_scale，不改变车辆模型、QP目标、转向幅度与变化率。该输入对应容差约1.10916e-4，实际记录残差在容差内。
真实故障输入保存tests/control/mpc-failure-case.json作为回归样本，冷启动复放成功；新增测试验证先前失败残差小于按尺度计算的容差。7项MPC/面板测试通过，仍不把超时/不可行/非有限结果直接当有效解，实车弯道换道需复测。
# GitHub 源码管理

提交 apps、ets2pilot、map/pipeline、tools、tests、docs、README、启动脚本、data/map-semantics.json 和第三方依赖版本记录。scs_sdk_1_14 的头文件和示例可以随源码保留，同时提交 sdk_license.txt。

.gitignore 排除游戏解包资源、地图数据库及生成报告、output、log、.runtime、本机编辑器配置、原生编译产物、游戏归档、录屏和环境密钥文件。测试用 JSON 和地图语义规则随源码管理。地图查看器运行前需要在本地生成 map/map.sqlite。

third_party 中的外部源码检出单独下载，版本记录位于 third_party/ets2la-plugin.lock.json。感知插件构建要求本地检出的 Git 提交与 tools/perception/build.py 一致。新电脑恢复感知依赖可在项目根目录执行以下命令。

```powershell
git clone --recursive https://github.com/ETS2LA/plugin.git third_party/ets2la-plugin-162
git -C third_party/ets2la-plugin-162 checkout 8a78f1509445278ce4448ae150c75121becd1383
git -C third_party/ets2la-plugin-162 submodule update --init --recursive
powershell -ExecutionPolicy Bypass -File apps/desktop_map/setup.ps1
```

原生插件构建另需按工具脚本准备 Zig 工具链。旧 ets2la-plugin 是历史版本检出。render_bridge 实验构建还依赖本地 third_party/minhook 源码及其许可证，相关实验默认停用。

scs_packer.exe 使用本地下载的官方工具。原创代码采用根目录 LICENSE 中的 MIT 许可证，第三方组件保留各自许可。

