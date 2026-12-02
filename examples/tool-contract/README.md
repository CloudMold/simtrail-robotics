# Six questions, six possible votes

[离线对照页](example.html) · [生成源码](generate.py)

在仓库根目录运行：

```sh
uv run python examples/tool-contract/generate.py /tmp/simtrail-tool-contract
```

打开输出的 `example.html` 查看六道题的结果。每次运行会重新冻结题目、工具目录、请求配置和允许使用的工具，再从原始请求、响应及索引生成中英文报告。工具均为虚构的查询或整数计算声明，示例只处理本地文件。

| 登记题 | 记录内容 | 结构判定 |
| --- | --- | --- |
| `two-lookups` | 同一题分别查询 fern 与 amber，两次调用均合规 | 1 道合格题 |
| `wrong-type` | `/quantity` 为字符串 `"4"`，登记类型为整数；同题另一次计算的参数正确 | 整题不合格 |
| `missing-field` | 查询参数为 `{}`，缺少 `/sku` | 不合格 |
| `unknown-tool` | 工具名写成未登记的 `look_up_card` | 不合格 |
| `no-response` | 已保存请求，响应原件缺失 | 保留在分母，待证 |
| `semantic-miss` | 原题要查 fern，调用却查 slate，两个货号都是合法取值 | 结构合格；语义需另审 |

The registered threshold is one half, or three of the six cases. Two cases are structurally valid, three are invalid and one lacks a response. The unresolved case stays in the denominator. Seven captured calls belong to five returned responses. One case containing two valid calls still counts once; a second case with one valid call and one invalid call is invalid.

The saved `lookup_card({"sku":"slate"})` call satisfies the declared schema even though the prompt asked for fern. Read the prompt and the original argument string together to see the semantic mistake. Nothing dispatches these calls or retrieves actual inventory.

从保存的原件再次生成英文报告：

```sh
run=/tmp/simtrail-tool-contract
index_sha=$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$run/index.json")
uv run simtrail tool-contract replay index.json --evidence-root "$run" \
  --expect-index-sha256 "$index_sha" --format html --language en --out "$run/replayed.html"
```

For an additional offline witness, run `uv run --locked --python 3.11 python examples/tool-contract/signature_demo.py`. A fictional no-argument method and an open-object schema both accept the empty object. Add an extra field and the schema still accepts it, while Python keyword binding rejects it. Neither test imports or executes the handler.
