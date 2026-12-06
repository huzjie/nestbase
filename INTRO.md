# 会话即进程，知识即图谱：从一次 8 小时无人值守的多智能体比赛冠军，拆解长时程智能体基座的三个原语

> 一句话：一个多智能体系统能不能跑 8 小时无人值守，不取决于你换了哪个模型，
> 取决于三件事——**worker 死了能不能有人接手、接手的人知不知道前人踩过什么坑、
> 知识多了以后读得完读不完**。这篇把这三件事拆成可实现的代码。

---

## 0. 先说清楚热点是什么，然后立刻不谈它

有个开源的多智能体自动渗透框架在 634 支队伍的攻防赛初赛里拿了第一，8 小时全程零人工，
token 消耗约 10 亿——是第二名 45 亿的四分之一。它的作者做了一件比"夺冠"更有价值的事：
把这套协作机制从渗透场景里抽出来，做成一个通用基座单独开源。

抽出来以后只剩三个能力：

- **造人**：新开一个 AI 会话，像人一样在输入框里敲命令
- **语言**：让智能体之间互相说话
- **历史**：把知识沉淀成一张分层的事实图谱

听起来平平无奇。但如果你真的写过一个跑一夜的 agent 系统，你会知道这三件事
每一件都是一个具体的坑，而不是一个抽象的概念。下面全部讲实现。

---

## 1. 第一个原语：worker 不是对象，是会话

这是全文最重要的一句话，也是最容易被糊弄过去的一句话。

大多数人写多智能体，写的是：

```python
class Worker:
    def __init__(self, name, model):
        self.history = []
    def step(self, task):
        self.history.append(...)
```

这个类有一个致命属性：**它的生命周期等于持有它的那个进程**。于是：

- "第 3 个 agent 在第 5 小时崩了，第 4 个接手" —— 无法表达，因为第 3 个
  和第 4 个是同一个对象；
- "交接" —— 无处安放，因为对象没有"死后遗言"这个概念；
- "它当时的上下文有多满" —— 只能靠猜。

换成会话语义，这些问题自动有位置：

```python
class Session:
    id, role, tier, born_ms, died_ms
    context_tokens, context_limit      # 占用是可观测的数字，不是感觉
    state: spawned/running/idle/saturated/dead/reaped/done
    successor = None                   # 明确记录"谁接了我的班"
    handover_in, handover_out          # 明确记录"谁的话我读了"
```

`spawn()` 返回的是一个**即使已经死了仍然可读**的句柄。这一点是整个设计的支点：

```python
def recycle(self, session, next_action=""):
    ho = self.extract_handover(session, next_action)   # 1. 先要遗言
    node = self.persist_handover(ho, session)          # 2. 遗言入图谱
    self.launcher.kill(session)                        # 3. 再杀
    succ = self.spawn(session.role, session.tier, handover=ho)  # 4. 带遗言上岗
    session.successor = succ.id
    return succ, ho, node
```

顺序不可调换。**先杀后问，问的是尸体**；而尸体不会回答，于是你只能拿到一个
空的交接，接班的人从零开始——你付出了一次回收的全部成本，却没有拿到任何收益。
这是"回收反而变慢"最常见的原因，不是玄学。

### 可复用的工程要点

1. **上下文占用必须自己记账**。真实 CLI 不告诉你精确占用，所以用"每轮输入输出
   token 累加"来近似，并按 `context_limit` 算比例。有数字才能定阈值，
   没数字只能靠"感觉它快满了"。
2. **饱和是一个事件，不是一个判断**。`charge_context()` 里一旦越过阈值就把
   `state` 置为 `SATURATED`，调度器只读状态。这样"什么时候该回收"在日志里
   有明确的时间戳。
3. **接班人继承的是游标，不是历史**。前任读到第几条消息，接班人就从第几条开始。
   否则你刚清空的上下文，会被"重读今天所有的聊天记录"立刻填满。

---

## 2. 第二个原语：说出来的话要能查到第几句

多智能体的"语言"，最常见的实现是"让几个模型在一个共享对话里发言"。这个做法
在 demo 里很好看，在长跑里必崩，原因不是模型，是三个结构性问题：

| 问题 | 表现 |
|---|---|
| 没有序号 | 事后无法回答"它在派这个任务之前知道什么" |
| 没有寻址 | 一条只该给 A 的报告，B 也读到了，B 开始做 A 的活 |
| 无法重放 | 崩了以后接手的人只能从零开始，而不是从断点开始 |

所以消息层不是聊天，是 **journal（追加日志）**：

```python
Journal.emit(Message(sender, role, intent, topic, body, refs, payload))
# -> 每条自带 seq（全序）、ts_ms（说出时刻）、to（寻址）、intent（动词）
```

