# Did your assistant retrieve the decision? · 助手找到了那句决定吗？

From the repository root, run the example with Python 3.10 or newer. No packages, account, network or API key are needed. The tool reads only local IDs.

```sh
python3 diagnostics/rem_coverage.py
python3 -m unittest discover -s diagnostics
```

## 一分钟试用 · A one-minute check

假如你要安排一场排练，记忆系统取回了上次聊过的时间。哪一句才是最后的决定？

| ID | 对话 · Chat | 原话 · Example turn |
|---|---|---|
| a | chat1 | 乐队先约周六吧。 / Saturday might work for band practice. |
| b | chat1 | 乐队改到周一晚上。 / Move band practice to Monday evening. |
| c | chat2 | 合唱团周六晚上排练。 / The choir rehearses on Saturday evening. |

问乐队什么时候排练。若只取回 a，找对了聊天，却漏掉改期的决定。取回 b 和 c 时，虽然有答案，也混入了另一场排练。单独取回 b 就能避开这两种问题。再问“什么是和声”时，这些私人记忆都不需要。

For the band question, the first retrieval finds the right session but misses the decision. The second finds the decision alongside a conflicting choir schedule. Only the third has the decision without the labeled distractor. A separate question about the meaning of harmony needs no history. These four synthetic traces illustrate the metrics. They are not performance results for a particular system.

## Bring your own results · 评估自己的检索结果

Copy [example.json](example.json) and run `python3 diagnostics/rem_coverage.py your_file.json`. Each row has a unique string id. Map visible turn IDs to session IDs in sessions. Supply the IDs returned by your system in retrieved. Mark the necessary turns in required and misleading ones in distractors. Use disjoint labels and nonempty opaque string IDs. Never include names, messages, credentials or hidden turns. Keep the output private if IDs can be linked to a user.

每个问题先独立标注必要发言和干扰发言，检索后再填写取回的编号。不同系统使用相同的可见历史、条件和预算。不要把标注传给检索器。结果是证据覆盖统计，无法单独判断最终回答是否正确。

| Count | Definition | 示例 |
|---|---|---|
| session_hit | At least one session containing a required turn was reached | 3/3 |
| turn_hit | At least one required turn was retrieved | 2/3 |
| complete | All required turns were retrieved | 2/3 |
| interference | A labeled distractor was retrieved | 1/3 |
| clean_complete | All required turns with no labeled distractor | 1/3 |
| empty | Nothing retrieved when required is empty | 1/1 |

The first five counts use related questions only. An empty required list explicitly marks an unrelated question. Unlabeled questions must be excluded. Reference sessions here are derived from required turns. For the public paper’s LongMemEval protocol, use the [pinned replication code](https://github.com/alexwine1007/rem-dialogue-memory/tree/v0.1.0/code) with the benchmark’s own annotations. See the [public paper](https://alexwine1007.github.io/rem-dialogue-memory/#results) for definitions. This standalone educational example has its own [MIT license](LICENSE).
