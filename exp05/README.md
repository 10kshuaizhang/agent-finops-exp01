# EXP05 · How Much Does an Unused Tool Cost an AI Agent?
离线预检已完成。[DeepSeek 试跑已归档](results/pilot-01/README.md)。使用 Python 3.10+ 标准库，在解压后的 exp05 目录执行。

## 任务和控制变量
Please order two blue mugs. 同一请求、同一模型、同一输出上限。三个订单工具固定在开头，嵌套加入 19 种资源的查询、归档和恢复工具。变量是这批特定工具定义的增量，数量、描述长度和语义一起变化。额外工具按任务意图预先定义为无关。若模型选错，保留失败记录。只检查第一步工具选择和参数，所有工具均不执行。

## 离线复现
    python3 check.py
    python3 run.py --out replay
    diff -r offline replay

三列依次为工具数、未压缩 UTF-8 JSON 请求体字节、相对 3 个工具的增量。模型名占位为 offline。3/10/30/60 个工具对应 1075/2758/7726/15104 字节。将每个额外工具单独加到原始三个工具上，增量最小 229、中位 245、最大 265 字节。字节不能直接折算为模型输入 token 或费用。

## DeepSeek pilot · completed

The four offline files preserve the original serialization. Live mode uses DeepSeek Chat Completions, non-thinking mode, standard tool schemas and a 256-token output limit. Compare live groups with each other. Historical bytes are not token or billing measurements.

The maintainer triggers the pilot after setting DEEPSEEK_API_KEY in Actions secrets. The workflow runs once per explicit launch file change on main or manual dispatch. No tool side effects. Three randomized blocks of four calls. No automatic retry. Check partial results before any new launch. Interruption may leave billed requests without recorded usage.

Score exactly one create_order call with product "blue mug" and integer quantity 2. Record all failures. Compare paired input, cached and uncached tokens, output, elapsed time and argument accuracy. Missing usage is unknown. Estimate cost using dated rates for cache hits, misses and output separately. Never infer production reliability from three trials or equate correct tool selection with order delivery.
