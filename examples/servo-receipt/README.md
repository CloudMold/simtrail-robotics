# 两份合格回单，为什么同一条总线仍会冲突？

[查看离线中英文对照页](example.html) · [生成器源码](generate.py)

在仓库根目录运行下面一条命令。打开新目录的 `example.html` 即可逐标签对照订单、回包和装配清单。

```sh
uv run python examples/servo-receipt/generate.py /tmp/simtrail-servo-example
```

| 虚构标签 | 订单型号 | 软件模拟情形 | 单件结论 |
| --- | --- | --- | --- |
| A1 | XL330-M077-T (1190) | PING 和控制表读取均返回 1190 | PASS |
| B2 | XL330-M288-T (1200) | 两次读数均返回 1200 | PASS |
| C3 | XL330-M288-T (1200) | 两次读数均返回 1190 | FAIL，型号不符 |
| D4 | XL330-M077-T (1190) | PING 等到超时仍是零字节 | INCONCLUSIVE |
| E5 | XL330-M288-T (1200) | PING 有效，后续控制表回包 CRC 损坏 | INCONCLUSIVE |

A1、B2 是两个独立标签、两次独立采集，各自报告主地址 17。把两件都编入同一条拟装总线 `display-loop` 后，正式清单校验给出 `duplicate_primary_id`。接线前可以找出这项冲突。整机的供电、信号稳定性与带载运动仍需实物测试。

The two model numbers come from the [M077 control table](https://emanual.robotis.com/docs/en/dxl/x/xl330-m077/) and the [M288 control table](https://emanual.robotis.com/docs/en/dxl/x/xl330-m288/). Each synthetic receipt retains its original read requests, simulated replies, timing window, tag image, registration, file digests and report. The generator runs the production single-piece replay and planned-bus roster evaluator. All acquisitions are marked `synthetic`, and every physical verdict remains inconclusive. No serial adapter or hardware dependency is required.

To independently replay the assembly check from the repository root after generating the directory:

```sh
demo=/tmp/simtrail-servo-example
roster_sha=$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$demo/roster.json")
uv run simtrail servo roster roster.json observations.json --evidence-root "$demo" --expect-roster-sha256 "$roster_sha"
```

The wiring plan and observations select the frozen indexes for A1 and B2. Each index identifies the exact registration and original trace used for that receipt.
