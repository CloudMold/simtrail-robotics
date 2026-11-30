# SimTrail Robotics｜把一句话变成能复验的机器人实验

给小车和机器狗同一条指令「先去蓝站，再到黄站，最后回家」，让它们各自运行。把实验发给别人时，对方既能看轨迹、检查哪里碰墙，也能用相同地图种子、机器人和算法重新运行。[打开线上实验室](https://cloudmold.github.io/simtrail-robotics/) · [查看四足机器狗的学习策略回放](https://cloudmold.github.io/simtrail-robotics/?robot=go2&planner=qlearn)

## 一份实验，三种用法

老师可以用一组成功和失败的录像讲清楚避障；创客可以换底盘宽度，观察原路线还能不能走；开发者可以保留目标与地图，替换自己的策略，比较碰撞、距离和耗时。三者分享同一份可读的 JSON 记录。首版聚焦有障碍的室内导航，机型包含两种宽度的轮式机器人和可选的宇树 Go2。

## AI 真正做了什么

1. **理解有限范围内的中英文指令。** 本地分类器从 52 条原创地标名称样本拟合，结合顺序语法，把短句映射为蓝站、黄站、起点。每一步保留最接近的示例和相似度。超出能力的目标、否定或条件句会被拒绝。
2. **从奖励学习导航。** 对于选中的地图和机体，64 个探索者在离散网格中试走，分别为目标学习 Q 表。系统记录训练前后在固定探测起点上的成绩，再把学到的路径交给 MuJoCo 里的机器人执行。A* 搜索和直接朝目标行驶可作为对照。这里检验的是在这一张地图上学到的行为，不代表学会了所有陌生房间。
3. **用实际神经网络控制四条腿。** Go2 的公开预训练策略每秒运行 50 次，把传感器与机体状态转成 12 个关节目标。回放保留实际测得的关节角度。导航学习和四足步态推理可以分别检查。[模型、许可和控制接口](GO2.md)

## 本地运行

```sh
git clone https://github.com/CloudMold/simtrail-robotics.git
cd simtrail-robotics
uv sync --locked --python 3.11
uv run simtrail serve
```

打开 **http://127.0.0.1:8765/** 可用 CPU 运行新任务。线上体验提供预先生成的真实实验回放。想在本机也运行 Go2，先执行 `uv run --extra go2 python -m simtrail.go2 fetch`，再用 `uv run --extra go2 simtrail serve` 启动服务。

```sh
uv run simtrail run "先去蓝站，再到黄站，最后回家" --seed 7 --robot rover --planner qlearn --out run.json
uv run simtrail verify run.json
```

运行记录包含地图、任务、实测轨迹和终止原因。相同配置复跑时，验证器会检查结果和数值容差；SHA-256 可检测文件改动，不能证明作者身份。欢迎贡献新任务、失败用例或有公开许可的机型与策略。[实验指标](benchmark.md) · [贡献说明](CONTRIBUTING.md) · [开源许可](../LICENSE)