消费侧是**拉模式 + 每消费者独立游标**：

```python
entries = journal.after(cursor, intents=[Intent.REPORT], to_me=sess.id)
```

拉模式不是复古，是长跑条件下的唯一选择：推模式下，一个慢的处理器会反压生产者，
一个死掉的处理器会带走它还没处理的消息。拉模式下，慢就是慢，落后就落后，
看门狗发现游标不动就知道出事了。

### 一个很小但很值钱的设计：意图是类型化的

```python
Intent.ALL = (ORDER, REPORT, QUESTION, ANSWER, CLAIM, DISPUTE,
              HANDOVER, BUDGET, HEARTBEAT)
```

再配一张每个意图的必填字段表：

```python
SCHEMAS = {
  Intent.ORDER:    {"required": ("task", "priority"), ...},
  Intent.REPORT:   {"required": ("status",), ...},   # status ∈ ok/blocked/failed/partial/no-finding
  Intent.CLAIM:    {"required": ("title", "summary"), ...},
  Intent.DISPUTE:  {"required": ("target", "why"), ...},
}
```

自由文本的 agent 间通信会腐烂得很快：某天一个 worker 开始把"报告"当"指令"发，
调度器的提示词模板默默把它当指令解释，整个运行就歪了，而且日志里看不出任何异常。
而字段校验的代价是几次字典查找——**在发送点报错，而不是在三小时后在提示词里报错**。

还有一条容易漏的：`ORDER` 和 `REPORT` 必须寻址。一个不写收件人的 ORDER，
在 20 个 worker 的舰队里就是 20 份工作。

---

## 3. 第三个原语：分层事实图谱，解决的不是"存"而是"读"

知识存储谁都会写。真正的问题是：跑到第 6 小时，你有 400 条事实，而每个
worker 的上下文只有 260k token，其中一半还要留给当前任务。

把知识平铺成 key-value，会失败在两个很具体的地方：

**中毒**：一条错的事实写进去，之后每一个接手的人都把它当权威引用，
因为它看起来和别的事实一模一样。

**烧上下文**：读完 400 条事实的全文要 200k token，于是 agent 把整个预算花在
重复读第 1 小时就知道的东西上。

三层结构同时打这两个点：**默认只读标题，需要时再往下钻，且每条事实都带
"可撤回"通道**。

```
title      "target runs nginx 1.18"                    ~9 token
summary    "Server header on :8080 shows nginx/1.18.0"  ~12 token
evidence   "Server: nginx/1.18.0"  [tool-output, ref]   ~8 token
```

同一个查询，`recall(g, "nginx", Tier.TITLE)` 花 9 token，
`Tier.EVIDENCE` 花 29 token。**检索的返回值里必须带上"这次读花了多少 token、
全量读要花多少"**，否则"我们省了 90% 上下文"永远只是一句宣称：

```python
nodes, rep = recall(g, "nginx", Tier.SUMMARY, budget_tokens=600)
# rep = {query, tier, candidates: 12, returned: 3, tokens: 41,
#        budget: 600, scan_cost: 118}
```

### 状态机比置信度重要

```python
Status.ACTIVE / DISPUTED / RETRACTED / SUPERSEDED
```

`RETRACTED` 是这一层最关键的一个状态，因为它是唯一一个能让"错的东西停下来"的
机制。如果系统只有"保留/删除"两个选项，团队一定选保留——删掉事实的同时也删掉了
"这条为什么是错的"这个更值钱的教训。于是错误继续传播，直到整个运行建立在
一条早就该撤回的假设上。

`retract(id, reason)` 把事实隔离，同时保留完整轨迹。这比任何"置信度打分"都管用，
因为它不试图用一个数字表达一件本质上需要上下文才能表达的事。

### 三件必须做的事

1. **按内容摘要合并重复**。同一条发现被三个人分别写下时，合成一个节点、
   证据取并集。不合并的话，第 6 小时的图谱就是一条事实的五个拼写。
2. **事件溯源，不是覆盖写**。每次变更追加一行 JSON，重放即重建。被 kill -9
   时最多丢最后一行（不完整的行直接跳过），而"这条事实被谁在什么时候质疑过"
   仍然查得到。
3. **交接也是事实**。`kind="handover"` 的节点和普通事实进同一张图，于是它可以
   被检索、被继承、被审计——"第 3 小时那次回收到底交接了什么"是一个查询，
   不是一次考古。

---

## 4. 四张消融表：哪些机制真的付钱

任何"我加了个机制所以变好了"的说法，都要用"拿掉它变差多少"来验证。

```
python -m nestbase ablate --pack recon
```

在默认上下文（260k）下，回收根本不触发（worker 还没填满窗口就把活干完了），
所以"拿掉回收"的 delta 恰好是 **0**。这不是 bug，这是"没人被回收时交接能值多少"的
正确答案。

