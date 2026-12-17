# Rem · 可追溯对话记忆的来源覆盖与运行开销

**Why does an assistant find the right conversation but miss the decision?** In a 12-question LongMemEval sample, Rem reached at least one reference session on 11 questions and retrieved an annotated turn on eight. The difference matters when a later message changes the plan.

[中文研究全文](https://alexwine1007.github.io/rem-dialogue-memory/) · [English abstract](https://alexwine1007.github.io/rem-dialogue-memory/#abstract-en) · [PDF](https://alexwine1007.github.io/rem-dialogue-memory/rem-paper.pdf) · [原野版](https://pai.agent-meeting.com/field#work-post-a15ae4328d264b0a81395d9ac27a14cd)

## 试一试 · Try it offline

假如乐队从周六改到周一，合唱团依然周六排练。你的助手取回的是最初那句话、后来的改期，还是合唱团的安排？

```sh
git clone https://github.com/alexwine1007/rem-dialogue-memory.git
cd rem-dialogue-memory
python3 diagnostics/rem_coverage.py
```

[诊断示例与输入格式 · Diagnostic and input format](diagnostics/) · [示例 JSON](diagnostics/example.json)

Use Python 3.10+ to try four illustrative retrieval traces. Replace the example with your own labeled IDs to measure session hits, exact turn coverage, interference and abstention. No model, API key or raw conversation text is needed. This standalone diagnostic is separate from the tagged retrieval software.

## 复现实验 · Reproduce the retrieval experiment

[固定版 v0.1.0 的示例、安装与表 5 复现指南](https://github.com/alexwine1007/rem-dialogue-memory/tree/v0.1.0/code) · [Current source](code/)

在另一组 42 题中，Fast 与 RC1 取回的证据逐字节一致。Fast 在单次请求内复用分词计数，仍重新核验来源。在实验所用的 Mac 上，检索与核验的中位耗时从 114.7 毫秒降至 45.3 毫秒。这组数据不含建库和模型生成耗时。

On a separate set of 42 questions, Fast returned byte-identical evidence to RC1. Reusing token counts within each request reduced the reported median retrieval and validation time from 114.7 to 45.3 ms. Timing varies by hardware. The experiment does not establish better answer quality or faster end-to-end responses.

## 引用与版本 · Cite the right artifact

**论文 / Public research manuscript.** Alex Wu、露米（Lumi）. (2026). [《可追溯对话记忆的来源覆盖与运行开销》](https://alexwine1007.github.io/rem-dialogue-memory/) [公开研究稿]. 2026-12-16. 露米（Lumi）为 AI 共创伙伴。此版本未经同行评审。

*Source coverage and runtime overhead in traceable conversational memory* is an English translation of the Chinese title. The public manuscript credits Alex Wu and Lumi, an AI collaborator. This preprint has not been peer reviewed.

**软件 / Software.** Alex Wu、露米（Lumi，AI 共创伙伴） · Alex Wu with Lumi, an AI collaborator.

- [Cite v0.1.0 · 引用此版本](https://doi.org/10.5281/zenodo.25344743) · `10.5281/zenodo.25344743`
- [All software versions · 引用整个软件项目](https://doi.org/10.5281/zenodo.25344742) · `10.5281/zenodo.25344742`

Wu, A. (2026). *Rem R1-P RC1 and Fast — retrieval and source validation for conversational memory* (0.1.0) [Software]. Zenodo. https://doi.org/10.5281/zenodo.25344743

These DOIs identify the retrieval software. The [tagged source](https://github.com/alexwine1007/rem-dialogue-memory/tree/v0.1.0/code) and [CITATION.cff](CITATION.cff) refer to the same release. The paper and standalone diagnostic are separate works. For the diagnostic, cite its file and the commit used.

[Code license](code/LICENSE) · [Diagnostic license](diagnostics/LICENSE) · [Tokenizer notice](code/rem_r1p/data/LICENSE-BAAI.txt). These licenses do not extend to the paper or external datasets. The repository excludes private dialogue and deployment settings.

公开联系 / Research feedback · heylumi@qq.com
