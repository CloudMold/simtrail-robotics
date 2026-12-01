# SimTrail Robotics｜机器鸭一米冲刺

**同一只鸭，同一份步态权重，平衡传感器都慢 160 毫秒。谁能先冲过一米线？**

[**看两只鸭同场起跑 →**](https://cloudmold.github.io/simtrail-robotics/duck/) · [English](../README.md) · [自己跑一次](#自己跑一次) · [完整数据](https://cloudmold.github.io/simtrail-robotics/duck/fast.json)

[![两只仿真机器鸭在同一把米尺上起跑。增强版在6.32秒时过一米线，原版在第5秒摔倒。](images/duck-speed.gif)](https://cloudmold.github.io/simtrail-robotics/duck/)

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

[线上赛道](https://cloudmold.github.io/simtrail-robotics/duck/)可直接查看回放、拖动时钟，读取任一时刻的实际位置。要用 CPU 从头复跑，安装 Git 和 [uv](https://docs.astral.sh/uv/getting-started/installation/) 后执行：

```sh
git clone https://github.com/CloudMold/simtrail-robotics.git
cd simtrail-robotics
uv run --locked --python 3.11 --extra duck python -m simtrail.duck_race --verify --out my-race.json
```

程序从公开来源获取固定版本的文件并校验摘要，再运行两版控制器、比较发布记录。无需真机、账号或私人故障录包。要重新拟合估计器，可执行 `uv run --locked --python 3.11 --extra duck python -m simtrail.duck_fast fit --out my-observer.json`。

[原版传感器延迟实验](https://cloudmold.github.io/simtrail-robotics/duck/delay.html) · [导航回归工具](https://cloudmold.github.io/simtrail-robotics/regression/) · [参与贡献](CONTRIBUTING.md) · [报告问题](https://github.com/CloudMold/simtrail-robotics/issues)

SimTrail 的代码和原创遥测动图采用 **Apache-2.0**。Open Duck Mini 与公开步态来自 Antoine Pirrone 和上游贡献者；物理模型及策略文件仍按固定上游版本下载。[许可证](../LICENSE) · [声明](../NOTICE) · [模型来源](duck-delay.md#public-inputs)
