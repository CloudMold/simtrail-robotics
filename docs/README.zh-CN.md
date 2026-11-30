# SimTrail Robotics

[English](../README.md) · [在线实验室](https://cloudmold.github.io/simtrail-robotics/) · [快速开始](#快速开始) · [版本与下载](https://github.com/CloudMold/simtrail-robotics/releases)

**SimTrail 是一个开源机器人导航实验室，用来查清一条路线为什么走得通，或者为什么会失败。** 给小车和宇树 Go2 同一句中英文指令，选定规划器，让机器人在 MuJoCo 中执行。把导出的 JSON 发给同伴，他就能看见规划器要求走的路线、机体实际走出的轨迹，以及任务停止的原因，还能在自己的电脑上复跑。

## 这次改动会不会让原本走得通的路线失败？

0.2 版可以把团队自己两个版本的 Python 路径规划器放进相同的任务、地图和机体里，逐项比较结果。报告能定位到失败时刻、未到达的站点、实测轨迹和碰撞计数。只要有一项退步，命令就返回非零状态，CI 可以直接拦截。有些旧问题可能仍未解决，报告会单列。[看 Go2 修复前后对照](https://cloudmold.github.io/simtrail-robotics/regression/) · [看仓储小车的退步如何被拦住](https://cloudmold.github.io/simtrail-robotics/regression/blocked/) · [用自己的规划器试一次](navigation-regression.md#try-it-with-your-own-planner)

Go2 的已知失败发生在 36.68 个仿真秒。机体中心越过规划器预留的边界约 1.95 毫米，MuJoCo 的障碍接触计数仍为零。新的可选控制器用低速转向重新进入可规划区域，在 46.16 秒走完三站，过程中沿用原有 Q 表。在另外 12 张未参与调参的地图上，对三种机体共做 36 组配对测试，修复了 5 个失败，原来通过的 31 个用例保留了相同的采样轨迹。[测试协议与完整数据](navigation-regression.md#release-evidence)

另一个示例接入了 PythonRobotics 公开的 A* 实现。上游代码、地图和目标都相同，只改调用方传入的车体半径。按实际配置规划时两种小车都到达蓝站，把半径设成零后两种车都撞上货架。报告逐例显示为什么应拦截这次改动。[查看两种小车的退步报告](https://cloudmold.github.io/simtrail-robotics/regression/pythonrobotics/)

## 先看一个实验

给 Go2 的任务是「先去蓝站，再到黄站，最后回家」。在种子为 7 的同一间房里，A* 搜索让它在 **43.24 个仿真秒**内到达三站。换成 Q-learning 学到的策略，它在 **36.68 秒**时停在返程途中，只到达 **2/3 站**。两次都没有碰到障碍。

![种子 7 下 Go2 的两条实测轨迹。A* 走完蓝站、黄站和起点，Q-learning 到达前两站后停在返程途中。](images/go2-seed7.png)

为什么没撞墙也会停？学习结束后，三个目标各自的 **32 次网格探测全部成功**。但在 MuJoCo 里，四足机体返程时走出了规划网格预留的安全范围。下一次规划时，策略无法从这个实际位置给出一条满足安全间距的路线。打开回放、拖动时间轴，就能对照计划与执行在哪一步出现偏差。[看 A* 完成任务](https://cloudmold.github.io/simtrail-robotics/?robot=go2&planner=astar) · [看 Q-learning 停在哪里](https://cloudmold.github.io/simtrail-robotics/?robot=go2&planner=qlearn) · [实验协议和全部九组结果](benchmark.md)

## 谁可以用它解决什么问题

| 使用者 | 可以直接做的实验 |
| --- | --- |
| 老师和学习者 | 先看小车直行撞上第一道障碍，再换一种规划器。学生可以用路线和碰撞次数解释两次结果。 |
| 创客和机器人开发者 | 固定房间和目标，在窄底盘、宽底盘和 Go2 之间切换，观察机身宽度、转向方式怎样影响实际路线。 |
| AI 研究者和算法工程师 | 导出一个失败样例，只改规划器或控制器，用相同的地图种子复跑。同伴能复现原始失败，衡量改动是否有效。 |

## 技术难点与项目创新

项目把**指令理解、路径规划和物理执行**放进同一份可复验的实验记录。遇到失败，可以沿着这三层定位原因。

1. **把日常指令落到明确的目标上。** 离线分类器使用 52 条原创中英文地标名称样本，通过 TF–IDF 文本相似度识别目的地，再按受限语法保留访问顺序。每步都给出匹配到的样本和得分。当前支持蓝站、黄站和起点。遇到有歧义的目标、否定或不支持的条件句，会返回拒绝原因。[语言编译器](../simtrail/language.py)
2. **让网格里学会的路线接受连续物理检验。** 表格型 Q-learning 为每个目的地单独从奖励中学习，直行和 A* 提供两组基线。进入 MuJoCo 后，控制器根据机体实际位置转向，重新规划时还要为机身宽度留出空间。记录把训练网格的探测成绩和物理执行的到站数、碰撞数分别列出。换地图种子，可以检验同类房间的其他布局。[导航学习实现](../simtrail/learning.py) · [仿真执行循环](../simtrail/runner.py)
3. **让轮子和四条腿接受相同的导航命令。** 规划器统一输出前进速度和转向角速度。小车把它们换算为轮速。Go2 使用冻结的预训练神经网络，每秒 50 次把 45 个观测值映射成 12 个关节目标。适配器按关节名称对齐模型与策略的顺序，回放保存全部 12 个实测关节角，可以检查机器狗转弯时每条腿做了什么。[轮式控制器](../simtrail/rover.py) · [Go2 适配与策略来源](GO2.md)
4. **让别人能复验一次失败。** 导出的记录包含原指令、站点顺序、地图种子、障碍物、计划路点、实测姿态、终止原因和软件版本。Go2 还记录机体和权重文件的摘要。验证器先检查 JSON 内容的 SHA-256，再重跑任务，比较结果和轨迹。浮点数有明确的容差。即使任务只完成两站，只要重跑重现了同一个失败，验证也可以通过。[记录格式与验证器](../simtrail/records.py)

## 快速开始

**直接在浏览器里体验。** 线上提供三种机体配置与三种规划器的九组实验回放，测量数据均来自仿真。选择机体和算法后，可以拖动时间轴，或导出完整记录。[打开实验室](https://cloudmold.github.io/simtrail-robotics/)

**在本机跑新任务。** 准备 Git 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。项目支持 Python 3.11–3.13，下面使用 Python 3.11 和锁定的依赖版本。两种轮式机器人用 CPU 即可运行，依赖安装后可离线使用，无需 API 密钥。

```sh
git clone https://github.com/CloudMold/simtrail-robotics.git
cd simtrail-robotics
uv sync --locked --python 3.11
uv run simtrail serve
```

打开[本地实验室](http://127.0.0.1:8765/)即可修改指令和种子。在仓库目录另开一个终端，可以用命令行运行并复验同一组目标。

```sh
uv run simtrail run "先去蓝站，再到黄站，最后回家" --seed 7 --robot rover --planner qlearn --out run.json
uv run simtrail verify run.json
```

对应的种子 7 参考实验中，小车用 **33.20 个仿真秒**走完三站，碰撞 **0 次**。[查看指标定义和其他对照实验](benchmark.md)

**可选的 Go2。** 首次使用需要 Torch 和固定版本的公开模型。下面第二条命令直接复跑已发布的返程失败案例，连同停止原因一起验证。要在界面里运行新的 Go2 任务，用 `uv run --extra go2 simtrail serve` 启动服务。[Go2 安装与资产校验](GO2.md)

```sh
uv run --extra go2 python -m simtrail.go2 fetch
uv run --extra go2 simtrail verify simtrail/web/example-go2-qlearn.json
```

## 参与贡献与反馈

可以从一条新的中英文指令、一个可复现的失败，或一组规划器对照开始。提交问题时，请附上指令、机型、规划器、种子和预期结果。如果愿意公开原始指令，也可以附上导出的 JSON。默认测试命令为 `uv run --extra dev python -m pytest`。[提交 Issue](https://github.com/CloudMold/simtrail-robotics/issues) · [贡献指南与提交要求](CONTRIBUTING.md)

## 许可证与致谢

项目代码和原创示例以 **Apache-2.0** 开源。可选的 Go2 机体来自 MuJoCo Menagerie，适用 **BSD-3-Clause**。预训练步态来自 Ziqi Fan 的 rl_sar，适用 **Apache-2.0**。下载 Go2 资产时会同时获取上游许可证。[项目许可证](../LICENSE) · [版权声明](../NOTICE) · [第三方模型来源与许可](GO2.md#provenance)
