# Two matching endpoints can hide a missing interval

[离线对照页 / Offline comparison](example.html) · [生成器 / Generator](generate.py)

在仓库根目录执行：

```sh
uv run python examples/endurance/generate.py /tmp/simtrail-endurance-demo
```

三个合成情形均观察一台虚构送料装置的 24 秒窗口，以同一个单调时钟记录。必检项为累计拒绝次数，初值均为 13，登记允许新增 0 次。位置通道每 4 秒抽样，仅供参考。夹具规定相邻采样最多间隔 6 秒。

| 运行目录 | 实际记录 | 可计入覆盖 | 运行判据 |
| --- | --- | ---: | --- |
| `complete` | 首末均为 13，采样连续 | 24 秒 | PASS |
| `gap` | 同样从 13 到 13，第 8、12 秒缺失，4–16 秒不能计入 | 12 秒 | INCONCLUSIVE |
| `increment` | 第 8 秒为 13，第 12 秒为 15，两次新增落在这两次读数之间 | 24 秒 | FAIL |

Open `example.html` for the comparison. Each run also includes `report.zh.html`, `report.en.html`, a frozen registration, method and criterion evidence, start and end receipts, the original JSONL samples, and the evidence index. The generator uses the production evidence builder and replayer. All data and qualification attachments are explicitly simulated. The physical verdict stays inconclusive.

To replay a single example and print its evidence report:

```sh
run=/tmp/simtrail-endurance-demo/gap
index_sha=$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$run/index.json")
uv run simtrail endurance replay index.json --evidence-root "$run" \
  --expect-index-sha256 "$index_sha" --format html --language en --out "$run/replayed.html"
```

A cumulative count measures only the events defined by that counter. Periodic position samples establish values at the sampling times; a brief excursion between them may be missed.
