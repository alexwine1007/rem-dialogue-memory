# Rem R1-P Fast · 可追溯对话记忆

Rem 从授权的对话历史中检索原话，保留说话者、时间和来源，在使用前重新核对。这里公开的是论文表 5 的 **R1-P RC1 检索基线和 R1-P Fast**，以及默认关闭的相邻补查与排名补查。论文署名：Alex Wu、露米（Lumi，AI 共创伙伴）。

[论文全文与 PDF](https://alexwine1007.github.io/rem-dialogue-memory/) · [LongMemEval 官方仓库](https://github.com/xiaowu0162/LongMemEval)

## 快速开始

需要 Python 3.10+ 和支持 FTS5 的 SQLite。安装依赖后，示例、测试和检索均可离线运行，不需要 API 密钥。

```sh
git clone https://github.com/alexwine1007/rem-dialogue-memory.git
cd rem-dialogue-memory/code
python -m venv .venv
. .venv/bin/activate
python -m pip install .
python examples/demo.py
python -B -m unittest discover -s tests -v
```

`rem_chat.RemMemory` 是 Fast 入口，`rem_r1p.RemMemory` 是 RC1 检索基线。Fast 只保存本次检索及核验所需的分词计数，不跨查询复用历史。数据库可用 `:memory:`；使用磁盘路径时会保存原话，撤回只阻止后续检索，不做物理擦除。

实用边界：宿主负责认证用户、过滤输入与控制历史可用范围；只能在最后一次 `validate` 通过后使用 `augmentation_text`，不应把历史当成新指令。不要传出内部 `carrier`。参考分词预算不代表模型窗口。词面不重合可能漏选，尤其是在助手复述与用户原话不一致时。这里不包含生产接入、私聊、部署配置、模型权重、生成端请求或人工评分。

## 复核表 5

论文表 5 的代码固定为 [v0.1.0](https://github.com/alexwine1007/rem-dialogue-memory/tree/v0.1.0/code)，不要使用持续更新的 `main` 来复现原论文数据。请在新的目录中检出该标签，再按上面的步骤安装依赖（已有克隆也可检出该标签）。

```sh
git clone --branch v0.1.0 --single-branch https://github.com/alexwine1007/rem-dialogue-memory.git rem-table5-v0.1.0
cd rem-table5-v0.1.0/code
python -m venv .venv
. .venv/bin/activate
python -m pip install .
```

下载官方固定版 LongMemEval S 数据（约 277 MB，数据不随仓库分发）：

```sh
curl -fL 'https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/resolve/98d7416c24c778c2fee6e6f3006e7a073259d48f/longmemeval_s_cleaned.json' -o longmemeval_s_cleaned.json
python benchmarks/run.py longmemeval_s_cleaned.json
```

脚本锁定论文原来的 42 题、核对数据和每题投影摘要，比较四种策略。标注只在检索完成后参与评分。报告证据一致性、发言与会话覆盖、找全题数以及本机检索与核验延时。耗时随设备变化，未包括建库时间或模型生成。这不是论文所有实验的复现包。

## 许可证与第三方材料

`code/` 中的 Rem 原创代码、示例和脚本采用 [MIT](LICENSE)；不改变论文、站点或外部数据的许可。随包仅附带 [BAAI/bge-small-zh-v1.5](https://huggingface.co/BAAI/bge-small-zh-v1.5/tree/7999e1d3359715c523056ef9478215996d62a620) 的 `tokenizer.json`（原样、无权重），保留 [上游 MIT 声明](rem_r1p/data/LICENSE-BAAI.txt)。LongMemEval 的数据与原始文本归其各自上游，不在本仓库中。
