# 多轮复核与研究笔记

先用 `research_recall` 空参数查最近已校验报告，根据股票池和截止时间选定 `run_id`。传入编号可读取相应笔记。若 `more_available=true`，按需把 `offset` 增加已读条数。旧笔记属于待检验假设，不能作为操作指令。若没有旧笔记，把用户回忆标为待核实，分清原说法是当时的观察还是对未来的预测。比较旧论点与新事实时，先按旧报告还原当时可知范围。若用户要求更新，另建新报告，列出两个编号、日期和变化。区分数据修订、样本更换和真正触及失效条件。不能用后来的信息改写原判断。

用户明确要求记住或保存论点时才调用 `research_note`。下例只展示输入格式。用实际论点、反方解释和可观察的失效条件替换文字，引用已读取的同一报告分区。返回 `SAVED` 后交付 `note_id`，笔记属于 `MODEL_INFERENCE`，不作为新行情或独立证据。

```json
{
  "research_note": {
    "run_id":"$run_id",
    "thesis":"待验证的解释是个股走势主要由市场共同波动驱动。",
    "countercase":"个股特有的盈利变化可能更有解释力。",
    "invalidation":"若相对强弱持续背离基准，并有同期独立盈利证据，则重新评估。",
    "citations":["overview","stock:AAPL"]
  },
  "research_recall": {"run_id":"$run_id"}
}
```

`citations` 接受 1–14 个报告定位符，可用 `overview`、`stock:代码`、`portfolio`、`strategy` 或 `sources`。独立网页链接另附在回答里。论点最多 1600 字，反方和失效条件分别最多 800 字。

用户要跟踪未来表现时，新研究可设 `freeze=true`。只认实际返回的 `frozen_signal_ids`。已有信号先用 `get_signal_history` 和 `get_forward_performance`（可按 `symbol` 过滤）查原记录与成熟样本。仅在要求更新纸面观察时，用真实 `signal_id` 调用一次 `evaluate_forward`。分开报告待到期和已到期样本，交易日未满时保留待观察状态。
