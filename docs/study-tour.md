# 研学团路线与到柜台账

研学团在前台报想看的矿名，老师定起点和最多能逛的柜数。系统按现行签发词典的俗名与来处（地域、展厅范围）认矿，歧义词不猜，留待老师确认；路线只排开放厅里的在展标本，按“矿种覆盖尽量多、换厅尽量少”求解，并把舍下的内容逐条给出缘由。

## 命令

所有命令走 `python3 -m app call <command> --role <role> --body '<json>'`，或经 `POST /commands/<command>` 携带 Bearer token。建团、报到、重排、确认是馆内工位操作（admin/operator）；查路线对三种角色开放。

| 命令（主名与别名） | 角色 | 作用 |
|---|---|---|
| `plan-tour`（`create-tour`、`start-tour`、`tour-plan`、`create-study-tour`） | staff | 报矿名、起点、柜额度，签发第 1 版路线 |
| `read-tour`（`tour-route`、`get-tour`、`query-tour`、`read-tour-route`） | 全部 | 当下路线、额度、已报到柜、漏看缘由；可带 `route_ref` 读历史签单 |
| `check-in-cabinet`（`cabinet-check-in`、`record-arrival`、`report-cabinet`、`arrive-cabinet` 等） | staff | 到柜记录；按所带 `route_ref` 认路线，扣额度并重排余程 |
| `replan-tour`（`reroute-tour`、`replan`、`rearrange-tour`） | staff | 闭厅、移柜后按现场重排余程，签发新版本 |
| `confirm-tour-term`（`confirm-term`、`resolve-tour-term`、`confirm-ambiguous`） | staff | 确认歧义词的矿种，或补来处上下文后重新认矿 |
| `list-tours`（`tour-list`） | staff | 列团与当前路线摘要 |

字段同时接受常见别名：团号可用 `tour_id`/`tour_ref`/`group_id`/`id`；额度可用 `max_cabinets`/`cabinet_quota`/`max_stops`/`quota`；矿名清单可用 `wants`/`minerals`/`wanted`/`names`/`wish_list`，每项是字符串或 `{"name": "lamp crystal", "region": "RIDGE", "hall": "NORTH-HALL"}`；起点是已登记的厅码或柜码（也接受 `{"hall": "..."}` 对象）。

## 规划口径

1. 每个矿名经 `label_resolution.rewrite` 用现行词典解析：`resolved` 得到唯一矿种；`ambiguous` 保留全部候选与缺失上下文；`unlisted` 记入漏看。
2. 以当前柜位投影取候选柜：最新状态为 `display` 且所在厅 `is_open=1`。在途（held）、入库（stored）、闭厅（display 但厅关闭）都不进路线。
3. 以柜为额度单位：一条路线的柜数不超过 `max_cabinets - 已报到柜数`。候选柜按子集精确搜索（候选过多时退化为确定性贪心），字典序目标为：新增矿种数最多 → 换厅次数最少 → 柜码序列稳定。选中的柜按厅分组，起点厅优先，厅内按柜码排序。
4. 每个路线版本（`tour_routes`）冻结词典版、目录序列、锚点厅、额度与完整 stops 快照；每柜列出标本、覆盖矿种和对应的申报位次。

## 取舍与漏看缘由

`read-tour` 返回 `missed`（同 `omitted`）数组，每项带 `reason`：

- `ambiguous`：俗名在不同来处指向不同矿种，附 `candidates` 与 `missing_context`，需 `confirm-tour-term`。
- `unlisted`：现行词典（含退休词处理）认不出。
- `hall_closed`：标本仍在展但所在厅关闭，附 `closed_halls` 与有效闭厅单。
- `specimen_in_transit` / `specimen_stored`：移柜在途或已入库。
- `quota_exhausted`：有开放在展柜但柜额度装不下，附 `available_cabinets`；这些条目同时进 `sacrificed`，`trade_off` 汇总申报矿种、已覆盖矿种、换厅次数与舍弃数。

## 报到、迟到与重试

- 到柜记录必须带 `arrival_ref`（重试幂等键）与 `cabinet`；可带 `route_ref` 表示队伍当时领取的路线版本。
- 记录的柜必须是该路线版本快照中的停柜；迟到记录即使对应旧版本、而当下路线已重排，仍按旧签单认账（`recognised_against` 回显）。未带 `route_ref` 时先认当前路线，找不到再回查该团含此柜的最新历史版本。
- 每柜每团只扣一次额度：同一 `arrival_ref` 同体重试返回首次结果；同号不同体返回 409 `arrival_ref_reused`；同柜不同报到号也不重复扣。HTTP 层另可用 `Idempotency-Key` 做传输级去重。
- 报到成功后立即按剩余额度重排余程并签发新路线版本；之后闭厅、移柜再调 `replan-tour`。已报到柜保留在 `visited` 与版本链中，额度照扣。

## 示例

```sh
python3 -m app --database ./data/tour.sqlite3 seed
python3 -m app call plan-tour --role operator --body '{
  "tour_id": "TOUR-01", "start": "NORTH-HALL", "max_cabinets": 3,
  "wants": ["lamp crystal", "winter beam", "钟乳石"]
}'
python3 -m app call check-in-cabinet --role operator --body '{
  "tour_id": "TOUR-01", "arrival_ref": "ARR-01",
  "cabinet": "CAB-A12", "route_ref": "ROUTE-TOUR-01-V1"
}'
python3 -m app call close-hall --role operator --body '{
  "hall": "EAST-HALL", "ref": "CLOSE-01", "note": "East relighting", "because_of": "WORK-1"
}'
python3 -m app call replan-tour --role operator --body '{"tour_id": "TOUR-01", "reason": "East hall closed"}'
python3 -m app call read-tour --role viewer --body '{"tour_id": "TOUR-01"}'
python3 -m app tour-demo
```

`python3 -m app tour-demo` 在临时库上回放完整脚本：三厅路线、准点报到、闭厅重排、迟到旧单认账、重试一致、歧义确认改道。