真正能看出差别的，是把窗口压到 4k / 5k：

| context_limit | baseline verified | no-handover | no-recycle（无限窗口） |
|---|---|---|---|
| 4 000 | 8 | 5 | 8 |
| 5 000 | 8 | 5 | 8 |

两个数要一起读。**第一，回收但没交接，少 3 个已解（−37%）**——接班人从零开始，
把前任已经排除过的死胡同又走了一遍。**第二，`no-recycle` 和 baseline 打平在 8**，
看起来像"回收没用"，但 `no-recycle` 拿的是无限窗口，它根本没面对这个问题。
诚实的读法是：**回收是你为了在小窗口里活下来付的租金。**

同一个 `recon` 包，只动 `context_limit`：

| context_limit | verified | recycles | spawns | $ / verified |
|---|---|---|---|---|
| 5 000 | 7 / 12 | 8 | 17 | 0.1024 |
| 6 000 | 7 / 12 | 7 | 16 | 0.0892 |
| 6 500 | 11 / 12 | 2 | 10 | 0.0597 |
| 12 000 | 11 / 12 | 0 | 8 | 0.0574 |
| 260 000 | 11 / 12 | 0 | 8 | 0.0574 |

看最后两行：过了 ~12k，窗口就不再是约束，回收和交接的成本**恰好为零**——
因为它们从不发生。会动的列只有 `recycles`，而它只在 5 000 和 6 500 之间动。

**这两张表要一起看才有意义。** 窄窗口下回收确实救了命（不回收根本跑不完），
但它是有租金的：每次回收要付一次交接的成本，接班人要重新建立对任务的理解。
窗口够大时，这笔租金白交——所以"该不该回收"不是一个架构信仰问题，
是一个"你的窗口和你的任务粒度之比"的问题。

还有个反例必须写出来：`saturation` 包在窄窗口下 `no-recycle` 拿到 **18**，
baseline 只有 **9**。那个包全是简单题，回收的开销（更多 spawn、更多交接 token）
买不到任何东西。这条负面结果记在 `CHANGELOG.md` 里，没有藏起来——
**一个在所有基准上都赢的机制，通常意味着那个基准是围着这个机制写的。**

一个诚实的基座应该同时打印这两个数字，而不是只在你窗口小的时候夸自己，
或者只在你窗口大的时候骂回收没用。

---

## 5. 看门狗必须是笨的

三种失败会杀掉长跑，每种需要一个不同的、**不需要模型**的机制：

| 故障 | 现象 | 机制 |
|---|---|---|
| 崩溃 | 心跳停 | reaper 带遗言重启 |
| key 耗尽 | 429 | keypool 轮换 + 冷却 |
| 时间到 | 预算/窗口见底 | quota 拒绝新开工 |

这里有一条设计原则值得单独说：**监控 agent 的东西必须比 agent 更笨、更可靠**。
一个需要 LLM 来判断"它还活着吗"的看门狗，把被监控的故障原样引进了监控器本身。

我自己踩过的坑，正好是这条原则的反面教材：最初的心跳检查是这样的——

```python
if len(set(h.turns for h in last_three_beats)) == 1:
    return "stuck"          # 三次心跳，轮次没变 -> 卡住了
```

看起来很合理。实际上，一个**只是因为这一 tick 没排到活**的 worker，轮次也不会变。
于是健康的空闲 worker 被判定为"卡死"，被 kill、被重启、被接手——舰队在自我攻击。
日志里每一次都是 `cause=stuck`，非常像真的。

修法不是调阈值，是**改变判定的证据基础**：

```python
if hist[-1].note != "work":       # 上一次心跳后面没有跟过工作轮次
    return "alive"                # 空闲不是卡死
window = hist[-stuck_turns:]
if len(set(h.turns for h in window)) == 1 and len(window) > grace:
    return "stuck"
```

阈值调不好的时候，先问"我用的是不是对的证据"，而不是"阈值该设多少"。

### key 轮换的一条细节

429 的 key 要**冷却**，不是**丢弃**。大多数限额几分钟就恢复，永久丢弃一个 key，
是舰队在跑到一半时明明有预算却用不上容量的标准原因。而 401/403 是硬失败，
必须直接标记为 DEAD，不能重试——把不可重试的错误当可重试，只会把配额烧在
注定失败的请求上。

---

## 6. 调度里那四条"用血换来的"规则

| 规则 | 它防止的失败 |
|---|---|
| 便宜的先做 | 开局就把预算砸在最难的那题上，第 5 小时既没结果也没钱做简单的 |
| 三次失败就止损 | 第三次同样的失败是策略问题，不是模型问题 |
| 难度 ≥0.75 直接上强模型 | 让弱模型反复试难题，是最贵的错误——每次试都要付全价买一个几乎确定的失败 |
| 截止前抢救半成品 | 已经拿到的部分结果是付过钱的价值，截止不是丢掉它的理由 |

