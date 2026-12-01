# SimTrail Robotics｜让机器鸭的平衡感慢八帧

**同一只机器鸭，同一个 AI 大脑。如果它晚八帧才感觉到自己正在倾斜，还能站多久？**

[**我来猜哪只先摔 →**](https://cloudmold.github.io/simtrail-robotics/duck/) · [English](../README.md) · [在本机复现实验](#在本机复现实验) · [下载完整数据](https://cloudmold.github.io/simtrail-robotics/duck/trial.json)

[![同一速度指令下，两只仿真机器鸭并排行走。左边读取当前传感器数据，右边看到的是 160 毫秒前的数据。](images/duck-challenge.gif)](https://cloudmold.github.io/simtrail-robotics/duck/)

两只 Open Duck Mini V2 从同一个姿势起步，使用同一份公开训练好的步态。左边的鸭子读取当前的陀螺仪和加速度计，右边读取 **160 毫秒前**的数据。控制器每秒做 50 次决策，刚好相差八帧。

给两只鸭子 **0.12 米/秒**的前进指令。左边走了 8 个仿真秒，前进 **81 厘米**。右边走出 **46 厘米**，在 **6.02 秒**时触发跌倒判据。把指令调到 **0.08 米/秒**再试：同样晚八帧，这次它撑过了整整 8 秒。你可以先猜，再拖动时间轴看看鸭子是什么时候开始摇晃的。

## 为什么测这个

一位 Open Duck 开发者遇到过这样的事：公开步态加载成功，一给前进指令，鸭子就在仿真里摔了。他怀疑过输入给策略的观测值和动作历史，但原帖没有确认根因。这个公开问题给了我们一个可检验的问题：只改平衡传感器的反馈时间，这份策略会怎样？[开发者原帖](https://github.com/apirrone/Open_Duck_Mini/issues/43) · [作者的仿真到真机笔记](https://github.com/apirrone/Open_Duck_Mini/blob/v2/docs/sim2real.md)

我们借用了飞控工程中的**故障注入**：主动给一个信号制造已知偏差，再测整个系统的反应。公开神经网络一直在驱动 14 个关节，足底接触和关节观测保持实时，MuJoCo 负责计算运动。画面来自这次仿真记录的头部、躯干、双腿姿态。[PX4 的测试方法](https://docs.px4.io/main/en/debug/failure_injection) · [完整实验协议和来源](duck-delay.md)

## 挑战怎么玩

1. 选一个速度和两档延迟，猜哪只鸭子会先失稳。
2. 揭晓后跳到跌倒时刻，比较同一时刻两只鸭子的倾角、位移和姿态。
3. 查看全部 **3 档速度 × 6 档延迟**，下载原始记录，或者自己从公开模型重新生成。

每组最多观察 8 个仿真秒。“撑过 8 秒”只表示在观察期内没有触发跌倒判据。譬如最慢指令配零延迟时，鸭子虽然站稳，却只前进 **3.6 厘米**。这些数字描述指定仿真条件下的表现。

## 在本机复现实验

[在线挑战](https://cloudmold.github.io/simtrail-robotics/duck/)可以直接玩。要在 CPU 上亲自运行，装好 Git 和 [uv](https://docs.astral.sh/uv/getting-started/installation/) 后执行：

```sh
git clone https://github.com/CloudMold/simtrail-robotics.git
cd simtrail-robotics
uv run --locked --python 3.11 --extra duck python -m simtrail.duck_check --out my-duck-trials.json
```

第一次运行会从上游下载固定版本的输入并校验 SHA-256，随后加载原始 ONNX 策略、执行全部 18 组试验、与公开参考结果对照。再次运行可复用缓存。加上 `--strict` 会进一步核对全部记录帧、指标和数值库版本。你只需要公开资料和本机 CPU，无需账号、API 密钥、真机或他人的故障录包。[容差和版本说明](duck-delay.md)

## 给想继续动手的人

- **做下一道机器鸭挑战。** 选择一个变量，公布来源、对照条件、失败判据和实际结果。别人能独立重跑的反例同样值得提交。[实验代码](../simtrail/duck.py) · [贡献指南](CONTRIBUTING.md)
- **检查一次算法改动是否引入退步。** 原来的导航实验与版本对照仍可独立使用，包含 Go2 失败定位、轨迹证据和团队自己的 Python 规划器接入。[回归报告](https://cloudmold.github.io/simtrail-robotics/regression/) · [接入指南](navigation-regression.md) · [导航实验室](https://cloudmold.github.io/simtrail-robotics/?studio=nav)
- **提问题或贡献改进。** 附上一条可运行的命令或可获取的公开输入即可。[Issues](https://github.com/CloudMold/simtrail-robotics/issues) · [版本与下载](https://github.com/CloudMold/simtrail-robotics/releases)

SimTrail 的代码及原创示意图以 **Apache-2.0** 开源。Open Duck Mini V2 与预训练步态来自 Antoine Pirrone 及上游贡献者。发布物包含 SimTrail 生成的仿真遥测和据此绘制的原创动图，模型文件和权重从各自固定的上游版本获取。[项目许可证](../LICENSE) · [声明](../NOTICE) · [机器鸭输入来源](duck-delay.md#public-inputs)
