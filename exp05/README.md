# EXP05 · How Much Does an Unused Tool Cost an AI Agent?
离线预检已完成。真实模型试跑待执行。使用 Python 3.10+ 标准库，在解压后的 exp05 目录执行。

## 任务和控制变量
Please order two blue mugs. 同一请求、同一模型、同一输出上限。三个订单工具固定在开头，嵌套加入 19 种资源的查询、归档和恢复工具。变量是这批特定工具定义的增量，数量、描述长度和语义一起变化。额外工具按任务意图预先定义为无关。若模型选错，保留失败记录。只检查第一步工具选择和参数，所有工具均不执行。

## 离线复现
    python3 check.py
    python3 run.py --out replay
    diff -r offline replay

三列依次为工具数、未压缩 UTF-8 JSON 请求体字节、相对 3 个工具的增量。模型名占位为 offline。3/10/30/60 个工具对应 1075/2758/7726/15104 字节。将每个额外工具单独加到原始三个工具上，增量最小 229、中位 245、最大 265 字节。字节不能直接折算为模型输入 token 或费用。

## 试验机运行（使用自己的 API 额度）
在本机安全配置 OPENAI_API_KEY。选择支持 Chat Completions、strict function tools、parallel_tool_calls=false 和 max_completion_tokens 的具体模型版本。确认项目预算可承受 12 次调用，单次最多 256 个生成 token。将 MODEL_ID 替换成实际模型名称。

    python3 run.py --live-model MODEL_ID --out pilot-01

三轮，每轮四组各一次，固定种子随机排列。网络错误即停止，检查已记录的 observations.jsonl 和服务端用量，重跑须另选目录且会再次计费。无需分享密钥。回传 pilot-01 下的请求与 observations.jsonl 即可。脚本保留完整 API 响应，分享前检查元数据。
   
## 试跑验收
核对 12 条记录和响应模型版本。每轮按 3 工具基线配对，比较 usage.prompt_tokens、prompt_tokens_details.cached_tokens、completion_tokens 和 elapsed_s。缓存字段缺失记为未知。严格通过条件为一次 create_order 且参数精确匹配 product=blue mug、quantity=2，单列可接受同义词造成的误判。对失败同样保留用量。若有适用价目，按各类 token 实际对应单价估算并注明日期，缺价留空。计费口径为每次正确工具选择的成本，零次正确则未定义。三轮只用于检查接入和识别异常。进入正式实验前再做工具位置轮换、多种请求和动态加载对照，计入发现工具所需的额外步骤。
