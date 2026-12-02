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

## 从仪表长表 CSV 导入

[下载 0.18.0 合成工位包](simtrail-weighing-station-v0.18.0.zip) · [压缩包 SHA-256](simtrail-weighing-station-v0.18.0.zip.sha256) · [列映射](vendor-map.json) · [生成脚本](generate_vendor.py)

解压后直接打开 `report.zh.html` 查看中文报告，或打开 `blank-worksheet.zh.html` 打印空白工作单。包内 `README.md` 给出完整的导入、复算和新采集命令。仪表 CSV、照片、校准记录和公差都是公开脚本生成的合成数据。

这份模拟仪表导出每行只有一个读数。四支点、三个阶段和两次摆位应有 24 行。`vendor-map.json` 指定分号分隔、逗号小数、以毫秒记录的时间及其零点，并把 `P1/P2`、`PRE/ON/POST` 和 `CH1…CH4` 映射到登记好的摆位、阶段和秤点。原表逐行保留采集 UUID、样件号、仪器编号、时间与单位。

从仓库根目录生成另一份完整证据包：

```sh
uv run python examples/static-weighing/generate_vendor.py \
  /tmp/simtrail-vendor-centered --case centered --zip /tmp/simtrail-vendor-centered.zip
```

脚本实际运行 `weighing import-csv`、`weighing evaluate`、`weighing replay`，并核对前后两份完整报告。居中情形 24/24 行都有来源。第一次摆位的净质量为 720 g，投影为 (−2, 4) mm，保守足底裕度为 16.134–17.866 mm。换成 `--case offset` 后，同样净质量的样件会低于裕度门槛；`--case incomplete` 则保留 23/24 行，指出第二次摆位缺少西北秤的卸载复零。三个情形的实物判定均为 `INCONCLUSIVE`。

要练习一轮独立录入，请使用包内 `weighing prepare` 命令创建新会话，再打开生成的 `entry.html`。每次准备会分配一个新采集编号。随包提供的 `worksheet.json` 和 `vendor-export.csv` 使用原模拟采集编号，只用于复算那一轮数据。
