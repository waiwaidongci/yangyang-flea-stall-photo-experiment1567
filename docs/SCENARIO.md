# 市场摊位照片去重提示实验操作过程

`make demo` 使用独立临时库。空库中的首次正常决定采用第 1 代数据。排除 `overlay-east` 后立即
进入退化状态。第 2 代撤销该项，回滚到第 1 代的内容产生第 3 代，期间排除持续生效。完成复核
解除排除后，业务决定恢复到初始结果。`stage-rows` 返回接收失败的行位置，`inspect-draft` 可另查隔离摘要。

| 步骤 | 命令 | 核验字段或结果 |
| --- | --- | --- |
| 1 | `stage-rows` | `base_generation` |
| 2 | `inspect-draft` | 已提交 |
| 3 | `publish` | `generation`, `item_count` |
| 4 | `assign-photo-review` | `generation`, `gate_epoch`, `decision` |
| 5 | `exclude` | `epoch`, `excluded` |
| 6 | `assign-photo-review` | `generation`, `gate_epoch`, `decision` |
| 7 | `assign-photo-review` | HTTP 409 |
| 8 | `stage-rows` | `base_generation` |
| 9 | `publish` | `generation`, `item_count` |
| 10 | `rollback` | `generation`, `source_generation` |
| 11 | `assign-photo-review` | `generation`, `gate_epoch`, `decision` |
| 12 | `restore` | `epoch`, `excluded` |
| 13 | `assign-photo-review` | `generation`, `gate_epoch`, `decision` |
| 14 | `coverage` | `current_generation`, `current_gate_epoch` |

在新库导入 `fixtures/seed.json` 后，可用下列 JSON 对象调用 `assign-photo-review`。

```json
{
  "query": {
    "participant": "visitor-07",
    "market": "RIVER",
    "mutex": "photo-confirm",
    "at": 3180,
    "max_age": 120
  }
}
```

同一业务输入可以通过 `--input` 读入，或 POST 到 `/v1/actions/assign-photo-review`。[HTTP 示例](../examples/actions.http)
按完整操作顺序给出请求。需要验证环境中已返回的回执时，调用 `review-receipt` 并传入回执编号及原始查询。
