# SimTrail Robotics｜查出机器人哪里有问题，修完再测一次

**同一件零件修后通过，下一次复查却量到 32.23 和 32.26 mm，超过 32.10 mm 的上限。你交给验收人的报告，会显示哪一次？**

SimTrail 按整机编号重新打开各工位的档案和原件，把最新异常、修前修后记录、已验件与实装件的对应关系，以及每个待办的负责人放在同一页。公开的双工位合成案例可以直接在浏览器查看。

[**打开整机交审单 →**](https://karekin.github.io/simtrail-robotics/dossier/) · [复现七种结果](../examples/assembly-review/README.md) · [接入自己的工位](assembly-dossier.md) · [English](../README.md)

## 机器鸭第一次上电

**装好机器鸭，右膝看起来是直的，编码器也真的读到零了吗？** 首启体检把关节、IMU 安装朝向和足底开关逐项核对，告诉你哪个部件异常、证据是什么、下一步查哪里，修完后再用同一套标准复测。

[**打开机器鸭首启体检单 →**](https://karekin.github.io/simtrail-robotics/checkup/) · [English](../README.md) · [工位试点说明](first-boot-pilot.md) · [空白采集模板](../simtrail/web/checkup/template.json)

先看合成样机 **DUCK-DEMO-002**。在独立机械零位，右膝测得 **+8.01°**。另外两个 IMU 摆位、两个足底开关状态也与治具参考不符。切到复测页，可以看到这五项恢复，原来通过的 16 项依然通过。另一台示例缺少三个测量项，体检单明确要求补采。

| 谁在使用 | 现在可以做什么 |
| --- | --- |
| 装机用户 | 看懂右膝、惯性传感器或左右脚的实际读数，按指引核对安装与配置，然后复测。 |
| 售后工程师 | 按序列号查看原始证据、固件、硬件修订、治具、配方和维修备注；校验测量条件后再比较修前修后。 |
| 厂商质量工程师 | 在现有检验工位旁边试跑，用独立人工结论核对漏过的坏件、误拦的良件、待复核比例和实际节拍，保留人工放行。 |

本版依据 Open Duck 作者公开的上电检查清单编写工程试点配方。展示记录是合成数据；串口只读路径经过软件和伪终端验证，真实设备兼容性、容差、节拍和质量表现需要现场验证。[上游清单](https://github.com/apirrone/Open_Duck_Mini_Runtime/blob/1d6ccf61859c3ff3f06a2d26e1456ad1404cdbce/checklist.md) · [规则、单位与限制](inspection-recipe.md)

```sh
git clone https://github.com/karekin/simtrail-robotics.git
cd simtrail-robotics
uv run --locked --python 3.11 simtrail serve
```

打开 **http://127.0.0.1:8765/checkup/** 即可在本机评估采集文件。官网可查看公开演示；有兼容工位时，再使用只读位置采集及已配置的传感器接口。[采集程序](inspection-capture.md) · [保存体检与复测历史](first-boot-pilot.md)

## 给自己的机器人建一个验收工位

用一个合成样例体验修后复测。第一次检查，表盘最大偏差 **2.4°**，超过样例允许的 **2°**，旁边的开关正常。调整后再测一次，可以同时看到偏差是否恢复、开关是否仍然正常。换成自己的设备时，由你指定硬件版本、治具、验收范围和每一项的判据。

```sh
uv run --locked --python 3.11 simtrail serve --plan examples/private-station/plan.json --evidence-root examples/private-station/evidence --ledger .local-station/demo.sqlite3
```

打开 **http://127.0.0.1:8765/station/**，载入 `examples/private-station/before.json` 保存初检，再载入 `after.json` 保存复测。按设备编号可回看记录。缺少原始文件、样本不足、标准待定的项目会显示「无法判定」。图纸检查和实物验收各用自己的计划，所有私有文件都保存在本机。[工位操作](local-station.md) · [验收计划格式](quality-plan.md) · [复核打印件 STL](quality-mesh.md) · [从原始事件重算响应时间](quality-timing.md)

### 工具参数合法，就一定听懂指令了吗？

在公开的模型答卷中，阶乘参数从整数 5 改成整数 6，结构检查依然通过；改成字符串“5”就能检出类型错误。SimTrail 按冻结题集核对原始请求和答卷，指出哪题用了未登记工具、哪项参数有误、哪些题还缺原件。软件发布成绩和实体机器的验收各自保留身份依据。[重放三份公开模型答卷](../examples/bfcl-tool-contract/README.md) · [看六题检查单](https://karekin.github.io/simtrail-robotics/tool-contract/) · [版本工位操作](tool-contract.md)

### 运行了两小时，中间一直有人在看吗？

起止时间相同，两份日志也可能支持不同结论。在一份公开热台实验记录中，删除峰值附近七个采样后，最高读数由 53.96°C 降到 53.74°C，复核器找到了 24 秒的空档。另一个例子展示累计计数从 13 到 13 时，新增事件是零；中途缺采时，这个结论要留待补证。[重放公开测量](../examples/tclab-endurance/README.md) · [看连续窗口与事件](https://karekin.github.io/simtrail-robotics/endurance/) · [耐久工位操作](endurance.md)

### 舵机型号拿对了吗？两只接到同一总线会不会重号？

工位分别读取每只 XL330 的型号、固件和地址。型号 1190 和 1200 可以区分两款相似的来料。即使每只都符合自己的选型要求，合到同一段线束时，主地址仍然可能冲突。公开样例还可查看无应答和回包损坏时保留的原始记录。[看双件对照](https://karekin.github.io/simtrail-robotics/servo/) · [现场只读采集说明](servo-receiving.md)

### 同样重，受力位置也一样吗？

两组虚构装配的净重都是 **720 g**，偏载却让水平合力移位，足底名义边界余量从 **17 mm** 降到 **7 mm**。报告保留各秤去皮、加载、卸载复零的读数，以及每次摆位的误差范围。另有一份公开测力板记录，可逐帧重算 6,000 个压力中心坐标。现场可以断网填秤单、中途保存，或直接导入仪器 CSV。复核时能重新打开原件，查出哪条读数缺证。[看称重对照](https://karekin.github.io/simtrail-robotics/static-weighing/) · [工作单与操作方法](static-weighing.md)

**拿到秤以后怎么用？** 双击 `weighing prepare` 生成的 `entry.html`，按每次摆位分别填写空载、加载和卸载复零三组数据。有一格没量到就留空，点“下载 entry.json”保存，稍后在同一张工位页恢复。已有仪器 CSV 时，保存原文件，再用列映射指明秤号、读数、单位和采样时钟。两种方式都可以回到原始文件重新计算。可以先用公开样例练一次，再接实物。[下载离线合成称重包](https://github.com/karekin/simtrail-robotics/releases/download/v0.18.0/simtrail-weighing-station-v0.18.0.zip) · [从零复现](../examples/static-weighing/README.md)

### 上电前，先检查送来的打印件

左右镜像件可以一样宽。收件员可用三视图认方向，再用卡尺重新摆位测两遍。公开夹块样例的允许范围为 **31.90–32.10 mm**，修前两次量到 **32.21、32.24 mm**，修后量到 **32.01、32.02 mm**，可按单件编号回看两份记录。未批准公差时，工位保留所有读数并提示待判。[看三视图](https://karekin.github.io/simtrail-robotics/dimensions/) · [看指定高度的截面间距](https://karekin.github.io/simtrail-robotics/mesh-section/) · [看超差报告](https://karekin.github.io/simtrail-robotics/dimensions/receiving-report.html) · [收件操作](dimensional-receiving.md)

### 为什么删掉一个零面积三角面，网格反而开了？

一个零面积面可能正好接在一条长边与两条短边之间。直接删除会留下开边。SimTrail 能沿原有顶点拆分相邻面，生成独立候选，并逐面核对几何和原件。可以在图上看到哪些三角面变动、哪些保持原样。[查看接缝变化](https://karekin.github.io/simtrail-robotics/mesh-repair/) · [本地复现](quality-mesh.md)

### 换个人看同一段录像，结论会变吗？

两位检验员分轮独立标出刺激和首动出现的第一帧。工位对比同一人两次相差多少、换人相差多少，并列出同一段录像既被判为达标又被判为超时的情况。如果两人都选了相同的帧，报告仍会计算帧间隔带来的误差，提醒哪些临界样本需要更快的相机或独立传感器。[亲自选帧](https://karekin.github.io/simtrail-robotics/readers/) · [看四份模拟答卷如何比较](https://karekin.github.io/simtrail-robotics/readers/example-report.html) · [盲读工位操作说明](reader-study.md)

### 整批能达标吗？

20 段录像、两个人各看两轮，共有 80 份判读，仍然只有 20 次试验。公开的虚构光闸示例中，P90 达标，P95 的时间区间跨过门槛。删掉一次采集，工位就标出 19/20，保留待补试次。[看批次报告](https://karekin.github.io/simtrail-robotics/readers/batch.html) · [登记试次及修后复测](reader-batch.md)

## 机器鸭盲诊室

**机器鸭走不稳，到底是平衡传感器慢了、电机指令堵了，还是脚下太滑？你最多能让它做三个动作，然后决定要不要下结论。**

[**打开一个匿名案例 →**](https://karekin.github.io/simtrail-robotics/detective/) · [English](../README.md) · [实验协议与复现方法](fault-investigation.md) · [看一米冲刺](https://karekin.github.io/simtrail-robotics/duck/)

我们在 MuJoCo 里给使用公开步态的机器鸭注入故障。排障程序先选动作，再看这次动作的传感器和命令摘要，然后决定要继续试、作出判断，还是回答「证据不足」。看完证据可以揭晓实验设置。整个流程可从公开输入重新生成。

**第一轮的结果有点反直觉。** 在 32 个正常或单故障留出案例中，主动挑动作答对 22 个、答错 1 个、拒判 9 个。开发集选出的最佳固定顺序答对 23 个、答错 0 个。主动策略每题平均用 2.31 个探针，固定顺序用 2.41 个。最难的是低摩擦：主动策略判对全部 8 个 IMU 延迟，却只判对 8 个低摩擦中的 1 个。第二轮我们让鸭子主动左右换重心，用两脚接地时的编码器估算足间距变化。在另一批 32 道题上，低摩擦识别从固定基线的 4/8 提升到 8/8，总体仍同为 25/32。[看专项三臂对照](slip-study.md)。[看逐题证据](fault-investigation.md) · [下载全部探针观测](../simtrail/web/detective/observations.json)

**能猜中，也要检验能否修好。** 我们保留故障，另开两种行走任务，把按诊断选择补偿、完全不补偿、以及对所有案例都补偿的结果放在一起。同一套诊断软件也在 Go2 上用第二种机体的校准数据重新测试。[验修数据](../simtrail/web/detective/repairs.json) · [Go2 迁移试验](go2-diagnosis-transfer.md)

[![同一换重心动作下，关节编码器重建出的双足间距；曲线间断表示此时没有测到双脚同时落地。](images/duck-footing.png)](slip-study.md)

## 这次排障用到的控制器

上一版的一米冲刺可以直接观察惯性观测补偿怎样影响机器鸭的真实仿真步态。[进入同场竞速](https://karekin.github.io/simtrail-robotics/duck/) · [本地复现](#自己跑一次)

[![两只仿真机器鸭在同一把米尺上起跑。增强版在6.32秒时过一米线，原版在第5秒摔倒。](images/duck-speed.gif)](https://karekin.github.io/simtrail-robotics/duck/)

给 Open Duck Mini V2 下达 **0.15 米/秒**的前进指令。第 5 秒，原版走了 **0.506 米**，触发跌倒判据；增强版在相同时刻已经走了 **0.784 米**。它在 **6.32 秒**冲过一米线，8 秒结束时前进了 **1.279 米**。

| 同一时钟上的实测成绩 | 原版 | 增强版 |
| --- | ---: | ---: |
| 从起步指令到前进 10 厘米 | 0.88 秒 | **0.82 秒** |
| 第 5 秒的前进距离 | 0.506 米 | **0.784 米** |
| 冲过一米线 | 中途跌倒 | **6.32 秒** |

## 怎样让它跑快

步态网络、地面、电机限速和传感器延迟都相同。我们从公开模型生成了 1,200 个仿真样本，训练一个小型估计器：用关节位置和速度、前两次动作、足底接触和步态相位，估计机身当前的惯性读数。增强版将估计值与延迟读数融合。静止起步时，它还会短暂提高发给步态网络的内部速度指令；行走中换挡时直接给新目标。提高的是运动表现，原有的 160 毫秒传感器延迟仍在。[控制器源码](../simtrail/duck_fast.py) · [训练、指标和边界](duck-speed.md)

**换个速度还管用吗？** 冻结控制器后，我们用 12 组未参与调参的速度与延迟复测。走满 8 秒从 **4/12 提升到 10/12**，前进 10 厘米在 11 组中更快，1 组持平。目标提高到 0.21 米/秒且延迟为 160 或 180 毫秒时，两版都还会摔。两组未参与调参的途中加速测试中，增强版均跑完全程，检测到的加速响应一组快了 80 毫秒，另一组慢了 20 毫秒。以上均为同一机体和平地上的仿真实测。

## 自己跑一次

[在线盲诊室](https://karekin.github.io/simtrail-robotics/detective/)可以直接玩。有 Git 和 [uv](https://docs.astral.sh/uv/getting-started/installation/) 的电脑可以复核同一套诊断：

```sh
git clone https://github.com/karekin/simtrail-robotics.git
cd simtrail-robotics
uv run --locked --python 3.11 python -m simtrail.fault_bench --from-observations simtrail/web/detective/observations.json --verify simtrail/web/detective/benchmark.json
```

上面只重算诊断。要从公开机体、权重和物理引擎重造全部观测，在 `uv run` 加上 `--extra duck`，并去掉 `--from-observations` 及其路径。要复跑冲刺实验，执行 `uv run --locked --python 3.11 --extra duck python -m simtrail.duck_race --verify`。[完整命令、盲测和修复验证协议](fault-investigation.md#reproduce)

[原版传感器延迟实验](https://karekin.github.io/simtrail-robotics/duck/delay.html) · [导航回归工具](https://karekin.github.io/simtrail-robotics/regression/) · [参与贡献](CONTRIBUTING.md) · [报告问题](https://github.com/karekin/simtrail-robotics/issues)

SimTrail 的代码和原创遥测动图采用 **Apache-2.0**。Open Duck Mini 与公开步态来自 Antoine Pirrone 和上游贡献者；物理模型及策略文件仍按固定上游版本下载。[许可证](../LICENSE) · [声明](../NOTICE) · [模型来源](duck-delay.md#public-inputs)
