# 删掉零面积面，为什么模型会开边？

[独立 HTML 图示](example.html) · [生成器源码](generate.py)

这个自建三角双锥有八张三角面。其中一张的三个顶点共线，面积为零。沿接缝，上侧三角面使用一条长边，下侧两个面分别使用一段短边。直接删除共线面后，这三条边各剩一个相邻面。它们仍在同一条直线上，因此只看模型外观容易漏掉开边。

The diagram uses the coordinates and face order read from each actual STL. Splitting the upper triangle at the existing middle vertex makes both sides share the same two edge segments.

| 文件 / File | 三角面 / Faces | 零面积 / Zero area | 开边 / Boundary |
| --- | ---: | ---: | ---: |
| `source.stl` | 8 | 1 | 0 |
| `delete-only.stl` | 7 | 0 | 3 |
| `repaired.stl` | 8 | 0 | 0 |

在仓库根目录执行下列命令，打开输出目录的 `example.html` 查看投影和每张局部面的顶点顺序。输出目录需要为空或尚未创建。

```sh
uv run python examples/mesh-repair/generate.py /tmp/simtrail-mesh-demo
```

The generator writes the three binary STL files, runs SimTrail's repair and independent verifier, and saves `repair.json`, `audits.json` and `verification.json`. Each panel identifies the changed faces and lists the actual boundary edges. The example verifies a local digital geometry edit. Physical strength, manufacturing tolerances and print quality require separate measurements.