这四条我写成了可检查的谓词 `Rule(name, fn, why)`，而不是分散在 if 里。好处很具体：
`Decision` 会记录**是哪条规则触发了这个动作**，于是事后复盘是读日志，不是推理。

还有一个顺序问题，看起来琐碎但会毁掉一次运行：

```
1. 先收割已死（止损）
2. 再存报告（结算）
3. 再回收（交接）
4. 最后派活
```

先把活派出去再结算报告，你会对同一件事重复付钱——某个 worker 刚报完"这个做完了"，
但派活逻辑还没读到报告，于是把同一个任务又派给另一个人。这个 bug 稳定复现，
且每次都要一整个运行的成本才能发现。

---

## 7. 可复用的提示词模板：交接单

这是全文唯一一段能直接抄走的提示词。它的设计原则是：**五个带标签的行，
不允许散文，`UNKNOWN` 是合法值**。

```text
You are being recycled: your context window is full.
Write a handover for your successor. Be brutally specific and short.

Answer these five lines only:
1. DONE: what is finished and verified (with the command or ref that proves it)
2. DEAD-ENDS: what was tried and failed, and why it must not be retried
3. NEXT: the single highest-value next action
4. TRAPS: the one thing that looks right but is wrong
5. REFS: fact ids worth reading (comma separated, or 'none')

Rules: no prose, no restating the task, no encouragement. If you do not know
something, write UNKNOWN -- a successor can act on UNKNOWN, it cannot act on a
confident lie.
```

为什么是这五行：

- `DONE` 必须带证明（命令或引用），否则接班人会重做一遍"已完成"的事；
- `DEAD-ENDS` 是整张单子里最值钱的一行——它是唯一能阻止后代重复踩坑的信息；
- `NEXT` 只允许一个。给三个等于没给，接班人会在三个之间摇摆；
- `TRAPS` 描述"看起来对但错"的东西，这类知识无法从任何文档里得到；
- `REFS` 是把交接钉进图谱的锚点。

交接的解析器要能容忍真实模型的输出：编号、冒号、中英文标签、多行续写。
`Handover.unknown_fields()` 会把缺失字段列出来——**交接的质量是可以打分的**：
`python -m nestbase handover --run <id>` 直接给出字段完整率。

---

## 8. 这个基座里最值得抄走的五个决定

1. **worker 是会话**。有 id、有生死、有遗言、有接班人。这一条决定了后面所有
   可观测性是否成立。
2. **知识是图谱，默认只读标题**。读得浅是默认，读得深是要付费的动作。
3. **状态比分数可靠**。`RETRACTED` 比任何置信度阈值都更能阻止错误传播。
4. **监控器不需要模型**。看门狗要笨、要确定、要在 agent 全死的时候还活着。
5. **每个机制都要有消融表**。说不出"拿掉它会差多少"，就不要把它算进架构优势。

---

## 9. 怎么跑

```bash
python -m nestbase doctor                       # 8 项自检，零网络
python -m nestbase run --pack recon             # 12 个任务，写完整产物
python -m nestbase score --pack recon           # 诚实记分板
python -m nestbase ablate --pack recon           # 机制消融
python -m nestbase sweep --pack recon --knob skill
python -m nestbase serve                        # HTTP 控制面 :8686
```

接真实模型只需要换一个 launcher：

```python
from nestbase.worker.launcher import SubprocessLauncher, RecordingLauncher
launcher = RecordingLauncher(
    SubprocessLauncher(["claude", "--print"], timeout_s=300),
    "artifacts/exchanges.jsonl")
```

每一次交互都被录下来，于是"这次事故"可以离线原样重放——
这是"我们觉得是交接写坏了"和"这是那份交接，这是接班人拿到它之后做了什么"
之间的区别。

---

## 10. 局限，说清楚

- 检索是词法的（idf 加权词项重叠）。几千个节点以内够用，再多应该换嵌入检索，
  接口已经留好了。
- 场景里的 worker 是**worker 的模型**，不是 worker。它存在的意义是让编排层的
  改动可测量；真实模型从 launcher 接口进来。
- 成本是按档位单价算的算术。真实账单会因缓存命中更小，但比较的**形状**不变。
- `recycle_churn > 2.5`（每个任务平均被回收超过 2.5 次）说明上下文窗口相对于
  任务粒度太小——评测会判失败，而不是假装通过。

---

*本文所有数字均来自本仓库 `python -m nestbase score` / `ablate` 的实测输出，
按 seed 可复现。代码 MIT 协议。*
