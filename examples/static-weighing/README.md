# Equal weight, different supported resultants

[离线对照页 / Offline comparison](example.html) · [复现脚本 / Generator](generate.py)

从仓库根目录运行下面的命令。打开 `example.html` 对比各次摆位，或打开每个子目录的 `report.zh.html` 查看报告，`worksheet.zh.html` 是可以离线填空后打印的采集单。

```sh
uv run python examples/static-weighing/generate.py /tmp/simtrail-static-weighing
```

| 合成情形 | 第一次摆位的净载 | 合力投影 X、Y | 足底边界保守余量 | 软件结论 |
| --- | --- | --- | --- | --- |
| `centered` | 720 g | −2, 4 mm | 16.134–17.866 mm | PASS |
| `offset` | 720 g | 13, 4 mm | 6.134–7.866 mm | FAIL |
| `incomplete` | 720 g | −2, 4 mm | 第一次可判；第二次西北秤缺卸载复零，无法给出保守界 | INCONCLUSIVE |

这里的 10 mm 最小余量和秤误差均为虚构的演练参数。四台秤称量刚性台板，机器的接触边界另由接触测量 CSV 给出。每个情形都模拟两次独立卸载、重新摆位、取读数和拍照。可以从原始 CSV 找到每台秤的加载前空载、加载及卸载复零读数，并从 JSON 报告核对误差范围。

The generated subdirectories are self-contained evidence roots. They include separate setup images, instrument records, calibration evidence, raw contact exports, the pinned registration, replay index, and printable English reports and worksheets. The images, readings and qualifications are simulated. The physical verdict remains inconclusive. One static pose does not establish centre-of-mass height, gait or balance under motion.

复核一个已生成的运行：

```sh
run=/tmp/simtrail-static-weighing/offset
index_sha=$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$run/index.json")
uv run simtrail weighing replay index.json --evidence-root "$run" \
  --expect-index-sha256 "$index_sha" --format html --language en --out "$run/replayed.html"
```
